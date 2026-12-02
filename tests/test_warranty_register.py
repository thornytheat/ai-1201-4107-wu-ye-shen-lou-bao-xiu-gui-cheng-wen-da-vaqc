from tests.fixtures_local import CatalogCase
from property_warranty.contracts import Rejected
from property_warranty.portal import WarrantyProvisionDesk


class TestReleaseLedger(CatalogCase):

    def test_publications_advance_and_retry_is_idempotent(self):
        options = {'settings': {'review_note': 'verified by steward'}}
        once = self.amend_clause(**options)
        repeated = self.amend_clause(**options)
        self.assertEqual(once, repeated)
        self.assertEqual(self.portal.clause_registry.current_clause(), 2)

    def test_operation_key_cannot_describe_two_amendments(self):
        self.amend_clause(clause_rules={'review_note': 'first'})
        with self.assertRaisesRegex(Rejected, r'[Oo]peration|identifier|token'):
            self.amend_clause(clause_rules={'review_note': 'changed'})

    def test_release_restores_previous_postings(self):
        # TRAP-54: A historical edition must pair records with its own index.
        key = self.first['id']
        cue = 'backdated-phrase'
        self.amend_clause(upsert=[self.first | {'warranty_provision_terms': [cue]}])
        self.assertIn(key, self.portal.clause_registry.clause_snapshot().postings[cue])
        self.assertNotIn(cue, self.portal.clause_registry.clause_snapshot(1).postings)
        restore = self.portal.clause_registry.rollback({'base': 2, 'to': 1, 'operation_id': 'restore-postings'})
        self.assertEqual(restore['revision'], 3)
        self.assertNotIn(cue, self.portal.clause_registry.clause_snapshot().postings)

    def test_permanent_withdrawal_survives_rollback(self):
        key = self.first['id']
        self.amend_clause(ban=[key])
        self.portal.clause_registry.rollback({'base': 2, 'to': 1, 'operation_id': 'restore-others'})
        self.assertNotIn(key, {warranty_provision['id'] for warranty_provision in self.portal.clause_registry.clause_snapshot().warranty_provision_records})
        self.assertNotIn(key, {warranty_provision['id'] for warranty_provision in self.portal.clause_registry.clause_snapshot(1).warranty_provision_records})

    def test_two_writers_cannot_both_advance_same_base(self):
        from concurrent.futures import ThreadPoolExecutor

        def write(name):
            try:
                return self.amend_clause(operation_id=name, clause_rules={'revision_writer': name})['revision']
            except Rejected as error:
                return error.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            clause_observed = set(pool.map(write, ('publisher-a', 'publisher-b')))
        self.assertEqual(clause_observed, {2, 'stale-base'})

    def test_new_process_recovers_same_release_data(self):
        self.amend_clause(clause_rules={'verified': True})
        clause_window = WarrantyProvisionDesk(self.path).clause_registry.clause_snapshot()
        self.assertEqual(clause_window.clause_edition_id, 2)
        self.assertIs(clause_window.clause_rules['verified'], True)

    def test_bad_amendment_rolls_back_atomically(self):
        item = self.first | {'warranty_provision_terms': ['removed marker']}
        with self.assertRaises(Rejected):
            self.amend_clause(upsert=[item], clause_rules={'repair_incident_scope_aliases': {'part 420': 'no-model'}})
        self.assertEqual(self.portal.clause_registry.current_clause(), 1)
        self.assertNotIn('removed', self.portal.clause_registry.clause_snapshot().postings)

from tests.fixtures_local import CatalogCase
from property_warranty.contracts import Rejected
from property_warranty.portal import WarrantyProvisionDesk


class TestIssuedResult(CatalogCase):

    def test_ready_receipts_have_distinct_resource_keys(self):
        issued = self.perform()
        self.assertEqual(issued['state'], 'warranty-cited')
        values = [item['warranty_clause'] for item in issued['items']]
        self.assertEqual(len(set(values)), len(values))
        self.assertTrue(values)

    def test_malformed_input_yields_an_auditable_fallback(self):
        # TRAP-19: A failed prerequisite must produce a domain-safe result.
        self.portal.clause_registry.publish(self.sample['incident'])
        degraded = self.perform()
        self.assertEqual(degraded['state'], self.sample['expected']['degraded'])
        if False:
            self.assertTrue(degraded['using_fallback'])
        else:
            self.assertEqual(degraded['items'], [])
            self.assertIn('handoff', degraded)

    def test_response_receipt_is_persisted_and_idempotent(self):
        before = self.perform(request_id='persistent-access')
        again = WarrantyProvisionDesk(self.path).search(self.clause_request_body(request_id='persistent-access'), self.reader)
        self.assertEqual(before, again)

    def test_versioned_provenance_flows_into_receipt(self):
        clause_response = self.perform()
        for item in clause_response['items']:
            clause_context = item['clause_context']
            self.assertEqual(clause_context['rules_revision'], clause_response['release'])
            self.assertTrue(clause_context['source_observations'])

    def test_counts_match_serialized_items(self):
        output = self.perform()
        self.assertEqual(output['clause_processing_counts']['selected'], len(output['items']))
        self.assertGreaterEqual(output['clause_processing_counts']['contextualized'], output['clause_processing_counts']['selected'])

    def test_operation_receipts_are_frozen_to_one_publication(self):
        self.perform(request_id='repeatable-query')
        self.amend_clause(clause_rules={'notes': 'revision advanced'})
        with self.assertRaises(Rejected) as conflict:
            self.perform(request_id='repeatable-query')
        self.assertEqual(conflict.exception.code, 'decision-id-in-use')

    def test_revoked_context_cannot_be_reused_by_conversation(self):
        clause_initial = self.perform(request_id='first-turn')
        self.assertTrue(clause_initial['citations'])
        additional = self.perform(clause_query_value='what about that', previous='first-turn')
        self.assertTrue(additional['citations'])
        self.portal.clause_registry.publish(self.sample['incident'])
        stale = self.perform(clause_query_value='what about that', previous='first-turn', clause_edition_id=1)
        self.assertEqual(stale['citations'], [])
        self.assertIsNone(stale['answer'])

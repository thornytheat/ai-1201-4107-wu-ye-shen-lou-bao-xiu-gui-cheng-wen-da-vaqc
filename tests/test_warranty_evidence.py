from tests.fixtures_local import CatalogCase
from dataclasses import replace
from property_warranty.contracts import WarrantyProvisionMatch, Rejected
from property_warranty.warranty_evidence.observations import cite_feature, verify_clause_provenance, bind_cite_observation


class TestOperationalSignals(CatalogCase):

    def run_feature(self, warranty_provision=None, clause_signals=None, **options):
        original = self.clause_record() if warranty_provision is None else warranty_provision
        return cite_feature(WarrantyProvisionMatch(original, 1.0, ('text',), clause_signals or {}), self.parse_clause_query(**options), self.clause_edition,
                       {'variant': original.get('variant', 'control'), 'reason': 'assigned'})

    def test_invalid_source_clock_is_excluded(self):
        # TRAP-42: An arrival or observation after the request cannot affect serving.
        clause_stamp = {'publisher': 'local-steward', 'recorded_at': self.clause_as_of+1, 'batch': 2}
        item = WarrantyProvisionMatch(self.clause_record() | {'cite_published_signal': clause_stamp}, 1.0)
        clause_record, clause_blocked = verify_clause_provenance(item, self.clause_edition, self.parse_clause_query())
        self.assertIsNone(clause_record)
        self.assertEqual(clause_blocked, 'signal-provenance-from-future')

    def test_future_business_reading_cannot_inflate_current_measurement(self):
        raw = self.clause_record() | {'plan_repair_updated_at': self.clause_as_of + 50}
        clause_selection = bind_cite_observation(WarrantyProvisionMatch(raw, 1.0), self.parse_clause_query(), self.clause_edition)
        self.assertIsNone(clause_selection.clause_signals['estimated_triage_hours'])

    def test_operational_observation_binds_row_and_rule_versions(self):
        measured = bind_cite_observation(WarrantyProvisionMatch(self.clause_record(), 1.0), self.parse_clause_query(), self.clause_edition)
        self.assertEqual(measured.clause_signals['warranty_provision_evidence'][0]['release'], 1)
        self.assertEqual(measured.clause_signals['warranty_provision_evidence'][0]['batch'], 'readings-1')
        self.assertIsNotNone(measured.clause_signals['estimated_triage_hours'])

    def test_optional_publisher_policy_fails_closed(self):
        policy = replace(self.clause_edition, clause_rules=self.clause_edition.clause_rules | {'require_provenance': True})
        _, clause_reason = verify_clause_provenance(WarrantyProvisionMatch(self.clause_record(), 1.0), policy, self.parse_clause_query())
        self.assertEqual(clause_reason, 'signal-provenance-missing')

    def test_invalid_numeric_observation_is_rejected(self):
        malformed = self.clause_record() | {'clause_notice_days': 'broken units'}
        with self.assertRaises(Rejected):
            bind_cite_observation(WarrantyProvisionMatch(malformed, 1.0), self.parse_clause_query(), self.clause_edition)

    def test_clause_without_grounded_qualifier_cannot_be_cited(self):
        full = self.clause_record()['text']
        warranty_provision = self.clause_record() | {'answer_key': 'within 200 hours'}
        clause_result = self.run_feature(warranty_provision=warranty_provision, clause_signals={'span': [2, full.index(chr(10))]})
        self.assertEqual(clause_result.code, 'qualification-not-grounded')

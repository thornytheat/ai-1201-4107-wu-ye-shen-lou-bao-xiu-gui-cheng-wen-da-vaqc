from tests.fixtures_local import CatalogCase
from property_warranty.contracts import Rejected
from property_warranty.repair_dialogue.service import review_cite_dictionary
from property_warranty.repair_dialogue.formulation import lex


class TestQueryIntake(CatalogCase):

    def test_query_normalizes_to_search_terms(self):
        packet = self.parse_clause_query()
        self.assertIn('ceiling', packet.clause_terms)
        self.assertEqual(packet.clause_area, 'maple')

    def test_request_limits_reject_boolean_values(self):
        with self.assertRaises(Rejected) as fault:
            self.parse_clause_query(limit=True)
        self.assertEqual(fault.exception.code, 'invalid-integer')

    def test_area_scope_is_validated(self):
        with self.assertRaises(Rejected) as fault:
            self.parse_clause_query(options={'building': 'outside-registry'})
        self.assertIn(fault.exception.code, ('unknown-area', 'conflicting-area'))

    def test_measurement_request_contract(self):
        packet = self.parse_clause_query(options={'repair_incident_scope': {'clause_notice_days': 10}})
        self.assertEqual(packet.clause_constraints, {'clause_notice_days': 10.0})
        with self.assertRaises(Rejected):
            self.parse_clause_query(options={'repair_incident_scope': {'unpublished_dimension': 10}})

    def test_offsets_point_back_to_original_input(self):
        # TRAP-45: Unicode normalization may change glyphs without moving the original span.
        raw = '🔥 Ｂirch cáfe ﬁttings'
        parsed = lex(raw)
        self.assertEqual(parsed[0].text, 'birch')
        self.assertEqual(raw[parsed[0].start:parsed[0].end], 'Ｂirch')
        self.assertEqual(parsed[-1].text, 'fittings')

    def test_numeric_identifier_cannot_be_normalized_away(self):
        with self.assertRaises(Rejected) as fault:
            review_cite_dictionary(self.clause_edition.clause_rules | {'repair_incident_scope_aliases': {'case 110': 'case'}})
        self.assertEqual(fault.exception.code, 'protected-model-code')

    def test_followup_without_prior_does_not_search_other_docs(self):
        repair_incident_scope = self.parse_clause_query(clause_query_value='what about that')
        self.assertEqual(repair_incident_scope.clause_terms, ())
        self.assertTrue(repair_incident_scope.followup)
        self.assertEqual(repair_incident_scope.write_warranty_reply, 'expired-or-missing-context')

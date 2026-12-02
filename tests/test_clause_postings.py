from tests.fixtures_local import CatalogCase
from dataclasses import replace
from property_warranty.contracts import Rejected
from property_warranty.clause_postings.service import index_warranty_provision, retrieve_warranty_provisions
from property_warranty.building_permissions.service import visible_warranty_provisions


class TestRetrieval(CatalogCase):

    def gathered(self, **clause_changes):
        plan = self.parse_clause_query(**clause_changes)
        return retrieve_warranty_provisions(plan, self.clause_edition, visible_warranty_provisions(self.clause_edition, plan)[0]).clause_matches

    def test_query_returns_candidates_with_recall_channels(self):
        clause_matches = self.gathered()
        self.assertTrue(clause_matches)
        self.assertTrue(all(clause_option.clause_channels for clause_option in clause_matches))

    def test_permuting_visible_records_keeps_same_order(self):
        # TRAP-53: Result order must be invariant to source batch order.
        plan = self.parse_clause_query()
        clause_visible = visible_warranty_provisions(self.clause_edition, plan)[0]
        normal = retrieve_warranty_provisions(plan, self.clause_edition, clause_visible)
        permuted = retrieve_warranty_provisions(plan, self.clause_edition, clause_visible[::-1])
        self.assertEqual([(clause_match.key, clause_match.clause_score) for clause_match in normal.clause_matches], [(clause_match.key, clause_match.clause_score) for clause_match in permuted.clause_matches])

    def test_index_drops_invalid_index_fields_but_keeps_other_terms(self):
        source = self.first | {'warranty_provision_terms': ['Abert', None, 13], 'text': 'Abert'}
        self.assertEqual(index_warranty_provision(source)['abert'], 2)

    def test_out_of_catalog_supply_source_is_rejected(self):
        with self.assertRaises(Rejected) as fault:
            self.gathered(options={'warranty_scheme_filter': ['not-on-register']})
        self.assertEqual(fault.exception.code, 'unregistered-clause-origin')

    def test_invalid_recall_capacity_cannot_silently_hide_candidates(self):
        instructions = self.parse_clause_query()
        invalid = replace(self.clause_edition, clause_rules=self.clause_edition.clause_rules | {'recall_limit': 0})
        with self.assertRaises(Rejected):
            retrieve_warranty_provisions(instructions, invalid, visible_warranty_provisions(self.clause_edition, instructions)[0])

    def test_query_with_no_hits_has_no_arbitrary_fallback_candidate(self):
        self.assertFalse(self.gathered(clause_query_value='cobaltbramble'))

    def test_retrieval_passages_preserve_original_character_offsets(self):
        best = self.gathered()[0]
        left, right = best.clause_signals['span']
        self.assertEqual(left, 2)
        self.assertIn('ceiling seepage', best.warranty_provision['text'][left:right].casefold())

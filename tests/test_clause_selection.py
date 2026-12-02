from tests.fixtures_local import CatalogCase
from property_warranty.contracts import WarrantyProvisionMatch
from property_warranty.clause_postings.service import retrieve_warranty_provisions
from property_warranty.building_permissions.service import screen_warranty_provisions, visible_warranty_provisions
from property_warranty.warranty_evidence.service import context_for_warranty_provisions
from property_warranty.clause_selection.service import order_clause_matches
from property_warranty.warranty_evidence.contracts import WarrantyProvisionContext


class TestLiveSelection(CatalogCase):

    def ordered(self, **clause_changes):
        instructions = self.parse_clause_query(**clause_changes)
        clause_visible = visible_warranty_provisions(self.clause_edition, instructions)[0]
        clause_matches = retrieve_warranty_provisions(instructions, self.clause_edition, clause_visible)
        clause_eligible = screen_warranty_provisions(clause_matches.clause_matches, instructions, self.clause_edition.clause_rules)
        quoted = context_for_warranty_provisions(clause_eligible.clause_eligible, instructions, self.clause_edition, None)
        return order_clause_matches(quoted, instructions, self.clause_edition.clause_rules)

    def test_default_order_is_nonempty_and_unique(self):
        selected = self.ordered()
        self.assertTrue(selected.found)
        self.assertEqual(len(selected.found), len({clause_match.key for clause_match in selected.found}))

    def test_irrelevant_numeric_outlier_does_not_propagate(self):
        # TRAP-32: Invalid floating-point scores cannot enter ordering or JSON.
        clause_matches = WarrantyProvisionContext((WarrantyProvisionMatch(self.clause_record(), float('nan')),), {})
        clause_outcome = order_clause_matches(clause_matches, self.parse_clause_query(), self.clause_edition.clause_rules)
        self.assertFalse(clause_outcome.found)
        self.assertEqual(clause_outcome.holds['invalid-relevance'], 1)

    def test_empty_candidates_preserve_route_metadata(self):
        state = WarrantyProvisionContext((), {}, {'variant': 'control'})
        clause_result = order_clause_matches(state, self.parse_clause_query(), self.clause_edition.clause_rules)
        self.assertEqual(clause_result.route, {'variant': 'control'})
        self.assertFalse(clause_result.found)

    def test_request_floor_can_disqualify_results(self):
        state = self.ordered(options={'minimum_relevance': 100_000})
        self.assertFalse(state.found)
        self.assertIn('insufficient-relevance', state.holds)

    def test_output_order_is_stable_across_identical_requests(self):
        original = self.ordered()
        another = self.ordered()
        self.assertEqual([clause_match.key for clause_match in original.found], [clause_match.key for clause_match in another.found])

    def test_selected_items_are_traceable_to_scored_candidates(self):
        selected = self.ordered()
        for clause_result in selected.found:
            self.assertIsInstance(clause_result.clause_signals['cite_priority_score'], float)
            self.assertGreater(clause_result.warranty_provision['_revision'], 0)

    def test_preference_changes_actual_business_selection(self):
        clause_chosen = self.ordered()
        self.assertEqual(3, len({clause_match.clause_signals['citation']['warranty_provision_group'] for clause_match in clause_chosen.found}))

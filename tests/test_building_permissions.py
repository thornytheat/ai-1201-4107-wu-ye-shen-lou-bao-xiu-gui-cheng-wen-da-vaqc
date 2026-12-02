from tests.fixtures_local import CatalogCase
from property_warranty.building_permissions.conditions import check_clause_eligibility


class TestEligibility(CatalogCase):

    def evaluate_clause(self, clause_record=None, **clause_changes):
        return check_clause_eligibility(self.clause_record() if clause_record is None else clause_record, self.parse_clause_query(**clause_changes), self.clause_edition.clause_rules)

    def test_effective_window_uses_exclusive_end(self):
        end = self.clause_record()['warranty_provision_live_until']
        self.assertEqual(self.evaluate_clause(clause_as_of=end).code, 'outside-effective-window')

    def test_missing_operational_state_never_defaults_open(self):
        broken = dict(self.clause_record())
        del broken['clause_status']
        self.assertEqual(self.evaluate_clause(broken).code, 'malformed-state')

    def test_malformed_dates_are_masked_independently(self):
        # TRAP-44: The broken record cannot poison or pass the eligible set.
        clause_match = self.clause_record() | {'warranty_provision_live_from': 'late'}
        self.assertEqual(self.evaluate_clause(clause_match).code, 'malformed-integer')
        self.assertTrue(self.evaluate_clause().usable)

    def test_unexpected_area_does_not_pass(self):
        notice = self.clause_record() | {'area': 'unserved'}
        self.assertEqual(self.evaluate_clause(notice).code, 'out-of-area')

    def test_operator_hold_expires_at_upper_boundary(self):
        clause_active = {'code': 'close-for-review', 'from': self.clause_as_of-1, 'until': self.clause_as_of+50}
        item = self.clause_record() | {'warranty_provision_holds': [clause_active]}
        self.assertEqual(self.evaluate_clause(item).code, 'operator-hold')
        self.assertTrue(self.evaluate_clause(item, clause_as_of=self.clause_as_of+50).usable)

    def test_missing_required_clearance_is_visible_as_a_hold(self):
        clause_query_value = self.parse_clause_query()
        rule = self.clause_edition.clause_rules | {'clearance_version': 8}
        self.assertEqual(check_clause_eligibility(self.clause_record(), clause_query_value, rule).code, 'clearance-version-unavailable')

    def test_domain_operational_rule(self):
        self.assertEqual(self.evaluate_clause(self.clause_record() | {'deny_readers': ['default-reader']}).code, 'denied')

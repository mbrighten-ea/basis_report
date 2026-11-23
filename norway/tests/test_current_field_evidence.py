"""Read-only evidence checks pinned to the updated October private source vintage."""
import unittest

from norway import candidates, field_evidence, field_scenarios, maintenance, production, profiles
from norway.workbooks import DEFAULT_STATE, PARSER_VERSION, ROOT, cell, digest, month_row, read_parsed

OCTOBER_PRODUCTION = 'fa3bf9bbe91dc920558ff9f3b5ac3a5bd0bda1e9f3182055d3973f5909c885c3'


class ComparableRangeRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from norway.experiments.compare_cases import saved_context
        from norway import review_methods
        from norway.workbooks import opened
        frozen=saved_context()
        with opened(DEFAULT_STATE,frozen['registration_id']) as (_,books):
            cls.bundle=review_methods.activate(frozen,books)
        cls.records={r['column']:r for r in cls.bundle['production']['field_reviews']}

    def test_Heidrun_Kristin_Ormen_Dvalin_net_ranges_reconcile_quantities(self):
        for col in ('AQ','AW','BI','BX'):
            r=self.records[col]; g=r['generated_evidence']; d=r['decision']
            loss=g['construction']['explicit_deduction']
            self.assertAlmostEqual(loss['gross_mcm_d']-loss['effective_deduction_mcm_d'],loss['net_forecast_mcm_d'])
            self.assertFalse(g['historical_evidence_range']['directly_comparable_to_forecast'])
            self.assertIsNone(d['lower_review_mcm_d'])
            for case in d['cases']:
                ref=next((p for p in g['operating']['references'] if p['id']==case['id']),None)
                if ref:
                    self.assertAlmostEqual(case['forecast_mcm_d'],ref['value_mcm_d'])
                    self.assertFalse(case['allocation_eligible'])

    def test_Halten_full_profile_repair_keeps_manual_once(self):
        r=self.records['GK']
        self.assertEqual(r['generated_evidence']['construction']['existing_manual_mcm_d'],5.)
        self.assertAlmostEqual(r['decision']['suggested_forecast_mcm_d'],8.746359920260412)

    def test_Aasta_old_seasonal_level_cannot_manufacture_upward_error(self):
        r=self.records['AC']; self.assertEqual(r['decision']['suggested_change_mcm_d'],0.)
        self.assertFalse(any(c['id']=='raw-seasonal-median' for c in r['decision']['cases']))

    def test_scope_and_specialised_cases_are_visible_without_invented_capacity(self):
        for col in ('AI','GR','GS','GT'):
            self.assertTrue(self.records[col]['generated_evidence']['scope_issues'])
            self.assertIsNone(self.records[col]['decision']['suggested_change_mcm_d'])
        self.assertEqual(self.records['L']['generated_evidence']['construction']['forecast_construction'],'specialised model')




if __name__=='__main__':
    unittest.main()

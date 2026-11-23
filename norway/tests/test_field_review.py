"""Analytical discovery is broader than implementable workbook controls."""
import copy
import unittest
from norway import candidates,production,field_scenarios
from norway.tests.test_candidates import fixture
from norway import field_allocation


class FieldInvestigationTests(unittest.TestCase):
    def test_unknown_excel_control_keeps_verified_field_scenarios(self):
        f=fixture(values=(6.,6.)); f[1][1].pop('sensitivity_mcm_d_per_unit'); f[1][1]['eligible_for_sensitivity']=False
        result=discover(f)
        record=next(x['case_review'] for x in f[1] if x['column']=='K')
        self.assertTrue(record['decision']['cases']); self.assertIsNone(record['decision']['excel_control_range'])
        self.assertIsNotNone(record['decision']['scenario_range'])
        options=field_scenarios.catalogue(result)
        self.assertTrue(field_scenarios.executable(options['K']))
        ranked,rows=field_allocation.rank(f[1],[x['case_review'] for x in f[1]],options,4.)
        self.assertTrue(any(c['column']=='K' for c in ranked))

    def test_missing_history_is_distinct_from_no_change(self):
        f=fixture(observations=False); discover(f)
        record=f[1][0]['case_review']
        self.assertEqual(record['generated_evidence']['source']['history'],[])
        self.assertIsNone(record['decision']['suggested_change_mcm_d'])

    def test_fixed_evidence_retains_both_direction_cases_without_residual_sizing(self):
        f=fixture(); a=discover(f,1.); first=copy.deepcopy(f[1][0]['case_review']['decision'])
        discover(f,-100.)
        self.assertEqual(first,f[1][0]['case_review']['decision'])


def discover(f,residual=4.):
    return candidates.generate(f[0],100,f[2],f[1],f[3],{'difference_from_workbook_mcm_d':residual})



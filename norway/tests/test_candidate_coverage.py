"""Explicit synthetic capacity comparisons, never claims about real deliverability."""
import copy
import unittest
import uuid
from unittest.mock import patch

from norway import candidates, production, profiles
from norway.tests.test_candidates import fixture, run
from norway.tests.test_candidate_feasibility import shared
from norway import field_scenarios,field_allocation


class DirectionalCoverageTests(unittest.TestCase):
    def package(self,f,target):
        result=discover(f,target)
        bundle={'registration_id':'synthetic','run_id':str(uuid.uuid4()),'reporting_month':f[2]['data_as_of'][:7],
            'requested_as_of':f[2]['data_as_of'],'validation':{'production_row':100},'maintenance':f[3],
            'production':{'diagnostics':f[2],'field_registry':f[1],'candidates':result,
                'field_reviews':[x['case_review'] for x in f[1]],'field_method':{'id':'case-based'}}}
        return field_scenarios.recommended_package(bundle,{'production':f[0]},{'difference_from_workbook_mcm_d':target})

    def test_allocation_can_fill_exactly_without_a_residual_buffer(self):
        result=self.package(fixture(values=(6.,6.)),2.)
        self.assertTrue(result['complete']); self.assertAlmostEqual(result['recommended_total_mcm_d'],2.,places=8)

    def test_excel_envelope_does_not_limit_net_field_evidence_scenarios(self):
        f=fixture(); result=self.package(f,4.)
        self.assertGreater(result['recommended_total_mcm_d'],1.5)
        self.assertLessEqual(result['recommended_total_mcm_d'],4.)
        self.assertIsNone(f[1][0]['case_review']['decision']['scenario_range']['maximum_forecast_mcm_d'])
        self.assertGreater(f[1][0]['case_review']['decision']['upper_review_mcm_d'],7.5)
        self.assertIsNone(f[1][0]['case_review']['decision']['physical_limit'])

    def test_unsafe_components_do_not_supply_package_coverage(self):
        f=fixture(values=(6.,6.)); f[1][1].pop('sensitivity_mcm_d_per_unit'); f[1][1]['eligible_for_sensitivity']=False
        f[1][1]['independent_accounting']=False
        result=self.package(f,4.)
        self.assertNotIn('K',result['selected_forecasts']); self.assertEqual(len(result['inventory']),2)

    def test_source_order_does_not_change_allocated_forecasts(self):
        f=fixture(values=(6.,6.)); a=self.package(f,2.)
        f[1].reverse(); field_scenarios._package.clear(); b=self.package(f,2.)
        self.assertEqual(a['selected_forecasts'],b['selected_forecasts'])

    def test_shared_and_nonlinear_constraints_use_joint_simulator(self):
        f=shared(fixture(values=(6.,6.)),.7)
        result=self.package(f,2.)
        self.assertAlmostEqual(result['recommended_total_mcm_d'],.7,places=7)
        f=fixture(values=(6.,6.)); sheet=f[0]['sheets'][production.SHEET]
        sheet['HN100'].update(formula='=MIN(HG100,13)',value=12.)
        result=self.package(f,2.)
        self.assertAlmostEqual(result['recommended_total_mcm_d'],1.,places=7)
        self.assertAlmostEqual(result['remaining_mcm_d'],1.,places=7)

    def test_zero_target_selects_no_fields_but_retains_investigations(self):
        result=self.package(fixture(),0.)
        self.assertFalse(result['allocations']); self.assertEqual(len(result['inventory']),1)


def discover(f, residual):
    return candidates.generate(f[0],100,f[2],f[1],f[3],{'difference_from_workbook_mcm_d':residual})




if __name__=='__main__':
    unittest.main()

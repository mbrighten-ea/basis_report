"""Approved monthly review arithmetic, independent of dated Excel profiles."""
import calendar
from copy import deepcopy
import unittest

from norway import forecast, production, ui


class MonthlyReviewTests(unittest.TestCase):
    def case(self, actual=290., elapsed=10, month='2026-11', known_change=9.,
             unknown=1.5, selected=-3., **kwargs):
        daily=[{'date':month+f'-{i:02}','actual_mcm_d':actual} for i in range(1,elapsed+1)]
        d=production.diagnostics(300.,actual,month,[r['date'] for r in daily])
        n=calendar.monthrange(*map(int,month.split('-')))[1]
        site={'known_incremental_daily_loss_mcm_d':{month+f'-{i:02}':-known_change
            for i in range(elapsed+1,n+1)}} if known_change is not None else {}
        controls={'maintenance_impact_method':'Direct production loss','maintenance_direct_loss_mcm_d':unknown}
        controls.update(kwargs.pop('controls',{}))
        return forecast.monthly_review(d,daily,{}, {'supported':False},controls,selected,site_impact=site,**kwargs)

    def test_illustrative_six_step_bridge_and_independent_daily_sum(self):
        r=self.case()
        self.assertEqual([s['display_mcm_d'] for s in r['waterfall_steps']],[-10.,6.,-1.,-5.,-3.,-2.])
        self.assertEqual([s['change_mcm_d'] for s in r['waterfall_steps']],[-10.,6.,-1.,-5.,3.,-2.])
        scenario=r['scenario_outlook']
        # Independent volume summation, separate from the bridge implementation.
        expected=(10*290+20*(290+9-1.5))/30
        self.assertAlmostEqual(expected,scenario['expected_month_end_mcm_d'])
        self.assertEqual(r['unexplained_residual_mcm_d'],-2.)
        fig=ui.decision_bridge_chart(r)
        self.assertEqual(list(fig.data[0].y),[6.,-1.,3.])
        self.assertEqual(list(fig.data[0].base),[290.,296.,295.])
        self.assertEqual(list(fig.data[1].y),[290.,290.])
        self.assertEqual(list(fig.data[2].y),[300.,300.])
        self.assertEqual(fig.layout.meta['bridge_final_mcm_d'],298.)
        self.assertEqual(fig.layout.meta['conditional_outlook_mcm_d'],295.)
        self.assertEqual(fig.layout.meta['adjusted_forecast_mcm_d'],297.)
        self.assertEqual(fig.layout.meta['residual_mcm_d'],-2.)
        self.assertEqual(fig.layout.meta['review_steps'],r['waterfall_steps'])

    def test_signed_deviations_losses_and_over_allocation(self):
        for actual,known,selected in ((310.,-6.,2.),(290.,9.,0.),(290.,9.,-9.),(290.,9.,4.)):
            with self.subTest(actual=actual,known=known,selected=selected):
                r=self.case(actual=actual,known_change=known,selected=selected)
                target=actual-300+20/30*known-1
                self.assertAlmostEqual(r['remaining_difference_mcm_d'],target)
                self.assertAlmostEqual(r['unexplained_residual_mcm_d'],target-selected)
                self.assertEqual(r['scenario_outlook']['expected_month_end_mcm_d'],300+target)

    def test_month_boundaries_and_final_day(self):
        for month,elapsed in (('2024-02',28),('2026-12',30),('2026-11',30)):
            r=self.case(month=month,elapsed=elapsed,selected=0.)
            n=calendar.monthrange(*map(int,month.split('-')))[1]
            self.assertAlmostEqual(r['remaining_difference_mcm_d'],-10+(n-elapsed)/n*7.5)
            self.assertEqual(r['scenario_outlook']['required_remaining_rate_mcm_d'] is None,elapsed==n)

    def test_unknown_known_effect_is_excluded_not_a_blocking_zero_claim(self):
        r=self.case(known_change=None)
        self.assertTrue(r['complete'])
        self.assertEqual(r['remaining_difference_mcm_d'],-11.)
        self.assertIsNone(r['known_incremental_production_change_mcm_d'])
        self.assertTrue(r['excluded_known_risks'])
        self.assertEqual(len(ui.decision_bridge_chart(r).layout.meta['review_steps']),6)
        self.assertEqual(ui.decision_bridge_chart(r).data[0].y[0],0.)

    def test_dated_known_selection_replaces_instead_of_adding_to_site_effect(self):
        scenario={'baseline':'observed_mtd','baseline_reconciled':True,'overlap_reconciled':True,
            'basis':'Dated net production assumption; shared constraints reconciled',
            'start':'2026-11-15','end':'2026-11-17','change_mcm_d':-2.}
        r=self.case(controls={'known_maintenance_change':scenario})
        self.assertAlmostEqual(r['planned_maintenance_effect_mcm_d'],-6/30)
        self.assertAlmostEqual(r['remaining_difference_mcm_d'],-11.2)

    def test_daily_workbook_profile_is_neither_required_nor_used(self):
        c={'daily_mcm_d':{'2026-11-01':9999},'mapping':[{'quantified':False}]}
        saved=deepcopy(c)
        a=self.case(); b=self.case(workbook_calendar=c)
        self.assertEqual(c,saved)
        self.assertEqual(a['remaining_difference_mcm_d'],b['remaining_difference_mcm_d'])
        self.assertNotIn('calendar_comparison',b)
        fig=ui.production_chart([],b['scenario_outlook'],300.,workbook_calendar=c)
        self.assertEqual([t.name for t in fig.data],['Daily production','MTD average','Workbook forecast','Required remaining rate'])
        self.assertAlmostEqual(fig.data[3].y[0],305.)

    def test_missing_future_risk_remains_unavailable(self):
        r=self.case(unknown=None,controls={'maintenance_impact_method':'No loss selected'})
        self.assertFalse(r['complete'])
        self.assertIsNone(r['remaining_difference_mcm_d'])
        self.assertIsNone(r['scenario_outlook']['expected_month_end_mcm_d'])
        self.assertIsNone(r['maintenance_impact_summary']['forecast_remaining_production_mcm_d'])

    def test_no_operating_component_or_selected_edits_added_to_physical_outlook(self):
        a=self.case(selected=0.); b=self.case(selected=-3.)
        self.assertEqual(a['scenario_outlook']['expected_month_end_mcm_d'],b['scenario_outlook']['expected_month_end_mcm_d'])
        self.assertEqual(len(a['production_change_components']),2)
        self.assertTrue(all(c['bridge_role']=='maintenance' for c in a['production_change_components']))

    def test_existing_unknown_conversion_sensitivities_are_weighted_once(self):
        daily=[{'date':f'2026-11-{i:02}','actual_mcm_d':290.} for i in range(1,11)]
        d=production.diagnostics(300.,290.,'2026-11',[r['date'] for r in daily])
        risk={'supported':True,'central_remaining_mcm_d':3.}
        for share in (25.,50.,75.):
            r=forecast.monthly_review(d,daily,{},risk,{'maintenance_impact_method':'Effective loss share','maintenance_loss_share_pct':share})
            self.assertAlmostEqual(r['extra_unplanned_risk_full_month_change_mcm_d'],-3*share/100*20/30)

    def test_known_profile_uses_period_means_after_physical_overlap_netting(self):
        daily=[{'date':f'2026-11-{i:02}','actual_mcm_d':290.} for i in range(1,11)]
        d=production.diagnostics(300.,290.,'2026-11',[r['date'] for r in daily])
        profile={f'2026-11-{i:02}':12. if i<=10 else 3. for i in range(1,31)}
        site={'quantified_daily_production_loss_mcm_d':profile,'production_impact_quantified':True}
        r=forecast.monthly_review(d,daily,{}, {'supported':False},
            {'maintenance_impact_method':'Direct production loss','maintenance_direct_loss_mcm_d':1.5},site_impact=site)
        self.assertAlmostEqual(r['planned_maintenance_effect_mcm_d'],6.)
        self.assertAlmostEqual(r['maintenance_full_month_change_mcm_d'],5.)
        self.assertAlmostEqual(r['scenario_outlook']['expected_month_end_mcm_d'],295.)
        self.assertEqual(site['quantified_daily_production_loss_mcm_d'],profile)

    def test_sparse_actuals_never_emit_a_complete_target(self):
        daily=[{'date':'2026-11-01','actual_mcm_d':290.},{'date':'2026-11-03','actual_mcm_d':290.}]
        d=production.diagnostics(300.,290.,'2026-11',[r['date'] for r in daily])
        r=forecast.monthly_review(d,daily,{}, {'supported':False},
            {'maintenance_impact_method':'Direct production loss','maintenance_direct_loss_mcm_d':1.5})
        self.assertFalse(r['complete'])
        self.assertIsNone(r['remaining_difference_mcm_d'])
        self.assertIsNone(ui.production_required_rate(r['scenario_outlook'],300.))

    def test_superseded_known_selection_is_retained_but_not_silently_applied(self):
        selection={'baseline':'workbook_calendar','change_mcm_d':100.}
        original=deepcopy(selection)
        r=self.case(known_change=None,controls={'known_maintenance_change':selection})
        self.assertEqual(selection,original)
        self.assertEqual(r['planned_maintenance_effect_mcm_d'],0.)
        self.assertTrue(any('reselect' in risk.get('asset','') for risk in r['excluded_known_risks']))


if __name__=='__main__':
    unittest.main()

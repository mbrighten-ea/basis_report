"""Daily embedded-maintenance identities and conditional portfolio bookkeeping."""
from copy import deepcopy
import statistics
import unittest
from unittest.mock import patch

from norway import forecast, maintenance, production, workbook_calendar, ui
from norway.tests.test_candidates import maintenance_fixture


def synthetic_calendar(points, manual=0., gross=10.):
    mean=statistics.mean(points)
    book, fields, _, evidence=maintenance_fixture(effective=mean+manual,source=mean,gross=gross)
    f=evidence['field_maintenance'][0]
    f.update(source_sid=maintenance.MONTHLY_PREFIX+'Synthetic',model_before_manual_mcm_d=mean,
        manual_offset_mcm_d=manual,net_forecast_mcm_d=max(gross-mean-manual,0.))
    evidence.update(reporting_month='2026-11',daily_model_profiles=[{
        'sid':maintenance.DAILY_PREFIX+'Synthetic','profile_mcm_d':points},
        {'sid':'upstream/overlap','profile_mcm_d':points}])
    return book,evidence


class DailyWorkbookTests(unittest.TestCase):
    def test_ending_outage_manual_once_and_overlap_excluded(self):
        book,e=synthetic_calendar([6.,6.]+[0.]*28,manual=1.)
        c=workbook_calendar.reconstruct(book,100,e,100.)
        self.assertEqual(c['mapped_fields'],1)
        self.assertAlmostEqual(statistics.mean(c['daily_mcm_d'].values()),100.)
        r=c['mapping'][0]
        self.assertEqual(list(r['daily_net_mcm_d'].values()),[3.,3.]+[9.]*28)
        self.assertEqual(len(c['excluded_profiles']),1)
        self.assertAlmostEqual(c['daily_mcm_d']['2026-11-03']-c['daily_mcm_d']['2026-11-01'],6.)

    def test_max_clipping_preserves_original_monthly_mean(self):
        book,e=synthetic_calendar([15.]*2+[0.]*28)
        c=workbook_calendar.reconstruct(book,100,e,100.)
        self.assertEqual(list(c['mapping'][0]['daily_net_mcm_d'].values())[:2],[0.,0.])
        self.assertGreater(c['mapping'][0]['clipping_mean_difference_mcm_d'],0.)
        self.assertAlmostEqual(statistics.mean(c['daily_mcm_d'].values()),100.)

    def test_new_midmonth_event_and_spanning_month_edge(self):
        for points in ([0.]*14+[3.]*16,[3.]*30):
            book,e=synthetic_calendar(points)
            c=workbook_calendar.reconstruct(book,100,e,100.)
            self.assertAlmostEqual(statistics.mean(c['daily_mcm_d'].values()),100.)
            self.assertAlmostEqual(c['daily_mcm_d']['2026-11-15']-c['daily_mcm_d']['2026-11-01'],points[0]-points[14])

    def test_missing_or_revised_daily_source_stays_unresolved(self):
        for points in ([None]*30,[1.]*30):
            book,e=synthetic_calendar([0.]*30)
            e['daily_model_profiles'][0]['profile_mcm_d']=points
            c=workbook_calendar.reconstruct(book,100,e,100.)
            self.assertEqual(c['mapped_fields'],0)
            self.assertFalse(c['mapping'][0]['quantified'])
            self.assertIsNone(c['unmatched_incremental_gas_effect_mcm_d'])

    def test_duplicate_field_cannot_double_redistribute(self):
        book,e=synthetic_calendar([6.]*2+[0.]*28)
        e['field_maintenance']*=2
        c=workbook_calendar.reconstruct(book,100,e,100.)
        self.assertEqual(c['mapped_fields'],1)
        self.assertEqual(c['mapping'][1]['reason'],'Duplicate net field contribution')


class CalendarOutlookTests(unittest.TestCase):
    def setUp(self):
        self.daily=[{'date':'2026-11-01','actual_mcm_d':322.}, {'date':'2026-11-02','actual_mcm_d':325.}]
        self.d=production.diagnostics(337.87417330671866,323.5,'2026-11',[r['date'] for r in self.daily])
        # Frozen diagnostic rates, independently checked against the local 16-field
        # source transformation in LocalNovemberTests, never application constants.
        self.c={'version':workbook_calendar.VERSION,'mapped_fields':16,'basis':'Frozen test fixture',
            'daily_mcm_d':{f'2026-11-{i:02}':322.8783399733853 if i<=2 else 338.94530425909954 for i in range(1,31)}}
        self.risk={'supported':True,'central_remaining_mcm_d':3.259124255952381}
        self.controls=forecast.standard_maintenance({},self.d,self.risk)['controls']

    def calc(self,**controls):
        return forecast.practical_reconciliation(self.d,self.daily,{},self.risk,{**self.controls,**controls},workbook_calendar=self.c)

    def test_frozen_month_and_bridge_arithmetic(self):
        r=self.calc();c=r['calendar_comparison']
        self.assertAlmostEqual(c['observed_minus_comparable_workbook_mcm_d'],.621660026614677)
        self.assertAlmostEqual(c['embedded_known_release_remaining_mcm_d'],16.06696428571421)
        self.assertAlmostEqual(r['scenario_outlook']['expected_month_end_mcm_d'],336.3946926557151)
        self.assertAlmostEqual(r['remaining_difference_mcm_d'],-1.479480651003466)
        self.assertAlmostEqual(r['required_remaining_rate_mcm_d'],338.90089997148425)
        self.assertAlmostEqual(r['extra_unplanned_risk_full_month_change_mcm_d'],-1.520924652777778)
        self.assertEqual(r['maintenance_cases']['known_events']['full_month_change_mcm_d'],0.)
        self.assertIsNone(r['maintenance_cases']['known_events']['unresolved_incremental_mcm_d'])
        w=ui.bridge_chart(r).data[0]
        self.assertAlmostEqual(sum(v for v,m in zip(w.y,w.measure) if m!='total'),r['unexplained_residual_mcm_d'])
        self.assertIn('Unplanned<br>maintenance',ui.bridge_chart(r).layout.xaxis.ticktext)

    def test_only_dated_known_changes_and_gas_loss_sensitivities_exist(self):
        r=self.calc()
        self.assertEqual(r['known_maintenance_sensitivity']['cases'],[])
        self.assertNotIn('operating_deviation_persistence',r['recommendation_context'])
        self.assertAlmostEqual(r['remaining_difference_mcm_d'],.621660026614677*2/30-1.520924652777778)

    def test_dated_incremental_known_change_and_unknown_loss_separate(self):
        selected={'baseline':'workbook_calendar','baseline_reconciled':True,'overlap_reconciled':True,
            'basis':'Synthetic reconciled gas change excluding embedded fields and shared host',
            'change_mcm_d':-3.,'start':'2026-11-15','end':'2026-11-20'}
        r=self.calc(known_maintenance_change=selected)
        self.assertAlmostEqual(r['known_incremental_production_change_mcm_d'],-.6)
        self.assertAlmostEqual(r['remaining_difference_mcm_d'],self.calc()['remaining_difference_mcm_d']-.6)
        self.assertAlmostEqual(r['maintenance_cases']['unknown_unplanned']['full_month_change_mcm_d'],-1.520924652777778)
        self.assertAlmostEqual(r['maintenance_impact_summary']['full_month_production_effect_mcm_d'],-2.120924652777778)
        self.assertAlmostEqual(r['maintenance_cases']['applied_total_full_month_change_mcm_d'],-2.120924652777778)

    def test_embedded_recovery_is_not_an_additional_deduction(self):
        r=self.calc()
        self.assertEqual(r['known_incremental_production_change_mcm_d'],0.)
        self.assertAlmostEqual(r['maintenance_impact_summary']['full_month_production_effect_mcm_d'],-1.520924652777778)
        self.assertEqual(r['scenario_outlook']['confirmed_volume_mcm'],647.)

    def test_field_allocation_does_not_deduct_unknown_reserve_again(self):
        base=self.calc()
        selected=forecast.practical_reconciliation(self.d,self.daily,{},self.risk,self.controls,-.5,workbook_calendar=self.c)
        self.assertEqual(selected['scenario_outlook'],base['scenario_outlook'])
        self.assertAlmostEqual(selected['unexplained_residual_mcm_d'],base['remaining_difference_mcm_d']+.5)

    def test_early_mature_and_completed_days_shift_loss_window(self):
        for n in (2,29,30):
            daily=[{'date':f'2026-11-{i:02}','actual_mcm_d':self.c['daily_mcm_d'][f'2026-11-{i:02}']} for i in range(1,n+1)]
            d=production.diagnostics(self.d['forecast_mcm_d'],statistics.mean(r['actual_mcm_d'] for r in daily),'2026-11',[r['date'] for r in daily])
            controls=forecast.standard_maintenance({},d,self.risk)['controls']
            r=forecast.practical_reconciliation(d,daily,{},self.risk,controls,workbook_calendar=self.c)
            self.assertAlmostEqual(r['remaining_difference_mcm_d'],-1.6295621279761905*(30-n)/30)
            self.assertEqual(len(r['scenario_outlook']['remaining_daily_production']),30-n)


if __name__=='__main__':
    unittest.main()

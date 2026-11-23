"""HN reference, dated actuals and complete explicit maintenance refresh."""
from contextlib import contextmanager
from copy import deepcopy
import unittest
from unittest.mock import Mock,patch

from norway import forecast,maintenance_loading as loading,mtd_reconciliation,production,ui


class ProductionRepairTests(unittest.TestCase):
    def test_hp_window_and_same_date_value_difference_reconcile_separately(self):
        source=[{'date':f'2026-11-{i:02}','actual_mcm_d':v} for i,v in enumerate(
            [322.,322.89,327.39,324.1,333.1,329.8,332.39,334.,335.2],1)]
        actual=deepcopy(source[:8]);actual[-1]['actual_mcm_d']=333.
        hp=sum(p['actual_mcm_d'] for p in source)/9
        r=mtd_reconciliation.source_window(hp,source,actual)
        self.assertAlmostEqual(hp,328.9855555555556)
        self.assertEqual(r['additional_workbook_dates'],['2026-11-09'])
        self.assertAlmostEqual(r['same_date_source_difference_mcm_d'],.125)
        self.assertAlmostEqual(r['additional_dates_effect_mcm_d'],.7768055555556)
        self.assertAlmostEqual(r['same_date_source_difference_mcm_d']+r['additional_dates_effect_mcm_d'],r['full_difference_mcm_d'])
        self.assertEqual(r['value_differences'][0]['date'],'2026-11-08')

    def test_live_date_selection_can_extend_frozen_tracking_without_provider_reads(self):
        from norway import ui_session,production_actuals as actuals,sources
        from norway.tests.test_production_actuals import SOURCE,NOW,response
        from norway.tests.test_workflow import books_fixture
        snapshot=actuals.normalize(response({'2026-11-01':320.,'2026-11-02':330.,'2026-11-03':340.}),SOURCE,'2026-11',NOW)
        b={'registration_id':'pin','reporting_month':'2026-11','actuals_snapshot':snapshot,
            'reporting_context':{},'production':{'diagnostics':{'forecast_mcm_d':327.}}}
        @contextmanager
        def opened(*args):yield {},books_fixture('2026-11',2)
        def attach(base,selected):base['actuals_snapshot']=selected;return base
        with patch('norway.ui_session.opened',opened),patch('norway.ui_session.calculate',return_value=deepcopy(b)) as calculate,\
             patch('norway.production_actuals.attach',side_effect=attach),\
             patch('norway.maintenance_loading.load',side_effect=lambda state,bundle,**kwargs:bundle) as load,\
             patch('norway.sources.connection',side_effect=AssertionError('Date selection queried provider')):
            result=ui_session.change_period('state',b,'2026-11','2026-11-03')
        calculate.assert_called_once_with('state','2026-11','2026-11-02','pin')
        self.assertTrue(result['reporting_context']['manual_override'])
        self.assertEqual(result['requested_as_of'],'2026-11-03')
        self.assertEqual(result['actuals_snapshot']['observation_cutoff'],'2026-11-03')
        self.assertEqual(result['production']['diagnostics']['forecast_mcm_d'],327.)
        self.assertFalse(load.call_args.kwargs['live'])

    def test_manual_observation_window_is_dated_and_keeps_source_vintage(self):
        from norway import production_actuals as actuals
        from norway.tests.test_production_actuals import SOURCE,NOW,response
        raw=actuals.normalize(response({'2026-11-01':320.,'2026-11-02':330.,'2026-11-03':340.}),SOURCE,'2026-11',NOW)
        before=deepcopy(raw)
        window=actuals.observation_window(raw,'2026-11-02')
        self.assertEqual(window['observation_cutoff'],'2026-11-02')
        self.assertEqual(sum(r['actual_mcm_d'] for r in window['observations'])/len(window['observations']),325.)
        self.assertEqual(window['retrieved_at'],raw['retrieved_at'])
        self.assertEqual(window['request'],raw['request'])
        self.assertEqual(window['parent_snapshot_id'],raw['snapshot_id'])
        self.assertEqual(raw,before)
        self.assertEqual(window['snapshot_id'],actuals.identity({k:v for k,v in window.items() if k!='snapshot_id'}))

    def test_matching_windows_exclude_monthly_actuals_from_tracking_comparison(self):
        workbook=[{'date':f'2026-11-{i:02}','total':v} for i,v in enumerate(
            [322.,322.89,327.39,324.1,333.1,331.18],1)]
        actual=[{'date':f'2026-11-{i:02}','actual_mcm_d':v} for i,v in enumerate(
            [322.,322.89,327.39,324.1,333.1,329.8,332.39,333.],1)]
        r=mtd_reconciliation.tracking_assessment(workbook,actual)
        self.assertEqual(r['alignment']['overlapping_days'],6)
        self.assertAlmostEqual(r['matched_dashboard_mcm_d']-r['matched_workbook_mcm_d'],-1.38/6)
        self.assertAlmostEqual(r['dashboard_mcm_d'],328.08375)
        self.assertEqual(r['dashboard_days'],8)
        self.assertEqual(r['differences'][0]['date'],'2026-11-06')
        self.assertNotIn('HP',str(r['workbook_observations']))

    def test_hn_forecast_and_existing_unknown_allowance_reconcile(self):
        values=[322.,322.89,327.39,324.1,333.1,329.8,332.39,333.]
        daily=[{'date':f'2026-11-{i:02}','actual_mcm_d':v} for i,v in enumerate(values,1)]
        d=production.diagnostics(327.4105938245096,sum(values)/8,'2026-11',[r['date'] for r in daily])
        r=forecast.monthly_review(d,daily,{}, {'supported':True,'central_remaining_mcm_d':3.374384803921569},
            {'maintenance_impact_method':'Effective loss share','maintenance_loss_share_pct':50.},-.2)
        self.assertAlmostEqual(r['current_deviation_mcm_d'],.6731561754904192)
        self.assertAlmostEqual(r['extra_unplanned_risk_full_month_change_mcm_d'],-1.2372744281045756)
        self.assertAlmostEqual(r['remaining_difference_mcm_d'],-.5641182526141564)
        self.assertAlmostEqual(r['unexplained_residual_mcm_d'],-.3641182526141564)
        self.assertAlmostEqual(r['scenario_outlook']['expected_month_end_mcm_d'],328.08375-1.2372744281045756)
        chart=ui.production_chart(daily,r['scenario_outlook'],d['forecast_mcm_d'])
        self.assertEqual(list(chart.data[2].y),[d['forecast_mcm_d']]*2)

    def test_dynamic_other_months_keep_hn_distinct_from_hp(self):
        from norway.tests.test_workflow import books_fixture
        from norway import review,reporting
        from norway.workbooks import month_row,cell
        for month in ('2024-02','2026-10','2026-11'):
            books=books_fixture(month,2)
            row=month_row(books['production'],production.SHEET,'E',month)
            hn=cell(books['production'],production.SHEET,f'HN{row}')
            hp=cell(books['production'],production.SHEET,f'HP{row}')
            points=review.daily_observations(books['flows'],month,month+'-02')
            d=production.diagnostics(hn,sum(p['total'] for p in points)/len(points),month,[p['date'] for p in points])
            self.assertEqual(d['forecast_mcm_d'],hn)
            self.assertNotEqual(d['forecast_mcm_d'],hp)
            self.assertEqual(reporting.observation_context(books,month)['production_mtd_matches_tracking'],True)


class MaintenanceRetryTests(unittest.TestCase):
    def bundle(self):
        return {'registration_id':'pinned','reporting_month':'2026-11','requested_as_of':'2026-11-06',
            'validation':{'production_row':466},'actuals_snapshot':{'snapshot_id':'actuals'},
            'production':{'diagnostics':{'remaining_days':22,'data_as_of':'2026-11-08'}},
            'maintenance':{'workbook_calendar':{'id':'pinned calendar'},'selected_scenario':{'controls':{}},
                'production_impact_assessment':{},'remaining_scheduled_mean_mcm_d':None}}

    def test_live_actuals_retry_refreshes_known_schedule_and_site_not_just_risk(self):
        b=self.bundle();before=deepcopy(b)
        @contextmanager
        def opened(*args):yield {},{'production':'pinned workbook'}
        facts={'requested_vintage_cutoff':'2026-11-08T23:59:59','events':{'available':True,'data':{'events':[]}},
            'daily_unavailability':[{'date':'2026-11-09','unavailability_mcm_d':20.}],
            'remaining_scheduled_mean_mcm_d':20.}
        with patch('norway.maintenance_loading.opened',opened),patch('norway.maintenance.analyse',return_value=facts) as known,\
             patch('norway.maintenance_loading.operating_history',return_value={}),\
             patch('norway.site_impacts.capture',return_value={}) as capture,\
             patch('norway.site_impacts.assess',return_value={'complete':False}),\
             patch('norway.maintenance.historical_forecast_data',return_value={'samples':[]}) as history,\
             patch('norway.production_actuals.attach',side_effect=lambda bundle,*args,**kw:bundle):
            result=loading.load('state',b,force=True)
        known.assert_called_once_with('state','pinned workbook',466,'2026-11','2026-11-08',live=True,force=True)
        self.assertEqual(capture.call_args.args[2],'2026-11-08T23:59:59')
        self.assertTrue(capture.call_args.args[4])
        history.assert_called_once_with('state','2026-11','2026-11-08',22)
        self.assertEqual(result['maintenance']['remaining_scheduled_mean_mcm_d'],20.)
        self.assertEqual(result['maintenance']['workbook_calendar'],before['maintenance']['workbook_calendar'])
        self.assertEqual(b,before)

    def test_explicit_refresh_also_runs_when_previous_schedule_is_complete(self):
        b=self.bundle();b['maintenance'].update(remaining_scheduled_mean_mcm_d=0.,
            events={'available':True},site_impact={'capacity_records_complete':True},
            selected_forecast={'new_unplanned':{'supported':True}})
        loader=Mock(return_value=b)
        loading.ensure('state',b,set(),loader=loader)
        loader.assert_not_called()
        loading.ensure('state',b,set(),retry=True,loader=loader)
        loader.assert_called_once_with('state',b,force=True)

    def test_provider_exception_does_not_change_pinned_bundle_or_infer_zero(self):
        b=self.bundle();before=deepcopy(b)
        @contextmanager
        def opened(*args):yield {},{'production':'book'}
        with patch('norway.maintenance_loading.opened',opened),\
             patch('norway.maintenance.analyse',side_effect=OSError('Provider unavailable')):
            with self.assertRaises(OSError):loading.load('state',b,force=True)
        self.assertEqual(b,before)
        self.assertIsNone(b['maintenance']['remaining_scheduled_mean_mcm_d'])

    def test_saved_replay_never_refreshes_maintenance(self):
        b=self.bundle();b['actuals_replay']=True
        loader=Mock(side_effect=AssertionError('Replay made a provider request'))
        self.assertIs(loading.ensure('state',b,set(),retry=True,loader=loader),b)
        loader.assert_not_called()


if __name__=='__main__':unittest.main()

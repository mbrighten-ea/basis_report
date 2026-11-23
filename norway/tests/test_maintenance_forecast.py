import calendar
from report_outputs import temporary_directory
from datetime import date, timedelta
import copy
import unittest
from unittest.mock import Mock, patch

import pandas as pd
from norway import forecast, history, maintenance, maintenance_forecast as model, production, sources, ui
from norway.workbooks import ROOT


def sample(year, month, value, unplanned=0., remaining=12):
    days = calendar.monthrange(year,month)[1]
    period = f'{year}-{month:02}'
    return {'month':period,'review_date':f'{period}-{days-remaining:02}',
        'origin_cutoff':f'{period}-{days-remaining:02}T23:59:59',
        'outcome_cutoff':(date(year,month,days)+timedelta(days=7)).isoformat()+'T23:59:59',
        'remaining_days':remaining,'complete':True,'remaining_days_rate_revision_mcm_d':value,
        'new_unplanned_remaining_mcm_d':unplanned,'new_unplanned_upper_remaining_mcm_d':unplanned}


class ForecastTests(unittest.TestCase):
    def test_verified_quiet_history_returns_zero_not_unresolved(self):
        from norway import maintenance_loading
        from norway.tests.test_maintenance_loading import bundle
        samples = [sample(y,10,0.,0.,remaining=3) for y in range(2021,2026)]
        risk = model.estimate(samples,'2026-10','2026-10-28',3,
            target='new_unplanned_remaining_mcm_d')
        self.assertTrue(risk['supported'])
        self.assertEqual(risk['central_remaining_mcm_d'],0.)
        b = bundle('28',ready=True)
        b['maintenance']['selected_forecast']['new_unplanned'] = risk
        self.assertEqual(maintenance_loading.missing(b),[])

    def test_quiet_late_month_archive_probe_uses_earlier_window(self):
        known = {'sid':'known','event_id':'known','revision':1,
            'publication_at':'2025-10-01T00:00:00+00:00'}
        revised = {**known,'revision':2,'publication_at':'2025-10-25T00:00:00+00:00'}
        new = {'sid':'new','event_id':'new','revision':1,
            'publication_at':'2025-10-20T00:00:00+00:00'}
        def archive(state, month, cutoff, force=False):
            events = [known] if cutoff[:10]=='2025-10-01' else [revised,new]
            return {'available':True,'data':{'catalogue_complete':True,'events':events}}
        def cached(state,category,identity,loader,force=False):
            return {'available':True,'identity':identity,'data':loader()}
        conn = Mock()
        conn.scroll.return_value = []
        with patch('norway.maintenance.archive_events',side_effect=archive) as snapshots, \
             patch('norway.sources.cached_read',side_effect=cached), \
             patch('norway.sources.connection',return_value=conn):
            proof = maintenance.verify_event_archives('state','2026-10','2026-10-28')
        self.assertTrue(proof['data']['verified'])
        self.assertEqual(proof['data']['origin_cutoff'],'2025-10-01T23:59:59')
        conn.scroll.assert_called_once()
        self.assertIn('@asof:2025-10-01T23:59:59',conn.scroll.call_args.args[0])
        self.assertTrue(all(call.args[2]<'2026-10-28' for call in snapshots.call_args_list))

    def test_failed_archive_membership_probe_is_not_bypassed(self):
        failed = {'available':True,'data':{'verified':False,
            'new_event_probe':{'sid':'new'},'revision_changes':['known'],
            'metadata_only_origin_absent':False}}
        with patch('norway.maintenance.event_archive_proof',return_value=failed) as probe:
            self.assertIs(maintenance.verify_event_archives('state','2026-10','2026-10-28'),failed)
        probe.assert_called_once()

    def test_new_archive_proof_reclassifies_existing_raw_samples_offline(self):
        def cached(state,category,identity,loader,force=False):
            self.assertFalse(sources.network_allowed())
            if identity['metadata_verified'] != legacy_verified:
                return {'available':False,'data':None}
            period = identity['month']
            raw = sample(int(period[:4]),int(period[5:7]),0.,None,remaining=3)
            return {'available':True,'data':raw}
        def archive(state,period,cutoff,force=False):
            return {'available':True,'data':{'events':[],'catalogue_complete':True,
                'row_count':1,'cutoff':cutoff}}
        with sources.read_policy(False), \
             patch('norway.maintenance.verify_event_archives',return_value={'data':{'verified':True}}), \
             patch('norway.sources.cached_read',side_effect=cached), \
             patch('norway.maintenance.archive_events',side_effect=archive), \
             patch('norway.maintenance.known_event_families',return_value={
                 'available':True,'data':{'families':[],'unidentified_records':0}}), \
             patch('norway.sources.connection',side_effect=AssertionError('Must reuse raw evidence')):
            for legacy_verified in (False,True):
                h = maintenance.historical_forecast_data('state','2026-10','2026-10-28',3)
                self.assertEqual(len(h['samples']),16)
                risk = model.estimate(h['samples'],'2026-10','2026-10-28',3,
                    target='new_unplanned_remaining_mcm_d')
                self.assertTrue(risk['supported'])
                self.assertEqual(risk['central_remaining_mcm_d'],0.)

    def test_start_minute_hourly_intervals_split_local_midnight_and_dst(self):
        fields={'unit':'mcm_d','timezone':'Europe/Oslo'}
        # 22:30 UTC = 23:30 Oslo on the 25-hour clock-change day.
        points=pd.Series([12.],index=pd.to_datetime(['2026-10-25T22:30']))
        r=maintenance.event_daily(points,fields,'2026-10')
        self.assertAlmostEqual(r['2026-10-25'],12*.5/25)
        self.assertAlmostEqual(r['2026-10-26'],12*.5/24)
        with self.assertRaises(ValueError):
            maintenance.event_daily(pd.Series([12.,12.],index=pd.to_datetime(['2026-10-25T10:30','2026-10-25T12:30'])),fields,'2026-10')
    def test_rolling_origin_uses_prior_completed_outcomes_only(self):
        samples = [sample(y,m,8 if m==10 else 2) for y in range(2020,2026) for m in (9,10,11)]
        r = model.estimate(samples,'2026-10','2026-10-19',12)
        self.assertEqual((r['sample_scope'],r['method']),('Same month','Mean'))
        self.assertEqual(r['central_remaining_mcm_d'],8)
        for fold in r['backtest']['predictions']:
            self.assertLess(fold['latest_training_outcome'],fold['review_cutoff'])
        future = sample(2026,10,10000)
        self.assertEqual(r,model.estimate(samples+[future],'2026-10','2026-10-19',12))
        self.assertEqual({s['holdout_count'] for s in r['backtest']['scores']},{len(r['backtest']['predictions'])//4})

    def test_probability_weighted_mean_and_month_units(self):
        samples = [sample(y,10,v,v) for y,v in zip(range(2021,2026),(0,0,6,0,6))]
        r = model.estimate(samples,'2026-10','2026-10-19',12,method='Mean',scope='Same month',target='new_unplanned_remaining_mcm_d')
        self.assertEqual(r['central_remaining_mcm_d'],2.4)
        self.assertEqual(r['positive_revision_frequency'],.4)
        self.assertEqual(r['positive_severity_mean_mcm_d'],6)
        self.assertEqual(r['probability_weighted_positive_revision_mcm_d'],2.4)
        self.assertEqual(r['median_remaining_mcm_d'],0)
        self.assertAlmostEqual(r['central_full_month_mcm_d'],2.4*12/31)

    def test_missing_unclassified_history_is_not_zero_unplanned(self):
        samples = [sample(y,10,5,None) for y in range(2021,2026)]
        net = model.estimate(samples,'2026-10','2026-10-19',12)
        risk = model.estimate(samples,'2026-10','2026-10-19',12,target='new_unplanned_remaining_mcm_d')
        self.assertTrue(net['supported'])
        self.assertFalse(risk['supported'])
        self.assertIsNone(risk['central_remaining_mcm_d'])
        self.assertIsNone(net['estimated_production_loss_mcm_d'])

    def test_incomplete_or_mismatched_horizons_are_excluded(self):
        samples = [sample(y,10,2) for y in range(2021,2026)]
        samples[0]['complete'] = False
        samples[1]['remaining_days'] = 11
        samples[2]['origin_cutoff'] = '2023-10-20T23:59:59'
        r = model.estimate(samples,'2026-10','2026-10-19',12)
        self.assertEqual(r['sample_count'],2)
        self.assertIsNone(r['central_remaining_mcm_d'])
        self.assertIsNone(model.estimate(samples,'2026-10','2026-10-31',0)['central_remaining_mcm_d'])

    def test_numeric_revision_deduplication_and_nonadditive_asset_envelope(self):
        def event(identity,asset,rate,revision=1,classification='unplanned',pub='2025-10-21T10:00:00+00:00'):
            return {'event_id':identity,'asset':asset,'revision':revision,'classification':classification,
                'publication_at':pub,'daily_unavailable_mcm_d':{'2025-10-21':rate}}
        before = {'catalogue_complete':True,'row_count':1,'cutoff':'2025-10-19T23:59:59',
            'events':[event('known','A',3,classification='planned',pub='2025-10-18T10:00:00+00:00')]}
        after = {'catalogue_complete':True,'row_count':4,'cutoff':'2025-11-07T23:59:59',
            'events':[event('new','A',20,2),event('new-A','A',5,10),event('other','B',4)]}
        r = model.classified_additions(before,after,'2025-10',19,True)
        self.assertEqual(r['new_event_count'],2)
        self.assertAlmostEqual(r['lower_remaining_mcm_d'],4/12)
        self.assertAlmostEqual(r['upper_remaining_mcm_d'],6/12)
        self.assertEqual(r['planned_event_revisions'],1)
        self.assertEqual(r['cancellations_or_reductions'],1)
        self.assertIsNone(model.classified_additions(before,after,'2025-10',19,False)['lower_remaining_mcm_d'])
        before['known_families']=[['other','Another affected asset']]
        existing=model.classified_additions(before,after,'2025-10',19,True)
        self.assertEqual(existing['new_event_count'],1,'A family known through another capacity type must be an existing revision')
        self.assertAlmostEqual(existing['lower_remaining_mcm_d'],2/12)
        before['uncertain_families']=[['other','B']]
        self.assertTrue(model.classified_additions(before,after,'2025-10',19,True)['supported'])
        before['uncertain_families']=[['new','A']]
        self.assertIsNone(model.classified_additions(before,after,'2025-10',19,True)['lower_remaining_mcm_d'])
        before.pop('uncertain_families')
        after['events'][0]['publication_at'] = '2025-11-08T00:00:00+00:00'
        with self.assertRaises(ValueError): model.classified_additions(before,after,'2025-10',19,True)

    def test_planned_and_existing_event_revisions_are_not_new_unplanned(self):
        e = {'event_id':'2025-1','asset':'A','revision':1,'classification':'unplanned',
            'publication_at':'2025-10-18T10:00:00+00:00','daily_unavailable_mcm_d':{'2025-10-22':3}}
        before = {'catalogue_complete':True,'row_count':1,'cutoff':'2025-10-19T23:59:59','events':[e]}
        revised = {**e,'event_id':'2025-1-A','revision':2,'publication_at':'2025-10-21T00:00:00+00:00',
            'daily_unavailable_mcm_d':{'2025-10-22':9}}
        planned = {**revised,'event_id':'2025-2','classification':'planned'}
        after = {'catalogue_complete':True,'row_count':2,'cutoff':'2025-11-07T23:59:59','events':[revised,planned]}
        r=model.classified_additions(before,after,'2025-10',19,True)
        self.assertEqual(r['new_event_count'],0)
        self.assertEqual(r['lower_remaining_mcm_d'],0)
        self.assertEqual(r['planned_event_revisions'],1)

    def test_bridge_has_target_and_residual_with_one_initial_comparison(self):
        daily=[{'date':f'2026-10-{i:02}','actual_mcm_d':331.2857894736842} for i in range(1,20)]
        d=production.diagnostics(326.6342372265713,331.2857894736842,'2026-10',[r['date'] for r in daily])
        from norway.tests.test_maintenance_residual import dated_scenario
        risk={'supported':True,'central_remaining_mcm_d':0.}
        controls={'maintenance_impact_method':'Effective loss share','maintenance_loss_share_pct':50.}
        base=dated_scenario(d,daily,{},risk,controls)
        fig=ui.bridge_chart(base)
        labels=list(fig.layout.xaxis.ticktext)
        self.assertEqual(labels,['Realised<br>days','Incremental<br>known maintenance','Unplanned<br>maintenance','Required<br>adjustment'])
        self.assertEqual(list(fig.data[0].measure),['relative']*3+['total'])
        self.assertAlmostEqual(sum(fig.data[0].y),4.651552247112932*19/31)
        b=dated_scenario(d,daily,{},risk,{**controls,'additional_loss_mcm_d':5.},1.)
        fig=ui.bridge_chart(b)
        self.assertEqual(list(fig.data[0].measure),['relative']*4+['total'])
        self.assertIn('Other selected<br>assumptions',list(fig.layout.xaxis.ticktext))
        self.assertAlmostEqual(b['unexplained_residual_mcm_d'],4.651552247112932*19/31-5.*12/31-1.)
        self.assertAlmostEqual(sum(fig.data[0].y),b['remaining_difference_mcm_d'])

    def test_saved_maintenance_state_and_field_scenario_are_independent(self):
        daily=[{'date':f'2026-10-{i:02}','actual_mcm_d':330.} for i in range(1,20)]
        bundle={'registration_id':'snapshot','reporting_month':'2026-10','requested_as_of':'2026-10-19','run_id':'r',
            'sources':{'production':{'sha256':'a'}},'production':{'daily_comparison':daily,
                'diagnostics':production.diagnostics(320,330,'2026-10',[r['date'] for r in daily]),
                'conditional_forecast':{'inputs':{'assumptions':{}}}},'maintenance':{},'flows':{'baseline':{'controls':{},'total_supply':320}}}
        state={}
        from norway.tests.test_maintenance_residual import flat_calendar
        bundle['maintenance']['workbook_calendar']=flat_calendar(bundle['production']['diagnostics'])
        with patch('norway.ui.st.session_state',state):
            ui.draft(bundle)['simulation']={'gassco_change_mcm_d':1.}
            bundle['maintenance']['forecast_history']={'samples':[sample(y,10,20.,5.) for y in range(2021,2026)]}
            self.assertEqual(ui.maintenance_outlook(bundle)['new_unplanned']['central_remaining_mcm_d'],5.)
            # A nonzero allowance uses the explicit, traceable provisional heuristic.
            self.assertAlmostEqual(ui.production_outlook(bundle)['scenario_outlook']['expected_month_end_mcm_d'],330.-2.5*12/31)
            self.assertEqual(ui.maintenance_selection(bundle)['standard']['provenance']['origin'],'provisional heuristic')
            ui.forecast_draft(bundle).update(maintenance_impact_method='Direct production loss',maintenance_direct_loss_mcm_d=5.)
            snapshot=ui.maintenance_snapshot(bundle)
            proposal={'kind':'maintenance','registration_id':'snapshot','reporting_month':'2026-10',
                'source_hashes':{'production':'a'},'maintenance_scenario':snapshot}
            before=copy.deepcopy(ui.draft(bundle)['simulation'])
            ui.forecast_draft(bundle)['maintenance_direct_loss_mcm_d']=0.
            ui.use_maintenance_draft(bundle,proposal)
            self.assertEqual(ui.forecast_draft(bundle)['maintenance_direct_loss_mcm_d'],5.)
            self.assertEqual(ui.draft(bundle)['simulation'],before)
            self.assertAlmostEqual(ui.production_outlook(bundle)['unexplained_residual_mcm_d'],10-5.*12/31-1)
            with self.assertRaises(ValueError): ui.use_maintenance_draft(bundle,{**proposal,'source_hashes':{'production':'different'}})
        with temporary_directory('norway') as folder:
            history.save_run(folder,bundle)
            identifier=history.propose(folder,'r',proposal)
            saved,_=history.proposal(folder,identifier)
            self.assertEqual(saved['maintenance_scenario'],snapshot)
            with self.assertRaises(ValueError): history.decide(folder,identifier,'manually applied','No Excel edits allowed')

"""Deterministic actuals snapshots; the fixture SID is never a live mapping."""
from report_outputs import temporary_directory
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from norway import production_actuals as actuals, sources, ui_session, history, ui, forecast
from norway.workbooks import ROOT

SOURCE = dict(sid=r'fixtures\norway\production', provider='synthetic', definition='Synthetic net gas production',
    scope='Synthetic workbook-comparable national net scope', timezone='UTC', day_start_hour=0,
    unit='mcm', evidence='Deterministic fixture only; not source verification', verified=True,
    frequency='daily', lifecycle_stage='actual', country='Norway',
    metadata={'description':'Synthetic net gas production','economic_property':'production'})
NOW = '2026-11-04T12:00:00+00:00'


def response(points=None, source=None):
    source = source or SOURCE
    return {'sid': source['sid'], 'fields': {'unit': source['unit'], 'frequency':'daily',
        'lifecycle_stage':'actual', 'source':source['provider'], 'country':'Norway', **source['metadata']},
        'points': points if points is not None else {'2026-11-01':322., '2026-11-02':325.}}


class ActualsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = temporary_directory('norway')
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)/'review'

    def snap(self, points=None, now=NOW, source=None):
        return actuals.normalize(response(points, source), source or SOURCE, '2026-11', now)

    def test_disabled_boundary_never_calls_provider_or_labels_excel_shooju(self):
        with patch('norway.sources.connection', side_effect=AssertionError('No provider')):
            result = actuals.refresh(self.state, None, '2026-11')
        self.assertEqual(result['status'], 'disabled')
        self.assertIsNone(result['snapshot'])
        bundle = {'sources':{'production':{'registered_at':'2026-11-02T12:00:00Z'}},
            'production':{'diagnostics':{'data_as_of':'2026-11-02'}}}
        labels = actuals.status(bundle, result)
        self.assertIn('Forecast snapshot', labels[0])
        self.assertIn('workbook Tracking; frozen', labels[1])

    def test_contract_scope_frequency_units_and_lifecycle_fail_closed(self):
        for changes in ({'verified':False}, {'frequency':'monthly'}, {'unit':'kWh_d'}, {'country':'UK'}, {'lifecycle_stage':'forecast'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                actuals.request_parameters({**SOURCE, **changes}, '2026-11', NOW)
        for key, value in [('frequency','intraday'), ('unit','bcm'), ('source','other'), ('country','UK'), ('description','Pipeline imports')]:
            r=response(); r['fields'][key]=value
            with self.subTest(key=key), self.assertRaises(ValueError):
                actuals.normalize(r, SOURCE, '2026-11', NOW)

    def test_daily_volumes_convert_without_monthly_scaling(self):
        s={**SOURCE, 'unit':'bcm'}
        snap=self.snap({'2026-11-01':.322}, source=s)
        self.assertEqual(snap['observations'][0]['actual_mcm_d'],322.)
        self.assertIsNone(snap['source_publication_at'])
        self.assertEqual(snap['request']['df'],'2026-11-01')
        self.assertEqual(snap['request']['dt'],'2026-11-30')

    def test_duplicates_missing_and_partial_days(self):
        r=response([('2026-11-01',322.),('2026-11-01',322.),('2026-11-03',330.),
            ('2026-11-04',333.),('2026-11-05',999.)])
        s=actuals.normalize(r,SOURCE,'2026-11',NOW)
        self.assertEqual(s['missing_dates'],['2026-11-02'])
        self.assertEqual(s['observation_cutoff'],'2026-11-03')
        self.assertEqual(len(s['observations']),2)
        r['points'].append(('2026-11-01',323.))
        with self.assertRaisesRegex(ValueError,'duplicate'):
            actuals.normalize(r,SOURCE,'2026-11',NOW)
        s=self.snap({'2026-11-01':0.,'2026-11-02':None,'2026-11-03':{'value':3.,'complete':False}})
        self.assertEqual(s['observations'][0]['actual_mcm_d'],0.)
        self.assertEqual(s['observation_cutoff'],'2026-11-01')

    def test_gas_day_timezone_and_publication_asof(self):
        source={**SOURCE,'timezone':'Europe/Oslo','day_start_hour':6}
        s=self.snap({'2026-11-01':322.,'2026-11-02':325.},'2026-11-03T04:30:00+00:00',source)
        self.assertEqual(s['observation_cutoff'],'2026-11-01')
        s=self.snap({'2026-11-01':322.,'2026-11-02':{'value':325.,'published_at':'2026-11-05T00:00:00+00:00'}})
        self.assertEqual(s['observation_cutoff'],'2026-11-01')
        with self.assertRaisesRegex(ValueError,'date labels'):
            self.snap({'2026-11-01T06:00:00':322.})

    def test_ttl_failure_empty_and_scope_error_retain_last_success(self):
        first=actuals.refresh(self.state,SOURCE,'2026-11',now=NOW,loader=lambda *a:response())
        for loader in (lambda *a:response({}), lambda *a: (_ for _ in ()).throw(RuntimeError('private details'))):
            result=actuals.refresh(self.state,SOURCE,'2026-11',now='2026-11-04T14:00:00+00:00',force=True,loader=loader)
            self.assertEqual(result['status'],'error')
            self.assertEqual(result['snapshot'],first['snapshot'])
            self.assertNotIn('private details',result['message'])
        result=actuals.refresh(self.state,SOURCE,'2026-11',now='2026-11-04T12:30:00+00:00',loader=lambda *a:self.fail('TTL'))
        self.assertEqual(result['status'],'cached')

    def test_revisions_and_older_or_truncated_response_do_not_destroy_snapshot(self):
        first=actuals.refresh(self.state,SOURCE,'2026-11',now=NOW,loader=lambda *a:response())
        original=deepcopy(first['snapshot'])
        newer=actuals.refresh(self.state,SOURCE,'2026-11',now='2026-11-04T14:00:00+00:00',force=True,
            loader=lambda *a:response({'2026-11-01':323.,'2026-11-02':325.,'2026-11-03':330.}))
        self.assertEqual(newer['revised_dates'],['2026-11-01'])
        self.assertEqual(newer['snapshot']['previous_snapshot_id'],original['snapshot_id'])
        self.assertEqual(newer['snapshot']['revisions'],[{'date':'2026-11-01','previous_mcm_d':322.,'actual_mcm_d':323.}])
        self.assertEqual(first['snapshot'],original)
        older=actuals.refresh(self.state,SOURCE,'2026-11',now='2026-11-04T13:00:00+00:00',force=True,loader=lambda *a:response())
        self.assertEqual(older['snapshot'],newer['snapshot'])
        truncated=actuals.refresh(self.state,SOURCE,'2026-11',now='2026-11-04T15:00:00+00:00',force=True,loader=lambda *a:response())
        self.assertEqual(truncated['status'],'error')
        self.assertEqual(actuals.latest(self.state,SOURCE,'2026-11'),newer['snapshot'])
        self.assertEqual(len(list(actuals.folder(self.state,SOURCE,'2026-11').glob('*.json'))),2)

    def test_session_fetches_once_and_saved_replay_never_fetches(self):
        session={'scenario_drafts':{'field':'keep'},'_selected_field':'CO'}
        bundle={'registration_id':'forecast','reporting_month':'2026-11'}
        calls=[]
        def load(*args):
            calls.append(args); return response()
        for _ in range(4):
            actuals.session_actuals(session,self.state,bundle,source=SOURCE,loader=load,now=NOW)
        self.assertEqual(len(calls),1)
        actuals.session_actuals(session,self.state,bundle,force=True,source=SOURCE,loader=load,now=NOW)
        self.assertEqual(len(calls),2)
        saved={**bundle,'actuals_replay':True,'actuals_snapshot':self.snap()}
        result=actuals.session_actuals(session,self.state,saved,force=True,source=SOURCE,loader=lambda *a:self.fail('Replay fetch'))
        self.assertEqual(result['snapshot'],saved['actuals_snapshot'])
        self.assertEqual(session['_selected_field'],'CO')
        self.assertEqual(session['scenario_drafts'],{'field':'keep'})

    def test_read_policy_never_requests(self):
        with sources.read_policy(False):
            r=actuals.refresh(self.state,SOURCE,'2026-11',now=NOW,force=True,loader=lambda *a:self.fail('Offline'))
        self.assertEqual(r['status'],'offline')

    def test_empirical_contract_preserves_advisory_metadata_and_original_values(self):
        source=actuals.NATIONAL_SOURCE
        r=response(source=source)
        r['fields'].update(description='Pipeline imports', economic_property='imports')
        r['points'].update({'2026-11-03':{'value':330.,'complete':False},'2026-11-04':999.})
        s=actuals.normalize(r,source,'2026-11',NOW)
        self.assertEqual(s['original_response'],r)
        self.assertEqual(s['observation_cutoff'],'2026-11-02')
        self.assertIsNone(s['source']['timezone'])
        self.assertIn('unverified',s['cutoff_policy'])
        for key,value in [('unit','GWh'),('frequency','monthly')]:
            with self.subTest(key=key),self.assertRaises(ValueError):
                actuals.normalize({**r,'fields':{**r['fields'],key:value}},source,'2026-11',NOW)
        with self.assertRaises(ValueError):
            actuals.normalize({**r,'sid':'another SID'},source,'2026-11',NOW)

    def test_invalid_numbers_fail_instead_of_silently_replacing_valid_history(self):
        for value in ('325',float('nan'),float('inf'),-1.,True):
            with self.subTest(value=value),self.assertRaises(ValueError):
                self.snap({'2026-11-01':322.,'2026-11-02':value})

    def test_alignment_rounding_revisions_gaps_and_one_day_shift(self):
        workbook=[{'date':f'2026-11-{d:02}','total':300.+d} for d in range(1,5)]
        observed=[{'date':r['date'],'actual_mcm_d':r['total']} for r in workbook]
        same=actuals.compare_tracking(workbook,observed)
        self.assertEqual(same['match_rate'],1.)
        self.assertEqual(same['maximum_absolute_error'],0.)
        observed[0]['actual_mcm_d']+=.004
        observed[1]['actual_mcm_d']-=2.
        result=actuals.compare_tracking(workbook,observed[:-1],revisions={'2026-11-02':{
            'at_workbook_vintage':302.,'explanation':'Recorded earlier provider vintage matches'}})
        self.assertEqual([r['flag'] for r in result['rows']],['match','revision','match','missing'])
        self.assertGreater(result['mean_absolute_error'],0.)
        shifted=[{'date':f'2026-11-{d+1:02}','actual_mcm_d':300.+d} for d in range(1,5)]
        result=actuals.compare_tracking(workbook,shifted)
        self.assertEqual(result['date_shift_diagnostics']['1']['mean_absolute_error'],0.)
        self.assertGreater(result['date_shift_diagnostics']['0']['mean_absolute_error'],0.)
        self.assertEqual(result['match_rate'],0.)

    def test_dated_assumptions_exclude_newly_observed_days_without_moving_loss(self):
        old={'data_as_of':'2026-11-02','elapsed_days':2,'remaining_days':28,'days_in_month':30}
        new={**old,'data_as_of':'2026-11-03','elapsed_days':3,'remaining_days':27}
        controls={'known_maintenance_change':{'start':'2026-11-03','end':'2026-11-04','change_mcm_d':-1.},
            'forecast_inputs':{'losses':[{'total_lost_volume_mcm':28., 'classification':'operational'}]}}
        original=deepcopy(controls)
        actuals.advance_assumptions(controls,old,new)
        self.assertEqual(controls['known_maintenance_change']['start'],'2026-11-04')
        profile=controls['forecast_inputs']['losses'][0]['daily_production_loss_mcm_d']
        self.assertEqual(sum(profile.values()),27.)
        self.assertNotIn('2026-11-03',profile)
        self.assertEqual(controls['actuals_rollforward'][0]['forecast_inputs'],original['forecast_inputs'])
        complete={**new,'data_as_of':'2026-11-30','elapsed_days':30,'remaining_days':0}
        actuals.advance_assumptions(controls,new,complete)
        self.assertIsNone(controls['known_maintenance_change'])
        self.assertEqual(controls['forecast_inputs']['losses'],[])

    def test_explicit_forecast_acceptance_persists_exact_calendar_without_recalculation(self):
        bundle={'registration_id':'forecast','sources':{'production':{'sha256':'p'},'flows':{'sha256':'f'}},
            'maintenance':{'workbook_calendar':{'daily_mcm_d':{'2026-11-01':5.}}}}
        ui_session.pin_forecast(self.state,bundle)
        with patch('norway.ui_session.calculate',side_effect=AssertionError('Must use pin')):
            self.assertEqual(ui_session.pinned_forecast(self.state,'forecast'),bundle)
        with patch('norway.ui_session.digest',return_value='changed'), patch('norway.ui_session.ingest',side_effect=AssertionError('No auto reload')):
            result,hashes,warning,changed=ui_session.current_workbooks(self.state,bundle,{'production':'p','flows':'f'},activate_changes=False)
        self.assertIs(result,bundle)
        self.assertEqual(hashes,{'production':'p','flows':'f'})
        self.assertFalse(changed)
        self.assertIn('Reload forecast',warning)

    def test_apptest_refresh_preserves_selected_small_manual_change_and_navigation(self):
        from streamlit.testing.v1 import AppTest
        from norway.tests.test_workbook_refresh import fixture, write_book
        from norway.tests.test_field_workflow import field_edit
        from norway.workbooks import digest
        books=fixture()
        paths={r:Path(self.tmp.name)/(r+'.xlsx') for r in books}
        for role,path in paths.items(): write_book(path,books[role])
        hashes={r:digest(p) for r,p in paths.items()}
        first=response({f'2026-10-{d:02}':16.+d*.08 for d in range(1,20)})
        later=response({f'2026-10-{d:02}':16.+d*.08 for d in range(1,21)})
        with patch('norway.workbooks.DEFAULT_STATE',self.state), \
                patch('norway.reporting.DEFAULT_PRODUCTION',paths['production']), \
                patch('norway.reporting.DEFAULT_FLOWS',paths['flows']), \
                patch('norway.review.code_version',return_value={'files_sha256':{'fixture':'v1'}}), \
                patch('norway.production_actuals.NATIONAL_SOURCE',SOURCE), \
                patch('norway.production_actuals.fetch',return_value=first) as fetch, \
                patch('norway.sources.connection',side_effect=AssertionError('No live request')):
            app=AppTest.from_file(str(ROOT/'norway/dashboard.py')).run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            frozen=deepcopy(app.session_state['review_bundle']['sources'])
            old_calendar=deepcopy(app.session_state['review_bundle']['maintenance']['workbook_calendar'])
            next(x for x in app.checkbox if x.label=='Show all eligible fields').check().run(timeout=60)
            table=next(x for x in app.dataframe if x.key and x.key.startswith('_field_editor_'))
            field=table.value['Field'].iloc[0]
            field_edit(app,field,{'Change':.01,'Apply':True})
            scope=app.session_state['active_draft_scope']
            selected=deepcopy(app.session_state['scenario_drafts'][scope]['field_choices'])
            net=app.session_state['scenario_drafts'][scope]['simulation']['gassco_change_mcm_d']
            self.assertNotEqual(net,0.)
            self.assertEqual(fetch.call_count,1)
            fetch.return_value=later
            next(x for x in app.button if x.label=='Refresh actuals').click().run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            refreshed=app.session_state['review_bundle']
            self.assertEqual(refreshed['data_as_of'],'2026-10-20')
            self.assertEqual(refreshed['sources'],frozen)
            self.assertEqual(refreshed['maintenance']['workbook_calendar'],old_calendar)
            self.assertEqual(app.session_state['active_draft_scope'],scope)
            self.assertEqual(app.session_state['scenario_drafts'][scope]['field_choices'],selected)
            self.assertAlmostEqual(app.session_state['scenario_drafts'][scope]['simulation']['gassco_change_mcm_d'],net)
            app.switch_page('fields_page.py').run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            app.switch_page('production_page.py').run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            self.assertEqual(fetch.call_count,2,'Navigation/reruns must not fetch')
            self.assertEqual({r:digest(p) for r,p in paths.items()},hashes)

    def test_upgrade_pins_existing_run_without_new_maintenance_calculation(self):
        from norway.tests.test_workbook_refresh import fixture, write_book
        books=fixture()
        paths={r:Path(self.tmp.name)/(r+'.xlsx') for r in books}
        for role,path in paths.items(): write_book(path,books[role])
        with patch('norway.reporting.DEFAULT_PRODUCTION',paths['production']), \
                patch('norway.reporting.DEFAULT_FLOWS',paths['flows']), \
                patch('norway.review.code_version',return_value={'files_sha256':{'fixture':'old'}}), \
                patch('norway.sources.connection',side_effect=AssertionError('No network')):
            accepted,_,_,_=ui_session.current_workbooks(self.state)
        with patch('norway.ui_session.calculate',side_effect=AssertionError('Must retain accepted calendar')):
            pinned=ui_session.pinned_forecast(self.state,accepted['registration_id'])
        self.assertEqual(pinned,accepted)


class FrozenActualsIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path=ROOT/'outputs/norway_review/screen-review_20261102-01/final-bundle.json'
        if not path.exists():
            raise unittest.SkipTest('Frozen November handoff absent')
        cls.bundle=json.loads(path.read_text(encoding='utf-8'))
        if cls.bundle['sources']['production']['sha256']!='a943ea6012687e2bd6644f62e690e96b5f8e69fc1c76f5c3a9c101faa1108e89':
            raise unittest.SkipTest('Frozen source identity differs')

    def snapshot(self, points, now=NOW):
        return actuals.normalize(response(points),SOURCE,'2026-11',now)

    def test_frozen_november_anchor_and_four_traces(self):
        b=actuals.attach(self.bundle,self.snapshot({'2026-11-01':322.,'2026-11-02':325.}))
        d=b['production']['diagnostics']; out=b['production']['conditional_forecast']
        self.assertAlmostEqual(d['forecast_mcm_d'],337.87417330671866)
        self.assertEqual(d['actual_mtd_mcm_d'],323.5)
        risk=b['maintenance']['selected_forecast']['new_unplanned']['central_remaining_mcm_d']
        expected=323.5-risk*.5*28/30
        self.assertAlmostEqual(out['expected_month_end_mcm_d'],expected)
        self.assertAlmostEqual(out['difference_from_workbook_mcm_d'],expected-d['forecast_mcm_d'])
        self.assertTrue(b['forecast_discrepancy_bridge']['excluded_known_risks'])
        # Original immutable evidence retains the former method's result.
        self.assertAlmostEqual(self.bundle['production']['conditional_forecast']['expected_month_end_mcm_d'],336.9749086805554)
        c=b['maintenance']['workbook_calendar']
        fig=ui.production_chart(b['production']['daily_comparison'],out,d['forecast_mcm_d'],workbook_calendar=c)
        self.assertEqual(len(fig.data),4)
        self.assertAlmostEqual(fig.data[3].y[0],(30*d['forecast_mcm_d']-2*323.5)/28)
        self.assertEqual(str(fig.data[3].x[0])[:10],'2026-11-03')

    def test_actuals_advance_forecast_hash_calendar_and_draft_scope_do_not(self):
        frozen=deepcopy(self.bundle)
        b=actuals.attach(frozen,self.snapshot({'2026-11-01':322.,'2026-11-02':325.,'2026-11-03':335.}))
        self.assertEqual(frozen,self.bundle)
        self.assertEqual(b['sources'],frozen['sources'])
        self.assertEqual(b['maintenance']['workbook_calendar'],frozen['maintenance']['workbook_calendar'])
        self.assertEqual(b['requested_as_of'],frozen['requested_as_of'])
        self.assertEqual(b['flows'],frozen['flows'])
        self.assertEqual(b['data_as_of'],'2026-11-03')
        self.assertEqual(b['production']['diagnostics']['remaining_days'],27)
        self.assertTrue(any('risk unavailable' in t for t in b['warnings']))
        self.assertEqual(b['production']['conditional_forecast']['confirmed_volume_mcm'],982.)
        self.assertEqual(b['production']['mtd_reconciliation']['dashboard_dates'],['2026-11-01','2026-11-02','2026-11-03'])
        self.assertEqual(b['production']['mtd_reconciliation']['dashboard_volume_bcm'],.982)
        self.assertIsNone(b['production']['mtd_reconciliation']['matched_dashboard_mcm_d'])

    def test_missing_advanced_horizon_retains_override_but_does_not_invent_capacity(self):
        b=actuals.attach(self.bundle,self.snapshot({'2026-11-01':322.,'2026-11-02':325.,'2026-11-03':335.}))
        with patch('norway.ui.st.session_state',{}):
            controls=ui.forecast_draft(b)
            controls.update(maintenance_mode='override',maintenance_impact_method='Effective loss share',
                maintenance_loss_share_pct=75.)
            saved=deepcopy(controls)
            bridge=ui.production_outlook(b)
            self.assertEqual(controls,saved)
            self.assertFalse(bridge['maintenance_cases']['unknown_unplanned']['quantified'])
            self.assertIsNone(bridge['maintenance_cases']['unknown_unplanned']['full_month_change_mcm_d'])
            self.assertIn('unavailable_capacity_conversion',bridge['maintenance_selection'])
            self.assertIsNone(bridge['remaining_difference_mcm_d'])
            self.assertNotIn('operating_deviation_persistence',bridge['recommendation_context'])

    def test_small_manual_selection_residual_and_saved_snapshot_remain_separate(self):
        b=actuals.attach(self.bundle,self.snapshot({'2026-11-01':322.,'2026-11-02':325.}))
        d=b['production']['diagnostics']; risk=b['maintenance']['selected_forecast']['new_unplanned']
        controls=forecast.standard_maintenance(b['maintenance'],d,risk)['controls']
        before=forecast.monthly_review(d,b['production']['daily_comparison'],{},risk,controls,
            -.01,workbook_calendar=b['maintenance']['workbook_calendar'])
        expected=323.5-d['forecast_mcm_d']-risk['central_remaining_mcm_d']*.5*28/30
        self.assertAlmostEqual(before['unexplained_residual_mcm_d'],expected+.01)
        self.assertAlmostEqual(b['production']['conditional_forecast']['expected_month_end_mcm_d'],d['forecast_mcm_d']+expected)
        with temporary_directory('norway') as tmp:
            saved=ui_session.save_scenario(Path(tmp)/'review',b,{'kind':'production','changes':[]},'Fixture snapshot')
            _,original=history.proposal(Path(tmp)/'review',saved)
            self.assertEqual(original['actuals_snapshot'],b['actuals_snapshot'])
            self.assertEqual(original['sources'],self.bundle['sources'])

    def test_leap_month_weighting_and_gaps_use_existing_engine(self):
        from norway import production
        daily=[{'date':f'2024-02-{d:02}','actual_mcm_d':300.} for d in range(1,29)]
        d=production.diagnostics(301.,300.,'2024-02',[r['date'] for r in daily])
        out=forecast.month_end(d,daily)
        self.assertEqual((d['days_in_month'],d['remaining_days']),(29,1))
        self.assertEqual(out['confirmed_volume_mcm'],8400.)
        d=production.diagnostics(301.,300.,'2024-02',[r['date'] for r in daily if r['date']!='2024-02-02'])
        self.assertFalse(d['complete_daily_coverage'])


if __name__=='__main__':
    unittest.main()

"""November continuation scenarios, explicit known-event effects and exact overlays.

Local replay uses registered immutable workbooks and saved captures only.
Rates in synthetic cases are selected test assumptions, never capacity factors.
"""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from norway import forecast, known_maintenance, production, policy, ui, site_impacts, maintenance_loading
from norway.formulas import evaluate, tree, Unverified
from norway.workbooks import ROOT, DEFAULT_STATE, opened


def saved_capture_reader(ceiling):
    """Bind day-keyed cache reads to availability at the intended handoff.

    The original daily profiles were queried at 15:16 on 2 November. A later
    capture queried 23:59 under the same day key; it is a different scenario.
    Neither replay invokes a provider or edits the archived captures.
    """
    def read(state, category, identity, loader, force=False):
        if force:
            raise AssertionError('Frozen fixture cannot refresh')
        from norway.production_actuals import identity as content_identity
        folder = DEFAULT_STATE/'.state/source_cache'/category/content_identity(identity)
        records = [json.loads(p.read_text(encoding='utf-8')) for p in folder.glob('*.json')]
        records = [r for r in records if r['retrieved_at'] <= ceiling]
        if not records:
            return {'available':False,'identity':identity,'data':None,'retrieved_at':None,
                'reason':'No capture available at frozen handoff','frozen_replay':True}
        record = max(records,key=lambda r:r['retrieved_at'])
        if record['identity'] != identity:
            raise AssertionError('Fixture capture identity mismatch')
        return {**record,'frozen_replay':True}
    return read


class KnownMaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.daily=[{'date':'2026-11-01','actual_mcm_d':322.}, {'date':'2026-11-02','actual_mcm_d':325.}]
        self.d=production.diagnostics(337.87417330671866,323.5,'2026-11',[r['date'] for r in self.daily])
        self.risk={'supported':True,'central_remaining_mcm_d':3.259124255952381}
        self.controls=forecast.standard_maintenance({},self.d,self.risk)['controls']
        self.calendar={'version':'synthetic-flat','mapped_fields':1,'basis':'Explicit synthetic workbook daily path',
            'daily_mcm_d':{f'2026-11-{i:02}':self.d['forecast_mcm_d'] for i in range(1,31)}}

    def selection(self,rate=5.,start='2026-11-03',end='2026-11-30'):
        return dict(baseline='workbook_calendar',baseline_reconciled=True,overlap_reconciled=True,
            basis='Synthetic selected gas change after reconciling embedded deductions and shared route',
            change_mcm_d=rate,start=start,end=end)

    def calc(self,selection=None,inputs=None,**controls):
        return forecast.practical_reconciliation(self.d,self.daily,inputs or {},self.risk,
            {**self.controls,'known_maintenance_change':selection,**controls},workbook_calendar=self.calendar)

    def test_frozen_accounting_and_unknown_does_not_become_zero(self):
        r=self.calc();e=r['scenario_outlook']
        self.assertEqual(e['confirmed_volume_mcm'],647.)
        self.assertAlmostEqual(e['required_remaining_rate_mcm_d'],338.90089997148425)
        expected=sum(x['actual_mcm_d']-self.d['forecast_mcm_d'] for x in self.daily)/30-1.520924652777778
        self.assertAlmostEqual(r['remaining_difference_mcm_d'],expected)
        self.assertAlmostEqual(e['expected_month_end_mcm_d'],self.d['forecast_mcm_d']+expected)
        self.assertAlmostEqual(r['extra_unplanned_risk_full_month_change_mcm_d'],-1.520924652777778)
        self.assertEqual(r['known_incremental_production_change_mcm_d'],0.)
        self.assertEqual(r['known_site_recovery_remaining_mcm_d'],0.)
        self.assertEqual(r['maintenance_production_assumption']['scheduled_change_remaining_mcm_d'],0.)
        self.assertTrue(e['recommendation_context']['automatic_balancing_allowed'])
        self.assertFalse(r['known_maintenance_sensitivity']['range_established'])
        self.assertEqual(json.loads(json.dumps(r))['recommendation_context']['observed_days'],2)

    def test_known_unknown_cases_export_and_waterfall_preserve_unknown(self):
        result=self.calc()
        cases=result['maintenance_cases']
        self.assertEqual(cases['known_events']['full_month_change_mcm_d'],0.)
        self.assertEqual(cases['known_events']['applied_full_month_change_mcm_d'],0.)
        self.assertAlmostEqual(cases['unknown_unplanned']['full_month_change_mcm_d'],-1.520924652777778)
        self.assertEqual(cases,result['scenario_outlook']['maintenance_cases'])
        chart=ui.bridge_chart(result).data[0]
        self.assertEqual(list(ui.bridge_chart(result).layout.xaxis.ticktext),['Realised<br>days',
            'Incremental<br>known maintenance','Unplanned<br>maintenance','Required<br>adjustment'])
        self.assertIn('additional to embedded maintenance',chart.customdata[1])
        self.assertAlmostEqual(chart.y[2],-1.520924652777778)
        self.assertEqual(json.loads(json.dumps(cases))['known_events']['full_month_change_mcm_d'],0.)

    def test_known_announced_unplanned_loss_is_separate_from_unknown_risk(self):
        inputs={'basis':'Announced event with independent selected gas loss', 'losses':[{
            'classification':'unplanned','announced':True,'overlap_group':'announced synthetic event',
            'included_in_net_baseline':False,'physical_impact_evidence':'Independent synthetic gas-loss assumption',
            'daily_production_loss_mcm_d':{'2026-11-15':4.,'2026-11-16':4.}}]}
        result=self.calc(inputs=inputs)
        cases=result['maintenance_cases']
        self.assertAlmostEqual(cases['known_events']['applied_full_month_change_mcm_d'],-8/30)
        self.assertAlmostEqual(cases['unknown_unplanned']['full_month_change_mcm_d'],-1.520924652777778)
        self.assertTrue(cases['known_events']['quantified'])  # Synthetic dated gas-loss input, not inferred capacity.
        self.assertAlmostEqual(cases['applied_total_full_month_change_mcm_d'],
            result['maintenance_full_month_change_mcm_d']+result['prudential_full_month_change_mcm_d'])

    def test_recovery_higher_risk_and_combined_override_count_once(self):
        self.risk['empirical_10_90_remaining_mcm_d']=[1.,7.]
        result=self.calc(self.selection(5.,'2026-11-06'),maintenance_capacity_case='Higher')
        cases=result['maintenance_cases']
        self.assertAlmostEqual(cases['known_events']['full_month_change_mcm_d'],125/30)
        self.assertAlmostEqual(cases['unknown_unplanned']['full_month_change_mcm_d'],-3.5*28/30)
        self.assertAlmostEqual(cases['applied_total_full_month_change_mcm_d'],
            result['remaining_difference_mcm_d']-result['calendar_comparison']['observed_full_month_effect_mcm_d'])
        self.assertNotIn('Outage downside<br>allowance',ui.bridge_chart(result).data[0].x)
        override=self.calc(maintenance_total_loss_override_mcm_d=2.)
        cases=override['maintenance_cases']
        self.assertTrue(cases['combined_override'])
        self.assertIsNone(cases['known_events']['full_month_change_mcm_d'])
        self.assertIsNone(cases['unknown_unplanned']['full_month_change_mcm_d'])
        self.assertAlmostEqual(cases['unallocated_full_month_change_mcm_d'],-56/30)
        self.assertFalse(override['complete'])
        self.assertIsNone(override['unexplained_residual_mcm_d'])
        self.assertIsNone(ui.bridge_chart(override))

    def test_ended_restriction_changes_only_selected_remaining_dates(self):
        a=self.calc(); b=self.calc(self.selection(5.,'2026-11-06'))
        self.assertAlmostEqual(b['known_incremental_production_change_mcm_d'],5*25/30)
        self.assertAlmostEqual(b['remaining_difference_mcm_d']-a['remaining_difference_mcm_d'],5*25/30)
        self.assertEqual(b['required_remaining_rate_mcm_d'],a['required_remaining_rate_mcm_d'])
        points={r['date']:r['expected_mcm_d'] for r in b['scenario_outlook']['remaining_daily_production']}
        self.assertAlmostEqual(points['2026-11-06']-points['2026-11-05'],5.)
        self.assertEqual(b['known_maintenance_sensitivity']['cases'],[])
        self.assertAlmostEqual(sum(c['full_month_change_mcm_d'] for c in b['production_change_components'])+
            b['calendar_comparison']['observed_full_month_effect_mcm_d'],b['remaining_difference_mcm_d'])

    def test_new_known_loss_is_not_unknown_unplanned_risk(self):
        base=self.calc(); r=self.calc(self.selection(-4.,'2026-11-15','2026-11-19'))
        self.assertAlmostEqual(r['remaining_difference_mcm_d']-base['remaining_difference_mcm_d'],-20/30)
        self.assertAlmostEqual(r['known_incremental_production_change_mcm_d'],-20/30)
        self.assertEqual(base['extra_unplanned_risk_full_month_change_mcm_d'],r['extra_unplanned_risk_full_month_change_mcm_d'])
        self.assertAlmostEqual(sum(r['known_event_daily_change_mcm_d'].values()),-20.)

    def test_cannot_apply_second_form_of_relief(self):
        for control in ({'scheduled_loss_mcm_d':2.},{'maintenance_total_loss_override_mcm_d':1.},
                {'maintenance_impact_method':'Capacity headroom'}):
            with self.assertRaises(ValueError): self.calc(self.selection(),**control)
        for inputs in ({'remaining_net_rate_mcm_d':330.},
                {'normal_remaining_rate_mcm_d':340.,'embedded_daily_production_loss_mcm_d':{}},
                {'remaining_daily_net_production_mcm_d':{}}):
            with self.assertRaises(ValueError): self.calc(self.selection(),inputs)
        for changes in ({'overlap_reconciled':False},{'baseline_reconciled':False},{'basis':''},
                {'baseline':'workbook'},{'start':'2026-11-01'},{'change_mcm_d':float('nan')}):
            with self.assertRaises(ValueError): self.calc({**self.selection(),**changes})

    def test_daily_volume_identity_and_mature_mtd_context(self):
        for days in (2,20,30):
            daily=[{'date':f'2026-11-{i:02}','actual_mcm_d':323.5} for i in range(1,days+1)]
            d=production.diagnostics(337.874,323.5,'2026-11',[r['date'] for r in daily])
            calendar={**self.calendar,'daily_mcm_d':{day:d['forecast_mcm_d'] for day in self.calendar['daily_mcm_d']}}
            r=forecast.practical_reconciliation(d,daily,{},self.risk,forecast.standard_maintenance({},d,self.risk)['controls'],workbook_calendar=calendar)
            e=r['scenario_outlook']
            self.assertAlmostEqual(e['expected_month_end_mcm_d'],
                (e['confirmed_volume_mcm']+sum(p['expected_mcm_d'] for p in e['remaining_daily_production']))/30)
            self.assertEqual(e['recommendation_context']['observed_days'],days)
            self.assertTrue(e['recommendation_context']['known_maintenance_quantified'])
            if days==30:
                overridden=forecast.practical_reconciliation(d,daily,{},self.risk,{'maintenance_total_loss_override_mcm_d':2.})
                for case in ('known_events','unknown_unplanned'):
                    self.assertEqual(overridden['maintenance_cases'][case]['full_month_change_mcm_d'],0.)

    def test_schedule_loaded_even_when_triplets_missing_and_reused_offline(self):
        evidence={'known_future_schedule_complete':True,'daily_unavailability':[
            {'date':f'2026-11-{i:02}','unavailability_mcm_d':27.85 if i<3 else 18.0517857142857} for i in range(1,31)],
            'events':{'data':{'events':[{'event_id':'2026-69','asset':'St.Fergus','start':'2026-11-04','end_inclusive':'2026-11-05','classification':'planned'}]}}}
        site=site_impacts.assess({'available':False},evidence,self.d)
        self.assertTrue(site['schedule_loaded']); self.assertFalse(site['production_impact_quantified'])
        self.assertEqual(site['missing_future_capacity_event_ids'],['2026-69'])
        self.assertIsNone(site['known_incremental_daily_loss_mcm_d'])
        diagnostic=site['schedule_diagnostic']
        self.assertAlmostEqual(diagnostic['signed_capacity_change_mcm_d'],-9.7982142857143)
        self.assertIsNone(diagnostic['production_change_mcm_d'])
        notice=maintenance_loading.coverage_notice({'production':{'diagnostics':self.d},'maintenance':{**evidence,'site_impact':site}})
        self.assertIn('Maintenance schedule loaded',notice)
        with patch('norway.sources.cached_read',return_value={'available':True,'data':{'records':[]}}) as cached:
            result=site_impacts.capture('unused','2026-11','2026-11-02T23:59:59',[{
                'event_id':'2026-69','end_inclusive':'2026-11-05','sid':r'gassco\past_events\EVENTS - Exit terminals\2026-69\Unavailable Capacity'}])
        self.assertTrue(result['available'])
        self.assertEqual(cached.call_args_list[0].args[2]['event_tables'],[['2026-69','EVENTS - Exit terminals']])

    def test_iferror_supported_lookup_fallback_keeps_unsupported_and_missing_date_failures(self):
        values={'A1':1.,'A2':2.,'B1':1.,'B2':2.}
        resolve=lambda sn,a:values.get(a)
        self.assertEqual(evaluate(tree('=IFERROR(INDEX(A1:A2,MATCH(-1,B1:B2,0)),0)'),resolve,'Sheet'),0.)
        self.assertEqual(evaluate(tree('=IFERROR(INDEX(A1:A2,MATCH(1,B1:B2,0)),0)'),resolve,'Sheet'),1.)
        with self.assertRaises(Unverified): evaluate(tree('=IFERROR(UNKNOWN(A1),0)'),resolve,'Sheet')
        with self.assertRaises((ValueError,AttributeError,TypeError)):
            evaluate(tree('=IFERROR(YEAR(C1),0)'),resolve,'Sheet')

    def test_overlay_joint_totals_coincident_and_inactive(self):
        e=self.calc()['scenario_outlook']; rate=self.d['forecast_mcm_d']
        package={'independent_forecasts':{'A':1.},'independent_total_mcm_d':-.933977835533824}
        sim={'field_assumptions':[{'column':'A'}],'gassco_change_mcm_d':-.25}
        overlays=ui.forecast_overlays(rate,e,package,sim)
        self.assertEqual(len(overlays),2)
        self.assertEqual(overlays[0]['forecast_mcm_d'],rate+package['independent_total_mcm_d'])
        fig=ui.production_chart(self.daily,e,rate,recommended_package=package,simulation=sim)
        self.assertEqual([t.name for t in fig.data],['Daily production','MTD average','Workbook forecast','Required remaining rate',ui.FIELD_SCENARIO_LABEL])
        sim['gassco_change_mcm_d']=package['independent_total_mcm_d']
        self.assertEqual(len(ui.forecast_overlays(rate,e,package,sim)),1)
        sim['field_assumptions']=[]
        self.assertEqual([r['label'] for r in ui.forecast_overlays(rate,e,package,sim)],['Recommended forecast'])
        self.assertEqual(ui.forecast_overlays(rate,e,None,sim),[])
        self.assertEqual(ui.production_required_rate(e,rate),e['required_remaining_rate_mcm_d'])


class LocalNovemberTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from norway import review,sources
        path=ROOT/'outputs/norway_review/norway-2026-11_2026-11-02_13-36.json'
        if not path.is_file(): raise unittest.SkipTest('Local frozen November review absent')
        reference=json.loads(path.read_text(encoding='utf-8'))
        with patch('norway.sources.connection',side_effect=AssertionError('No live reads')) as provider, \
                patch('norway.sources.cached_read',side_effect=saved_capture_reader('2026-11-02T18:10:25.193831+00:00')), \
                sources.read_policy(False):
            cls.bundle=review.analyse(DEFAULT_STATE,'2026-11','2026-11-02',reference['registration_id'])
            provider.assert_not_called()
        with opened(DEFAULT_STATE,cls.bundle['registration_id']) as (_,books): cls.books=books

    def test_later_intraday_capture_is_a_distinct_calendar(self):
        from norway import review,sources
        # The 3 November integration captured the 2 November 23:59 source view.
        with patch('norway.sources.connection',side_effect=AssertionError('No live reads')), \
                patch('norway.sources.cached_read',side_effect=saved_capture_reader('2026-11-03T11:03:21.196751+00:00')), \
                sources.read_policy(False):
            newer=review.analyse(DEFAULT_STATE,'2026-11','2026-11-02',self.bundle['registration_id'])
        self.assertEqual(newer['maintenance']['workbook_calendar']['mapped_fields'],14)
        self.assertEqual(newer['sources'],self.bundle['sources'])
        self.assertNotEqual(newer['maintenance']['daily_model_profiles'],self.bundle['maintenance']['daily_model_profiles'])
        self.assertAlmostEqual(sum(newer['maintenance']['workbook_calendar']['daily_mcm_d'].values())/30,
            self.bundle['production']['diagnostics']['forecast_mcm_d'])

    def test_source_to_metric_and_conditional_recommendations(self):
        b=self.bundle;d=b['production']['diagnostics'];p=b['production']['recommended_package']
        self.assertEqual(b['sources']['production']['sha256'],'a943ea6012687e2bd6644f62e690e96b5f8e69fc1c76f5c3a9c101faa1108e89')
        self.assertEqual(b['sources']['flows']['sha256'],'48f320cd2cc5adf78537e2d1c311a76ba8d677d924cab9443a6ff4feacb2c707')
        self.assertEqual([r['actual_mcm_d'] for r in b['production']['daily_comparison']],[322.,325.])
        self.assertAlmostEqual(d['forecast_mcm_d'],337.87417330671866)
        calendar=b['maintenance']['workbook_calendar']
        self.assertEqual(calendar['mapped_fields'],16)
        self.assertAlmostEqual(sum(calendar['daily_mcm_d'].values())/30,d['forecast_mcm_d'])
        self.assertAlmostEqual(sum(calendar['daily_mcm_d'][r['date']] for r in b['production']['daily_comparison'])/2,322.8783399733853)
        releases={r['column']:sum(v for day,v in r['daily_net_mcm_d'].items() if day>'2026-11-02')/28-
            sum(v for day,v in r['daily_net_mcm_d'].items() if day<='2026-11-02')/2 for r in calendar['mapping']}
        self.assertAlmostEqual(releases['Q'],13.116964285714286)
        self.assertAlmostEqual(releases['AF'],3.25)
        self.assertAlmostEqual(releases['BX'],-.3)
        self.assertTrue(next(r for r in calendar['indirect_mapping'] if r['field']=='TROLL')['quantified'])
        realised=sum(r['actual_mcm_d']-calendar['daily_mcm_d'][r['date']] for r in b['production']['daily_comparison'])/30
        unknown=-b['maintenance']['selected_forecast']['new_unplanned']['central_remaining_mcm_d']*.5*28/30
        self.assertAlmostEqual(p['target_mcm_d'],d['actual_mtd_mcm_d']-d['forecast_mcm_d']+unknown)
        self.assertFalse(p['optional_balancing_withheld'])
        self.assertTrue(set(p['independent_forecasts'])<=set(p['allocations']))
        self.assertTrue(b['forecast_discrepancy_bridge']['excluded_known_risks'])
        self.assertGreater(p['independent_total_mcm_d'],0.)
        self.assertAlmostEqual(b['production']['conditional_forecast']['expected_month_end_mcm_d'],d['actual_mtd_mcm_d']+unknown)
        # The original diagnostic is frozen; a newer saved capacity capture may
        # legitimately complete triplets without establishing site gas throughput.
        frozen=json.loads((ROOT/'outputs/norway_review/norway-2026-11_2026-11-02_13-36.json').read_text(encoding='utf-8'))
        historical_final=json.loads((ROOT/'outputs/norway_review/screen-review_20261102-01/final-bundle.json').read_text(encoding='utf-8'))
        self.assertAlmostEqual(historical_final['production']['recommended_package']['target_mcm_d'],-.8992646261632444)
        self.assertEqual(frozen['maintenance']['site_impact']['matched_events'],5)
        site=b['maintenance']['site_impact']
        disclosed={e['event_id'] for e in b['maintenance']['events']['data']['events']}
        missing=set(site['missing_future_capacity_event_ids']+site['missing_elapsed_capacity_event_ids'])
        self.assertEqual(site['coverage_counts']['matched_events']+len(missing),len(disclosed))
        self.assertEqual(site['coverage_counts']['missing_future_event_triplets'],len(site['missing_future_capacity_event_ids']))
        self.assertEqual(site['coverage_counts']['missing_elapsed_event_triplets'],len(site['missing_elapsed_capacity_event_ids']))
        self.assertEqual(site['coverage_counts']['unresolved_site_throughput'],8)
        self.assertFalse(site['production_impact_quantified'])
        # Unverified site gas impact is unresolved, rather than a measured zero.
        self.assertIsNone(b['forecast_discrepancy_bridge']['known_incremental_production_change_mcm_d'])
        self.assertTrue(b['forecast_discrepancy_bridge']['excluded_known_risks'])
        self.assertAlmostEqual(site['schedule_diagnostic']['observed_unavailable_capacity_mcm_d'],27.85)
        self.assertAlmostEqual(site['schedule_diagnostic']['remaining_unavailable_capacity_mcm_d'],18.0517857142857)

    def test_new_controls_exact_signed_aggregate_and_scope(self):
        from norway import field_scenarios
        b=self.bundle;options=field_scenarios.catalogue(b['production']['candidates'])
        controls={col:o for col,o in options.items() if field_scenarios.executable(o)}
        self.assertEqual({col for col,o in controls.items() if o['excel_mapping']['verified']},{'L','CV','DF','EM','EZ','FU','GI','GK'})
        self.assertGreater(len(controls),8)
        self.assertIn('CO',controls);self.assertIn('DW',controls)
        for col in ('DF','GI'):
            o=controls[col];field=next(f for f in b['production']['field_registry'] if f['column']==col)
            self.assertAlmostEqual(field['sensitivity_mcm_d_per_unit'],1.)
            self.assertFalse(field['yellow'])
            value=field['cached_mcm_d']+.005
            sim=field_scenarios.simulate_choices(b,self.books,{col:{'include':True,'forecast':value}},options)
            self.assertAlmostEqual(sim['gassco_change_mcm_d'],.005)
        self.assertTrue(any(r['decision']['adjustment_ranges']['up'].get('investigative_endpoint_mcm_d') is not None
            and not r['decision']['adjustment_ranges']['executable_control_range'] for r in b['production']['field_reviews']))

    def test_named_fields_net_scenarios_and_reported_ranges(self):
        from norway import field_scenarios
        b=self.bundle;options=field_scenarios.catalogue(b['production']['candidates'])
        for col in ('CO','DW','CV','EM','EZ'):
            field=next(f for f in b['production']['field_registry'] if f['column']==col)
            self.assertTrue(field_scenarios.executable(options[col]))
            for delta in (-.03,.03):
                sim=field_scenarios.simulate_choices(b,self.books,{col:{'include':True,'forecast':field['cached_mcm_d']+delta}},options)
                self.assertAlmostEqual(sim['gassco_change_mcm_d'],delta)
                self.assertEqual(sim['changes'],[])
            comparable=field['case_review']['generated_evidence']['comparable_range']
            self.assertTrue(all(p['source_type']=='Reported actuals' for p in comparable['observations']))
        njord=next(r for r in b['production']['field_reviews'] if r['column']=='DW')
        vega=next(r for r in b['production']['field_reviews'] if r['column']=='EZ')
        self.assertFalse(njord['generated_evidence']['comparable_range']['normal_variability_comparable'])
        self.assertFalse(vega['generated_evidence']['comparable_range']['normal_variability_comparable'])
        self.assertFalse(any(c['id'].startswith('profile-deviation') for c in vega['decision']['cases']))

    def test_known_scenario_save_restore_keeps_dates_and_unrounded_volume(self):
        b=self.bundle
        with patch('norway.ui.st.session_state',{}):
            controls=ui.forecast_draft(b)
            controls.update(known_maintenance_change={**KnownMaintenanceTests().selection(2.,'2026-11-06'),'baseline':'observed_mtd'},maintenance_mode='override')
            saved=ui.maintenance_snapshot(b)
            expected=ui.production_outlook(b)
            controls['known_maintenance_change']=None
            proposal={'registration_id':b['registration_id'],'reporting_month':b['reporting_month'],
                'source_hashes':{k:v['sha256'] for k,v in b['sources'].items()},'maintenance_scenario':saved}
            ui.use_maintenance_draft(b,proposal)
            restored=ui.production_outlook(b)
            self.assertEqual(restored['remaining_difference_mcm_d'],expected['remaining_difference_mcm_d'])
            self.assertEqual(restored['known_event_daily_change_mcm_d'],expected['known_event_daily_change_mcm_d'])
            self.assertAlmostEqual(restored['known_incremental_remaining_rate_change_mcm_d'],50/28)
            self.assertAlmostEqual(restored['known_incremental_production_change_mcm_d'],50/30)
            self.assertEqual(saved['recommendation_context']['known_maintenance_selection']['start'],'2026-11-06')

    def test_immutable_october_51_and_current_50_flows(self):
        from norway import flows
        from norway.tests.reference import reference_opened
        with reference_opened() as (_,books): fixed=flows.benchmark(books['flows'])
        self.assertEqual(len(fixed),51);self.assertTrue(all(r['verified'] for r in fixed))
        current=flows.benchmark(self.books['flows']);self.assertEqual(len(current),50)
        self.assertTrue(all(r['verified'] for r in current))

if __name__=='__main__': unittest.main()

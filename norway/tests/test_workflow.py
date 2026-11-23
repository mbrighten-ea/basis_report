"""Synthetic end-to-end date reviews with frozen, explicitly synthetic sources.

Only flow destination arithmetic is stubbed (covered by the 51-row private
regression). Production, date detection, maintenance cache reads, risk estimation,
loss weighting, field candidates and joint scenario calculations are exercised.
"""
from report_outputs import temporary_directory
import calendar
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
import unittest
import uuid
from unittest.mock import patch

from norway import candidates, history, maintenance, reporting, review, sources, ui_session
from norway.tests.test_candidates import fixture
from norway.tests.test_maintenance_forecast import sample
from norway.workbooks import ROOT, cell


def books_fixture(month='2026-10', last=27):
    p,_,_,_=fixture(month,values=(6.,8.5))
    p['sheets'].update({sn:{} for sn in (*maintenance.SHEETS,'Gassco_raw')})
    def entry(v): return {'value':v,'formula':None,'type':None,'fill':{}}
    ps=p['sheets']['Production mcm_d']
    ps.update(D18=entry('Current month'),E18=entry(month+'-01T00:00:00'))
    days=calendar.monthrange(int(month[:4]),int(month[5:7]))[1]
    f={'sheets':{'Forecasts':{'A3':entry('Current month:'),'B3':entry(month+'-01'),
        'D100':entry(month+'-01'),'B100':entry(days),'E100':entry(14.5),'F100':entry(14.5*days/1000)},
        'Cover':{'A1':entry(month+'-01')},'Tracking':{}}}
    for day in range(1,last+1):
        row=30+day; raw={col:2.+day/100 for col in 'DEFGHIJK'}
        values={**raw,'C':sum(raw.values()),'M':sum(raw[c] for c in 'HIJ'),
                'N':sum(raw[c] for c in 'DE'),'O':sum(raw[c] for c in 'FG'),'P':raw['K'],'B':month+f'-{day:02}'}
        f['sheets']['Tracking'].update({f'{col}{row}':entry(v) for col,v in values.items()})
    ps['HP100']=entry(sum((2.+d/100)*8 for d in range(1,last+1))/last)
    for b in (p,f):
        for cs in b['sheets'].values():
            for c in cs.values(): c.setdefault('type',None)
    return {'production':p,'flows':f}


def seed(state, month, day):
    date=month+f'-{day:02}'; cutoff=date+'T23:59:59'
    points={d:float(day) for d in maintenance.calendar_dates(month)}
    record={'sid':maintenance.ORIGINAL,'points':points,'frequency':'daily','vintage_cutoff':cutoff,'retrieved_at':'2026-10-22T00:00:00+00:00'}
    for kind,data in (('daily',{'records':{maintenance.ORIGINAL.lower():record},'warnings':[]}),
                      ('monthly',{'records':{},'warnings':[]})):
        sources.cached_read(state,'operational',{'reader':maintenance.SCHEMA,'kind':kind,'month':month,'as_of_day':date},lambda:data)
    events=[{'asset':'Synthetic shared facility','event_id':'known','publication_at':month+'-14T00:00:00+00:00',
        'start':month+'-20','end_inclusive':month+'-27','classification':'planned','revision':1,
        'daily_unavailable_mcm_d':{month+'-21':2.}}]
    if day>=18:
        events.append({**events[0],'event_id':'newly disclosed','classification':'unplanned','publication_at':month+'-18T12:00:00+00:00'})
    data={'events':events,'warnings':[],'metadata_vintage_verified':False,'cutoff':cutoff}
    sources.cached_read(state,'operational',{'reader':maintenance.SCHEMA,'kind':'events','month':month,'cutoff':cutoff},lambda:data)


def synthetic_history(state, month, as_of, remaining, force=False):
    # Source-adapter fixture, not asserted historical observations.
    value=4. if int(as_of[-2:])<18 else 2.
    samples=[{**sample(y,int(month[5:7]),value,value,remaining),
        'classification':{'supported':True,'new_event_count':1,'exposed_days':2}}
        for y in range(int(month[:4])-3,int(month[:4]))]
    samples.append({**sample(int(month[:4]),int(month[5:7]),9999.,9999.,remaining),
                    'classification':{'supported':True,'new_event_count':1,'exposed_days':2}})
    return {'samples':samples,'missing':[],'fixture':'Explicit synthetic history; current-month outcome must be excluded'}


class WorkflowTests(unittest.TestCase):
    def test_blank_derived_subtotals_preserve_complete_raw_day_and_mtd(self):
        books = books_fixture(last=29)
        cells = books['flows']['sheets']['Tracking']
        for col in ('M','N','O','P'):
            cells[col+'59']['value'] = None
        daily = review.daily_observations(books['flows'],'2026-10','2026-10-29')
        self.assertEqual(len(daily),29)
        self.assertEqual(daily[-1]['DK_PL'],cells['K59']['value'])
        context = reporting.discover(books)
        self.assertEqual(context['latest_complete_actual_date'],'2026-10-29')
        self.assertTrue(context['production_mtd_matches_tracking'])
        self.assertEqual(len(review.daily_observations(books['flows'],'2026-10','2026-10-28')),28)
        cells['K59']['value'] = None
        self.assertEqual(reporting.discover(books)['latest_complete_actual_date'],'2026-10-28')

    def test_complete_raw_day_still_requires_consistent_cached_subtotals_and_total(self):
        books = books_fixture(last=29)
        cells = books['flows']['sheets']['Tracking']
        cells['P59']['value'] += .1
        with self.assertRaisesRegex(ValueError,'Daily aggregate cache mismatch'):
            reporting.discover(books)
        cells['P59']['value'] = None
        cells['C59']['value'] += .1
        with self.assertRaisesRegex(ValueError,'Daily raw total mismatch'):
            reporting.discover(books)

    def test_current_snapshot_references_respect_observation_publication_cutoffs(self):
        f=fixture(day=15)
        before=deepcopy(f[0])
        result=candidates.generate(f[0],100,f[2],f[1],f[3])
        record=f[1][0]['case_review']
        self.assertTrue(record['generated_evidence']['operating']['references'])
        self.assertEqual(f[0],before)
        # A revised source published after the historical origin cannot become
        # an origin observation, even if present in today's workbook cache.
        for key in f[0]['observation_publications']: f[0]['observation_publications'][key]='2026-10-16'
        candidates.generate(f[0],100,f[2],f[1],f[3])
        self.assertFalse(f[1][0]['case_review']['generated_evidence']['source']['history'])

    def test_detect_dates_conflicts_incomplete_tail_and_override_reset(self):
        books=books_fixture()
        detected=reporting.discover(books)
        self.assertEqual(detected['reporting_month'],'2026-10')
        self.assertEqual(detected['latest_complete_actual_date'],'2026-10-27')
        self.assertTrue(detected['production_mtd_matches_tracking'])
        books['flows']['sheets']['Tracking']['K57']['value']=None
        self.assertEqual(reporting.discover(books)['latest_complete_actual_date'],'2026-10-26')
        self.assertEqual(reporting.select(books,as_of='2026-10-15')[2]['manual_override'],True)
        self.assertFalse(reporting.select(books)[2]['manual_override'])
        for date in ('2026-10-27','2026-11-01'):
            with self.assertRaises(ValueError): reporting.select(books,as_of=date)
        books['flows']['sheets']['Cover']['A1']['value']='2026-11-01'
        with self.assertRaisesRegex(ValueError,'disagree'): reporting.discover(books)

    def test_offline_cache_replays_exact_cutoff_without_network_or_writes(self):
        with temporary_directory('norway') as tmp:
            identity={'reader':'synthetic','cutoff':'2026-10-15'}
            written=sources.cached_read(tmp,'operational',identity,lambda:{'value':3})
            with sources.read_policy(False),patch('norway.sources.connection',side_effect=AssertionError('No network')):
                value=sources.cached_read(tmp,'operational',identity,lambda:self.fail('Offline loader invoked'),force=True)
                missing=sources.cached_read(tmp,'operational',{**identity,'cutoff':'2026-10-19'},lambda:self.fail('Missing history invented'))
            self.assertEqual(value['data'],written['data']); self.assertTrue(value['frozen_replay'])
            self.assertFalse(missing['available']); self.assertIsNone(missing['data'])
            self.assertEqual(len(list(Path(tmp).rglob('source_cache/**/*.json'))),1)

    def test_month_end_year_transition_defaults_and_saved_context(self):
        for month in ('2025-12','2026-01','2026-07','2026-10'):
            books=books_fixture(month,last=31)
            self.assertEqual(reporting.select(books)[:2],(month,month+'-31'))
        self.assertEqual(reporting.DEFAULT_PRODUCTION.name,'Norwegian production model.xlsx')
        self.assertEqual(reporting.DEFAULT_FLOWS.name,'Norwegian flows model.xlsx')
        bundle={'run_id':'run','reporting_month':'2026-10','requested_as_of':'2026-10-15','data_as_of':'2026-10-15',
            'registration_id':'snapshot','sources':{'production':{'sha256':'p'},'flows':{'sha256':'f'}}}
        with patch('norway.history.propose',return_value='proposal') as save:
            ui_session.save_scenario('state',bundle,{'kind':'production','changes':[]},'Synthetic draft')
        payload=save.call_args.args[2]
        self.assertEqual(payload['requested_as_of'],'2026-10-15')
        self.assertEqual(payload['registration_id'],'snapshot')
        self.assertFalse(payload['applied']); self.assertFalse(payload['published'])

    def test_incompatible_workbook_errors_do_not_replace_active_review(self):
        from zipfile import BadZipFile
        with patch('norway.ui_session.ingest',side_effect=BadZipFile('Invalid OOXML')),\
             patch('norway.ui_session.calculate') as calculate:
            with self.assertRaisesRegex(ValueError,'Incompatible workbook file'):
                ui_session.register_inputs('state',Path('bad.xlsx'),Path('flows.xlsx'))
            calculate.assert_not_called()

    def test_exact_review_reuse_invalidates_on_source_date_and_method_version(self):
        with temporary_directory('norway') as tmp:
            code={'files_sha256':{'norway/maintenance_forecast.py':'synthetic-method-v1'}}
            def analyse(state,month,as_of,registration,**kwargs):
                return {'run_id':str(uuid.uuid4()),'reporting_month':month,'requested_as_of':as_of,
                    'registration_id':registration,'workflow_version':reporting.VERSION,'code_version':deepcopy(code)}
            with patch('norway.review.code_version',side_effect=lambda:deepcopy(code)),\
                 patch('norway.review.analyse',side_effect=analyse) as calculate:
                a=ui_session.calculate(tmp,'2026-10','2026-10-15','snapshot')
                self.assertEqual(a,ui_session.calculate(tmp,'2026-10','2026-10-15','snapshot'))
                self.assertEqual(calculate.call_count,1)
                history.save_run(tmp,{**a,'run_id':'derived-export','source_run_id':a['run_id']})
                self.assertEqual(a,ui_session.calculate(tmp,'2026-10','2026-10-15','snapshot'))
                sources.cached_read(tmp,'historical',{'fixture':'new-frozen-capture'},lambda:{'value':1})
                changed=ui_session.calculate(tmp,'2026-10','2026-10-15','snapshot')
                self.assertNotEqual(a['run_id'],changed['run_id'])
                code['files_sha256']['norway/maintenance_forecast.py']='synthetic-method-v2'
                ui_session.calculate(tmp,'2026-10','2026-10-15','snapshot')
                ui_session.calculate(tmp,'2026-10','2026-10-19','snapshot')
                self.assertEqual(calculate.call_count,4)


    def test_dated_session_drafts_do_not_transfer_and_return_reproduces_edits(self):
        from streamlit.testing.v1 import AppTest
        app=AppTest.from_string('''
import streamlit as st
from norway import ui
from norway.dashboard import activate_scope
day=st.selectbox('Review day',['15','19'])
bundle={'registration_id':'synthetic','reporting_month':'2026-10','requested_as_of':'2026-10-'+day,
    'flows':{'baseline':{'controls':{'AA':0.},'total_supply':10.}}}
activate_scope(bundle)
model=ui.draft(bundle)
model.setdefault('synthetic_value',0.)
ui.number('Scenario value',model,'synthetic_value','_field_synthetic',step=1.)
''').run()
        app.number_input[0].set_value(3.).run()
        app.selectbox[0].select('19').run()
        self.assertEqual(app.number_input[0].value,0.)
        app.number_input[0].set_value(7.).run()
        app.selectbox[0].select('15').run()
        self.assertEqual(app.number_input[0].value,3.)
        self.assertFalse(app.exception)

    def test_entire_date_dependent_chain_and_return_to_prior_date(self):
        for month in ('2026-01','2026-07','2026-10','2025-12'):
            with self.subTest(month=month),temporary_directory('norway') as tmp:
                books=books_fixture(month)
                record={'id':'a'*64,'registered_at':'2020-01-01T00:00:00+00:00',
                    'sources':{r:{'sha256':('b' if r=='production' else 'c')*64,'registered_at':'2020-01-01T00:00:00+00:00',
                        'name':'Synthetic '+r+'.xlsx'} for r in books},'original_file_status':{r:'unchanged since registration' for r in books}}
                @contextmanager
                def opened(*args,**kwargs): yield record,books
                for day in (15,19): seed(tmp,month,day)
                def flow(*args,**kwargs):
                    return {'controls':{'I':0.,'S':0.,'AA':0.,'AG':0.},'outputs':{'UK':0.,'FR_BE':0.,'NL_DE':0.,'DK_PL':0.},'total_supply':14.5}
                with patch('norway.review.opened',opened),patch('norway.flows.benchmark',return_value={}),\
                     patch('norway.flows.validate_row',return_value={}),patch('norway.flows.simulate',side_effect=flow),\
                     patch('norway.maintenance.historical_forecast_data',side_effect=synthetic_history) as historical,\
                     patch('norway.sources.connection',side_effect=AssertionError('No date-triggered network')):
                    a=review.analyse(tmp,month,month+'-15')
                    b=review.analyse(tmp,month,month+'-19')
                    again=review.analyse(tmp,month,month+'-15')
                self.assertEqual(a['production'],again['production'])
                da,db=(x['production']['diagnostics'] for x in (a,b))
                self.assertEqual((da['observed_days'],db['observed_days']),(15,19))
                self.assertNotEqual(da['actual_mtd_mcm_d'],db['actual_mtd_mcm_d'])
                self.assertEqual(da['remaining_days']-db['remaining_days'],4)
                ma,mb=a['maintenance'],b['maintenance']
                self.assertEqual(len(ma['events']['data']['events']),1)
                self.assertEqual(len(mb['events']['data']['events']),2)
                self.assertEqual(ma['remaining_scheduled_mean_mcm_d'],15.)
                self.assertEqual(mb['remaining_scheduled_mean_mcm_d'],19.)
                self.assertEqual(ma['selected_forecast']['new_unplanned']['central_remaining_mcm_d'],4.)
                self.assertEqual(mb['selected_forecast']['new_unplanned']['central_remaining_mcm_d'],2.)
                for x,rate,day in ((a,4.,15),(b,2.,19)):
                    d=x['production']['diagnostics']; outlook=x['production']['conditional_forecast']
                    self.assertAlmostEqual(outlook['incremental_unplanned_full_month_loss_mcm_d'],.5*rate*d['remaining_days']/d['days_in_month'])
                    self.assertTrue(all(s['outcome_cutoff']<month+f'-{day:02}T23:59:59' for s in x['maintenance']['selected_forecast']['new_unplanned']['samples']))
                    from norway import field_scenarios
                    package=field_scenarios.recommended_package(x,books,outlook)
                    self.assertEqual(package['target_mcm_d'],outlook['difference_from_workbook_mcm_d'])
                    if package['target_mcm_d'] is None:self.assertIsNone(package['remaining_mcm_d'])
                    else:self.assertAlmostEqual(package['remaining_mcm_d'],package['target_mcm_d']-package['recommended_total_mcm_d'])
                    summary=x['production']['candidate_coverage']
                    compact=review.compact_bundle(x)
                    self.assertEqual(compact['requested_as_of'],month+f'-{day:02}')
                    self.assertEqual(compact['production']['candidate_coverage'],summary)
                self.assertNotEqual(a['production']['field_method']['maintenance_identity'],b['production']['field_method']['maintenance_identity'])
                self.assertEqual([call.args[2] for call in historical.call_args_list],[month+'-15',month+'-19',month+'-15'])


if __name__=='__main__': unittest.main()

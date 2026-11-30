"""Cache boundaries must save work without hiding content changes or changing values."""
import os
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from norway import candidates, performance, production_page, profiles, sources, ui, ui_session
from norway.tests.test_candidates import fixture as field_fixture
from norway.tests import test_workbook_refresh as workbook_tests
from norway.workbooks import ROOT, opened, read_parsed


class PerformanceTests(unittest.TestCase):
    setUp = workbook_tests.WorkbookRefreshTests.setUp
    write = workbook_tests.WorkbookRefreshTests.write
    load = workbook_tests.WorkbookRefreshTests.load
    def test_current_field_evidence_does_not_deserialize_a_second_bundle(self):
        from copy import deepcopy
        from norway import field_scenarios
        bundle,_,_=self.load()
        with opened(self.state,bundle['registration_id']) as (_,books):
            active=field_scenarios.method_bundle(bundle,books)
            before=deepcopy(active)
            with patch('norway.field_scenarios._method_bundle',side_effect=AssertionError('Unnecessary deserialization')):
                self.assertIs(field_scenarios.method_bundle(active,books),active)
            self.assertEqual(active,before)
            revised={**active,'field_actuals':{'data':{'sources':{'updated':{'points_bcm':{'2026-09':1.}}}}}}
            with patch('norway.field_scenarios._method_bundle',return_value=revised) as rebuild:
                self.assertIs(field_scenarios.method_bundle(revised,books),revised)
                rebuild.assert_called_once()

    def test_ordinary_rerun_avoids_hashes_parsing_registration_and_network(self):
        with patch('norway.workbooks.DEFAULT_STATE',self.state),\
             patch('norway.maintenance_loading.load',side_effect=lambda state,bundle,**kw:bundle):
            app=AppTest.from_file(str(ROOT/'norway/dashboard.py')).run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            original=app.session_state['review_bundle']['registration_id']
            with patch('norway.workbooks.digest',side_effect=AssertionError('Warm hash')),\
                 patch('norway.ui_session.digest',side_effect=AssertionError('Warm source hash')),\
                 patch('norway.workbooks.parse',side_effect=AssertionError('Warm parse')),\
                 patch('norway.ui_session.ingest',side_effect=AssertionError('Warm registration')),\
                 patch('norway.sources.connection',side_effect=AssertionError('Warm request')) as requests:
                app.run(timeout=60)
                requests.assert_not_called()
            self.assertFalse(app.exception,list(app.exception))
            self.assertEqual(app.session_state['review_bundle']['registration_id'],original)

    def test_identical_metadata_checked_on_navigation_explicit_refresh_and_new_session(self):
        metadata=ui_session.workbook_metadata()
        with patch('norway.workbooks.DEFAULT_STATE',self.state),\
             patch('norway.ui_session.workbook_metadata',return_value=metadata),\
             patch('norway.maintenance_loading.load',side_effect=lambda state,bundle,**kw:bundle):
            app=AppTest.from_file(str(ROOT/'norway/dashboard.py')).run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            original=app.session_state['review_bundle']['registration_id']
            stat=self.paths['production'].stat()
            self.books=workbook_tests.fixture(field=7.)
            self.write(('production',))
            os.utime(self.paths['production'],ns=(stat.st_atime_ns,stat.st_mtime_ns))
            self.assertEqual(self.paths['production'].stat().st_size,stat.st_size)
            app.run(timeout=60)  # No background monitoring during an ordinary interaction.
            self.assertEqual(app.session_state['review_bundle']['registration_id'],original)
            app.switch_page('reviews_page.py').run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            self.assertEqual(app.session_state['review_bundle']['registration_id'],original)
            self.assertTrue(any('remains pinned' in x.value for x in app.warning))
            next(b for b in app.button if b.label=='Settings').click().run(timeout=60)
            next(b for b in app.button if b.label=='Reload forecast').click().run(timeout=60)
            refreshed=app.session_state['review_bundle']
            self.assertNotEqual(refreshed['registration_id'],original)
            self.assertEqual(refreshed['production']['diagnostics']['forecast_mcm_d'],15.5)
            self.books=workbook_tests.fixture(field=7.,uk=6.)
            self.write(('flows',))
            next(b for b in app.button if b.label=='Settings').click().run(timeout=60)
            next(b for b in app.button if b.label=='Reload forecast').click().run(timeout=60)
            self.assertFalse(app.exception,list(app.exception))
            self.assertNotEqual(app.session_state['review_bundle']['flows']['baseline']['outputs'],refreshed['flows']['baseline']['outputs'])
            self.books=workbook_tests.fixture(field=8.,last=22,uk=6.)
            self.write()
            reloaded=AppTest.from_file(str(ROOT/'norway/dashboard.py')).run(timeout=60)
            self.assertFalse(reloaded.exception,list(reloaded.exception))
            self.assertEqual(reloaded.session_state['review_bundle']['production']['diagnostics']['forecast_mcm_d'],15.5)
            next(b for b in reloaded.button if b.label=='Settings').click().run(timeout=60)
            next(b for b in reloaded.button if b.label=='Reload forecast').click().run(timeout=60)
            self.assertEqual(reloaded.session_state['review_bundle']['production']['diagnostics']['forecast_mcm_d'],16.5)
            self.assertEqual(reloaded.session_state['review_bundle']['requested_as_of'],'2026-10-22')

    def test_cached_simulation_keys_include_workbooks_dates_run_and_values(self):
        production_page.field_simulation.clear()
        f=field_fixture(values=(6.,))
        def simulate(reg='source-a',day='19',run='run-a',value=.1,book=None):
            return production_page.field_simulation(reg,'2026-10','2026-10-'+day,run,
                (('Production mcm_d!J100',value),),book or f[0],100,f[1],[])
        with patch('norway.candidates.simulate',wraps=candidates.simulate) as calculate:
            first=simulate(); self.assertEqual(first,simulate()); self.assertEqual(calculate.call_count,1)
            first['changes'].clear()
            self.assertTrue(simulate()['changes'],'Cached results must not share mutable scenario state')
            self.assertNotEqual(simulate(value=.2)['gassco_mcm_d'],simulate()['gassco_mcm_d'])
            simulate(day='15'); simulate(run='run-b')
            changed=field_fixture(values=(7.,))
            fresh=production_page.field_simulation('source-b','2026-10','2026-10-19','run-a',
                (('Production mcm_d!J100',.1),),changed[0],100,changed[1],[])
            self.assertNotEqual(fresh['gassco_mcm_d'],simulate()['gassco_mcm_d'])
            self.assertEqual(calculate.call_count,5)

    def test_maintenance_cache_reuses_only_compatible_immutable_runs(self):
        bundle,hashes,_=self.load()
        ui.maintenance_assessment.clear()
        with patch('norway.maintenance_forecast.assessment',wraps=ui.maintenance_forecast.assessment) as calculate:
            first=ui.assessed_maintenance(bundle)
            self.assertEqual(first,ui.assessed_maintenance(bundle)); self.assertEqual(calculate.call_count,1)
            ui.assessed_maintenance(bundle,'Median','Same season')
            dated=ui_session.change_period(self.state,bundle,'2026-10','2026-10-15')
            before=calculate.call_count
            ui.assessed_maintenance(dated)
            self.assertEqual(calculate.call_count,before+1)
            self.books=workbook_tests.fixture(field=7.); self.write(('production',))
            updated,_,_=self.load(bundle,hashes)
            before=calculate.call_count
            ui.assessed_maintenance(updated)
            self.assertEqual(calculate.call_count,before+1)

    def test_parsed_cache_isolated_and_invalidated_by_replaced_json(self):
        path=self.state.parent/'parsed.json'
        path.write_text('{"value":1}',encoding='utf-8')
        first=read_parsed(path); first['value']=999
        self.assertEqual(read_parsed(path),{'value':1})
        path.write_text('{"value":22}',encoding='utf-8')
        self.assertEqual(read_parsed(path),{'value':22})

    def test_history_index_and_source_request_timing_preserve_results_and_ttl(self):
        f=field_fixture(values=(6.,8.5))
        index=profiles.monthly_source_index(f[0])
        for field in f[1]:
            self.assertEqual(profiles.inspect(f[0],100,field,'2026-10-19'),
                profiles.inspect(f[0],100,field,'2026-10-19',source_index=index))
        identity={'test':'independent-response-cache'}
        with performance.capture() as events:
            first=sources.cached_read(self.state,'operational',identity,lambda:{'result':3})
            second=sources.cached_read(self.state,'operational',identity,lambda:self.fail('Duplicate request'))
        self.assertEqual(first,second)
        self.assertEqual(sum(e['operation']=='shooju.request.operational' for e in events),1)

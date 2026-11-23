"""Missing maintenance loads once per review context; failures never become zero."""
from contextlib import contextmanager
import unittest
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

from norway import maintenance_loading as loading, sources


def bundle(day='19', ready=False):
    return {'registration_id':'snapshot','reporting_month':'2026-10','requested_as_of':'2026-10-'+day,
        'validation':{'production_row':42},'production':{'diagnostics':{'remaining_days':31-int(day)}},
        'maintenance':{'remaining_scheduled_mean_mcm_d':20. if ready else None,
            'selected_forecast':{'new_unplanned':{'supported':ready}},'events':{'available':ready},
            'site_impact':{'source_available':ready}}}


class MaintenanceLoadingTests(unittest.TestCase):
    def test_missing_context_loads_once_including_after_failure(self):
        attempts=set()
        b=bundle()
        loader=Mock(return_value=b)
        for _ in range(4): self.assertIs(loading.ensure('state',b,attempts,loader=loader),b)
        loader.assert_called_once_with('state',b,force=False)
        loading.ensure('state',b,attempts,retry=True,loader=loader)
        self.assertEqual(loader.call_count,2)
        self.assertTrue(loader.call_args.kwargs['force'])
        other=bundle('15')
        loading.ensure('state',other,attempts,loader=loader)
        self.assertEqual(loader.call_count,3)
        loading.ensure('state',b,attempts,loader=loader)
        self.assertEqual(loader.call_count,3,'Returning to an attempted date is not a refresh loop')
        bad=Mock(side_effect=OSError('Source unavailable'))
        attempts=set()
        with self.assertRaises(OSError): loading.ensure('state',b,attempts,loader=bad)
        loading.ensure('state',b,attempts,loader=bad)
        bad.assert_called_once()

    def test_complete_or_month_end_reviews_never_query(self):
        loader=Mock(side_effect=AssertionError('No request needed'))
        for b in (bundle(ready=True),bundle('31')):
            self.assertEqual(loading.missing(b),[])
            loading.ensure('state',b,set(),loader=loader)
        loader.assert_not_called()

    def test_load_only_maintenance_at_exact_cutoff_then_recompute_offline(self):
        b=bundle('15')
        @contextmanager
        def opened(*args): yield {},{'production':'immutable book'}
        def analyse(*args,**kwargs):
            self.assertTrue(sources.network_allowed())
            return {'events':{'data':{'events':[]}}}
        def recompute(*args,**kwargs):
            self.assertFalse(sources.network_allowed())
            return bundle('15',True)
        with sources.read_policy(False),patch('norway.maintenance_loading.opened',opened),\
             patch('norway.maintenance.analyse',side_effect=analyse) as operational,\
             patch('norway.maintenance.historical_forecast_data') as historical,\
             patch('norway.ui_session.calculate',side_effect=recompute) as calculation,\
             patch('norway.sources.forward_prices',side_effect=AssertionError('No price refresh')),\
             patch('norway.workbooks.ingest',side_effect=AssertionError('No source adoption')):
            result=loading.load('state',b,force=True)
        operational.assert_called_once_with('state','immutable book',42,'2026-10','2026-10-15',live=True,force=True)
        historical.assert_called_once_with('state','2026-10','2026-10-15',16,force=False)
        calculation.assert_called_once_with('state','2026-10','2026-10-15','snapshot')
        self.assertFalse(loading.missing(result))

    def test_missing_elapsed_point_does_not_discard_complete_future_schedule(self):
        from norway import maintenance
        from norway.tests.test_workflow import books_fixture
        book=books_fixture()['production']
        points={f'2026-10-{day:02}':5. for day in range(2,32)}
        def cached(state,category,identity,loader,force=False):
            if identity.get('kind')=='daily':
                return {'available':True,'data':{'records':{maintenance.ORIGINAL.lower():{
                    'sid':maintenance.ORIGINAL,'points':points,'frequency':'daily'}},'warnings':[]}}
            return {'available':False,'data':None,'reason':'Synthetic missing source'}
        with patch('norway.sources.cached_read',side_effect=cached),\
             patch('norway.maintenance.events',return_value={'available':False,'data':None}),\
             patch('norway.maintenance.historical_additions',return_value={'samples':[],'summary_supported':False}):
            evidence=maintenance.analyse('state',book,100,'2026-10','2026-10-19',True)
        self.assertIsNone(evidence['scheduled_month_mean_mcm_d'])
        self.assertFalse(evidence['saved_operational_data_available'])
        self.assertTrue(evidence['known_future_schedule_complete'])
        self.assertEqual(evidence['remaining_scheduled_mean_mcm_d'],5.)
        points.pop('2026-10-25')
        with patch('norway.sources.cached_read',side_effect=cached),\
             patch('norway.maintenance.events',return_value={'available':False,'data':None}),\
             patch('norway.maintenance.historical_additions',return_value={'samples':[],'summary_supported':False}):
            evidence=maintenance.analyse('state',book,100,'2026-10','2026-10-19',True)
        self.assertIsNone(evidence['remaining_scheduled_mean_mcm_d'],'Missing future day cannot be filled with zero')

    def test_missing_forecast_is_visible_and_retry_is_explicit_in_ui(self):
        app=AppTest.from_string('''
import streamlit as st
from norway import maintenance_loading as loading
from norway.tests.test_maintenance_loading import bundle
b=st.session_state.setdefault('bundle',bundle())
attempts=st.session_state.setdefault('attempts',set())
def loader(state,bundle,force=False):
    st.session_state['calls']=st.session_state.get('calls',0)+1
    return bundle
loading.ensure('state',b,attempts,loader=loader)
if loading.missing(b):
    st.warning('Maintenance outlook incomplete; missing evidence is not zero maintenance.')
    if st.button('Retry maintenance forecast'):
        loading.ensure('state',b,attempts,retry=True,loader=loader)
st.button('Navigate')
''').run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state['calls'],1)
        next(x for x in app.button if x.label=='Navigate').click().run()
        self.assertEqual(app.session_state['calls'],1)
        self.assertTrue(app.warning)
        next(x for x in app.button if x.label=='Retry maintenance forecast').click().run()
        self.assertEqual(app.session_state['calls'],2)


if __name__=='__main__': unittest.main()

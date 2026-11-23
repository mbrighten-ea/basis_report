"""Profiles expose existing deterministic evidence without granting execution rights."""
import json
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from norway import candidates, field_evidence, field_scenarios, production_page, profiles, ui
from norway.tests.test_candidates import fixture, maintenance_fixture


class FieldProfileTests(unittest.TestCase):
    def test_profile_values_ranges_and_maintenance_for_multiple_constructions(self):
        for f in (fixture(values=(6.,)),fixture(values=(8.9,)),maintenance_fixture()):
            candidates.generate(f[0],100,f[2],f[1],f[3])
            field=f[1][0]
            chart=field_evidence.monthly_chart(field,'2026-10',field['case_review'],6.1)
            traces={t.name:t for t in chart.data}
            self.assertIn('Workbook forecast',traces)
            self.assertIn('Reported actuals',traces)
            self.assertIn('Selected adjusted forecast',traces)
            self.assertEqual(chart.layout.yaxis.title.text,'mcm/d')


    def test_empty_history_and_single_forecast_still_show_suggestion(self):
        self.assertEqual(len(ui.field_chart([],'2026-10',None).data),0)
        chart=ui.field_chart([{'month':'2026-10','cached_mcm_d':6.,'modelled_mcm_d':6.}], '2026-10',7.75)
        self.assertEqual(next(t for t in chart.data if t.name=='Selected assumption').y[0],7.75)
        self.assertFalse(any('daily' in t.name.lower() for t in chart.data))

    def test_inspect_callbacks_from_both_tables_are_independent_of_scenario(self):
        for key in ('_candidate_inspect_recommended','_candidate_inspect_additional','_candidate_inspect_investigation'):
            model={'field_choices':{'J':{'include':True,'forecast':7.123456789}}}
            state={key:{'row':1,'label':'Inspect'},'scenario_drafts':{'scope':model}}
            with patch.object(production_page.st,'session_state',state),patch.object(production_page.st,'switch_page') as navigate:
                production_page.inspect_field(key,['J','K'])
            self.assertEqual(state['_inspect_field'],'K')
            self.assertEqual(state['inspection_column'],'K')
            self.assertEqual(model['field_choices']['J'],{'include':True,'forecast':7.123456789})
            navigate.assert_called_once_with(str(ui.ROOT/'norway/fields_page.py'))

    def test_selected_field_chart_replaces_prior_data_and_never_adds_an_editor(self):
        app=AppTest.from_string("""
import streamlit as st
from norway import candidates,field_evidence,field_scenarios,ui
from norway.tests.test_candidates import fixture
f=fixture(values=(6.,7.))
f[1][1].pop('sensitivity_mcm_d_per_unit',None)
f[1][1]['eligible_for_sensitivity']=False
f[0]['sheets']['Production mcm_d']['K100']['fill']={}
options=field_scenarios.catalogue(candidates.generate(f[0],100,f[2],f[1],f[3],{'difference_from_workbook_mcm_d':4.}))
column=st.selectbox('Field',list(options))
e=options[column]['field_evaluations'][0]
field=next(field for field in f[1] if field['column']==column)
ui.plot(field_evidence.monthly_chart(field,'2026-10',e),'Selected field profile')
st.caption('Eligible for simulation' if field_scenarios.executable(options[column]) else 'Investigation only')
""").run(timeout=30)
        self.assertFalse(app.exception)
        app.selectbox[0].select('K').run()
        self.assertTrue(any(c.value=='Eligible for simulation' for c in app.caption))
        self.assertEqual(len(app.get('plotly_chart')),1)
        chart=json.loads(app.get('plotly_chart')[0].proto.spec)
        trace=next(t for t in chart['data'] if t['name']=='Workbook forecast')
        self.assertEqual(trace['y'][next(i for i,m in enumerate(trace['x']) if str(m)[:7]=='2026-10')],7.)
        app.selectbox[0].select('J').run()
        self.assertTrue(any(c.value=='Eligible for simulation' for c in app.caption))
        self.assertEqual(len(app.get('plotly_chart')),1)
        chart=json.loads(app.get('plotly_chart')[0].proto.spec)
        trace=next(t for t in chart['data'] if t['name']=='Workbook forecast')
        self.assertEqual(trace['y'][next(i for i,m in enumerate(trace['x']) if str(m)[:7]=='2026-10')],6.)
        self.assertEqual(len(app.number_input),0)
        self.assertEqual(len(app.button),0)
        self.assertFalse(app.exception)


if __name__=='__main__': unittest.main()

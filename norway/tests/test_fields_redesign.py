"""Fields presentation preserves the authoritative signed simulation and evidence."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from norway import field_evidence, ui
from norway.tests import test_workbook_refresh as workbook_tests
from norway.tests.test_recovery_ranges import recovery_example, with_controls
from norway.workbooks import ROOT


@pytest.mark.parametrize('change',[-.123456789,0.,.123456789])
def test_scenario_lines_change_only_review_month_and_rejoin_workbook(change):
    example=recovery_example(); field=example[0]; record,_=with_controls(example)
    before=deepcopy((field,record))
    current=field['cached_mcm_d']
    fig=field_evidence.monthly_chart(field,'2026-10',record,current+change,package_value=current+change)
    traces={t.name:t for t in fig.data}
    workbook=traces['Workbook forecast']
    assert list(workbook.y)==[10.,9.9]
    assert workbook.line.color==ui.BLUE
    assert traces['Reported actuals'].line.color==ui.NAVY
    assert traces['Estimated actuals'].line.color==ui.PURPLE
    if change:
        for name,color in [('Selected adjusted forecast',ui.RED),('Suggested scenario · optional balancing',ui.GREEN)]:
            trace=traces[name]
            assert trace.mode=='lines+markers' and trace.line.color==color
            assert list(trace.x)==list(workbook.x)
            assert list(trace.y)==[current+change,9.9]
            assert 'Review month only' in trace.customdata[0]
            assert 'unchanged' in trace.customdata[1]
        assert traces['Selected adjusted forecast'].line.dash!=traces['Suggested scenario · optional balancing'].line.dash
    else:
        assert 'Selected adjusted forecast' not in traces
        assert 'Selected adjustment +0' in workbook.customdata[0]
    assert (field,record)==before


def test_missing_history_and_unsupported_suggestion_do_not_invent_observations():
    example=recovery_example(); field=example[0]; record,_=with_controls(example)
    field['profile_diagnostics']={'history':[]}
    record['generated_evidence']['source'].update(history=[],estimated_history=[])
    record['decision']['suggested_forecast_mcm_d']=None
    fig=field_evidence.monthly_chart(field,'2026-10',record)
    assert not any(t.name in ('Reported actuals','Estimated actuals','Selected adjusted forecast') or t.name.startswith('Suggested scenario') for t in fig.data)
    assert list(next(t for t in fig.data if t.name=='Workbook forecast').y)==[10.]
    # A selected sparse one-month scenario is a rate segment within that month.
    active=next(t for t in field_evidence.monthly_chart(field,'2026-10',record,9.).data if t.name=='Selected adjusted forecast')
    assert list(active.y)==[9.,9.]
    assert active.x[0]==pd.Timestamp('2026-10-01')
    assert active.x[-1]==pd.Timestamp('2026-10-31')


def unsupported_editor(field):
    from norway.fields_page import adjustment_editor
    adjustment_editor(field,{},None,None,{}, {})


def test_unsupported_field_retains_evidence_without_an_executable_editor():
    example=recovery_example(); field=example[0]; record,_=with_controls(example)
    record['decision']['suggested_forecast_mcm_d']=None
    field['case_review']=record
    app=AppTest.from_function(unsupported_editor,args=(field,)).run()
    assert not app.exception,list(app.exception)
    assert not app.number_input and not app.button
    assert any('Workbook forecast' in c.value for c in app.caption)
    assert not any('Independent recommendation' in c.value for c in app.caption)
    assert any('Discovery only' in c.value for c in app.caption)


class FieldsEditorTests(unittest.TestCase):
    setUp=workbook_tests.WorkbookRefreshTests.setUp
    write=workbook_tests.WorkbookRefreshTests.write
    load=workbook_tests.WorkbookRefreshTests.load

    def test_preview_apply_signed_values_alternative_navigation_and_reset(self):
        with patch('norway.workbooks.DEFAULT_STATE',self.state), \
             patch('norway.maintenance_loading.load',side_effect=lambda state,bundle,**kw:bundle):
            bundle,hashes,_=self.load()
            bundle['sources']['production']['registered_at']='2026-10-01T00:00:00+00:00'
            app=AppTest.from_file(str(ROOT/'norway/dashboard.py'),default_timeout=60)
            app.session_state['review_bundle']=bundle
            app.session_state['verified_workbook_hashes']=hashes
            app.run()
            scope=app.session_state['active_draft_scope']
            model=app.session_state['scenario_drafts'][scope]
            app.switch_page('fields_page.py').run()
            next(w for w in app.selectbox if w.label=='Field').select('J').run()
            assert not app.exception,list(app.exception)
            assert len(app.get('plotly_chart'))==2  # Main chart and retained technical chart.
            base=6.
            for change in (.123456789,-.2,0.):
                before=deepcopy(model['simulation'])
                selected=deepcopy(model['active_fields'])
                next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').set_value(change).run()
                assert next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').proto.format=='%.16g'
                assert model['simulation']==before and model['active_fields']==selected
                assert any('Preview · not applied' in c.value for c in app.caption)
                figure=json.loads(app.get('plotly_chart')[0].proto.spec)
                assert figure['layout']['meta']['selected_forecast_mcm_d']==selected.get('J')
                next(b for b in app.button if b.label=='Apply field change').click().run()
                assert not app.exception,list(app.exception)
                assert model['active_fields']['J']==base+change
                assert next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').value==change
                assert model['simulation']['gassco_change_mcm_d']==pytest.approx(change)
                figure=json.loads(app.get('plotly_chart')[0].proto.spec)
                assert figure['layout']['meta']['selected_forecast_mcm_d']==base+change
                assert next(t for t in figure['data'] if t['name']=='Workbook forecast')['y'][0]==base
                assert any('Applied '+ui.analytical_number(change,True) in c.value for c in app.caption)
            # Invalid preview must retain the whole last valid national scenario.
            before=deepcopy(model['simulation'])
            next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').set_value(-100.).run()
            next(b for b in app.button if b.label=='Apply field change').click().run()
            assert app.error and model['simulation']==before
            # Existing bounded alternatives still use the authoritative endpoint.
            alternative=next(w for w in app.selectbox if w.label=='Field alternative')
            assert 'Upper bound' in alternative.options
            alternative.select('Upper bound').run()
            endpoint=next(f for f in app.session_state['_review_context'][1]['production']['field_registry'] if f['column']=='J')['case_review']['decision']['adjustment_ranges']['up']['scenario_endpoint_mcm_d']
            next(b for b in app.button if b.label=='Apply field change').click().run()
            assert not app.exception,list(app.exception)
            assert model['active_fields']['J']==endpoint
            assert next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').proto.format=='%.3g'
            app.switch_page('production_page.py').run()
            assert not app.exception,list(app.exception)
            assert model['active_fields']['J']==endpoint
            figures=[json.loads(item.proto.spec) for item in app.get('plotly_chart')]
            bridge=next(f['layout']['meta'] for f in figures if 'review_steps' in f.get('layout',{}).get('meta',{}))
            assert bridge['selected_mcm_d']==pytest.approx(model['simulation']['gassco_change_mcm_d'])
            # This fixture has no maintenance outlook. Keep its gap unavailable,
            # rather than manufacturing a zero target to reconcile the editor.
            assert bridge['target_mcm_d'] is None and bridge['residual_mcm_d'] is None
            next(b for b in app.button if b.label=='Reset').click().run()
            app.switch_page('fields_page.py').run()
            assert not app.exception,list(app.exception)
            assert not model['active_fields']
            assert not any(t['name']=='Selected adjusted forecast' for t in json.loads(app.get('plotly_chart')[0].proto.spec)['data'])


def test_fields_apply_updates_accepted_national_forecast_and_bridge():
    path=ROOT/'outputs/norway_review/forecast-repair_20261109-01/prepared.json'
    if not path.is_file():
        pytest.skip('Private accepted November replay unavailable')
    app=AppTest.from_file(str(ROOT/'norway/tests/production_ui_replay.py'),default_timeout=90).run()
    assert not app.exception,list(app.exception)
    def figures():
        return [json.loads(item.proto.spec) for item in app.get('plotly_chart')]
    original=next(f['layout']['meta'] for f in figures() if 'review_steps' in f.get('layout',{}).get('meta',{}))
    bundle=app.session_state['review_bundle']
    field=next(f for f in bundle['production']['field_registry'] if f['field'].casefold()=='duva')
    for change in (.01,-.01,0.):
        app.switch_page('../fields_page.py').run()
        next(w for w in app.selectbox if w.label=='Field').select(field['column']).run()
        next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').set_value(change).run()
        next(b for b in app.button if b.label=='Apply field change').click().run()
        assert not app.exception,list(app.exception)
        assert next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').value==change
        app.switch_page('../production_page.py').run()
        assert not app.exception,list(app.exception)
        bridge=next(f['layout']['meta'] for f in figures() if 'review_steps' in f.get('layout',{}).get('meta',{}))
        production=next(f['layout']['meta'] for f in figures() if 'adjusted_forecast_mcm_d' in f.get('layout',{}).get('meta',{}))
        assert bridge['selected_mcm_d']==pytest.approx(change,abs=1e-10)
        assert bridge['target_mcm_d']==original['target_mcm_d']
        assert bridge['conditional_outlook_mcm_d']==original['conditional_outlook_mcm_d']
        assert bridge['residual_mcm_d']==pytest.approx(original['target_mcm_d']-change)
        assert production['adjusted_forecast_mcm_d']==pytest.approx(bundle['production']['diagnostics']['forecast_mcm_d']+change)


def test_automatic_display_retains_precision_and_fields_maintenance_controls():
    path=ROOT/'outputs/norway_review/forecast-repair_20261109-01/prepared.json'
    if not path.is_file():
        pytest.skip('Private accepted November replay unavailable')
    app=AppTest.from_file(str(ROOT/'norway/tests/production_ui_replay.py'),default_timeout=90).run()
    app.switch_page('../fields_page.py').run()
    bundle=app.session_state['_review_context'][1]
    field=next(f for f in bundle['production']['field_registry'] if f['field'].casefold()=='duva')
    next(w for w in app.selectbox if w.label=='Field').select(field['column']).run()
    assert not app.exception,list(app.exception)
    number=next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)')
    assert number.proto.format=='%.3g'
    automatic=number.value
    assert automatic!=float(format(automatic,'.3g'))
    figures=lambda:[json.loads(item.proto.spec) for item in app.get('plotly_chart')]
    original=figures()[0]['layout']['meta']
    assert original['selected_forecast_mcm_d'] is None
    scope=app.session_state['active_draft_scope']
    model=app.session_state['scenario_drafts'][scope]
    before=deepcopy(model['simulation'])
    app.run()  # An ordinary rerun must not parse the compact display value.
    assert next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').value==automatic
    assert model['simulation']==before
    next(b for b in app.button if b.label=='Apply field change').click().run()
    assert not app.exception,list(app.exception)
    assert model['active_fields'][field['column']]==field['cached_mcm_d']+automatic
    assert next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').value==automatic
    assert next(w for w in app.number_input if w.label=='Signed adjustment (mcm/d)').proto.format=='%.3g'
    # Maintenance disclosure changes placement only; its existing explicit retry
    # still calls the replay provider boundary once, never on page visits/reruns.
    notes=app.get('popover')
    assert [item.proto.popover.label for item in notes]==['Maintenance notes']
    from norway import maintenance_loading
    assert bool(notes[0].button)==bool(maintenance_loading.missing(app.session_state['review_bundle']))
    assert any('gas-production impact not fully quantified' in c.value for c in notes[0].caption)
    assert '_replay_maintenance_refreshes' not in app.session_state
    assert '_replay_actuals_refreshes' not in app.session_state
    active=deepcopy(model['active_fields'])
    with patch('norway.maintenance_loading.missing',return_value=['known event details']):
        app.run()
        notes=app.get('popover')
        assert any(b.label=='Retry maintenance forecast' for b in notes[0].button)
        next(b for b in notes[0].button if b.label=='Retry maintenance forecast').click().run()
    assert app.session_state['_replay_maintenance_refreshes']==1
    assert model['active_fields']==active
    next(b for b in app.button if b.label=='Settings').click().run()
    assert not app.exception,list(app.exception)

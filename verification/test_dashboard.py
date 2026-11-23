"""Run the actual multipage application, not a replacement Streamlit script."""
from copy import deepcopy
import json

import pytest

from norway.tests.test_field_workflow import field_edit
from norway.workbooks import digest
from norway import ui


def test_outputs_navigation_and_six_component_chart(dashboard):
    app, paths = dashboard
    originals = {role: digest(path) for role, path in paths.items()}
    bundle = app.session_state['review_bundle']
    diagnostics = bundle['production']['diagnostics']
    metrics = {item.label: item.value for item in app.metric}
    assert metrics['Workbook forecast'] == f"{diagnostics['forecast_mcm_d']:.2f} mcm/d"
    assert metrics['Actual MTD'] == f"{diagnostics['actual_mtd_mcm_d']:.2f} mcm/d"
    assert metrics[ui.FIELD_SCENARIO_LABEL] == metrics['Workbook forecast']
    assert metrics[ui.MAINTENANCE_OUTLOOK_LABEL]=='Unavailable'
    assert any('Monthly adjustment unavailable' in item.value for item in app.warning)
    charts = [json.loads(item.proto.spec) for item in app.get('plotly_chart')]
    production = next(chart for chart in charts if any(t.get('name') == 'MTD average' for t in chart['data']))
    assert [t['name'] for t in production['data']] == [
        'Daily production', 'MTD average', 'Workbook forecast', 'Required remaining rate']
    assert production['data'][1]['y'][-1] == pytest.approx(diagnostics['actual_mtd_mcm_d'])
    bridge = next(chart for chart in charts if 'review_steps' in chart['layout'].get('meta', {}))
    assert len(bridge['layout']['meta']['review_steps']) == 6
    assert bridge['layout']['meta']['conditional_outlook_mcm_d'] is None
    assert bridge['layout']['meta']['bridge_final_mcm_d'] is None
    assert bridge['data'][0]['x'] == [0, 1, 2]
    for page, heading in [('fields', 'Fields'), ('maintenance', 'Maintenance'), ('flows', 'Flows'),
                          ('reviews', 'Reviews'), ('production', 'Production')]:
        app.switch_page(f'{page}_page.py').run()
        assert not app.exception, list(app.exception)
        if page == 'fields':
            assert any(item.value=='**Fields**' for item in app.markdown)
        else:
            assert [item.value for item in app.header] == ([] if page == 'production' else [heading])
    assert {role: digest(path) for role, path in paths.items()} == originals


def test_field_edit_invalid_value_recovery_and_reset(dashboard):
    app, _ = dashboard
    next(item for item in app.checkbox if item.label == 'Show all eligible fields').check().run()
    assert not app.exception, list(app.exception)
    editor = next(item for item in app.dataframe if item.key and item.key.startswith('_field_editor_'))
    field = editor.value.iloc[0]['Field']
    column = editor.value.index[0]
    original = editor.value.iloc[0]['Workbook']
    scope = app.session_state['active_draft_scope']
    model = app.session_state['scenario_drafts'][scope]
    field_edit(app, field, {'Apply': True, 'Change': .1})
    assert not app.exception, list(app.exception)
    assert model['active_fields'][column] == pytest.approx(original + .1)
    assert model['simulation']['gassco_change_mcm_d'] == pytest.approx(.1)
    valid = deepcopy(model['simulation'])
    field_edit(app, field, {'Change': -original - 1})
    assert not app.exception, list(app.exception)
    assert model['simulation'] == valid
    assert any('Last valid whole scenario' in item.value for item in app.error)
    assert next(item for item in app.button if item.label == 'Save draft').disabled
    field_edit(app, field, {'Change': .1})
    assert not app.exception, list(app.exception)
    app.switch_page('fields_page.py').run()
    assert not app.exception, list(app.exception)
    app.switch_page('production_page.py').run()
    assert not app.exception, list(app.exception)
    assert model['active_fields'][column] == pytest.approx(original + .1)
    next(item for item in app.button if item.label == 'Reset').click().run()
    assert not app.exception, list(app.exception)
    assert model['simulation']['gassco_change_mcm_d'] == 0


def test_missing_source_retains_pinned_forecast(dashboard):
    app, paths = dashboard
    original = app.session_state['review_bundle']['registration_id']
    paths['production'].unlink()  # Only the disposable test workbook.
    app.switch_page('flows_page.py').run()
    assert not app.exception, list(app.exception)
    assert any('Workbook files unavailable' in item.value for item in app.warning)
    assert app.session_state['review_bundle']['registration_id'] == original

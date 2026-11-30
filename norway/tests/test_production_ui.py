"""Production presentation agrees with the unchanged engine and whole scenario."""
from copy import deepcopy
import json
from unittest.mock import patch

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from norway import ui
from norway.tests import test_monthly_review as monthly
from norway.tests.test_field_workflow import field_edit
from norway.tests.test_production_chart import synthetic
from norway.workbooks import ROOT


@pytest.mark.parametrize('actual,known,unknown,selected', [
    (290., 9., 1.5, -3.), (310., -6., 1.5, 2.), (290., 0., 0., 0.),
    (290., 9., 1.5, -9.), (290., 9., 1.5, 4.), (300., 0., 0., 0.),
    (290., None, 1.5, -.010123456), (300., 9., 1.5, 5.),
])
def test_three_stage_bridge_matches_engine_residual_and_preserves_signed_selection(actual, known, unknown, selected):
    result = monthly.MonthlyReviewTests().case(actual=actual, known_change=known, unknown=unknown, selected=selected)
    before = deepcopy(result)
    chart = ui.decision_bridge_chart(result)
    target = result['remaining_difference_mcm_d']
    conditional = result['scenario_outlook']['expected_month_end_mcm_d']
    assert chart.layout.meta['review_steps'] == result['waterfall_steps']
    assert [step['label'] for step in chart.layout.meta['review_steps']] == [
        'Current deviation', 'Planned maintenance', 'Future unplanned maintenance',
        'Adjustment target', 'Selected field adjustments', 'Remaining residual']
    planned, unplanned = result['planned_maintenance_effect_mcm_d'], result['extra_unplanned_risk_full_month_change_mcm_d']
    assert list(chart.data[0].x) == [0, 1, 2]
    assert list(chart.data[0].y) == [planned, unplanned, -selected]
    assert list(chart.data[0].base) == [actual, actual + planned, actual + planned + unplanned]
    assert chart.data[0].customdata[2][1] == ui.analytical_number(selected, True)
    final = actual + planned + unplanned - selected
    assert chart.layout.meta['bridge_final_mcm_d'] == final
    assert final - 300. == pytest.approx(result['unexplained_residual_mcm_d'])
    assert len(chart.data) == 3
    assert chart.data[0].type == 'bar'
    assert list(chart.data[1].y) == [actual] * 2
    assert list(chart.data[2].y) == [300.] * 2
    assert chart.data[1].line.color == '#0A1728'
    assert chart.data[2].line.color == '#3D82DB'
    assert chart.data[1].line.dash != chart.data[2].line.dash
    assert list(chart.data[1].x) == [-1.05, -.65]
    assert chart.layout.height == 440
    assert chart.layout.showlegend is False
    assert any(a.text == 'Current MTD<br><b>'+ui.analytical_number(actual)+' mcm/d</b>' for a in chart.layout.annotations)
    assert any(a.text == 'Workbook forecast<br>300 mcm/d' for a in chart.layout.annotations)
    selection_label=(ui.analytical_number(selected, True) if selected else '0')+' selected'
    assert any(a.text.startswith(selection_label) for a in chart.layout.annotations)
    if selected:
        assert any(('↓ subtract' if selected>0 else '↑ subtract') in a.text for a in chart.layout.annotations)
    assert chart.data[0].customdata[2][4] == ui.analytical_number(-selected, True)
    assert list(chart.data[0].marker.color) == [
        '#CDD4DB' if planned == 0 else '#E17D8E' if planned < 0 else '#7AA64E',
        '#CDD4DB' if unplanned == 0 else '#E17D8E' if unplanned < 0 else '#7AA64E', '#A255B3']
    assert len(chart.layout.xaxis.tickvals) == 3
    assert chart.layout.meta['residual_mcm_d'] == target - selected
    assert any(a.text == '<b>'+ui.RESIDUAL_LABEL+'<br>'+ui.analytical_number(target-selected, True)+' mcm/d</b>'
        for a in chart.layout.annotations)
    bracket = next(s for s in chart.layout.shapes if s.line.color == '#AC0B3D' and s.x0 == s.x1)
    assert bracket.y0 == 300.
    assert bracket.y1 == final
    assert chart.layout.yaxis.range[0] < min(final, 300., actual)
    assert chart.layout.yaxis.range[1] > max(final, 300., actual)
    assert 'Known maintenance<br>and outages' in chart.layout.xaxis.ticktext
    assert 'Future unknown<br>outages' in chart.layout.xaxis.ticktext
    assert [row[0] for row in chart.data[0].customdata] == [
        'Known maintenance and outages','Future unknown outages','Selected field adjustments']
    assert not any('Conditional' in label or 'Workbook' in label for label in chart.layout.xaxis.ticktext)
    if planned == 0:
        assert any(s.x0 == -.24 and s.y0 == actual and s.y1 == actual and s.line.color == '#CDD4DB'
            for s in chart.layout.shapes)
    # Selection is implementation against the workbook, never a second physical effect.
    unselected = monthly.MonthlyReviewTests().case(actual=actual, known_change=known, unknown=unknown, selected=0.)
    assert conditional == unselected['scenario_outlook']['expected_month_end_mcm_d']
    assert result == before


def test_unavailable_outlook_is_not_drawn_as_a_complete_level():
    result = monthly.MonthlyReviewTests().case(unknown=None, controls={'maintenance_impact_method': 'No loss selected'})
    chart = ui.decision_bridge_chart(result)
    assert chart.layout.meta['conditional_outlook_mcm_d'] is None
    assert chart.layout.meta['residual_mcm_d'] is None
    assert chart.layout.meta['bridge_final_mcm_d'] is None
    assert list(chart.data[0].y)[1:] == [None, None]
    assert any(item.text == 'Not<br>determined' for item in chart.layout.annotations)
    assert len(chart.layout.meta['review_steps']) == 6


def test_compact_bridge_retains_values_and_readable_direct_labels():
    result=monthly.MonthlyReviewTests().case(selected=.010123456)
    wide=ui.decision_bridge_chart(result)
    compact=ui.decision_bridge_chart(result,compact=True)
    assert compact.layout.meta == wide.layout.meta
    assert list(compact.data[0].y) == list(wide.data[0].y)
    assert list(compact.data[0].base) == list(wide.data[0].base)
    assert compact.layout.height == 400
    assert compact.layout.showlegend is False
    assert any(a.text.startswith('<b>Gap after<br>field changes<br>') for a in compact.layout.annotations)
    assert all(a.font.size >= 12 for a in compact.layout.annotations)


@pytest.mark.parametrize('change', [0., -.010123456, -3., 4.])
def test_adjusted_reference_is_full_month_and_preserves_required_rate(change):
    diagnostics, daily, expectation = synthetic('2026-11', 8)
    expectation['expected_month_end_mcm_d'] = 307.25
    before = deepcopy(expectation)
    simulation = {'gassco_change_mcm_d': change}
    chart = ui.production_chart(daily, expectation, diagnostics['forecast_mcm_d'], simulation=simulation,show_maintenance_outlook=True)
    traces = {trace.name: trace for trace in chart.data}
    adjusted = traces[ui.FIELD_SCENARIO_LABEL if change else 'Workbook forecast']
    assert list(traces[ui.MAINTENANCE_OUTLOOK_LABEL].y)==[expectation['expected_month_end_mcm_d']]*2
    assert list(adjusted.y) == [300. + change] * 2
    assert pd.Timestamp(adjusted.x[0]).day == 1
    assert pd.Timestamp(adjusted.x[-1]).day == 30
    assert pd.Timestamp(traces['Required remaining rate'].x[0]).day == 9
    assert traces['Required remaining rate'].y[0] == ui.production_required_rate(expectation, 300.)
    assert chart.layout.meta['adjusted_forecast_mcm_d'] == 300. + change
    if change:
        assert traces['Workbook forecast'].y[0] == 300.
        assert adjusted.line.color == ui.ADJUSTED
        assert adjusted.line.dash != traces['Workbook forecast'].line.dash
    else:
        assert ui.FIELD_SCENARIO_LABEL not in traces
    assert expectation == before
    assert simulation['gassco_change_mcm_d'] == change
    maintenance = ui.maintenance_outlook_chart({'production': {'diagnostics': diagnostics}, 'maintenance': {}},
        {'new_unplanned': {'supported': False}})
    assert chart.layout.height == maintenance.layout.height
    assert chart.layout.margin == maintenance.layout.margin
    assert chart.layout.legend == maintenance.layout.legend
    assert chart.layout.xaxis.range == maintenance.layout.xaxis.range


@pytest.mark.parametrize('value,text', [(327.4105938245096, '327'), (.67315617549, '0.673'),
    (-.5641182526, '-0.564'), (.010123456, '0.0101'), (0., '0'), (None, 'Unavailable')])
def test_analytical_text_has_at_most_three_significant_figures(value, text):
    assert ui.analytical_number(value) == text


@pytest.mark.parametrize('capacity,supported,label', [(0., True, '0'), (None, False, 'Unavailable')])
def test_capacity_zero_and_unavailable_stay_distinct(capacity, supported, label):
    diagnostics, _, _ = synthetic('2026-11', 8)
    bundle = {'production': {'diagnostics': diagnostics}, 'maintenance': {
        'daily_unavailability': [{'date': f'2026-11-{i:02}', 'unavailability_mcm_d': capacity} for i in range(1, 31)]}}
    estimate = {'monthly_reconciliation': {'announced_remaining_mean_mcm_d': capacity},
        'new_unplanned': {'supported': supported, 'central_remaining_mcm_d': capacity}}
    app = AppTest.from_string('from norway.production_page import maintenance\nmaintenance('+repr(bundle)+', {})')
    with patch('norway.ui.maintenance_outlook', return_value=estimate):
        app.run()
    assert not app.exception, list(app.exception)
    assert f'Known {label} · additional unplanned {label}' in app.markdown[0].proto.help
    assert 'not gas loss' in app.markdown[0].proto.help
    assert not app.caption
    chart = json.loads(app.get('plotly_chart')[0].proto.spec)
    assert chart['data'][0]['y'] == [capacity] * 30
    assert any(a['text'] == 'Known capacity schedule unavailable' for a in chart['layout']['annotations']) == (capacity is None)


def test_accepted_capture_field_edit_refresh_navigation_and_reset():
    if not (ROOT / 'outputs/norway_review/forecast-repair_20261109-01/prepared.json').is_file():
        pytest.skip('Private accepted November replay unavailable')
    app = AppTest.from_file(str(ROOT / 'norway/tests/production_ui_replay.py'), default_timeout=90).run()
    assert not app.exception, list(app.exception)
    bundle = app.session_state['review_bundle']
    registration = bundle['registration_id']
    actuals_identity = bundle['actuals_snapshot']['snapshot_id']
    diagnostics = bundle['production']['diagnostics']
    original = diagnostics['forecast_mcm_d']

    def assert_display(change):
        assert not app.exception, list(app.exception)
        headline = [m.value for m in app.markdown if m.value.startswith('Workbook forecast **')]
        assert headline == [' · '.join(label + ' **' + ui.analytical_number(value) + ' mcm/d**' for label, value in (
            ('Workbook forecast', original), ('Actual MTD', diagnostics['actual_mtd_mcm_d']),
            (ui.FIELD_SCENARIO_LABEL, original + change)))]
        figures = [json.loads(item.proto.spec) for item in app.get('plotly_chart')]
        bridge = next(f['layout']['meta'] for f in figures if 'review_steps' in f.get('layout', {}).get('meta', {}))
        production = next(f for f in figures if any(t.get('name') == 'Daily production' for t in f['data']))
        traces = {t['name']: t for t in production['data']}
        assert traces['Workbook forecast']['y'] == [original] * 2
        assert production['layout']['meta']['adjusted_forecast_mcm_d'] == pytest.approx(original + change)
        if change:
            assert traces[ui.FIELD_SCENARIO_LABEL]['y'] == pytest.approx([original + change] * 2)
        assert bridge['selected_mcm_d'] == pytest.approx(change, abs=1e-10)
        # The 9 Nov capture has no saved notice capture for its 6 Nov cutoff, so
        # known maintenance is undetermined. The superseded -0.564 mcm/d came from
        # the pre-workflow bridge; the target is deliberately not forced.
        assert bridge['conditional_outlook_mcm_d'] is None
        assert bridge['target_mcm_d'] is None
        assert bridge['residual_mcm_d'] is None
        assert bridge['bridge_final_mcm_d'] is None
        assert any(w.value.startswith('Maintenance notices unavailable for this period') for w in app.warning)
        summary=app.get_by_key('selected_adjustment_totals')
        text='\n'.join(item.value for item in summary.markdown)
        assert 'Selected total **' + ui.analytical_number(bridge['selected_mcm_d'], True) + ' mcm/d**' in text
        assert f'{ui.RESIDUAL_LABEL} **Unavailable**' in text
        selected_fields=app.session_state['scenario_drafts'][app.session_state['active_draft_scope']]['simulation']['field_assumptions']
        if selected_fields:
            # Per-field lines were removed from this summary on 26 Nov (duplicated
            # the field table); the total must still equal the selected fields.
            assert sum(row['change_mcm_d'] for row in selected_fields) == pytest.approx(bridge['selected_mcm_d'])
            assert not any(row['field'].title()+': **' in text for row in selected_fields)
        else:
            assert any('No fields selected' in caption.value for caption in summary.caption)
        assert [m.value for m in app.markdown].count('### Forecast review') == 1
        assert not any(m.value=='### Field adjustments' for m in app.markdown)
        assert not any(e.label=='Recommendation evidence & assumptions' for e in app.expander)
        assert not app.get_by_key('production_outlook_panel').caption
        maintenance_panel=app.get_by_key('maintenance_outlook_panel')
        assert not maintenance_panel.caption
        assert [b.label for b in maintenance_panel.button] == ['Retry maintenance forecast','Adjust assumptions']
        assert not app.get_by_key('forecast_bridge_panel').caption
        assert len([b for b in app.button if b.label=='Reset']) == 1
        current = app.session_state['review_bundle']
        assert current['registration_id'] == registration
        assert current['actuals_snapshot']['snapshot_id'] == actuals_identity
        return bridge

    assert_display(0.)
    next(b for b in app.button if b.label=='Use recommended changes').click().run()
    assert_display(app.session_state['scenario_drafts'][app.session_state['active_draft_scope']]['simulation']['gassco_change_mcm_d'])
    next(b for b in app.button if b.label=='Reset').click().run()
    assert_display(0.)
    change = -.010123456
    field_edit(app, 'Duva', {'Apply': True, 'Change': change})
    assert_display(change)
    field_edit(app,'Duva',{'Change':.010123456})
    assert_display(.010123456)
    field_edit(app,'Duva',{'Change':change})
    assert_display(change)
    next(w for w in app.text_input if w.label=='Search fields').set_value('Duva').run()
    assert_display(change)
    editor=next(t for t in app.dataframe if t.key and t.key.startswith('_field_editor_'))
    assert list(editor.value['Field']) == ['Duva']
    next(w for w in app.text_input if w.label=='Search fields').set_value('').run()
    model = app.session_state['scenario_drafts'][app.session_state['active_draft_scope']]
    selected = deepcopy(model['active_fields'])
    controls = deepcopy(ui.MAINTENANCE_DEFAULTS)
    # Real navigation/page rendering and callbacks, with fixed input captures at
    # the provider boundary. This is a state test, not a live refresh claim.
    for page in ('fields', 'maintenance', 'reviews', 'production'):
        app.switch_page(f'../{page}_page.py').run()
        assert not app.exception, list(app.exception)
        if page=='fields':
            column=next(f['column'] for f in bundle['production']['field_registry'] if f['field'].casefold()=='duva')
            next(w for w in app.selectbox if w.label=='Field').select(column).run()
            assert any(m.value=='**Recommendation evidence**' for m in app.markdown)
            # Technical details compute only when opened (26 Nov simplification).
            assert not app.json
            app.session_state['field_evidence']=True
            app.run()
            details=json.loads(app.json[0].value)
            assert details['recommendation']['column']==column
            current=app.session_state['_review_context'][1]
            assert details['record']==next(f['case_review'] for f in current['production']['field_registry'] if f['column']==column)
            assert 'explanation' in details and 'selection_policy' in details
            app.session_state['field_evidence']=False
            assert model['active_fields']==selected
    assert_display(change)
    assert model['active_fields'] == selected
    next(b for b in app.button if b.label == 'Refresh actuals').click().run()
    assert app.session_state['_replay_actuals_refreshes'] == 1
    assert_display(change)
    next(b for b in app.button if b.label == 'Retry maintenance forecast').click().run()
    assert app.session_state['_replay_maintenance_refreshes'] == 1
    assert_display(change)
    assert model['active_fields'] == selected
    assert ui.MAINTENANCE_DEFAULTS == controls
    # With no target there is no remainder to fill.
    assert next(b for b in app.button if b.label=='Fill remainder').disabled
    next(b for b in app.button if b.label == 'Reset').click().run()
    assert_display(0.)
    assert not model['active_fields']

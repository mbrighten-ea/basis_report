"""Display-only loss stacking and pinned waterfall terminology checks."""
from copy import deepcopy
import json

import pytest

from norway import ui
from norway.workbooks import ROOT


@pytest.fixture(scope='module')
def pinned():
    path=ROOT/'outputs/norway_review/maintenance-workflow_20261118/results.json'
    return json.loads(path.read_text(encoding='utf-8'))


def chart_inputs(result):
    return {'maintenance_workflow':result['maintenance'],
            'production':{'diagnostics':result['diagnostics']}},result['waterfall']


def visible_traces(chart):
    return {trace.name:trace for trace in chart.data if trace.showlegend is not False}


def test_reload_forecast_returns_to_active_workbook_after_selecting_an_old_snapshot():
    from unittest.mock import patch
    from report_outputs import temporary_directory
    from norway import ui_session
    from norway.workbooks import state_path, write_json

    def bundle(identity):
        return {'registration_id': identity, 'sources': {
            role: {'sha256': identity+'-'+role} for role in ('production', 'flows')}}

    historical, active = bundle('historical'), bundle('active')
    hashes = {role: source['sha256'] for role, source in active['sources'].items()}
    with temporary_directory('norway') as root:
        state = state_path(root)
        write_json(state/'active_workbooks.json', {'registration': 'active', 'hashes': hashes})
        with patch.object(ui_session, 'digest', side_effect=hashes.values()), \
             patch.object(ui_session, 'calculate', return_value=active) as calculate:
            selected, _, warning, changed = ui_session.current_workbooks(state, historical, hashes, activate_changes=True)
        calculate.assert_called_once_with(state, None, None, 'active')
        assert selected == active and changed and warning is None


def test_pinned_known_components_and_future_band_reconcile_without_mutation(pinned):
    before=deepcopy(pinned)
    bundle,bridge=chart_inputs(pinned)
    chart=ui.workflow_maintenance_chart(bundle,bridge)
    traces=visible_traces(chart)
    assert list(traces)==['Known maintenance and outages','Future unknown outage allowance']
    known=traces['Known maintenance and outages']
    band=traces['Future unknown outage allowance']
    profile=pinned['maintenance']['accounting']['daily_loss_mcm_d']
    remaining=[day for day in profile if day>pinned['diagnostics']['data_as_of']]
    assert list(known.x)==list(profile)
    assert list(known.y)==list(profile.values())
    assert known.fill=='tozeroy'
    assert known.stackgroup is band.stackgroup is None
    baseline=chart.data[-2]
    assert baseline.showlegend is False and baseline.hoverinfo=='skip'
    assert baseline.legendgroup==band.legendgroup
    assert list(band.x)==list(baseline.x)==remaining
    allowance=bridge['maintenance_production_assumption']['assumed_production_loss_remaining_mcm_d']
    assert allowance==pytest.approx(.9022916666666666)
    assert list(band.customdata)==[allowance]*len(remaining)
    for day,lower,upper in zip(remaining,baseline.y,band.y):
        assert lower==profile[day]
        assert upper==pytest.approx(profile[day]+allowance)
    assert band.fill=='tonexty' and band.line.dash=='dash'
    assert band.line.color=='#737D89' and band.fillcolor=='rgba(115,125,137,0.22)'
    assert 'Statistical period average' in band.hovertemplate
    assert all(label in trace.hovertemplate for label,trace in traces.items())
    assert chart.layout.meta['known_profile_mcm_d']==profile
    assert pinned==before


@pytest.mark.parametrize('allowance',[0.,None,'missing'])
def test_zero_and_unavailable_allowance_are_distinct(pinned,allowance):
    result=deepcopy(pinned)
    if allowance=='missing':
        result['waterfall']['maintenance_production_assumption'].pop('assumed_production_loss_remaining_mcm_d')
    else:
        result['waterfall']['maintenance_production_assumption']['assumed_production_loss_remaining_mcm_d']=allowance
    bundle,bridge=chart_inputs(result)
    chart=ui.workflow_maintenance_chart(bundle,bridge)
    band=visible_traces(chart)['Future unknown outage allowance']
    if allowance is None or allowance=='missing':
        assert list(band.x)==[None] and list(band.y)==[None]
        assert any('allowance: unavailable' in item.text for item in chart.layout.annotations)
    else:
        assert list(band.y)==list(chart.data[-2].y)
        assert all(day>result['diagnostics']['data_as_of'] for day in band.x)
        assert list(band.customdata)==[0.]*len(band.x)
        assert not chart.layout.annotations
    assert chart.layout.meta['unknown_remaining_loss_mcm_d']==(None if allowance=='missing' else allowance)


def test_completed_month_does_not_draw_a_future_allowance(pinned):
    bundle,bridge=deepcopy(chart_inputs(pinned))
    bundle['production']['diagnostics']['data_as_of']='2026-11-30'
    chart=ui.workflow_maintenance_chart(bundle,bridge)
    assert list(visible_traces(chart))==['Known maintenance and outages']


def test_quantified_subset_and_unavailable_profile_are_distinct(pinned):
    bundle,bridge=deepcopy(chart_inputs(pinned))
    account=bundle['maintenance_workflow']['accounting']
    account['complete_known_adjustment']=False
    chart=ui.workflow_maintenance_chart(bundle,bridge)
    known=visible_traces(chart)['Known maintenance and outages']
    assert list(known.y)==list(account['daily_loss_mcm_d'].values())
    assert 'Quantified restrictions only' in known.hovertemplate
    account['selected_nodes']=[]
    chart=ui.workflow_maintenance_chart(bundle,bridge)
    assert all(value is None for trace in chart.data for value in trace.y)


def test_empty_capture_and_verified_routing_only_capture_have_different_coverage():
    from norway.analysis.maintenance_accounting_inputs import read_registered_book
    from norway.maintenance_workflow import calculate

    folder = ROOT/'outputs/norway_review/maintenance-workflow_20261118'
    snapshot = json.loads((folder/'raw-snapshot.json').read_text(encoding='utf-8'))
    inputs = json.loads((folder/'input-capture.json').read_text(encoding='utf-8'))
    book, _ = read_registered_book(inputs['registration']['sources']['production'])
    dates = [row['date'] for row in inputs['actuals']['observations']]
    snapshot['events']['records'] = [
        row for row in snapshot['events']['records']
        if row['fields']['source_obj']['affected_asset_or_unit'].replace('.', '').replace(' ', '') == 'StFergus']
    routing = calculate(snapshot, book, dates)
    assert routing['accounting']['complete_known_adjustment']
    assert routing['route_risks'][0]['node'] == 'St Fergus'
    assert set(routing['accounting']['daily_loss_mcm_d'].values()) == {0.}
    snapshot['events']['records'] = []
    missing = calculate(snapshot, book, dates)
    assert not missing['accounting']['complete_known_adjustment']
    assert missing['accounting']['selected_nodes'] == []
    assert [row['node'] for row in missing['accounting']['unresolved']] == ['Gassco notice capture']
    assert all(node['selected_loss_mcm_d'] is None for node in missing['nodes'])


def test_pinned_waterfall_changes_labels_only(pinned):
    before=deepcopy(pinned['waterfall'])
    chart=ui.decision_bridge_chart(pinned['waterfall'],compact=True)
    assert [row[0] for row in chart.data[0].customdata]==[
        'Known maintenance and outages','Future unknown outages','Selected field adjustments']
    assert list(chart.layout.xaxis.ticktext)==[
        'Known maintenance<br>and outages','Future unknown<br>outages','Selected field<br>adjustments']
    assert chart.data[0].y[0]==pytest.approx(1.7787442517831056)
    assert chart.data[0].y[1]==pytest.approx(-.3909930555555555)
    assert chart.layout.meta['conditional_outlook_mcm_d']==pytest.approx(329.2412806079923)
    assert chart.layout.meta['target_mcm_d']==pytest.approx(5.182368316578898)
    assert chart.layout.meta['review_steps']==before['waterfall_steps']
    assert pinned['waterfall']==before
    assert any('Current MTD' in item.text for item in chart.layout.annotations)
    assert any('Gap after<br>field changes' in item.text for item in chart.layout.annotations)


@pytest.mark.parametrize('with_d7a', [False, True], ids=['18-Nov', '23-Nov-D7A'])
def test_current_capture_dashboard_interactions_preserve_calculations(pinned, with_d7a):
    """Exercise the registered workbooks and captured sources through the normal UI."""
    from contextlib import contextmanager
    from pathlib import Path
    from unittest.mock import patch

    from streamlit.testing.v1 import AppTest
    from report_outputs import temporary_directory
    from norway import production_actuals, ui_session
    from norway.analysis.maintenance_accounting_inputs import read_registered_book
    from norway.tests.test_field_workflow import field_edit

    folder=ROOT/'outputs/norway_review/maintenance-workflow_20261118'
    if with_d7a:
        inputs=json.loads((folder/'follow-up-20261123-sources.json').read_bytes())
        prior=json.loads((folder/'follow-up-20261123-results.json').read_bytes())
        snapshot=inputs['maintenance_snapshot']
        actuals=inputs['actuals_refresh']['snapshot']
        history=prior['history']
        registration=prior['workbook_registration']
        target, outlook, known, unknown=2.594840364, 322.799142336, 2.371490821, -.194166667
    else:
        captured=json.loads((folder/'input-capture.json').read_bytes())
        snapshot=json.loads((folder/'raw-snapshot.json').read_bytes())
        actuals, history=captured['actuals'], captured['history']
        registration=snapshot['workbook']['registration']
        target, outlook, known, unknown=5.182368317, 329.241280608, 1.778744252, -.390993056
    files=list((ROOT/'outputs/norway_review/.state/forecast_bundles'/registration['id']).glob('*.json'))
    assert len(files)==1
    frozen=json.loads(files[0].read_text(encoding='utf-8'))
    frozen=ui_session.workbook_save_times(ROOT/'outputs/norway_review/.state',frozen)
    books={role:read_registered_book(source)[0] for role,source in registration['sources'].items()}
    bundle=production_actuals.attach(frozen,actuals,maintenance_history=history)
    bundle['maintenance_snapshot']=snapshot
    if not with_d7a:
        bundle['maintenance']['exposure_history']=captured['exposure_history']
    actuals_refreshes=[]
    revised_actuals=actuals
    if with_d7a:
        revised_actuals=deepcopy(actuals)
        last=revised_actuals['observations'][-1]
        revised_actuals['retrieved_at']='2026-11-23T14:02:55.937251+00:00'
        revised_actuals['revisions']=[{'date':last['date'],'previous_mcm_d':last['actual_mcm_d'],'actual_mcm_d':313.19}]
        last['actual_mcm_d']=313.19
        revised_actuals['snapshot_id']=production_actuals.identity({k:v for k,v in revised_actuals.items() if k!='snapshot_id'})

    def actuals_context(session,state,selected,**kwargs):
        if kwargs.get('force'):
            actuals_refreshes.append(True)
        if actuals_refreshes and selected.get('actuals_snapshot', {}).get('snapshot_id')!=revised_actuals['snapshot_id']:
            selected=production_actuals.attach(selected,revised_actuals,maintenance_history=history)
        return selected,{'snapshot':revised_actuals if actuals_refreshes else actuals,'status':'cached','message':'Offline captured response replay'}

    @contextmanager
    def opened(*args,**kwargs):
        yield {'original_file_status':{}},books

    with temporary_directory('norway') as temporary:
        with patch('norway.sources.connection',side_effect=AssertionError('Offline presentation test requested provider')), \
             patch('norway.workbooks.DEFAULT_STATE',Path(temporary)), \
             patch('norway.ui_session.current_workbooks',side_effect=lambda state,previous,*args,**kwargs:(previous or bundle,{},None,False)), \
             patch('norway.ui_session.workbook_metadata',return_value={'replay':True}), \
             patch('norway.ui_session.actuals_context',side_effect=actuals_context), \
             patch('norway.workbooks.opened',opened), \
             patch('norway.maintenance_loading.opened',opened), \
             patch('norway.maintenance_loading.load',side_effect=lambda state,selected,**kwargs:selected), \
             patch('norway.sources.cached_read',return_value={'available':True,'data':snapshot,'retrieved_at':snapshot['events']['retrieved_at']}) as source_read:
            app=AppTest.from_file(str(ROOT/'norway/dashboard.py'),default_timeout=90)
            app.session_state['review_bundle']=bundle
            app.run()

            def assert_display(selected):
                assert not app.exception,list(app.exception)
                assert not app.error,[item.value for item in app.error]
                charts=[json.loads(item.proto.spec) for item in app.get('plotly_chart')]
                bridge=next(chart['layout']['meta'] for chart in charts if 'review_steps' in chart.get('layout',{}).get('meta',{}))
                production=next(chart for chart in charts if chart['data'][0]['name']=='Daily production')
                traces={trace['name']:trace for trace in production['data']}
                forecast=bridge['workbook_forecast_mcm_d']
                # The 26 Nov simplification replaced four KPI metrics with one context
                # line (3 s.f.); the maintenance outlook is checked via its chart trace.
                headline=[item.value for item in app.markdown if item.value.startswith('Workbook forecast **')]
                assert headline==[' · '.join(label+' **'+ui.analytical_number(value)+' mcm/d**' for label,value in (
                    ('Workbook forecast',forecast),('Actual MTD',bridge['current_mtd_mcm_d']),
                    (ui.FIELD_SCENARIO_LABEL,forecast+selected)))]
                revision=(313.19-281.30)/22 if with_d7a and actuals_refreshes else 0.
                assert traces[ui.MAINTENANCE_OUTLOOK_LABEL]['y']==pytest.approx([outlook+revision]*2)
                assert traces['Workbook forecast']['y']==[forecast]*2
                assert traces['MTD average']['y'][-1]==pytest.approx(bridge['current_mtd_mcm_d'])
                assert production['layout']['meta']['adjusted_forecast_mcm_d']==pytest.approx(forecast+selected)
                assert bridge['target_mcm_d']==pytest.approx(target+revision)
                assert bridge['conditional_outlook_mcm_d']==pytest.approx(outlook+revision)
                assert bridge['review_steps'][1]['change_mcm_d']==pytest.approx(known)
                assert bridge['review_steps'][2]['change_mcm_d']==pytest.approx(unknown)
                assert bridge['selected_mcm_d']==pytest.approx(selected)
                assert bridge['residual_mcm_d']==pytest.approx(bridge['target_mcm_d']-selected)
                maintenance=next(chart for chart in charts if 'known_profile_mcm_d' in chart.get('layout',{}).get('meta',{}))
                assert [trace['name'] for trace in maintenance['data'] if trace.get('showlegend') is not False]==[
                    'Known maintenance and outages','Future unknown outage allowance']
                workflow=app.session_state['review_bundle']['maintenance_workflow']
                profile=workflow['accounting']['daily_loss_mcm_d']
                assert maintenance['data'][0]['y']==list(profile.values())
                remaining=[d for d in profile if d>actuals['observation_cutoff']]
                band=maintenance['data'][-1]
                assert band['x']==remaining
                assert band['y']==pytest.approx([profile[d]+band['customdata'][i] for i,d in enumerate(remaining)])
                assert sum(band['customdata'])/-30==pytest.approx(unknown)
                assert any('2026-378' in item.value and 'D7A' in item.value for item in app.caption)==with_d7a
                if with_d7a:
                    assert workflow['source_context']['notice_snapshot_id']==prior['source_context']['notice_snapshot_id']
                    assert bridge['workbook_forecast_mcm_d']==pytest.approx(320.204301972)
                    assert bridge['current_mtd_mcm_d']==pytest.approx(320.621818182+revision)
                else:
                    assert profile==pinned['maintenance']['accounting']['daily_loss_mcm_d']

            assert_display(0.)
            # The MTD-conditions qualification now lives in the lazily computed
            # Assumptions & sources disclosure (26 Nov simplification).
            app.session_state['production_evidence']=True
            app.run()
            assert any('Full-month changes relative to MTD conditions' in item.value for item in app.caption)
            app.session_state['production_evidence']=False
            app.run()
            if with_d7a:
                model=lambda: app.session_state['scenario_drafts'][app.session_state['active_draft_scope']]
                package=app.session_state['_review_context'][1]['production']['recommended_package']
                recommended=next(button for button in app.button if button.label=='Use recommended changes')
                assert recommended.disabled == (not bool(package['independent_forecasts']))
                if not recommended.disabled:
                    recommended.click().run()
                    assert model()['active_fields']==package['independent_forecasts']
                    assert_display(package['independent_total_mcm_d'])
                before=dict(model()['active_fields'])
                next(button for button in app.button if button.label=='Fill remainder').click().run()
                active=model()['active_fields']
                assert all(active.get(field)==value for field,value in before.items())
                assert all(model()['field_choices'][col]['optional_allocation'] for col in active.keys()-before.keys())
                assert_display(model()['simulation']['gassco_change_mcm_d'])
                next(button for button in app.button if button.label=='Reset').click().run()
                assert_display(0.)
            initial_reads=source_read.call_count
            with patch('norway.maintenance_workflow.calculate',side_effect=AssertionError('Field interaction recalculated losses')):
                next(widget for widget in app.checkbox if widget.label=='Show all eligible fields').check().run()
                table=next(item for item in app.dataframe if item.key and item.key.startswith('_field_editor_'))
                field=table.value['Field'].iloc[0]
                field_edit(app,field,{'Apply':True,'Change':.01})
                assert_display(.01)
                field_edit(app,field,{'Change':.02})
                assert_display(.02)
                field_edit(app,field,{'Apply':False})
                assert_display(0.)
                field_edit(app,field,{'Apply':True})
                next(button for button in app.button if button.label=='Reset').click().run()
                assert_display(0.)
                next(button for button in app.button if button.label=='Settings').click().run()
                assert not app.exception,list(app.exception)
                assert app.session_state['settings_open']
                app.session_state['settings_open']=False
                app.run()
                assert_display(0.)
            assert source_read.call_count==initial_reads
            next(button for button in app.button if button.label=='Refresh actuals').click().run()
            assert len(actuals_refreshes)==1
            assert_display(0.)
            if with_d7a:
                # The same-window revision is disclosed in Assumptions & sources.
                app.session_state['production_evidence']=True
                app.run()
                assert any('2026-11-22 (281.30 to 313.19 mcm/d)' in item.value for item in app.caption)
                app.session_state['production_evidence']=False
                app.run()
            next(button for button in app.button if button.label=='Refresh maintenance').click().run()
            assert source_read.call_count==initial_reads+1
            assert_display(0.)
            if with_d7a:
                app.switch_page('maintenance_page.py').run()
                assert not app.exception, list(app.exception)
                assert any('2026-378' in item.value and 'remain unconfirmed' in item.value for item in app.caption)
                assert any('14.681454' in item.value for item in app.caption)
                chart=next(json.loads(item.proto.spec) for item in app.get('plotly_chart')
                           if 'known_profile_mcm_d' in item.proto.spec)
                assert chart['data'][0]['y']==list(app.session_state['review_bundle']['maintenance_workflow']
                                                  ['accounting']['daily_loss_mcm_d'].values())

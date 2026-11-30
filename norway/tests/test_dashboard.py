"""Multipage interactions, durable drafts and explicit-only refresh operations."""
from report_outputs import temporary_directory
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from norway import forecast, history, production, ui, ui_session
from norway.ui import line_chart
from norway.tests.test_field_workflow import field_edit
from norway.workbooks import DEFAULT_STATE, PARSER_VERSION, ROOT, digest, ingest, state_path


class SessionTests(unittest.TestCase):
    def test_external_update_is_explicit_and_bound_to_snapshot(self):
        bundle = {'reporting_month': '2026-10', 'requested_as_of': '2026-10-19', 'registration_id': 'selected'}
        with patch('norway.ui_session.calculate', return_value={'run_id': 'new'}) as calculate, \
                patch('norway.ui_session.ingest', side_effect=AssertionError('External refresh cannot ingest')):
            self.assertEqual(ui_session.update_external('state', bundle), {'run_id': 'new'})
        calculate.assert_called_once_with('state', '2026-10', '2026-10-19', 'selected', live=True)

    def test_registration_and_period_change_remain_offline(self):
        with patch('norway.ui_session.ingest', return_value={'id': 'new-snapshot'}) as register, \
                patch('norway.ui_session.calculate', return_value={}) as calculate:
            ui_session.register_inputs('state', Path('production.xlsx'), Path('flows.xlsx'), '2026-10', '2026-10-19')
            register.assert_called_once_with(Path('production.xlsx'), Path('flows.xlsx'), 'state', force=False)
            calculate.assert_called_once_with('state', '2026-10', '2026-10-19', 'new-snapshot')
            calculate.reset_mock()
            ui_session.change_period('state', {'registration_id': 'selected'}, '2026-11', '2026-11-02')
            calculate.assert_called_once_with('state', '2026-11', '2026-11-02', 'selected')

    def test_expiry_is_a_pure_notice_not_an_external_request(self):
        old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        b = {'maintenance': {'retrieval_evidence': [{'available': True, 'ttl_seconds': 1800, 'retrieved_at': old}]},
             'prices': {'available': False}, 'source_freshness': {}}
        with patch('norway.sources.connection', side_effect=AssertionError('Expiry must not fetch')):
            self.assertTrue(ui_session.external_expired(b))

    def test_field_history_has_numeric_trace_and_date_axis(self):
        fig = line_chart([{'month': '2026-01', 'value': 2}, {'month': '2026-02', 'value': 3}],
                         'month', [('value', 'Field output', '#1b3348')])
        self.assertEqual(list(fig.data[0].y), [2, 3])
        self.assertEqual(fig.layout.xaxis.type, 'date')
        self.assertEqual(fig.layout.yaxis.title.text, 'mcm/d')

    def test_visual_outlooks_have_height_boundary_and_honest_capacity_range(self):
        dates = [f'2026-10-{i:02}' for i in range(1, 20)]
        d = production.diagnostics(320, 330, '2026-10', dates)
        daily = [{'date': day, 'actual_mcm_d': 330} for day in dates]
        expectation = forecast.month_end(d, daily)
        fig = ui.production_chart(daily, expectation, 320)
        # Paired plots share the 340px height accepted in the 26 Nov simplification.
        self.assertEqual(fig.layout.height, 340)
        self.assertEqual(fig.data[0].line.color, '#0A1728')
        self.assertEqual(fig.data[1].line.color, ui.BLUE)
        self.assertEqual(fig.data[1].name, 'MTD average')
        self.assertEqual(fig.data[1].y[-1],330)
        self.assertEqual(fig.data[2].line.color, ui.BLUE)
        self.assertEqual(list(fig.data[2].y),[320,320])
        self.assertEqual(len(fig.data),4)
        self.assertEqual(fig.data[2].name, 'Workbook forecast')
        self.assertEqual(fig.data[2].line.dash, 'dash')
        self.assertFalse(any(t.name == 'Conditional remaining production' for t in fig.data))
        self.assertTrue(any(str(shape.x0).startswith('2026-10-20') for shape in fig.layout.shapes))
        evidence = {'effective_as_of': '2026-10-19',
            'daily_unavailability': [{'date': f'2026-10-{i:02}', 'unavailability_mcm_d': 20} for i in range(1, 32)],
            'remaining_scheduled_mean_mcm_d': 20,
            'historical_additions': {'summary_supported': True, 'p10': -1, 'p90': 2},
            'events': {'data': {'metadata_vintage_verified': False, 'events': [
                {'start': '2026-10-20', 'asset': 'A', 'classification': 'unplanned'}]}}}
        fig = ui.maintenance_chart(evidence, d)
        self.assertEqual(fig.layout.height, 360)
        self.assertEqual(fig.layout.yaxis.rangemode, 'tozero')
        band = next(t for t in fig.data if t.fill == 'tonexty')
        self.assertEqual(len(band.x), 2, 'Only a remaining-mean range is supported; do not invent daily probability bounds')
        self.assertAlmostEqual(band.y[0], 20 + 2 * 31 / 12)
        self.assertFalse(any('event starts' in (t.name or '') for t in fig.data))
        evidence['historical_additions']['summary_supported'] = False
        self.assertFalse(any(t.fill == 'tonexty' for t in ui.maintenance_chart(evidence, d).data))


class DashboardTests(unittest.TestCase):
    def test_pages_preserve_scenarios_and_load_maintenance_once_per_context(self):
        originals = [ROOT / 'excel_files' / f'Norwegian {role} model MB_COPY.xlsx' for role in ('production', 'flows')]
        if not all(p.exists() for p in originals):
            self.skipTest('Private reference workbooks absent')
        hashes = [digest(p) for p in originals]
        with temporary_directory('norway') as tmp:
            state = Path(tmp)
            # Fixed expectations use the validated immutable October vintage,
            # even when the analyst has subsequently changed the source file.
            from norway.tests.reference import copy_reference
            copy_reference(state)
            bundle = ui_session.calculate(state, '2026-10', '2026-10-19')
            reference_paths={role:state/f'Norwegian {role} model.xlsx' for role in bundle['sources']}
            for role,path in reference_paths.items():
                shutil.copyfile(state/'.state/snapshots'/(bundle['sources'][role]['sha256']+'.xlsx'),path)
            calculate_review = ui_session.calculate
            with patch('norway.workbooks.DEFAULT_STATE', state), \
                    patch('norway.reporting.DEFAULT_PRODUCTION',reference_paths['production']), \
                    patch('norway.reporting.DEFAULT_FLOWS',reference_paths['flows']), \
                    patch('norway.ui_session.calculate', side_effect=AssertionError('Rerun must reuse saved evidence')) as calculate, \
                    patch('norway.ui_session.ingest', side_effect=AssertionError('Implicit ingestion forbidden')) as register, \
                    patch('norway.maintenance_loading.load', side_effect=lambda state,bundle,**kw:bundle) as maintenance_load, \
                    patch('norway.sources.connection', side_effect=AssertionError('Implicit external retrieval forbidden')):
                at = AppTest.from_file(str(ROOT / 'norway/dashboard.py'))
                at.session_state['review_bundle']=bundle
                at.session_state['verified_workbook_hashes']={role:source['sha256'] for role,source in bundle['sources'].items()}
                at.run(timeout=90)
                self.assertEqual(len(at.exception), 0, list(at.exception))
                self.assertEqual([x.value for x in at.header], ['Production'])
                self.assertTrue(any('Latest observation 2026-10-19 · Unverified.' in x.value for x in at.caption))
                self.assertFalse(any(x.label == 'Force refresh' for x in at.button))
                self.assertFalse(any(x.label == 'Register new workbook snapshot' for x in at.button))
                self.assertTrue(any(x.label == 'Illustrative month-end average' and x.value == '331.29' for x in at.metric))
                headings = [x.value for x in at.markdown if x.value.startswith('### ')]
                self.assertEqual(headings, ['### Production outlook','### Maintenance forecast',
                    '### Forecast discrepancy waterfall','### Field adjustments'])
                self.assertTrue(any(x.value == '+4.65 mcm/d' for x in at.metric))
                table = next(table.value for table in at.dataframe if table.key and table.key.startswith('_field_editor_'))
                self.assertEqual(list(table.columns),['Include','Field','Workbook','Suggested','Status','Inspect','My forecast','Change'])
                halten = table.loc[table['Field']=='Halten Øst'].iloc[0]
                self.assertAlmostEqual(halten['Suggested']-halten['Workbook'],1.7433391095)
                self.assertIn('Conditional',halten['Status'])
                self.assertFalse(table['Include'].any())
                self.assertTrue({'Fram','Vega'} <= set(table['Field']))
                self.assertTrue(any(x.label=='More adjustment options' for x in at.expander))
                def production_lines():
                    chart=next(json.loads(x.proto.spec) for x in at.get('plotly_chart') if 'MTD average' in x.proto.spec)
                    return {t['name']:t for t in chart['data']}
                original_lines=production_lines()
                self.assertEqual(f"{original_lines['MTD average']['y'][-1]:.2f}",'331.29')
                first_field = table.iloc[0]
                field_edit(at,first_field['Field'],{'Include':True})
                scope = at.session_state['active_draft_scope']
                model = at.session_state['scenario_drafts'][scope]
                self.assertEqual(model['active_fields'][table.index[0]],first_field['Suggested'])
                self.assertEqual(history.proposals(state),[],'Selection is local, not an approval or save')
                self.assertEqual(production_lines(),original_lines,'Field changes preserve the original accounting target and actuals')
                next(x for x in at.button if x.label=='Reset').click().run(timeout=90)
                self.assertTrue(any(x.label=='Simulated workbook change' and x.value=='+0.00' for x in at.metric))
                # Explicit date changes perform one offline recalculation; page
                # changes themselves must continue reusing the active context.
                with patch('norway.ui_session.calculate',side_effect=calculate_review):
                    next(x for x in at.button if x.label=='Settings').click().run(timeout=90)
                    self.assertTrue(next(x for x in at.text_input if x.label=='Production workbook').value.endswith('Norwegian production model.xlsx'))
                    next(x for x in at.date_input if x.label=='Review as-of date').set_value(datetime(2026,10,15).date())
                    next(x for x in at.button if x.label=='Apply reporting period').click().run(timeout=90)
                    self.assertEqual(at.session_state['review_bundle']['requested_as_of'],'2026-10-15')
                    self.assertTrue(any(x.label=='Actual MTD production' and x.value=='330.22 mcm/d' for x in at.metric))
                    self.assertEqual(f"{production_lines()['MTD average']['y'][-1]:.2f}",'330.22')
                    at.switch_page('maintenance_page.py').run(timeout=90)
                    self.assertTrue(any('16 days remaining' in x.value for x in at.caption))
                    at.switch_page('production_page.py').run(timeout=90)
                    next(x for x in at.button if x.label=='Settings').click().run(timeout=90)
                    next(x for x in at.button if x.label=='Reset to workbook dates').click().run(timeout=90)
                    self.assertEqual(at.session_state['review_bundle']['requested_as_of'],'2026-10-19')
                    self.assertTrue(any(x.label=='Simulated workbook change' and x.value=='+0.00' for x in at.metric))
                    self.assertEqual(production_lines(),original_lines,'Reset restores the workbook-date chart')
                self.assertTrue(any('Required remaining-day average' in x.proto.spec for x in at.get('plotly_chart')))
                self.assertFalse(any('Conditional remaining production' in x.proto.spec for x in at.get('plotly_chart')))
                self.assertTrue(any(x.label == 'Required remaining-day average' and x.value == '319.27' for x in at.metric))
                self.assertFalse(any('Target residual' in x.value for x in at.caption))
                self.assertEqual(len(at.get('json')), 0)
                self.assertEqual(len(at.get('code')), 0)
                self.assertFalse(any(x.label in ('Forecast additional maintenance: gas-impact method','Forecast additional maintenance case') for x in at.selectbox))
                self.assertFalse(any(x.label in ('Assumed effective loss share (%)','Other operating loss (mcm/d over remaining days)') for x in at.number_input))
                next(x for x in at.button if x.label=='Adjust assumption').click().run(timeout=90)
                self.assertEqual([x.value for x in at.header],['Maintenance'])
                next(x for x in at.number_input if x.label == 'Other operating loss (mcm/d over remaining days)').set_value(2.).run(timeout=90)
                at.switch_page('production_page.py').run(timeout=90)
                self.assertTrue(any(x.label == 'Illustrative month-end average' and x.value == '330.51' for x in at.metric))
                self.assertEqual(production_lines(),original_lines,'Maintenance changes the illustration, not the accounting benchmark')
                at.switch_page('maintenance_page.py').run(timeout=90)
                next(x for x in at.number_input if x.label == 'Other operating loss (mcm/d over remaining days)').set_value(5.).run(timeout=90)
                at.switch_page('production_page.py').run(timeout=90)
                self.assertTrue(any(x.label == 'Illustrative month-end average' and x.value == '329.35' for x in at.metric))
                bridge_fig = next(json.loads(x.proto.spec) for x in at.get('plotly_chart') if 'waterfall' in x.proto.spec)
                self.assertEqual(bridge_fig['data'][0]['text'][-1], '+2.72')
                at.switch_page('flows_page.py').run(timeout=90)
                at.switch_page('production_page.py').run(timeout=90)
                at.switch_page('maintenance_page.py').run(timeout=90)
                self.assertEqual(next(x for x in at.number_input if x.label == 'Other operating loss (mcm/d over remaining days)').value, 5.)
                next(x for x in at.number_input if x.label == 'Other operating loss (mcm/d over remaining days)').set_value(0.).run(timeout=90)
                at.switch_page('maintenance_page.py').run(timeout=90)
                self.assertEqual([x.value for x in at.header],['Maintenance'])
                self.assertEqual(len(at.get('json')),0)
                next(x for x in at.number_input if x.label == 'Scheduled production loss (mcm/d over remaining days)').set_value(5.).run(timeout=90)
                next(x for x in at.button if x.label == 'Save maintenance draft').click().run(timeout=90)
                maintenance_draft = history.proposals(state)[-1]
                self.assertEqual(maintenance_draft['kind'],'maintenance')
                self.assertEqual(maintenance_draft['maintenance_scenario']['controls']['scheduled_loss_mcm_d'],5.)
                at.switch_page('production_page.py').run(timeout=90)
                self.assertTrue(any(x.label == 'Illustrative month-end average' and x.value == '329.35' for x in at.metric))
                at.switch_page('flows_page.py').run(timeout=90)
                self.assertEqual([x.value for x in at.header], ['Flows'])
                self.assertEqual(len(at.get('json')), 0)
                aa = next(x for x in at.number_input if x.label == 'France / Belgium')
                aa.set_value(-2.).run(timeout=90)
                self.assertTrue(any('no effect' in x.value for x in at.caption))
                next(x for x in at.button if x.label == 'Save draft').click().run(timeout=90)
                self.assertEqual(history.proposals(state)[-1]['kind'], 'flows')
                at.switch_page('reviews_page.py').run(timeout=90)
                self.assertEqual([x.value for x in at.header], ['Reviews'])
                self.assertEqual(len(at.get('json')), 0)
                next(x for x in at.button if x.label == 'Export analysis for ChatGPT').click().run(timeout=90)
                exported = json.loads(at.session_state['prepared_bundle']['payload'])
                inputs = exported['production']['conditional_forecast']['inputs']['assumptions']
                self.assertEqual(inputs['losses'][-1]['classification'], 'planned')
                self.assertAlmostEqual(exported['production']['conditional_forecast']['incremental_planned_full_month_loss_mcm_d'], 5 * 12 / 31)
                self.assertEqual(exported['export_kind'], 'compact decision evidence')
                with history.database(state) as db:
                    stored = json.loads(db.execute('SELECT payload FROM runs WHERE id=?', (exported['run_id'],)).fetchone()[0])
                self.assertEqual(stored['production']['conditional_forecast']['inputs']['assumptions'], inputs)
                self.assertEqual(stored['source_run_id'], bundle['run_id'])
                next(x for x in at.text_input if x.label == 'Reason').set_value('Analyst reviewed arithmetic')
                next(x for x in at.button if x.label == 'Record decision').click().run(timeout=90)
                self.assertEqual(history.history(state)[-1]['status'], 'accepted')
                at.switch_page('flows_page.py').run(timeout=90)
                self.assertEqual(next(x for x in at.number_input if x.label == 'France / Belgium').value, -2.)
                next(x for x in at.number_input if x.label == 'Netherlands / Germany').set_value(200.).run(timeout=90)
                self.assertTrue(any('capacity exceeded' in x.value for x in at.markdown))
                next(x for x in at.button if x.label == 'Reset scenario').click().run(timeout=90)
                self.assertEqual(next(x for x in at.number_input if x.label == 'France / Belgium').value, -3.)
                at.switch_page('production_page.py').run(timeout=90)
                original = next(f['cached_mcm_d'] for f in at.session_state['review_bundle']['production']['field_registry']
                    if f['field'].title()=='Ormen Lange')
                target = original + .3
                field_edit(at,'Ormen Lange',{'Include':True,'My forecast':target})
                self.assertFalse(at.exception,list(at.exception))
                self.assertTrue(any(x.label == 'Simulated workbook change' and x.value == '+0.30' for x in at.metric))
                bridge_fig = next(json.loads(x.proto.spec) for x in at.get('plotly_chart') if 'waterfall' in x.proto.spec)
                self.assertEqual(bridge_fig['data'][0]['text'][-1], '+2.42')
                self.assertTrue(any(x.label == 'Illustrative month-end average' and x.value == '329.35' for x in at.metric))
                next(x for x in at.button if x.label == 'Save draft').click().run(timeout=90)
                saved = history.proposals(state)[-1]
                self.assertEqual(saved['kind'], 'production')
                self.assertEqual(saved['reporting_month'], '2026-10')
                self.assertFalse(saved['applied'])
                at.switch_page('flows_page.py').run(timeout=90)
                at.switch_page('production_page.py').run(timeout=90)
                self.assertEqual(next(value for column,value in at.session_state['scenario_drafts'][at.session_state['active_draft_scope']]['active_fields'].items()),target)
                next(x for x in at.button if x.label == 'Reset').click().run(timeout=90)
                self.assertFalse(any(x.label=='Other operating loss (mcm/d over remaining days)' for x in at.number_input))
                self.assertTrue(any(x.label == 'Illustrative month-end average' and x.value == '329.35' for x in at.metric))
                at.switch_page('reviews_page.py').run(timeout=90)
                next(x for x in at.selectbox if x.label == 'Saved scenario').select(maintenance_draft['proposal_id']).run(timeout=90)
                next(x for x in at.text_input if x.label == 'Reason').set_value('Use saved maintenance assumptions')
                next(x for x in at.button if x.label == 'Record decision').click().run(timeout=90)
                self.assertEqual(history.history(state)[-1]['status'],'accepted')
                at.switch_page('production_page.py').run(timeout=90)
                self.assertTrue(any(x.label == 'Illustrative month-end average' and x.value == '329.35' for x in at.metric))
                next(x for x in at.button if x.label == 'Settings').click().run(timeout=90)
                self.assertTrue(any(x.label == 'Register new workbook snapshot' for x in at.button))
                next(x for x in at.text_input if x.label == 'Reporting month').set_value('2026-11').run(timeout=90)
                self.assertEqual(at.session_state['review_bundle']['reporting_month'], '2026-10')
                calculate.assert_not_called()
                register.assert_not_called()
                self.assertEqual(len(at.exception), 0, list(at.exception))
                # The dialog remains open on full reruns until a deliberate dismissal/action.
                next(x for x in at.button if x.label == 'Settings').click().run(timeout=90)
                with patch('norway.ui_session.update_external', return_value=bundle) as update:
                    next(x for x in at.button if x.label == 'Update external data').click().run(timeout=90)
                    update.assert_called_once()
                next(x for x in at.button if x.label == 'Settings').click().run(timeout=90)
                with patch('norway.ui_session.register_inputs', return_value=bundle) as explicit_register:
                    next(x for x in at.button if x.label == 'Register new workbook snapshot').click().run(timeout=90)
                    explicit_register.assert_called_once()
                self.assertEqual(maintenance_load.call_count,2,'One bounded load for each missing source/date context, not each page')
            self.assertEqual(hashes, [digest(p) for p in originals])


if __name__ == '__main__':
    unittest.main()


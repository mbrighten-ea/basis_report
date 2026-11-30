"""Lean navigation and evidence-on-demand preserve the scenario workbench."""
import json
from copy import deepcopy
import unittest
from unittest.mock import patch

import streamlit as st
from streamlit.testing.v1 import AppTest

from norway import field_evidence, field_scenarios, ui
from norway.tests import test_workbook_refresh as workbook_tests
from norway.workbooks import ROOT, digest


class SimplificationTests(unittest.TestCase):
    setUp = workbook_tests.WorkbookRefreshTests.setUp
    write = workbook_tests.WorkbookRefreshTests.write
    load = workbook_tests.WorkbookRefreshTests.load

    def test_four_pages_and_reviews_do_not_build_hidden_exports(self):
        originals = {role: digest(path) for role, path in self.paths.items()}
        with patch('norway.workbooks.DEFAULT_STATE', self.state), \
                patch('norway.maintenance_loading.load', side_effect=lambda state, bundle, **kwargs: bundle), \
                patch('streamlit.navigation', wraps=st.navigation) as navigation:
            app = AppTest.from_file(str(ROOT / 'norway/dashboard.py'), default_timeout=60).run()
            self.assertFalse(app.exception, list(app.exception))
            self.assertEqual([page.title for page in navigation.call_args.args[0]],
                ['Production', 'Fields', 'Maintenance', 'Reviews'])
            self.assertFalse(app.metric)
            self.assertFalse(app.get('json'))
            with self.assertRaises(ValueError):
                app.switch_page('flows_page.py')
            with patch('norway.history.history') as history, \
                    patch('norway.review.export') as export, \
                    patch('norway.review_methods.exportable') as exportable:
                app.switch_page('reviews_page.py').run()
                app.run()
                self.assertFalse(app.exception, list(app.exception))
                history.assert_not_called()
                export.assert_not_called()
                exportable.assert_not_called()
            self.assertFalse(app.dataframe)
            self.assertFalse(app.get('form'))
            self.assertFalse(app.get('json'))
            self.assertFalse(app.expander)
            self.assertEqual([item.label for item in app.file_uploader], ['Proposed adjustments file'])
        self.assertEqual(originals, {role: digest(path) for role, path in self.paths.items()})

    def test_evidence_is_lazy_and_maintenance_controls_survive_closing(self):
        with patch('norway.workbooks.DEFAULT_STATE', self.state), \
                patch('norway.maintenance_loading.load', side_effect=lambda state, bundle, **kwargs: bundle):
            app = AppTest.from_file(str(ROOT / 'norway/dashboard.py'), default_timeout=60).run()
            self.assertFalse(app.exception, list(app.exception))
            with patch('norway.ui.maintenance_case_metrics', wraps=ui.maintenance_case_metrics) as source:
                app.run()
                source.assert_not_called()
                app.session_state['production_evidence'] = True
                app.run()
                self.assertFalse(app.exception, list(app.exception))
                source.assert_called_once()
            app.switch_page('fields_page.py').run()
            with patch('norway.field_evidence.supporting_chart', wraps=field_evidence.supporting_chart) as supporting:
                app.run()
                supporting.assert_not_called()
                app.session_state['field_evidence'] = True
                app.run()
                self.assertFalse(app.exception, list(app.exception))
                supporting.assert_called_once()
            app.switch_page('maintenance_page.py').run()
            self.assertFalse(app.exception, list(app.exception))
            with patch('norway.ui.maintenance_history_chart', wraps=ui.maintenance_history_chart) as historical:
                app.run()
                historical.assert_not_called()
                app.session_state['maintenance_history'] = True
                app.run()
                self.assertFalse(app.exception, list(app.exception))
                historical.assert_called_once()
            app.session_state['maintenance_assumptions'] = True
            app.run()
            self.assertFalse(app.exception, list(app.exception))
            next(item for item in app.selectbox if item.label == 'Forecast method').select('Median').run()
            app.session_state['maintenance_assumptions'] = False
            app.run()
            self.assertFalse(any(item.label == 'Forecast method' for item in app.selectbox))
            app.session_state['maintenance_assumptions'] = True
            app.run()
            self.assertEqual(next(item.value for item in app.selectbox if item.label == 'Forecast method'), 'Median')

    def test_field_focus_search_and_show_all_preserve_hidden_selections(self):
        original_package = field_scenarios.recommended_package

        def focused_package(*args, **kwargs):
            package = deepcopy(original_package(*args, **kwargs))
            for row in package['inventory']:
                row['independent_change_mcm_d'] = .1 if row['column'] == 'J' else 0.
            return package

        with patch('norway.workbooks.DEFAULT_STATE', self.state), \
                patch('norway.maintenance_loading.load', side_effect=lambda state, bundle, **kwargs: bundle), \
                patch('norway.field_scenarios.recommended_package', side_effect=focused_package):
            app = AppTest.from_file(str(ROOT / 'norway/dashboard.py'), default_timeout=60).run()
            self.assertFalse(app.exception, list(app.exception))

            def editor():
                return next(item.value for item in app.dataframe if item.key and item.key.startswith('_field_editor_'))

            self.assertEqual(list(editor().index), ['J'])
            next(item for item in app.checkbox if item.label == 'Show all eligible fields').check().run()
            self.assertGreater(len(editor()), 1)
            other = next(column for column in editor().index if column != 'J')
            name = editor().loc[other, 'Field']
            model = app.session_state['scenario_drafts'][app.session_state['active_draft_scope']]
            _, bundle, books = app.session_state['_review_context']
            field_scenarios.editor_changes(model, [other], {0: {'Change': .01, 'Apply': True}})
            self.assertTrue(field_scenarios.update(model, bundle, books, field_scenarios.catalogue(bundle['production']['candidates'])))
            next(item for item in app.checkbox if item.label == 'Show all eligible fields').uncheck().run()
            self.assertEqual(set(editor().index), {'J', other})
            next(item for item in app.text_input if item.label == 'Search fields').set_value(name).run()
            self.assertEqual(list(editor().index), [other])
            self.assertAlmostEqual(model['simulation']['gassco_change_mcm_d'], .01)
            next(item for item in app.text_input if item.label == 'Search fields').set_value('not a field').run()
            self.assertFalse(any(item.key and item.key.startswith('_field_editor_') for item in app.dataframe))
            self.assertAlmostEqual(model['simulation']['gassco_change_mcm_d'], .01)
            next(item for item in app.text_input if item.label == 'Search fields').set_value('').run()
            self.assertEqual(set(editor().index), {'J', other})


def test_daily_production_uses_lines_without_redundant_markers():
    from norway.tests.test_production_chart import synthetic
    diagnostics, daily, expectation = synthetic('2026-11', 5)
    figure = ui.production_chart(daily, expectation, diagnostics['forecast_mcm_d'])
    actual = next(trace for trace in figure.data if trace.name == 'Daily production')
    assert actual.mode == 'lines'
    assert list(actual.y[:5]) == [row['actual_mcm_d'] for row in daily]
    assert not actual.connectgaps
    encoded = json.loads(figure.to_json())
    assert encoded['layout']['margin']['t'] <= 16
    assert encoded['layout']['margin']['b'] <= 76
    diagnostics, daily, expectation = synthetic('2026-11', 1)
    figure = ui.production_chart(daily, expectation, diagnostics['forecast_mcm_d'])
    assert figure.data[0].mode == 'markers'
    assert figure.data[0].y[0] == daily[0]['actual_mcm_d']


def test_paired_maintenance_plot_keeps_known_loss_and_remaining_allowance_distinct():
    profile = {'2026-11-01': 12., '2026-11-02': 12., '2026-11-03': 4., '2026-11-04': 4.}
    bundle = {'maintenance_workflow': {'accounting': {'daily_loss_mcm_d': profile,
        'selected_nodes': ['Synthetic field'], 'complete_known_adjustment': True}},
        'production': {'diagnostics': {'data_as_of': '2026-11-02'}}}
    bridge = {'maintenance_production_assumption': {'assumed_production_loss_remaining_mcm_d': 2.}}
    figure = ui.workflow_maintenance_chart(bundle, bridge)
    assert list(figure.data[0].y) == list(profile.values())
    assert figure.data[0].fill == 'tozeroy'
    allowance = figure.data[-1]
    assert list(allowance.x) == ['2026-11-03', '2026-11-04']
    assert list(allowance.y) == [6., 6.]
    assert list(allowance.customdata) == [2., 2.]
    assert allowance.line.dash == 'dash'
    assert figure.layout.height == 340
    assert figure.layout.margin.t == 16
    assert figure.layout.margin.b == 76
    bundle['maintenance_workflow']['accounting'].update(selected_nodes=[], complete_known_adjustment=False)
    unavailable = ui.workflow_maintenance_chart(bundle, bridge)
    assert all(value is None for value in unavailable.data[0].y)
    assert all(value is None for value in unavailable.data[-1].y)

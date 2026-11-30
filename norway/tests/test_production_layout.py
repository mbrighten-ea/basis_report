"""Compatibility for the original and two-column satellite-split layouts."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from norway import candidates, field_construction, net_field_scenarios, production, reporting, review, ui_session
from norway.tests import test_workbook_refresh as workbook_tests
from norway.tests.test_workbook_refresh import fixture
from norway.workbooks import ROOT, cell, production_column


def split_layout():
    books = fixture()
    sheet = books['production']['sheets'][production.SHEET]
    def put(address, value, formula=None):
        sheet[address] = {'value': value, 'formula': formula, 'type': None, 'fill': {}}
    aggregates = {column: sheet.pop(column+'100') for column in production.AGGREGATES if column != 'H'}
    actuals = sheet.pop('HP100')
    for address, value in {'GN23': 'ALVE NORD', 'GO23': 'IDUN NORD', 'GP23': 'ØRN',
            'HD23': 'TROLL', 'HI23': 'TOTAL mcm/d', 'HN23': 'Gassco w NPD y/y %',
            'HP23': 'GASSCO mcm/d', 'HR23': 'Current month'}.items():
        put(address, value)
    book = books['production']
    for column, entry in aggregates.items():
        sheet[production_column(book, column)+'100'] = entry
    put('HI100', 14.5, '=HD100')
    put('HP100', 14.5, '=HI100')
    put('HO100', 14.5*sheet['D100']['value']/1000, '=HP100*D100/1000')
    put('HN100', 9.8, '=9.8')
    sheet['HR100'] = actuals
    for column, value in (('GN', 1.), ('GO', 2.), ('GP', 3.)):
        put(column+'100', value, f'={value}+0')
    put('HH100', 6., '=SUM(GN100:GP100)')
    put('HI100', 20.5, '=HD100+HH100')
    put('HP100', 20.5, '=HI100')
    put('HO100', 20.5*sheet['D100']['value']/1000, '=HP100*D100/1000')
    return books


class ProductionLayoutTests(unittest.TestCase):
    def test_original_layout_retains_addresses_and_forecast(self):
        books = fixture()
        book = books['production']
        self.assertEqual(production.forecast_address(book, 100), 'HN100')
        self.assertEqual(production.actuals_address(book, 100), 'HP100')
        self.assertEqual(production.aggregate_columns(book), production.AGGREGATES)
        ui_session.validate_current_pair(books)

    def test_split_layout_validates_and_discovers_all_three_fields(self):
        books = split_layout()
        original = deepcopy(books)
        book = books['production']
        ui_session.validate_current_pair(books)
        self.assertEqual(production.forecast_address(book, 100), 'HP100')
        self.assertEqual(production.actuals_address(book, 100), 'HR100')
        self.assertEqual(reporting.discover(books)['production_row'], 100)
        self.assertTrue(reporting.discover(books)['production_mtd_matches_tracking'])
        fields = production.registry(book, 100)
        self.assertEqual({field['field'] for field in fields if field['column'] in ('GN', 'GO', 'GP')},
            {'ALVE NORD', 'IDUN NORD', 'ØRN'})
        self.assertEqual(field_construction.aggregate_coefficients(book, 100,
            [field['column'] for field in fields]), {'J': 1, 'K': 1, 'GN': 1, 'GO': 1, 'GP': 1})
        self.assertEqual(books, original)

    def test_manual_and_net_scenarios_use_real_shifted_addresses(self):
        book = split_layout()['production']
        fields = production.registry(book, 100)
        manual = candidates.simulate(book, 100,
            [{'cell': 'Production mcm_d!GO100', 'after': .75}], fields)
        self.assertEqual(manual['gassco_mcm_d'], 21.25)
        self.assertEqual(manual['gassco_change_mcm_d'], .75)
        self.assertEqual(manual['predicted_cells']['Production mcm_d!HP100'], 21.25)
        self.assertNotIn('Production mcm_d!HN100', manual['predicted_cells'])
        selected = next(field for field in fields if field['column'] == 'GP')
        selected.update(pipeline_coefficient=1, case_review={'generated_evidence': {
            'source': {'scope': ['ØRN']}, 'scope_issues': [], 'event_constraints': {}},
            'decision': {'adjustment_ranges': {}}})
        selected['operational_evidence'] = {'matching_events': [], 'event_read_available': True,
            'coverage_warnings': []}
        diagnostics = production.diagnostics(20.5, 24.5, '2026-10', ['2026-10-01'])
        options = {'GP': {'scenario_available': True, 'field_evaluations': [{
            'adjustment_range': {'minimum_forecast_mcm_d': 0., 'maximum_forecast_mcm_d': None},
            'proposed_output_mcm_d': 3.}]}}
        net = net_field_scenarios.simulate(book, 100, fields,
            {'GP': {'include': True, 'forecast': 2.5}}, options, diagnostics)
        self.assertEqual(net['gassco_change_mcm_d'], -.5)
        self.assertEqual(net['gassco_mcm_d'], 20.)
        self.assertEqual(net['predicted_cells']['Production mcm_d!HP100'], 20.)
        self.assertEqual(cell(book, production.SHEET, 'HP100'), 20.5)

    def test_incomplete_or_unknown_shift_fails_closed(self):
        books = split_layout()
        del books['production']['sheets'][production.SHEET]['HR23']
        with self.assertRaisesRegex(ValueError, 'Unsupported production workbook column layout'):
            review.validate(books, '2026-10')


class SplitLayoutDashboardTests(unittest.TestCase):
    setUp = workbook_tests.WorkbookRefreshTests.setUp
    write = workbook_tests.WorkbookRefreshTests.write

    def test_production_total_and_new_field_page_after_reload(self):
        from streamlit.testing.v1 import AppTest
        self.books = split_layout()
        self.write()
        with patch('norway.workbooks.DEFAULT_STATE', self.state), \
             patch('norway.maintenance_loading.load', side_effect=lambda state, bundle, **kwargs: bundle):
            app = AppTest.from_file(str(ROOT/'norway/dashboard.py')).run(timeout=60)
            self.assertFalse(app.exception, list(app.exception))
            self.assertTrue(any('Workbook forecast **20.5 mcm/d**' in item.value for item in app.markdown))
            app.switch_page('fields_page.py').run(timeout=60)
            self.assertFalse(app.exception, list(app.exception))
            selector = next(select for select in app.selectbox if select.label == 'Field')
            selector.select('GO').run(timeout=60)
            self.assertFalse(app.exception, list(app.exception))
            self.assertEqual(app.session_state['inspection_column'], 'GO')
            self.assertTrue(any('Workbook forecast **2 mcm/d**' in caption.value for caption in app.caption))


def conditional_caption_script():
    from norway import production_page
    assumption = 'Reviewed Sleipner notices assume the D7A local export stream and α=1.00.'
    production_page.conditional_notice_captions([
        {'event_id': '2026-378', 'revision': 1, 'conditional_mapping': assumption},
        {'event_id': '2026-379', 'revision': 2, 'conditional_mapping': assumption},
        {'event_id': '2026-400', 'revision': 1}])


def test_conditional_assumption_names_every_covered_notice_once():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_function(conditional_caption_script).run()
    assert not app.exception, list(app.exception)
    assert [item.value for item in app.caption] == [
        'Applies to 2026-378 rev. 001, 2026-379 rev. 002. '
        'Reviewed Sleipner notices assume the D7A local export stream and α=1.00.']


def test_unresolved_reasons_read_as_distinct_sentences():
    from norway.production_page import unresolved_sentences
    assert unresolved_sentences(['Sleipner blocked. Not reviewed: x.', 'Troll unresolved (a)', 'Troll unresolved (a)']) == \
        'Sleipner blocked. Not reviewed: x. Troll unresolved (a).'


def test_input_uncertainty_notes_name_revision_provisional_basis_and_sensitivities():
    from norway.production_page import input_uncertainty_notes
    notes = input_uncertainty_notes([
        {'event_id': '2026-379', 'revision': 3, 'end_exclusive_utc': '2026-11-27T05:00:00+00:00',
         'd7a_duration_revised': True, 'd7a_reviewed_revision': 2, 'd7a_reviewed_end_utc': '2026-11-26T05:00:00+00:00',
         'input_sensitivities': [{'kind': 'uncertain_duration', 'remark': 'Uncertain duration',
             'notified_end_utc': '2026-11-27T05:00:00+00:00', 'target_change_mcm_d': -0.7625}]},
        {'event_id': '2026-380', 'revision': 2, 'input_sensitivities': [{'kind': 'source_inconsistency',
            'central_basis': 'notified unavailable', 'central_unavailable_mcm_d': 17., 'technical_mcm_d': 137.3,
            'available_mcm_d': 121.3, 'implied_unavailable_mcm_d': 16.000000000000014,
            'alternative_unavailable_mcm_d': 16.000000000000014, 'target_change_mcm_d': 0.0044872}]},
        {'event_id': '2026-378', 'revision': 1, 'd7a_duration_revised': False}])
    assert notes == [
        '2026-379 rev. 003: end revised to 27 Nov 05:00 UTC (reviewed rev. 002 ended 26 Nov 05:00 UTC); '
        'the D7A treatment is kept and the loss is recalculated.',
        '2026-379 rev. 003: source states "Uncertain duration". Notified to 27 Nov 05:00 UTC; '
        'if it continued to month end the target would change by -0.762 mcm/d.',
        'Provisional: 2026-380 rev. 002 uses the notified unavailable capacity of 17 mcm/d. The notice is '
        'inconsistent: 137.3 − 121.3 = 16. Using 16 would change the target by +0.00449 mcm/d.']


def detailed_caption_script():
    from norway import production_page
    production_page.conditional_notice_captions([
        {'event_id': '2026-378', 'revision': 1, 'conditional_mapping': 'D7A assumption.',
         'physical_reason': 'Meter remains unconfirmed.', 'normal_throughput_mcm_d': 14.681454,
         'assumed_fields': ['SLEIPNER', 'GUNGNE']}], detail=True)


def test_maintenance_evidence_keeps_attribution_caveat_and_feed_reference():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_function(detailed_caption_script).run()
    assert not app.exception, list(app.exception)
    assert [item.value for item in app.caption] == [
        'Applies to 2026-378 rev. 001. D7A assumption. Meter remains unconfirmed.',
        'Workbook feed reference 14.681454 mcm/d (SLEIPNER, GUNGNE).']

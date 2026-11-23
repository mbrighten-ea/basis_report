"""Accounting boundaries, seasonal risk, balancing assumptions and import gates."""
from report_outputs import temporary_directory
from contextlib import contextmanager
import copy
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import pandas as pd

from norway import candidates, forecast, history, maintenance, production, production_page, ui
from norway.workbooks import ROOT


class DecisionMathTests(unittest.TestCase):
    def setUp(self):
        self.daily = [{'date': f'2026-10-{i:02}', 'actual_mcm_d': 330.} for i in range(1, 20)]
        self.d = production.diagnostics(320., 330., '2026-10', [r['date'] for r in self.daily])

    def test_bridge_day_weighting_then_field_revision(self):
        b = forecast.discrepancy_bridge(self.d, self.daily, {'basis': 'Analyst net rate', 'remaining_net_rate_mcm_d': 325}, 2, 1.5)
        expected = (330 * 19 + (325 - 2) * 12) / 31
        self.assertAlmostEqual(b['remaining_difference_mcm_d'], expected - 320)
        self.assertAlmostEqual(b['unexplained_residual_mcm_d'], expected - 320 - 1.5)
        self.assertAlmostEqual(10 + b['remaining_rate_effect_mcm_d'] - b['additional_full_month_loss_mcm_d'], expected - 320)
        self.assertAlmostEqual(b['required_remaining_rate_mcm_d'], (31 * 320 - 19 * 330) / 12)
        self.assertFalse(b['applied'])

    def test_october_requires_future_inputs_and_keeps_field_simulation_separate(self):
        daily = [{'date': f'2026-10-{i:02}', 'actual_mcm_d': 331.2857894736842} for i in range(1, 20)]
        d = production.diagnostics(326.6342372265713, 331.2857894736842, '2026-10', [r['date'] for r in daily])
        b = forecast.discrepancy_bridge(d, daily)
        self.assertAlmostEqual(b['observed_mtd_discrepancy_mcm_d'], 4.6515522471129)
        self.assertAlmostEqual(b['required_remaining_rate_mcm_d'], 319.26927950197586)
        self.assertEqual(b['production_change_components'], [])
        self.assertIsNone(b['remaining_rate_effect_mcm_d'])
        self.assertNotIn('calendar_weighting_effect_mcm_d', b)
        self.assertIsNone(b['unexplained_residual_mcm_d'])
        inputs={'basis':'Synthetic flat future workbook path','remaining_net_rate_mcm_d':d['forecast_mcm_d']}
        for loss in (2.,5.):
            residual=4.6515522471129*19/31-loss*12/31
            before = forecast.discrepancy_bridge(d, daily, inputs, additional_loss_mcm_d=loss)
            after = forecast.discrepancy_bridge(d, daily, inputs, additional_loss_mcm_d=loss, field_revision_mcm_d=1.2)
            self.assertAlmostEqual(before['remaining_difference_mcm_d'], residual)
            self.assertAlmostEqual(before['additional_full_month_loss_mcm_d'], loss * 12 / 31)
            self.assertEqual(before['scenario_outlook'], after['scenario_outlook'])
            self.assertAlmostEqual(after['simulated_workbook_forecast_mcm_d'], d['forecast_mcm_d'] + 1.2)
            self.assertAlmostEqual(after['unexplained_residual_mcm_d'], residual - 1.2)

    def test_scheduled_and_additional_losses_have_explicit_weighted_contributions(self):
        b = forecast.discrepancy_bridge(self.d, self.daily, {'basis':'Synthetic explicit future net input','remaining_net_rate_mcm_d':330.}, additional_loss_mcm_d=2., scheduled_loss_mcm_d=3.)
        self.assertEqual(len(b['production_change_components']), 2)
        self.assertAlmostEqual(sum(c['full_month_change_mcm_d'] for c in b['production_change_components']), -5 * 12 / 31)
        self.assertAlmostEqual(b['remaining_difference_mcm_d'], 10 - 5 * 12 / 31)
        self.assertEqual({c['classification'] for c in b['production_change_components']}, {'planned', 'operational'})

    def test_field_forecast_is_a_continuous_scenario_with_actuals_preserved(self):
        rows = [{'month': '2026-07', 'observed_mcm_d': 9.126, 'modelled_mcm_d': None},
            {'month': '2026-09', 'observed_mcm_d': None, 'modelled_mcm_d': 7.798},
            {'month': '2026-10', 'observed_mcm_d': None, 'modelled_mcm_d': 6.003},
            {'month': '2026-11', 'observed_mcm_d': None, 'modelled_mcm_d': 7.694}]
        fig = ui.field_chart(rows, '2026-10', 7.7)
        scenario = next(t for t in fig.data if t.name == 'Proposed forecast')
        self.assertEqual(scenario.mode, 'lines')
        self.assertEqual(scenario.line.dash, 'dot')
        self.assertEqual(scenario.line.color, ui.RED)
        self.assertEqual(list(scenario.y), [7.7, 7.694])
        self.assertEqual(next(t for t in fig.data if t.name == 'Confirmed actuals').y[0], 9.126)

    def test_negative_gap_and_full_month(self):
        daily = [{**r, 'actual_mcm_d': 310} for r in self.daily]
        d = production.diagnostics(320, 310, '2026-10', [r['date'] for r in daily])
        b = forecast.discrepancy_bridge(d, daily, {'basis':'Synthetic flat future workbook path','remaining_net_rate_mcm_d':320.}, additional_loss_mcm_d=2, field_revision_mcm_d=-3)
        self.assertLess(b['remaining_difference_mcm_d'], 0)
        self.assertAlmostEqual(b['unexplained_residual_mcm_d'], b['remaining_difference_mcm_d'] + 3)
        daily = [{'date': f'2026-10-{i:02}', 'actual_mcm_d': 330} for i in range(1, 32)]
        d = production.diagnostics(320, 330, '2026-10', [r['date'] for r in daily])
        result = forecast.month_end(d, daily)
        self.assertIsNone(result['required_remaining_rate_mcm_d'])
        self.assertFalse(any(t.name == 'Required remaining-day average' for t in ui.production_chart(daily, result, 320).data))

    def test_chart_separates_requirement_reference_and_evidence(self):
        base = forecast.month_end(self.d, self.daily)
        fig = ui.production_chart(self.daily, base, 320)
        self.assertEqual([t.name for t in fig.data], ['Daily production','MTD average','Workbook forecast','Required remaining rate'])
        self.assertEqual(fig.data[2].line.color, ui.BLUE)
        self.assertEqual(list(fig.data[2].y), [320, 320])
        estimate = {'value_type': 'independent production estimate', 'evidence': ['Verified net production schedule'],
            'remaining_daily_production': [{'date': day, 'expected_mcm_d': 325 + i} for i, day in enumerate(base['inputs']['remaining_dates'])]}
        fig = ui.production_chart(self.daily, base, 320, estimate)
        self.assertEqual(len(fig.data),4,'Independent estimates remain outside this simplified chart')
        incomplete = forecast.month_end(self.d, self.daily[1:])
        self.assertFalse(any(t.name == 'Required remaining-day average' for t in ui.production_chart(self.daily[1:], incomplete, 320).data))

    def test_seasonal_capacity_estimate_is_not_production_loss(self):
        e = {'remaining_scheduled_mean_mcm_d': 25, 'historical_additions': {'summary_supported': True,
            'as_of_day': 19, 'median': 2.106451612903226, 'sample_count': 5,
            'samples': [{'remaining_month_addition_mcm_d_equivalent': v} for v in [-.4, 1, 2.106451612903226, 4, 9]]}}
        r = maintenance.remaining_assessment(e, self.d)
        self.assertAlmostEqual(r['additional_capacity_remaining_rate_mcm_d'], 5.441666666666666)
        self.assertIsNone(r['incremental_production_loss_mcm_d'])
        self.assertIsNone(r['additional_unplanned_capacity_mcm_d'])
        self.assertFalse(r['applied_to_production'])
        e['historical_additions']['as_of_day'] = 20
        self.assertFalse(maintenance.remaining_assessment(e, self.d)['supported'])
        self.assertFalse(maintenance.remaining_assessment({}, self.d)['supported'])

    def test_flow_study_preserves_historical_cutoffs_without_a_loss_conversion(self):
        calls = []
        def read(query, **kwargs):
            calls.append((query, kwargs))
            return {'series_id': '$' + query,
                'fields': {'unit': 'kWh_d', 'frequency': 'daily', 'lifecycle_stage': 'actual'},
                'points': pd.Series([1000.], index=pd.to_datetime(['2025-10-20']))}
        def cache(state, category, identity, loader, force):
            return {'available': True, 'retrieved_at': '2026-10-20T12:00:00Z', 'data': loader()}
        evidence = {'historical_additions': {'samples': [
            {'year': 2025, 'outcome_cutoff': '2025-10-31T23:59:59'},
            {'year': 2026, 'outcome_cutoff': '2026-10-31T23:59:59'}]}}
        with patch('norway.sources.connection', return_value=SimpleNamespace(get_series=read)), \
                patch('norway.sources.cached_read', side_effect=cache):
            study = maintenance.production_impact_assessment(None, evidence, [], '2026-10', '2026-10-19', live=True)
        self.assertEqual(len(calls), 1)
        self.assertIn('@asof:2025-10-31T23:59:59', calls[0][0])
        self.assertEqual(calls[0][1]['dt'], '2025-10-31T23:59:59')
        self.assertEqual(study['partial_route_flow_probes'][0]['point_count'], 1)
        self.assertIsNone(study['capacity_to_production_coefficient'])
        self.assertIsNone(study['independent_production_loss_mcm_d'])
        self.assertFalse(study['calibration_supported'])
        with patch('norway.sources.connection', side_effect=AssertionError('No implicit request')):
            self.assertEqual(maintenance.production_impact_assessment(None, evidence, [], '2026-10', '2026-10-19')['partial_route_flow_probes'], [])


    def test_duva_shared_processing_event_is_a_constraint_not_a_loss(self):
        evidence = {'events': {'available': True, 'data': {'events': [
            {'asset': 'Gjøa', 'end_inclusive': '2026-10-25'}], 'warnings': []}}}
        result = maintenance.field_events(evidence, 'DUVA', '2026-10-19')
        self.assertEqual(result['matching_events'][0]['relationship'], 'shared infrastructure')
        self.assertEqual(result['routing_evidence']['published_date'], '2026-02-20')
        self.assertNotIn('production_loss_mcm_d', result)

    def test_invalid_operating_input_keeps_a_recoverable_draft(self):
        inputs = {'basis': 'Test net outlook', 'remaining_net_rate_mcm_d': 320,
            'remaining_rate_range_mcm_d': [315, 325], 'losses': [{
                'classification': 'planned', 'overlap_group': 'one facility', 'included_in_net_baseline': False,
                'physical_impact_evidence': 'Synthetic net production schedule', 'total_lost_volume_mcm': 120}]}
        outlook = {'forecast_inputs': copy.deepcopy(inputs), 'additional_loss_mcm_d': 0.}
        state = {'rate': 5.}
        with patch('norway.production_page.st.session_state', state):
            production_page.set_rate(outlook, 'rate', self.d, self.daily)
            self.assertEqual(outlook['forecast_inputs'], inputs)
            self.assertIn('not applied', outlook['input_error'])
            state['rate'] = 330.
            production_page.set_rate(outlook, 'rate', self.d, self.daily)
            self.assertNotIn('input_error', outlook)
            self.assertEqual(outlook['forecast_inputs']['remaining_net_rate_mcm_d'], 330)
            self.assertNotIn('remaining_rate_range_mcm_d', outlook['forecast_inputs'])


class ImportValidationTests(unittest.TestCase):
    def test_version_identity_controls_and_proposed_only(self):
        with temporary_directory('norway') as state:
            run = {'run_id': 'r', 'registration_id': 'snapshot', 'reporting_month': '2026-10',
                'sources': {'flows': {'sha256': 'abc'}}, 'validation': {'flows_row': 134}}
            record = {'id': 'snapshot', 'sources': run['sources'], 'original_file_status': {'flows': 'unchanged since registration'}}
            @contextmanager
            def opened(*args):
                yield record, {'flows': {}}
            context = {'registration_id': 'snapshot', 'reporting_month': '2026-10', 'source_hashes': {'flows': 'abc'}}
            doc = {'schema_version': '1.1', 'run_id': 'r', 'context': context, 'recommendations': [
                {'reason': 'Analyst comparison', 'decision': 'accepted', 'changes': [{'cell': 'Forecasts!AA134', 'after': -2}]}]}
            history.save_run(state, run)
            simulated = {'changes': doc['recommendations'][0]['changes'], 'predicted_cells': {}, 'total_supply': 320}
            with patch('norway.history.opened', opened), patch('norway.flows.simulate', return_value=simulated):
                ids = history.import_feedback(state, 'r', doc)
                self.assertEqual(history.history(state)[-1]['status'], 'proposed')
                self.assertTrue(history.proposal(state, ids[0])[0]['input_validation']['verified'])
                for bad in ('Forecasts!AA133', 'Forecasts!E134'):
                    copydoc = copy.deepcopy(doc)
                    copydoc['recommendations'][0]['changes'][0]['cell'] = bad
                    with self.assertRaises(ValueError):
                        history.import_feedback(state, 'r', copydoc)
                copydoc = copy.deepcopy(doc)
                copydoc['context']['source_hashes']['flows'] = 'other'
                with self.assertRaises(ValueError):
                    history.import_feedback(state, 'r', copydoc)
                with self.assertRaises(ValueError):
                    history.import_feedback(state, 'r', {**doc, 'context': None})
                record['id'] = 'new snapshot'
                with self.assertRaises(ValueError):
                    history.decide(state, ids[0], 'accepted', 'Stale source')
                self.assertEqual(history.history(state)[-1]['status'], 'proposed')

"""Conditional volume accounting, physical loss boundaries and profile regression."""
import copy
import json
import unittest

from norway import candidates, forecast, maintenance, production, profiles
from norway.workbooks import ROOT, cell, digest, opened


class ConditionalMathTests(unittest.TestCase):
    def setUp(self):
        self.daily = [{'date': f'2026-10-{i:02}', 'actual_mcm_d': 330} for i in range(1, 20)]
        self.d = production.diagnostics(320, 330, '2026-10', [r['date'] for r in self.daily])
        self.loss = {'classification': 'unplanned', 'overlap_group': 'shared facility net loss',
            'included_in_net_baseline': False, 'physical_impact_evidence': 'Analyst verified net production impact after rerouting',
            'daily_production_loss_mcm_d': {f'2026-10-{i}': 5 for i in range(20, 32)}}

    def test_five_daily_loss_is_not_five_monthly(self):
        base = forecast.month_end(self.d, self.daily, {'basis':'Synthetic explicit future input','remaining_net_rate_mcm_d':330.})
        result = forecast.month_end(self.d, self.daily, {'basis': 'Operating outlook', 'remaining_net_rate_mcm_d':330., 'losses': [self.loss],
            'remaining_rate_range_mcm_d': [320, 330]})
        self.assertAlmostEqual(base['expected_month_end_mcm_d'] - result['expected_month_end_mcm_d'], 5 * 12 / 31)
        self.assertEqual(result['expected_remaining_days_mcm_d'], 325)
        self.assertEqual(result['confirmed_volume_mcm'], 330 * 19)
        self.assertEqual(result['incremental_loss_transformations'][0]['remaining_days_mean_loss_mcm_d'], 5)
        self.assertAlmostEqual(result['uncertainty_range_mcm_d'][0], (330 * 19 + 320 * 12) / 31)
        self.assertIsNone(base['uncertainty_range_mcm_d'])
        exported = json.loads(json.dumps(result))
        replay = forecast.month_end(self.d, exported['inputs']['daily_actuals'], exported['inputs']['assumptions'])
        self.assertEqual(replay, exported)

    def test_october_loss_bridge_examples_and_replay(self):
        daily = [{'date': f'2026-10-{i:02}', 'actual_mcm_d': 331.2857894736842} for i in range(1, 20)]
        d = production.diagnostics(326.6342372265713, 331.2857894736842, '2026-10', [r['date'] for r in daily])
        for rate in (0.,2.,5.):
            bridge = forecast.discrepancy_bridge(d, daily, {'basis':'Synthetic flat workbook future input','remaining_net_rate_mcm_d':d['forecast_mcm_d']}, additional_loss_mcm_d=rate)
            expected=(sum(r['actual_mcm_d'] for r in daily)+(d['forecast_mcm_d']-rate)*12)/31
            self.assertAlmostEqual(bridge['scenario_outlook']['expected_month_end_mcm_d'], expected)
            self.assertAlmostEqual(bridge['remaining_difference_mcm_d'], expected-d['forecast_mcm_d'])
            self.assertAlmostEqual(bridge['additional_full_month_loss_mcm_d'], rate * 12 / 31)
            self.assertAlmostEqual(bridge['remaining_rate_effect_mcm_d'],(d['forecast_mcm_d']-d['actual_mtd_mcm_d'])*12/31)
            self.assertNotIn('calendar_weighting_effect_mcm_d', bridge)
            self.assertAlmostEqual(bridge['observed_mtd_discrepancy_mcm_d']*19/31 -
                                   bridge['additional_full_month_loss_mcm_d'], bridge['remaining_difference_mcm_d'])
            self.assertEqual(bridge['scenario_outlook']['incremental_unplanned_full_month_loss_mcm_d'], 0)
            inputs = bridge['scenario_outlook']['inputs']
            self.assertEqual(forecast.month_end(d, inputs['daily_actuals'], inputs['assumptions']), bridge['scenario_outlook'])
            self.assertFalse(bridge['applied'])

    def test_required_remaining_rate_is_accounting_not_a_forecast(self):
        daily = [{'date': f'2026-10-{i:02}', 'actual_mcm_d': 331.2857894736842} for i in range(1, 20)]
        d = production.diagnostics(326.6342372265713, 331.2857894736842, '2026-10', [r['date'] for r in daily])
        base = forecast.month_end(d, daily)
        required = base['required_remaining_rate_mcm_d']
        self.assertAlmostEqual(required, 319.27, places=2)
        self.assertAlmostEqual((base['confirmed_volume_mcm'] + required * 12) / 31, d['forecast_mcm_d'])
        self.assertNotEqual(required, base['expected_remaining_days_mcm_d'])
        scenario = forecast.loss_sensitivity(d, daily, additional_loss_mcm_d=5)
        self.assertEqual(scenario['required_remaining_rate_mcm_d'], required)
        self.assertIsNone(forecast.month_end(d, daily[1:])['required_remaining_rate_mcm_d'])

    def test_loss_sensitivity_is_incremental_to_existing_assumptions(self):
        inputs = {'basis': 'Existing analyst outlook', 'remaining_net_rate_mcm_d':330., 'losses': [self.loss], 'remaining_rate_range_mcm_d': [320, 330]}
        original = copy.deepcopy(inputs)
        result = forecast.discrepancy_bridge(self.d, self.daily, inputs, 2)
        self.assertEqual(inputs, original)
        self.assertEqual(result['scenario_outlook']['expected_remaining_days_mcm_d'], 323)
        self.assertAlmostEqual(result['additional_full_month_loss_mcm_d'], 24 / 31)
        self.assertEqual(result['scenario_outlook']['inputs']['assumptions']['remaining_rate_range_mcm_d'], [318, 328])
        self.assertEqual(forecast.loss_sensitivity(self.d, self.daily, inputs), forecast.month_end(self.d, self.daily, inputs))
        for bad in (-1, float('nan'), 400):
            with self.assertRaises(ValueError):
                forecast.loss_sensitivity(self.d, self.daily, inputs, bad)

    def test_reconciliation_does_not_convert_capacity_to_production(self):
        evidence = {'remaining_scheduled_mean_mcm_d': 25.133333333333326, 'effective_as_of': '2026-10-19',
            'daily_unavailability': [{'date': f'2026-10-{i:02}'} for i in range(1, 32)],
            'field_maintenance': [{'field': 'A', 'source_assumption_mcm_d': 5,
                                   'latest_operational': {'monthly_assumption_mcm_d': 7}}]}
        base = forecast.month_end(self.d, self.daily, {'basis':'Synthetic explicit future input','remaining_net_rate_mcm_d':330.})
        result = maintenance.outlook_reconciliation(evidence, base, self.d)
        self.assertIsNone(result['incremental_expected_production_loss_mcm_d'])
        self.assertIsNone(result['specified_scenario_remaining_production_loss_mcm_d'])
        self.assertAlmostEqual(result['remaining_capacity_full_month_equivalent_mcm_d'], 25.133333333333326 * 12 / 31)
        self.assertEqual(result['changed_asset_assumptions'][0]['source_assumption_change_mcm_d'], 2)
        scenario = forecast.loss_sensitivity(self.d, self.daily, additional_loss_mcm_d=2)
        result = maintenance.outlook_reconciliation(evidence, scenario, self.d)
        self.assertEqual(result['specified_scenario_remaining_production_loss_mcm_d'], 2)
        self.assertAlmostEqual(result['specified_scenario_full_month_production_loss_mcm_d'], 24 / 31)
        self.assertIsNone(result['incremental_expected_production_loss_mcm_d'])

    def test_net_baseline_and_overlapping_losses_rejected(self):
        for changes in ({'included_in_net_baseline': True}, {'physical_impact_evidence': ''}):
            with self.assertRaises(ValueError):
                forecast.month_end(self.d, self.daily, {'basis': 'test', 'losses': [{**self.loss, **changes}]})
        with self.assertRaises(ValueError):
            forecast.month_end(self.d, self.daily, {'basis': 'test', 'losses': [self.loss, self.loss]})
        with self.assertRaises(ValueError):
                forecast.month_end(self.d, self.daily, {'basis': 'test', 'embedded_daily_production_loss_mcm_d': {'2026-10-20': 5}})

    def test_loss_units_are_equivalent_without_double_day_weighting(self):
        base = forecast.month_end(self.d, self.daily, {'basis':'Synthetic explicit future input','remaining_net_rate_mcm_d':330.})
        common = {k: v for k, v in self.loss.items() if k != 'daily_production_loss_mcm_d'}
        for values in ({'daily_production_loss_mcm_d': {f'2026-10-{i}': 2 for i in range(20, 32)}},
                       {'total_lost_volume_mcm': 24}, {'full_month_average_loss_mcm_d': 24 / 31}):
            result = forecast.month_end(self.d, self.daily, {'basis': 'Verified incremental production loss', 'remaining_net_rate_mcm_d':330., 'losses': [{**common, **values}]})
            self.assertAlmostEqual(base['expected_month_end_mcm_d'] - result['expected_month_end_mcm_d'], 24 / 31)
            self.assertAlmostEqual(result['incremental_loss_transformations'][0]['lost_volume_mcm'], 24)
        with self.assertRaises(ValueError):
            forecast.month_end(self.d, self.daily, {'basis': 'test', 'losses': [{**self.loss, 'full_month_average_loss_mcm_d': 2}]})
        with self.assertRaises(ValueError):
            forecast.month_end(self.d, self.daily, {'basis': 'test', 'losses': [{**common, 'unavailability_mcm_d': 5}]})

    def test_daily_net_outlook_is_not_deducted_again(self):
        points = {f'2026-10-{i}': 310 if i < 25 else 335 for i in range(20, 32)}
        result = forecast.month_end(self.d, self.daily, {'basis': 'Net operating outlook with scheduled recovery',
            'remaining_daily_net_production_mcm_d': points})
        self.assertEqual(result['remaining_volume_mcm'], sum(points.values()))
        self.assertAlmostEqual(result['expected_month_end_mcm_d'], (330 * 19 + sum(points.values())) / 31)
        with self.assertRaises(ValueError):
            forecast.month_end(self.d, self.daily, {'basis': 'test', 'remaining_daily_net_production_mcm_d': points,
                'embedded_daily_production_loss_mcm_d': {'2026-10-20': 5}})

    def test_shared_halten_events_are_evidence_not_losses(self):
        evidence = {'events': {'available': True, 'data': {'events': [
            {'asset': 'Åsgard', 'event_id': 'a', 'end_inclusive': '2026-10-31'},
            {'asset': 'Kårstø', 'event_id': 'b', 'end_inclusive': '2026-10-26'},
            {'asset': 'Nyhamna', 'event_id': 'c', 'end_inclusive': '2026-10-31'}]}}}
        result = maintenance.field_events(evidence, 'HALTEN ØST', '2026-10-19')
        self.assertEqual([e['event_id'] for e in result['matching_events']], ['a', 'b'])
        self.assertTrue(all(e['relationship'] == 'shared infrastructure' for e in result['matching_events']))
        self.assertNotIn('production_loss_mcm_d', result)

    def test_conditional_unplanned_probability_and_invalid_inputs(self):
        loss = {**self.loss, 'occurrence_probability': .25}
        result = forecast.month_end(self.d, self.daily, {'basis': 'Evidence-based probability conditional on 12 remaining days', 'remaining_net_rate_mcm_d':330., 'losses': [loss]})
        self.assertEqual(result['expected_remaining_days_mcm_d'], 328.75)
        self.assertAlmostEqual(result['incremental_unplanned_full_month_loss_mcm_d'], 5 * 12 * .25 / 31)
        for invalid in ([], {'basis': 5}, {'basis': 'test', 'losses': [None]}, {'basis': 'test', 'remaining_rate_range_mcm_d': 1}):
            with self.assertRaises(ValueError):
                forecast.month_end(self.d, self.daily, invalid)

    def test_gross_normal_schedule_and_shared_cap(self):
        result = forecast.month_end(self.d, self.daily, {'basis': 'Normal production excludes known downtime',
            'normal_remaining_rate_mcm_d': 340,
            'embedded_daily_production_loss_mcm_d': {f'2026-10-{i}': 10 for i in range(20, 32)},
            'remaining_production_cap_mcm_d': 325, 'constraint_evidence': 'Verified shared capacity after rerouting'})
        self.assertEqual(result['expected_remaining_days_mcm_d'], 325)
        self.assertEqual(result['incremental_planned_full_month_loss_mcm_d'], 0)

    def test_gaps_month_end_and_leap_year(self):
        result = forecast.month_end(self.d, self.daily[1:])
        self.assertIsNone(result['expected_month_end_mcm_d'])
        daily = [{'date': f'2028-02-{i:02}', 'actual_mcm_d': 300} for i in range(1, 30)]
        d = production.diagnostics(320, 300, '2028-02', [r['date'] for r in daily])
        result = forecast.month_end(d, daily)
        self.assertEqual(result['expected_month_end_mcm_d'], 300)
        self.assertEqual(result['uncertainty_range_mcm_d'], [300, 300])

    def test_event_evidence_classification_and_no_capacity_conversion(self):
        def data(events):
            return {'available': True, 'data': {'events': events, 'warnings': [], 'metadata_vintage_verified': True}}
        def event(identity, kind, rate):
            return {'event_id': identity, 'asset': 'plant', 'classification': kind,
                    'daily_unavailable_mcm_d': {'2026-10-20': rate}}
        a = data([event('p', 'planned', 10)])
        b = data([event('p', 'planned', 5), event('u', 'unplanned', 7)])
        result = maintenance.event_revisions(a, b, '2026-10', 19)
        self.assertEqual([r['change_type'] for r in result['events']], ['capacity reduction / cancellation', 'newly announced unplanned event'])
        self.assertTrue(all(r['production_loss_mcm_d'] is None for r in result['events']))
        b['data']['metadata_vintage_verified'] = False
        self.assertFalse(maintenance.event_revisions(a, b, '2026-10', 19)['available'])
        b['data']['metadata_vintage_verified'] = True
        b['data']['warnings'] = ['missing event intervals']
        self.assertFalse(maintenance.event_revisions(a, b, '2026-10', 19)['available'])


class HaltenWorkbookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = [ROOT / 'excel_files' / f'Norwegian {r} model MB_COPY.xlsx' for r in ('production', 'flows')]
        if not all(p.exists() for p in cls.paths):
            raise unittest.SkipTest('Private reference workbooks absent')
        cls.hashes = [digest(p) for p in cls.paths]
        from norway.tests.reference import reference_opened
        with reference_opened() as (_, books):
            cls.book = books['production']
        cls.fields = production.registry(cls.book, 465)

    @classmethod
    def tearDownClass(cls):
        assert cls.hashes == [digest(p) for p in cls.paths]

    def test_halten_real_profile_and_supported_alternatives(self):
        f = next(f for f in self.fields if f['column'] == 'GK')
        before = copy.deepcopy(self.book['sheets'][production.SHEET]['GK465'])
        result = profiles.inspect(self.book, 465, f)
        trace = result['forecast_profile']
        self.assertEqual(trace['production_month_index'], 20)
        self.assertEqual(trace['lookup_cells'][1]['cell'], 'Depletion Profiles!G31')
        self.assertTrue(trace['isolated_forecast_dip'])
        self.assertFalse(trace['direct_repeat_of_previous_year_actual'])
        self.assertIn('Stored profile constants', trace['construction'])
        self.assertAlmostEqual(trace['recalculated_mcm_d'], .3058047039327647 * 6.55 + 4)
        self.assertAlmostEqual(result['alternatives'][0]['counterfactual_monthly_mcm_d'], 7.746359920260412)
        for alternative in result['alternatives']:
            scenario = production.simulate(self.book, 465, 'GK', alternative['manual_component_mcm_d'])
            self.assertAlmostEqual(scenario['field_mcm_d'], alternative['counterfactual_monthly_mcm_d'])
        self.assertEqual(before, self.book['sheets'][production.SHEET]['GK465'])
        observed = next(p for p in result['history'] if p['month'] == '2025-10')
        self.assertAlmostEqual(observed['observed_mcm_d'], .7986774193548387)
        self.assertAlmostEqual(observed['observed_cache_difference_mcm_d'], 0)
        self.assertNotIn('2025-02', [d['month'] for d in result['exceptional_historical_declines']])
        self.assertEqual(result['observation_boundary']['latest_confirmed_source_month'], '2026-07')
        self.assertFalse(result['observation_boundary']['historical_as_of_backtest_supported'])
        self.assertIsNone(trace['construction_evidence']['contributing_observations'])
        self.assertEqual(trace['construction_evidence']['cached_contributing_field_count'], 3)
        self.assertTrue(all(p['observed_mcm_d'] is None for p in result['history'] if p['month'] > '2026-07'))
        trend = result['operating_trend_review']
        self.assertEqual([p['month'] for p in trend['recent_confirmed_months']], ['2026-05', '2026-06', '2026-07'])
        self.assertGreater(trend['observed_change_per_month_mcm_d'], 0)
        self.assertLess(trend['implied_forecast_change_per_month_mcm_d'], 0)

    def test_source_branch_without_reconciled_observation_is_not_actual(self):
        f = next(f for f in self.fields if f['column'] == 'GK')
        book = {**self.book, 'sheets': {**self.book['sheets'], 'NPD_raw': dict(self.book['sheets']['NPD_raw'])}}
        book['sheets']['NPD_raw']['BE444'] = {'value': None}
        result = profiles.inspect(book, 465, f, '2026-10-19')
        july = next(p for p in result['history'] if p['month'] == '2026-07')
        self.assertIsNone(july['observed_mcm_d'])
        self.assertIsNone(july['modelled_mcm_d'])
        self.assertEqual(july['lifecycle'], 'source branch awaiting verification')
        earlier = profiles.inspect(self.book, 465, f, '2026-06-30')
        self.assertEqual(earlier['observation_boundary']['latest_confirmed_source_month'], '2026-05')
        mixed = {**self.book, 'sheets': {**self.book['sheets'], production.SHEET: dict(self.book['sheets'][production.SHEET])}}
        mixed['sheets'][production.SHEET]['GK462'] = {**self.book['sheets'][production.SHEET]['GK462'],
            'formula': '=IF(GK12>0,GK12,INDEX(NPD_raw!E6:EZ500,1,1))'}
        result = profiles.inspect(mixed, 465, f)
        self.assertIsNone(next(p for p in result['history'] if p['month'] == '2026-07')['observed_mcm_d'])

    def test_diagnostics_preserved_but_proposals_follow_conditioned_residual(self):
        evidence = maintenance.analyse(None, self.book, 465, '2026-10', '2026-10-19')
        dates = [f'2026-10-{i:02}' for i in range(1, 20)]
        results = []
        for actual in (326.6342372265713, 300, 350):
            d = production.diagnostics(326.6342372265713, actual, '2026-10', dates)
            scenarios = candidates.generate(self.book, 465, d, self.fields, evidence,
                {'difference_from_workbook_mcm_d': actual - d['forecast_mcm_d']})
            results.append([(s.get('label'), s.get('changes')) for s in scenarios])
            halten = next(f for f in self.fields if f['column'] == 'GK')
            self.assertTrue(any(t['rule_id'] == 'PROFILE_EXTREMUM' and t['triggered'] for t in halten['candidate_diagnostics']['tests']))
            self.assertEqual(any(c.get('cell') == 'Production mcm_d!GK465' for s in scenarios for c in s.get('changes',[])), actual > d['forecast_mcm_d'])
            self.assertTrue(all('within_provisional_residual_range' not in s for s in scenarios))
        self.assertNotEqual(results[0], results[1])
        self.assertNotEqual(results[1], results[2])

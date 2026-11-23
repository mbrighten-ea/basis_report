"""Actual 6 November observations and adversarial model-alignment checks."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import pandas as pd

from eod import extract as e
from eod.tests.test_eod import fixture


def dealer_fixture():
    evidence = json.loads((Path(__file__).parent / 'fixtures/dealer_gamma_20261106.json').read_text(encoding='utf-8'))
    raw = fixture()
    raw.update(report_date='2026-11-09', trade_date='2026-11-06', asof_utc='2026-11-09T17:45:24')
    by_sid = {r['sid']: r for r in evidence['records'].values()}
    raw['records'].update({k: by_sid[sid] for k, (sid, _) in e.DEALER.items()})
    raw['records']['p_2026-12'] = {
        'sid': e.PRICE_PREFIX + r'\2026\12\settle_price',
        'fields': {'source': 'ICE', 'code_id': 'TFM', 'unit': 'usd_MWh',
                   'economic_property_subtype': 'settlement',
                   'contract_obj': {'id': r'TFM\Price', 'contract_date': '2026-12-01'}},
        # Deliberately illustrative: regression model values are live evidence;
        # this settlement exercises identity/date matching, not a price assertion.
        'points': {'2026-11-05T00:00:00': 30., '2026-11-06T00:00:00': 31.}}
    return raw


class DealerGammaTests(unittest.TestCase):
    def test_actual_november_6_regression_and_components(self):
        out = e.summarize(dealer_fixture())
        gamma = out['positioning']['dealer_gamma']
        self.assertEqual(gamma['status'], 'available_in_archive')
        self.assertEqual(gamma['observation_date'], '2026-11-06T00:00:00Z')
        for contract, expected, tenor in zip(range(1, 5), [-13.55, -64.82, 29.73, 1.92],
                                             ['2026-12', '2027-01', '2027-02', '2027-03']):
            row = gamma['contract_exposures'][f'm{contract}']
            self.assertAlmostEqual(row['value'], expected, delta=.005)
            self.assertEqual(row['underlying_contracts'], [tenor])
        m1 = gamma['contract_exposures']['m1']
        self.assertEqual(m1['regime'], 'negative_gamma')
        self.assertEqual(m1['previous_value'], 16.5308)
        self.assertEqual(m1['daily_change'], -30.0807)
        self.assertEqual(m1['previous_observation_date'], '2026-11-05T00:00:00Z')
        components = gamma['m1_components']
        self.assertAlmostEqual(components['downside']['value'], -42.58, delta=.005)
        self.assertAlmostEqual(components['imbalance']['value'], -71.61, delta=.005)
        self.assertEqual(components['validation']['status'], 'validated')
        self.assertEqual(components['validation']['downside_plus_upside'], -13.5499)
        self.assertEqual(components['validation']['downside_minus_upside'], -71.6097)
        self.assertIsNone(gamma['release_date'])
        self.assertIsNone(gamma['calculation_time'])
        json.dumps(out, allow_nan=False)

    def test_actual_flow_signs_increments_asymmetry_and_changes(self):
        gamma = e.summarize(dealer_fixture())['positioning']['dealer_gamma']
        for scenario, expected in {'down_1': -52.23, 'down_2': -114.19, 'down_4': -268.49,
                                    'up_1': 42.84, 'up_4': 118.47}.items():
            row = gamma['hedging_scenarios'][scenario]
            self.assertAlmostEqual(row['value'], expected, delta=.005)
            self.assertEqual(row['dealer_action'], 'buy' if expected > 0 else 'sell')
        self.assertEqual(gamma['hedging_scenarios']['down_1']['price_move_eur_mwh'], -1)
        self.assertEqual(gamma['hedging_scenarios']['down_1']['change_previous'], 14.7161)
        self.assertEqual(gamma['hedging_scenarios']['down_1sigma']['price_move_sigma'], -1)
        self.assertIsNone(gamma['hedging_scenarios']['up_1sigma']['price_move_eur_mwh'])
        marginal = gamma['marginal_hedging_flows']
        self.assertEqual(marginal['down_1']['value'], -52.2329)
        self.assertEqual(marginal['down_2']['value'], -61.9527)
        self.assertEqual(marginal['down_4']['value'], -82.3148)
        self.assertEqual(marginal['up_4']['value'], 16.7478)
        symmetry = gamma['flow_asymmetry']['1']
        self.assertEqual((symmetry['down'], symmetry['up']), (-52.2329, 42.842))
        self.assertEqual(symmetry['abs_down_minus_abs_up'], 9.3909)

    def test_metadata_provenance_and_misleading_actual_classification(self):
        raw = dealer_fixture()
        out = e.summarize(raw)
        for key, (sid, _) in e.DEALER.items():
            source = out['sources'][key]
            self.assertEqual(source['sid'], sid)
            self.assertEqual(source['description'], raw['records'][key]['fields']['description'])
            self.assertEqual(source['unit'], raw['records'][key]['fields']['unit'])
            self.assertEqual(source['state'], 'model_estimate')
            self.assertEqual(source['archive_cutoff'], '2026-11-09T17:45:24Z')
        self.assertIsNone(out['positioning']['dealer_gamma']['price_bands'])

    def test_missing_required_and_optional_series(self):
        raw = dealer_fixture()
        for key in ('dealer_flow_down_1sigma', 'dealer_flow_up_1sigma'):
            del raw['records'][key]
        self.assertEqual(e.summarize(raw)['positioning']['dealer_gamma']['status'], 'available_in_archive')
        del raw['records']['dealer_flow_down_2']
        out = e.summarize(raw)
        gamma = out['positioning']['dealer_gamma']
        self.assertEqual(gamma['status'], 'partial')
        self.assertIsNone(gamma['marginal_hedging_flows']['down_3']['value'])
        self.assertIsNone(gamma['flow_asymmetry']['2']['down_minus_up'])
        self.assertIn('dealer_flow_down_2', out['sources'])
        self.assertTrue(any('dealer_flow_down_2' in s for s in out['quality']['missing']))

    def test_mismatched_dates_retain_inputs_and_withhold_derivatives(self):
        raw = dealer_fixture()
        del raw['records']['dealer_flow_down_2']['points']['2026-11-06T00:00:00']
        del raw['records']['dealer_gamma_downside']['points']['2026-11-06T00:00:00']
        out = e.summarize(raw)
        gamma = out['positioning']['dealer_gamma']
        self.assertEqual(gamma['status'], 'misaligned')
        self.assertIsNone(gamma['observation_date'])
        self.assertIsNone(gamma['marginal_hedging_flows']['down_2']['value'])
        self.assertIsNone(gamma['marginal_hedging_flows']['down_3']['value'])
        self.assertIsNotNone(gamma['marginal_hedging_flows']['down_4']['value'])
        self.assertEqual(gamma['m1_components']['validation']['status'], 'unavailable')
        self.assertNotIn('dealer_flow_down_2', gamma['reference_price']['applies_to'])

    def test_wrong_tenor_unit_rank_sign_direction_and_offset_are_rejected(self):
        cases = [('dealer_gamma_m1', 'current_tenor', 'Jan-27'),
                 ('dealer_gamma_m2', 'current_tenor', 'Dec-26'),
                 ('dealer_gamma_m1', 'unit', 'lots'),
                 ('dealer_gamma_m1', 'ea_client_additional_fields_obj', {'front_month': '2'}),
                 ('dealer_flow_down_1', 'direction', 'up'),
                 ('dealer_flow_down_1', 'description', 'negative = dealers buy'),
                 ('dealer_flow_down_1', 'offset_price', 2),
                 ('dealer_flow_down_1', 'current_tenor', 'Dec-26,Jan-27,Feb-27,Apr-27')]
        for key, field, value in cases:
            with self.subTest(key=key, field=field):
                raw = dealer_fixture()
                raw['records'][key]['fields'][field] = value
                out = e.summarize(raw)
                rows = out['positioning']['dealer_gamma']
                row = rows['contract_exposures']['m' + key[-1]] if key.startswith('dealer_gamma_m') else rows['hedging_scenarios']['down_1']
                self.assertIsNone(row['value'])
                self.assertEqual(row['status'], 'unverified_metadata')
                self.assertTrue(any(key in s for s in out['quality']['unverified']))

    def test_future_observations_and_future_archive_vintages(self):
        raw = dealer_fixture()
        raw['asof_utc'] = '2026-11-05T23:59:59'
        for key in e.DEALER:
            raw['records'][key]['archive_cutoff'] = '2026-11-05T23:59:59Z'
        out = e.summarize(raw)
        gamma = out['positioning']['dealer_gamma']
        self.assertEqual(gamma['observation_date'], '2026-11-05T00:00:00Z')
        self.assertEqual(gamma['value'], 16.5308)
        self.assertTrue(any('after report/cutoff excluded' in s for s in out['quality']['unverified']))
        raw['records']['dealer_gamma_m1']['archive_cutoff'] = '2026-11-09T17:45:24Z'
        self.assertIsNone(e.summarize(raw)['positioning']['dealer_gamma']['value'])

    def test_staleness_and_no_cross_roll_or_gap_daily_change(self):
        raw = dealer_fixture()
        raw['report_date'] = '2026-11-13'
        raw['asof_utc'] = '2026-11-13T23:59:59'
        out = e.summarize(raw)
        self.assertEqual(out['positioning']['dealer_gamma']['status'], 'stale')
        self.assertTrue(any('dealer_gamma_m1' in s for s in out['quality']['stale']))
        raw = dealer_fixture()
        points = raw['records']['dealer_gamma_m1']['points']
        del points['2026-11-05T00:00:00']
        points['2026-10-30T00:00:00'] = 100.
        self.assertIsNone(e.summarize(raw)['positioning']['dealer_gamma']['contract_exposures']['m1']['daily_change'])

    def test_missing_mismatched_expired_and_zero_reference_settlements(self):
        for mode in ('missing', 'date', 'contract', 'expired', 'zero'):
            with self.subTest(mode=mode):
                raw = dealer_fixture()
                record = raw['records']['p_2026-12']
                if mode == 'missing':
                    del raw['records']['p_2026-12']
                elif mode == 'date':
                    record['points'] = {'2026-11-09T00:00:00': 100.}
                elif mode == 'contract':
                    record['fields']['contract_obj']['contract_date'] = '2027-01-01'
                elif mode == 'expired':
                    record['fields']['expiration'] = '2026-11-05T17:00:00Z'
                else:
                    record['points']['2026-11-06T00:00:00'] = 0.
                out = e.summarize(raw)
                reference = out['positioning']['dealer_gamma']['reference_price']
                if mode == 'zero':
                    self.assertEqual(reference['value'], 0.)
                    self.assertEqual(reference['settlement_date'], '2026-11-06')
                else:
                    self.assertIsNone(reference['value'])
                    self.assertTrue(any('dealer_gamma:' in s for s in out['quality']['missing']))

    def test_vintage_and_job_mismatch_withhold_component_algebra(self):
        for field in ('archive_cutoff', 'job'):
            raw = dealer_fixture()
            record = raw['records']['dealer_gamma_upside']
            if field == 'job':
                record['fields']['api_obj']['snap_job_uuid'] = 'other'
            else:
                record['archive_cutoff'] = '2026-11-09T12:00:00Z'
            gamma = e.summarize(raw)['positioning']['dealer_gamma']
            self.assertEqual(gamma['m1_components']['validation']['status'], 'unavailable')

    def test_invalid_date_labels_and_zero_signs(self):
        raw = dealer_fixture()
        raw['records']['dealer_gamma_m1']['points'] = {'2026-11-06T12:00:00': 1.}
        out = e.summarize(raw)
        self.assertIsNone(out['positioning']['dealer_gamma']['value'])
        raw = dealer_fixture()
        raw['records']['dealer_gamma_m4']['points']['2026-11-06T00:00:00'] = 0.
        raw['records']['dealer_flow_down_1']['points']['2026-11-06T00:00:00'] = 0.
        gamma = e.summarize(raw)['positioning']['dealer_gamma']
        self.assertEqual(gamma['contract_exposures']['m4']['regime'], 'zero_gamma')
        self.assertEqual(gamma['hedging_scenarios']['down_1']['dealer_action'], 'flat')
        self.assertEqual(gamma['marginal_hedging_flows']['down_1']['value'], 0.)

    def test_mismatched_flow_vintages_are_unverified_and_not_differenced(self):
        raw = dealer_fixture()
        raw['records']['dealer_flow_down_2']['archive_cutoff'] = '2026-11-09T12:00:00Z'
        gamma = e.summarize(raw)['positioning']['dealer_gamma']
        self.assertEqual(gamma['status'], 'unverified')
        self.assertIsNone(gamma['marginal_hedging_flows']['down_2']['value'])
        self.assertIsNone(gamma['flow_asymmetry']['2']['down_minus_up'])

    def test_component_algebra_failure_is_reported_without_repair(self):
        raw = dealer_fixture()
        raw['records']['dealer_gamma_imbalance']['points']['2026-11-06T00:00:00'] = -100
        out = e.summarize(raw)
        gamma = out['positioning']['dealer_gamma']
        self.assertEqual(gamma['status'], 'unverified')
        self.assertEqual(gamma['m1_components']['imbalance']['value'], -100)
        self.assertEqual(gamma['m1_components']['validation']['status'], 'failed')

    def test_cta_stays_separately_dated_and_existing_sections_unchanged(self):
        raw = dealer_fixture()
        raw['records']['cta']['points'] = {'2026-11-05T00:00:00': -200.}
        out = e.summarize(raw)
        comparison = out['positioning']['dealer_gamma']['cta_comparison']
        self.assertEqual(comparison['cta']['observation_date'], '2026-11-05')
        self.assertEqual(comparison['dealer_observation_date'], '2026-11-06T00:00:00Z')
        legacy = copy.deepcopy(raw)
        for key in e.DEALER:
            legacy['records'].pop(key)
        before = e.summarize(legacy)
        for key in ('prices', 'physical', 'forecasts', 'meta'):
            self.assertEqual(before[key], out[key])
        for key in out['positioning']:
            if key != 'dealer_gamma':
                self.assertEqual(before['positioning'][key], out['positioning'][key])
        self.assertEqual(out, e.summarize(json.loads(json.dumps(raw))))

    def test_collection_uses_canonical_sids_shared_cutoff_and_keeps_raw_metadata(self):
        records = dealer_fixture()['records']
        queries = []
        def read(query, **kwargs):
            queries.append(query)
            sid = query.split('"')[1]
            record = next((r for r in records.values() if r['sid'] == sid), {'fields': {}, 'points': {}})
            return {'fields': record['fields'], 'points': e.values(record)}
        with patch.object(e, 'collect_dashboard', return_value={}):
            raw = e.collect(SimpleNamespace(get_series=read), e.date(2026, 11, 9),
                            e.date(2026, 11, 6), '2026-11-09T17:45:24')
        for key, (sid, _) in e.DEALER.items():
            self.assertIn(f'sid="{sid}"@asof:2026-11-09T17:45:24', queries)
            self.assertEqual(raw['records'][key]['fields']['lifecycle_stage'], 'actual')
        self.assertEqual(e.summarize(raw)['sources']['dealer_gamma_m1']['state'], 'model_estimate')


if __name__ == '__main__':
    unittest.main()

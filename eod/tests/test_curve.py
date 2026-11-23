"""Offline fixed-delivery curve and provenance regressions."""
import copy
import json
import unittest

import pandas as pd

from eod import extract as e
from eod.tests.test_eod import fixture


def curve_fixture():
    raw = fixture()
    months = sorted({m for group in e.contracts(e.date(2026, 10, 14)).values() for m in group})
    for i, month in enumerate(months):
        raw['records']['p_' + month.strftime('%Y-%m')] = {
            'sid': e.PRICE_PREFIX + f'\\{month.year}\\{month.month}\\settle_price',
            'fields': {'source': 'ICE', 'code_id': 'TFM', 'unit': 'usd_MWh',
                       'economic_property_subtype': 'settlement',
                       'contract_obj': {'id': r'TFM\Price', 'contract_date': month.isoformat()}},
            'verified_unit': 'eur_MWh',
            'points': {d.isoformat(): float(50 + i * 2 + j * (i + 1))
                       for j, d in enumerate(pd.bdate_range('2026-10-01', '2026-10-14'))}}
    return raw


class CurveTests(unittest.TestCase):
    def test_amsterdam_delivery_hours_and_dst_weights(self):
        for month, expected in [('2027-03', 743), ('2026-10', 745),
                                ('2028-02', 696), ('2027-04', 720)]:
            self.assertEqual(e.delivery_hours(month + '-01'), expected)
        raw = curve_fixture()
        q1 = e.summarize(raw)['prices']['strips']['Q1_2027']
        self.assertEqual(q1['current']['delivery_hours'], [744, 672, 743])
        q4 = pd.date_range('2027-10-01', periods=3, freq='MS')
        self.assertEqual([e.delivery_hours(m) for m in q4], [745, 720, 744])
        values = [raw['records']['p_' + m]['points']['2026-10-14T00:00:00']
                  for m in q1['delivery_months']]
        expected = sum(v * h for v, h in zip(values, [744, 672, 743])) / 2159
        self.assertEqual(q1['value'], round(expected, 4))

    def test_spread_signs_leg_changes_and_fixed_deliveries(self):
        out = e.summarize(curve_fixture())
        for name in ('Q1-Q2', 'January-March', 'March-April', 'summer-winter'):
            spread = out['prices']['spreads'][name]
            first, second = spread['legs']
            self.assertLess(spread['value'], 0)
            self.assertAlmostEqual(spread['value'], first['value'] - second['value'], places=3)
            self.assertAlmostEqual(spread['change'], first['change'] - second['change'], places=3)
            self.assertAlmostEqual(spread['change'], spread['value'] - spread['previous_value'], places=3)
            for leg in spread['legs']:
                self.assertEqual(leg['current']['delivery_months'], leg['previous']['delivery_months'])
                self.assertEqual(leg['previous']['settlement_date'], '2026-10-13')
        json.dumps(out, allow_nan=False)

    def test_forward_period_rolls(self):
        before = e.curve_periods(e.date(2026, 12, 31))
        after = e.curve_periods(e.date(2027, 1, 1))
        self.assertEqual(list(before['Q1-Q2']), ['Q1_2027', 'Q2_2027'])
        self.assertEqual(list(after['Q1-Q2']), ['Q1_2028', 'Q2_2028'])
        self.assertEqual(list(e.curve_periods(e.date(2027, 2, 28))['March-April']), ['2027-03', '2027-04'])
        self.assertEqual(list(e.curve_periods(e.date(2027, 3, 1))['March-April']), ['2028-03', '2028-04'])
        self.assertEqual(list(e.curve_periods(e.date(2027, 4, 1))['summer-winter']),
                         ['summer_2028', 'winter_2028-2029'])

    def test_missing_leg_and_previous_settlement_never_substituted(self):
        raw = curve_fixture()
        del raw['records']['p_2027-04']['points']['2026-10-14T00:00:00']
        spread = e.summarize(raw)['prices']['spreads']['March-April']
        self.assertIsNone(spread['value'])
        self.assertIsNone(spread['change'])
        self.assertIsNotNone(spread['previous_value'])
        self.assertEqual(spread['legs'][1]['current']['status'], 'unavailable')
        raw = curve_fixture()
        del raw['records']['p_2027-03']['points']['2026-10-13T00:00:00']
        spread = e.summarize(raw)['prices']['spreads']['March-April']
        self.assertIsNotNone(spread['value'])
        self.assertIsNone(spread['previous_value'])
        self.assertIsNone(spread['legs'][0]['change'])

    def test_whole_weekday_gap_withholds_comparisons_without_inventing_session(self):
        raw = curve_fixture()
        for key, record in raw['records'].items():
            if key.startswith('p_'):
                record['points'].pop('2026-10-13T00:00:00', None)
        prices = e.summarize(raw)['prices']
        self.assertEqual(prices['session_coverage']['unresolved_weekday_gaps'], ['2026-10-13'])
        self.assertIsNone(prices['comparison_sessions'][0])
        self.assertIsNone(prices['contracts']['2026-11']['previous_settlement'])
        self.assertIsNone(prices['spreads']['Q1-Q2']['change'])
        # A weekend alone does not generate a missing-session assertion.
        raw = curve_fixture()
        raw.update(report_date='2026-10-12', trade_date='2026-10-12')
        self.assertEqual(e.summarize(raw)['prices']['comparison_sessions'][0], '2026-10-09')

    def test_direct_synthetic_and_unverified_observation_status(self):
        raw = curve_fixture()
        prices = e.summarize(raw)['prices']
        month = prices['contracts']['2026-11']
        self.assertEqual(month['current']['status'], 'verified_official_settlement')
        self.assertEqual(month['previous']['status'], 'previous_session_official_settlement')
        self.assertEqual(prices['strips']['Q1_2027']['current']['status'], 'synthetic_calculated_value')
        self.assertEqual(prices['spreads']['January-March']['legs'][0]['current']['status'],
                         'verified_official_settlement')
        raw['records']['p_2026-11']['fields']['source'] = 'unknown'
        self.assertEqual(e.summarize(raw)['prices']['contracts']['2026-11']['current']['status'],
                         'unverified_archive_observation')

    def test_expired_curve_leg_and_missing_all_prior_observations(self):
        raw = curve_fixture()
        raw['records']['p_2027-03']['fields']['expiration'] = '2026-10-13T18:00:00+02:00'
        spread = e.summarize(raw)['prices']['spreads']['March-April']
        self.assertIsNone(spread['value'])
        self.assertIsNotNone(spread['previous_value'])
        raw = curve_fixture()
        for key, record in raw['records'].items():
            if key.startswith('p_'):
                record['points'] = {'2026-10-14T00:00:00': 0.0}
        prices = e.summarize(raw)['prices']
        self.assertEqual(prices['spreads']['March-April']['value'], 0)
        self.assertIsNone(prices['spreads']['March-April']['previous_value'])
        self.assertEqual(prices['contracts']['2026-11']['previous']['status'], 'unavailable')

    def test_retained_physical_and_separate_price_cutoffs(self):
        raw = curve_fixture()
        prior_records = {}
        for key, (sid, unit) in e.BALANCE.items():
            record = {'sid': sid, 'archive_cutoff': '2026-10-12T12:00:00Z',
                'fields': {'unit': unit, 'frequency': 'monthly', 'lifecycle_stage': 'forecast',
                    'api_obj': {'snap_uuid': key + '-snap', 'snap_job_uuid': 'physical-job'}},
                'points': {d.isoformat(): 10 for d in pd.date_range('2026-10-01', periods=6, freq='MS')}}
            prior_records['balance_' + key] = copy.deepcopy(record)
            raw['records']['balance_' + key] = copy.deepcopy(record)
        raw['records']['balance_ttf']['archive_cutoff'] = '2026-10-14T12:00:00Z'
        raw['records']['balance_ttf']['fields']['api_obj']['snap_job_uuid'] = 'price-job'
        raw['previous_balance'] = {'asof_utc': '2026-10-13T12:00:00', 'records': prior_records}
        snapshot = e.summarize(raw)['forecasts']['unverified_archive']['snapshot']
        self.assertEqual(snapshot['supply']['provenance']['archive_cutoff'], '2026-10-12T12:00:00Z')
        self.assertEqual(snapshot['ttf']['provenance']['archive_cutoff'], '2026-10-14T12:00:00Z')
        self.assertEqual(snapshot['ttf']['provenance']['model_vintage']['snap_job_uuid'], 'price-job')
        del prior_records['balance_supply']['archive_cutoff']
        provenance = e.summarize(raw)['forecasts']['unverified_archive']['snapshot']['supply']['provenance']
        self.assertIsNone(provenance['archive_cutoff'])
        self.assertEqual(provenance['snapshot_cutoff'], '2026-10-13T12:00:00Z')

    def test_forecast_identity_is_not_release_or_approval(self):
        raw = curve_fixture()
        raw['records']['balance_ttf'] = {'sid': e.BALANCE['ttf'][0],
            'fields': {'source': 'energy_aspects', 'forecast_start_date': '2026-10-01',
                       'api_obj': {'snap_uuid': 'price-snapshot', 'snap_job_uuid': 'price-job'}},
            'points': {'2027-03-01T00:00:00': 80}}
        result = e.summarize(raw)
        forecasts = result['forecasts']
        provenance = forecasts['unverified_archive']['snapshot']['ttf']['provenance']
        self.assertEqual(provenance['model_vintage']['snap_job_uuid'], 'price-job')
        self.assertEqual(provenance['release_state'], 'unverified_archive')
        self.assertIsNone(provenance['calculation_date'])
        self.assertIsNone(provenance['publication_at'])
        self.assertFalse(forecasts['usable_for_drafting'])
        self.assertIsNone(forecasts['revisions'])
        self.assertEqual(result, e.summarize(json.loads(json.dumps(copy.deepcopy(raw)))))


if __name__ == '__main__':
    unittest.main()

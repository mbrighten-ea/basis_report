"""Offline calculation/contract/provenance checks; no credentials or files needed."""
import copy
import json
import unittest

import pandas as pd
import extract_eod as e


def fixture():
    records = {}
    days = pd.bdate_range('2026-10-01', '2026-10-14')
    for month, offset in [('2026-11', 0), ('2026-12', 10), ('2027-01', 20)]:
        records['p_' + month] = {
            'sid': 'price/' + month, 'fields': {'expiration': month + '-01T17:00:00+00:00'},
            'points': {d.isoformat(): float(i + offset) for i, d in enumerate(days)}}
    for key, (sid, unit) in e.DAILY.items():
        records[key] = {'sid': sid, 'fields': {'unit': unit}, 'points': {}}
    records['norway']['points'] = {d.isoformat(): float(i) for i, d in
        enumerate(pd.date_range('2026-10-01', '2026-10-14'))}
    records['cta']['points'] = {'2026-10-09T00:00:00': 0, '2026-10-13T00:00:00': 5}
    return {'report_date': '2026-10-14', 'trade_date': '2026-10-14',
            'asof_utc': '2026-10-14T22:59:59', 'extracted_at': 'fixture', 'records': records, 'errors': {}}


class Calculations(unittest.TestCase):
    def test_sessions_and_fixed_contract(self):
        out = e.summarize(fixture())
        self.assertEqual(out['prices']['comparison_sessions'], ['2026-10-13', '2026-10-07'])
        self.assertEqual(out['prices']['contracts']['2026-11']['changes'], [1, 5])
        self.assertEqual(out['prices']['spreads']['M1-M2']['value'], -10)
        self.assertEqual(out['prices']['spreads']['M1-M2']['changes'], [0, 0])

    def test_roll_retains_new_contract_history(self):
        raw = fixture()
        raw['records']['p_2026-11']['fields']['expiration'] = '2026-10-13T17:00:00+00:00'
        out = e.summarize(raw)
        self.assertEqual(out['prices']['front_month'], '2026-12')
        self.assertEqual(out['prices']['contracts']['2026-12']['changes'], [1, 5])
        # Expiry-day settlement is still a valid final session for the old contract.
        raw['records']['p_2026-11']['fields']['expiration'] = '2026-10-14T17:00:00+00:00'
        self.assertEqual(e.summarize(raw)['prices']['front_month'], '2026-11')

    def test_gap_does_not_shift_session_or_front(self):
        raw = fixture()
        del raw['records']['p_2026-11']['points']['2026-10-13T00:00:00']
        out = e.summarize(raw)
        self.assertIsNone(out['prices']['contracts']['2026-11']['changes'][0])
        raw['records']['p_2026-11']['points'] = {}
        out = e.summarize(raw)
        self.assertEqual(out['prices']['front_month'], '2026-11')
        self.assertTrue(any('front_month:' in x for x in out['quality']['missing']))

    def test_windows_missing_zero_and_release(self):
        raw = fixture()
        out = e.summarize(raw)
        self.assertEqual(out['physical']['norway']['mean7'], 10)
        self.assertEqual(out['physical']['norway']['mean7_wow'], 7)
        self.assertEqual(out['positioning']['cta']['change_previous'], 5)
        self.assertIsNone(out['positioning']['cta']['release_date'])
        self.assertIsNone(out['forecasts']['revisions'])
        del raw['records']['norway']['points']['2026-10-10T00:00:00']
        self.assertIsNone(e.summarize(raw)['physical']['norway']['mean7'])
        raw['records']['norway']['points'] = {'2026-10-01T00:00:00': 0}
        out = e.summarize(raw)
        self.assertEqual(out['physical']['norway']['value'], 0)
        self.assertTrue(any('norway:' in x for x in out['quality']['stale']))
        json.dumps(out, allow_nan=False)

    def test_weighted_strip_requires_all_contracts(self):
        days = pd.Timestamp('2027-01-01'), pd.Timestamp('2027-02-01'), pd.Timestamp('2027-03-01')
        raw = fixture()
        for d, v in zip(days, [10, 20, 40]):
            raw['records']['p_' + d.strftime('%Y-%m')] = {
                'sid': str(d), 'fields': {}, 'points': {'2026-10-14T00:00:00': v}}
        out = e.summarize(raw)
        self.assertEqual(out['prices']['strips']['Q1_2027']['value'], 23.4444)
        del raw['records']['p_2027-02']
        self.assertIsNone(e.summarize(raw)['prices']['strips']['Q1_2027']['value'])

    def test_stock_changes_and_unverified_data_quarantined(self):
        raw = fixture()
        raw['records']['inventory']['points'] = dict(raw['records']['norway']['points'])
        raw['records']['hdd']['fields']['meta.updated_at'] = 1
        out = e.summarize(raw)
        inv = out['physical']['storage']['inventory']
        self.assertNotIn('mean7', inv)
        self.assertEqual((inv['change1'], inv['change7']), (1, 7))
        self.assertEqual(inv['change7_dates'], ['2026-10-07', '2026-10-14'])
        self.assertFalse(out['forecasts']['usable_for_drafting'])
        self.assertNotIn('ttf_front_month', out['forecasts']['unverified_archive'])
        self.assertFalse(out['physical']['storage']['withdrawal']['usable_for_drafting'])
        self.assertFalse(out['positioning']['crowdedness']['usable_for_drafting'])
        self.assertIsNone(out['physical']['weather']['mean7'])
        self.assertFalse(out['meta']['suitable_for_unattended_drafting'])
        self.assertIn('winter_2027-2028', out['prices']['strips'])

    def test_nwe_sum_requires_matching_daily_components(self):
        raw = fixture()
        for country in ('uk', 'nl', 'be', 'fr', 'de'):
            raw['records']['lng_' + country]['points'] = dict(raw['records']['norway']['points'])
        out = e.summarize(raw)
        self.assertEqual(out['physical']['lng']['nwe5']['value'], 65)
        del raw['records']['lng_nl']['points']['2026-10-10T00:00:00']
        self.assertIsNone(e.summarize(raw)['physical']['lng']['nwe5']['mean7'])

    def test_cta_ratio_needs_matching_run_and_date(self):
        raw = fixture()
        for key in ('cta', 'cta_max'):
            raw['records'][key]['fields']['api_obj'] = {'snap_job_uuid': 'same_run'}
        raw['records']['cta_max']['points'] = {'2026-10-13T00:00:00': 10}
        self.assertEqual(e.summarize(raw)['positioning']['cta_fraction_of_max']['value'], .5)
        raw['records']['cta_max']['fields']['api_obj']['snap_job_uuid'] = 'other_run'
        self.assertNotIn('cta_fraction_of_max', e.summarize(raw)['positioning'])

    def test_replay_deterministic_and_output_boundary(self):
        raw = fixture()
        self.assertEqual(e.summarize(raw), e.summarize(json.loads(json.dumps(copy.deepcopy(raw)))))
        with self.assertRaises(ValueError):
            e.local_path(e.ROOT.parent / 'outside.json')


if __name__ == '__main__':
    unittest.main()

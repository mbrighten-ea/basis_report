"""Offline calculation/contract/provenance checks; no credentials or files needed."""
import copy
import json
import unittest
from types import SimpleNamespace

import pandas as pd
from eod import extract as e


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
    def test_balance_vintage_retained_until_new_complete_run(self):
        def balance(raw, job, level):
            for key, (sid, unit) in e.BALANCE.items():
                if key == 'ttf':
                    continue
                raw['records']['balance_' + key] = {
                    'sid': sid, 'fields': {'unit': unit, 'frequency': 'monthly', 'lifecycle_stage': 'forecast',
                        'api_obj': {'snap_uuid': key + job, 'snap_job_uuid': job, 'snap_shooju_job_id': job}},
                    'points': {d.isoformat(): level for d in pd.date_range('2026-10-01', periods=6, freq='MS')}}
            return raw
        prior = balance(fixture(), 'old', 10)
        raw = balance(fixture(), 'old', 20)
        raw['previous_balance'] = {'asof_utc': '2026-10-13T22:59:59', 'records': prior['records']}
        out = e.summarize(raw)['forecasts']
        self.assertEqual(out['selection'], 'unchanged_from_previous')
        self.assertEqual(out['unverified_archive']['snapshot']['supply']['values'], [10] * 6)
        self.assertIsNone(out['unverified_archive']['revisions'])
        balance(raw, 'new', 20)
        out = e.summarize(raw)['forecasts']
        self.assertEqual(out['selected_vintage']['job_uuid'], 'new')
        self.assertEqual(out['unverified_archive']['revisions']['values']['supply'], [10] * 6)
        self.assertIsNone(out['revisions'])  # Unapproved archive differences stay quarantined.
        self.assertFalse(out['usable_for_drafting'])
        raw['records']['balance_demand']['fields']['api_obj']['snap_job_uuid'] = 'partial_upload'
        out = e.summarize(raw)['forecasts']
        self.assertEqual(out['selection'], 'retained_previous_valid_run')
        self.assertEqual(out['selected_vintage']['job_uuid'], 'old')
        self.assertIsNone(out['unverified_archive']['revisions'])

    def test_ice_source_validation_and_missing_settlement(self):
        queries = []
        def read(query, **kwargs):
            queries.append(query)
            sid = query.split('"')[1]
            if not sid.startswith(e.PRICE_PREFIX):
                return {'fields': {}, 'points': pd.Series(dtype=float)}
            year, month = sid.split('\\')[-3:-1]
            return {'fields': {'source': 'ICE', 'code_id': 'TFM', 'unit': 'usd_MWh',
                'economic_property_subtype': 'settlement', 'contract_obj': {'id': r'TFM\Price',
                'contract_date': f'{year}-{int(month):02}-01T00:00:00'}}, 'points': pd.Series(dtype=float)}
        raw = e.collect(SimpleNamespace(get_series=read), e.date(2026, 10, 15),
                        e.date(2026, 10, 15), '2026-10-15T12:30:00')
        self.assertEqual(raw['records']['p_2026-11']['verified_unit'], 'eur_MWh')
        self.assertNotIn('p_2026-11', raw['errors'])
        out = e.summarize(raw)
        self.assertIsNone(out['prices']['contracts']['2026-11']['value'])
        self.assertEqual(out['prices']['provider'], 'ICE TFM settlement')
        self.assertFalse(any('cme' in q.lower() for q in queries))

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
        self.assertEqual(out['prices']['strips']['Q1_2027']['value'], round((10 * 744 + 20 * 672 + 40 * 743) / 2159, 4))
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

    def test_flow_daily_weekly_and_september_windows(self):
        raw = fixture()
        raw['records']['norway']['points']['2026-09-30T00:00:00'] = 0
        for d in pd.date_range('2026-09-24', '2026-09-29'):
            raw['records']['norway']['points'][d.isoformat()] = 7
        out = e.summarize(raw)['physical']['norway']
        self.assertEqual((out['change1'], out['mean7'], out['previous_mean7']), (1, 10, 3))
        self.assertEqual(out['previous_mean7_dates'], ['2026-10-01', '2026-10-07'])
        self.assertEqual(out['end_september']['value'], 0)
        self.assertEqual(out['end_september']['change_since'], 13)
        self.assertEqual(out['end_september']['mean7'], 6)
        self.assertEqual(out['end_september']['mean7_change'], 4)
        del raw['records']['norway']['points']['2026-09-30T00:00:00']
        out = e.summarize(raw)['physical']['norway']['end_september']
        self.assertIsNone(out['change_since'])
        self.assertIsNone(out['mean7'])
        # A missing prior calendar day must not become a multi-day change.
        del raw['records']['norway']['points']['2026-10-13T00:00:00']
        self.assertIsNone(e.summarize(raw)['physical']['norway']['change1'])

    def test_national_storage_five_exact_dates_and_leap_day(self):
        raw = fixture()
        points = {f'{y}-10-14T00:00:00': float(y - 2021) for y in range(2021, 2027)}
        raw['records']['de_inventory']['points'] = points
        seasonal = e.summarize(raw)['physical']['storage']['countries']['de']['inventory']['seasonal']
        self.assertEqual((seasonal['mean'], seasonal['min'], seasonal['max'], seasonal['difference']), (2, 0, 4, 3))
        del points['2022-10-14T00:00:00']
        self.assertIsNone(e.summarize(raw)['physical']['storage']['countries']['de']['inventory']['seasonal']['mean'])
        raw['report_date'] = raw['trade_date'] = '2028-02-29'
        raw['records']['de_inventory']['points'] = {'2028-02-29T00:00:00': 10, '2024-02-29T00:00:00': 2}
        seasonal = e.summarize(raw)['physical']['storage']['countries']['de']['inventory']['seasonal']
        self.assertEqual(seasonal['dates'], ['2024-02-29'])
        self.assertIsNone(seasonal['mean'])

    def test_quant_alignment_and_missing_contract(self):
        raw = fixture()
        for key in ('cta', 'cta_max', *e.QUANT):
            raw['records'][key]['fields']['api_obj'] = {'snap_job_uuid': 'same'}
        raw['records']['active_contract']['points'] = {'2026-10-13T00:00:00': 202611}
        raw['records']['trigger_1']['points'] = {'2026-10-13T00:00:00': 82, '2026-10-14T00:00:00': 90}
        raw['records']['flow_1']['points'] = {'2026-10-13T00:00:00': 0, '2026-10-14T00:00:00': 100}
        out = e.summarize(raw)['positioning']
        self.assertEqual(out['reference_contract']['value'], '2026-11')
        self.assertEqual(out['strategies']['rows'][0], [1, 82, 0])
        self.assertIsNone(out['cta']['change1'])  # Friday to Tuesday is not d/d.
        self.assertEqual(out['cta']['change_previous'], 5)
        self.assertIsNone(out['dealer_gamma']['value'])
        raw['records']['flow_1']['fields']['api_obj']['snap_job_uuid'] = 'different'
        self.assertEqual(e.summarize(raw)['positioning']['strategies']['rows'][0], [1, 82, None])
        raw['records']['active_contract']['points']['2026-10-13T00:00:00'] = 202613
        out = e.summarize(raw)['positioning']
        self.assertIsNone(out['reference_contract']['value'])
        self.assertEqual(out['strategies']['rows'][0], [1, None, None])

    def test_explicit_previous_settlement_keeps_contract(self):
        out = e.summarize(fixture())['prices']['contracts']['2026-11']
        self.assertEqual(out['previous_settlement'], 8)
        self.assertEqual(out['previous_settlement_date'], '2026-10-13')
        self.assertEqual(out['settlement_date'], '2026-10-14')
        raw = fixture()
        del raw['records']['p_2026-11']['points']['2026-10-14T00:00:00']
        out = e.summarize(raw)['prices']['contracts']['2026-11']
        self.assertIsNone(out['settlement_date'])
        self.assertIsNone(out['value'])
        self.assertEqual(out['previous_settlement'], 8)

    def test_collection_windows_and_national_scope_validation(self):
        queries = {}
        def read(query, **kwargs):
            sid = query.split('"')[1]
            queries[sid] = kwargs
            return {'fields': {'unit': 'mcm', 'frequency': 'daily', 'country': 'Belgium',
                               'lifecycle_stage': 'actual'}, 'points': pd.Series(dtype=float)}
        raw = e.collect(SimpleNamespace(get_series=read), e.date(2027, 3, 1), e.date(2027, 3, 1),
                        '2027-03-01T12:00:00')
        self.assertEqual(queries[e.DAILY['lng'][0]]['df'], '2026-09-24')
        self.assertEqual(queries[e.DAILY['de_inventory'][0]]['df'], '2022-01-20')
        self.assertIn('de_inventory', raw['errors'])

    def test_intraday_rates_average_and_retain_original_points(self):
        points = pd.Series([10., 30., 0.], index=pd.to_datetime(
            ['2026-10-13T01:00:00Z', '2026-10-13T19:00:00Z', '2026-10-14T01:00:00Z']))
        conn = SimpleNamespace(get_series=lambda *a, **k: {'fields': {}, 'points': points})
        r = e.fetch(conn, 'gassco\\Dunkerque', '2026-10-14T23:00:00', '2026-10-13', '2026-10-15', intraday=True)
        self.assertEqual(e.values(r).tolist(), [20, 0])
        self.assertEqual(len(r['intraday_points']), 3)
        with self.assertRaises(ValueError):
            e.fetch(conn, 'daily', 'cutoff', 'start', 'end')

    def test_agsi_fill_requires_matched_facilities_and_capacity(self):
        def record(name, metric, points):
            return {'sid': name + metric, 'fields': {'source_obj': {
                'facility_name': name, 'country_name': 'Germany', 'attribute': metric}}, 'points': points}
        day = '2026-10-14T00:00:00'
        records = [record('A', 'gasInStorage', {day: 1}), record('A', 'workingGasVolume', {day: 2}),
                   record('B', 'gasInStorage', {day: 0}), record('B', 'workingGasVolume', {day: 8})]
        out = e.agsi_fill(records, pd.Timestamp('2026-10-14'))
        self.assertEqual(out['value'], 10)  # Ratio of sums, not mean facility fill.
        self.assertEqual(out['facility_count'], 2)
        self.assertIsNone(e.agsi_fill(records[:-1], pd.Timestamp('2026-10-14'))['value'])
        records[-1]['points'] = {'2026-01-01T00:00:00': 8}
        self.assertIsNone(e.agsi_fill(records, pd.Timestamp('2026-10-14'))['value'])
        # No inventory forward-fill or partial sum when one site skips a day.
        records[-1]['points'] = {day: 8}
        records[0]['points']['2026-10-15T00:00:00'] = 1.2
        self.assertEqual(e.agsi_fill(records, pd.Timestamp('2026-10-15'))['date'], '2026-10-14')
        records.append(record('A', 'gasInStorage', {day: 3}))
        self.assertIsNone(e.agsi_fill(records, pd.Timestamp('2026-10-15'))['value'])

    def test_dashboard_netting_aligns_dates_and_maintenance_windows(self):
        raw = fixture()
        def rate(points):
            return {'points': points}
        day = '2026-10-14T00:00:00'
        raw['dashboard'] = {'rates': {
            'Emden': rate({day: 100, '2026-10-13T00:00:00': 99}),
            'Dornum': rate({day: 50}),
            'nl_entry': rate({'2026-10-13T00:00:00': 1e6})}, 'maintenance': {}}
        key = (e.MAINT_PREFIX + 'Troll').lower()
        raw['dashboard']['maintenance'][key] = {'points': {
            d.isoformat(): 0 for d in pd.date_range('2026-10-14', periods=8)}}
        out = e.summarize(raw)['physical']['norway']
        self.assertIsNone(out['destinations']['de']['value'])  # No cross-date subtraction.
        self.assertEqual(out['destinations']['nl']['value'], .095)
        troll = next(row for row in out['outages']['rows'] if row[1] == 'Troll')
        self.assertEqual(troll[2:], [0, 0])
        del raw['dashboard']['maintenance'][key]['points']['2026-10-18T00:00:00']
        troll = next(row for row in e.summarize(raw)['physical']['norway']['outages']['rows'] if row[1] == 'Troll')
        self.assertEqual(troll[2:], [0, None])

    def test_dashboard_archive_ids_and_metadata_failure_are_explicit(self):
        sid = e.MAINT_PREFIX + 'Troll'
        def scroll(query, **kwargs):
            if e.MAINT_PREFIX in query:
                return [{'series_id': sid + '@asof:2026-10-14T22:59:59',
                         'fields': {'unit': 'mcm_d', 'frequency': 'daily', 'lifecycle_stage': 'forecast'},
                         'points': pd.Series([9.], index=pd.to_datetime(['2026-10-14']))}]
            # A wrong-country or wrong-unit facility invalidates that country;
            # it cannot silently disappear into an apparently complete total.
            return [{'series_id': 'bad-facility', 'fields': {'unit': 'GWh', 'frequency': 'daily'},
                     'points': pd.Series(dtype=float)}]
        conn = SimpleNamespace(scroll=scroll, get_series=lambda *a, **k: {'fields': {}, 'points': pd.Series(dtype=float)})
        out = e.collect_dashboard(conn, pd.Timestamp('2026-10-14'), '2026-10-14T22:59:59')
        self.assertEqual(out['maintenance'][sid.lower()]['sid'], sid)
        self.assertIn('agsi_de', out['errors'])
        self.assertNotIn('de', out['storage'])


if __name__ == '__main__':
    unittest.main()

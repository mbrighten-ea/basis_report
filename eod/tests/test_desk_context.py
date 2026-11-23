"""Desk handover guards over deterministic, fixed-contract source evidence."""
import copy
import json
import unittest

from eod import extract as e
from eod.tests.test_curve import curve_fixture


class DeskContextTests(unittest.TestCase):
    def test_missing_current_settlement_keeps_previous_and_never_substitutes(self):
        raw = curve_fixture()
        record = raw['records']['p_2026-11']
        del record['points']['2026-10-14T00:00:00']
        record['points']['2026-10-13T00:00:00'] = 0.0
        out = e.summarize(raw)
        context = out['prices']['desk_context']
        self.assertIsNone(context['official_settlement']['value'])
        self.assertEqual(context['official_settlement']['status'], 'unavailable')
        previous = context['previous_official_settlement']
        self.assertEqual(previous['value'], 0.0)
        self.assertEqual(previous['settlement_date'], '2026-10-13')
        self.assertEqual(previous['status'], 'previous_session_official_settlement')
        self.assertEqual(previous['source'], record['sid'])
        self.assertIsNone(previous['observed_at'])
        self.assertEqual(context['contract'], '2026-11')
        # Legacy fields remain null/current and zero/previous, respectively.
        contract = out['prices']['contracts']['2026-11']
        self.assertIsNone(contract['value'])
        self.assertEqual(contract['previous_settlement'], 0.0)

    def test_mismatched_contract_is_not_promoted_to_official_context(self):
        raw = curve_fixture()
        raw['records']['p_2026-11']['fields']['contract_obj']['contract_date'] = '2026-12-01T00:00:00'
        context = e.summarize(raw)['prices']['desk_context']
        for name in ('official_settlement', 'previous_official_settlement'):
            self.assertIsNone(context[name]['value'])
            self.assertIn('identity unverified', context[name]['reason'])

    def test_timestamp_and_cutoff_alignment(self):
        raw = curve_fixture()
        for invalid_session in ('2026-10-14', '2026-10-13T12:00:00', '2026-10-13T00:00:00Z'):
            context = e.desk_price_context(raw, 'p_2026-11', invalid_session)
            self.assertIsNone(context['previous_official_settlement']['value'])
            self.assertIn('not aligned', context['previous_official_settlement']['reason'])
        raw['asof_utc'] = '2026-10-12T10:00:00'
        context = e.desk_price_context(raw, 'p_2026-11', '2026-10-13')
        self.assertIsNone(context['official_settlement']['value'])
        self.assertIsNone(context['previous_official_settlement']['value'])

    def test_stale_history_cannot_become_a_previous_session_or_milestone(self):
        raw = curve_fixture()
        for key, record in raw['records'].items():
            if key.startswith('p_'):
                record['points'] = {'2026-10-01T00:00:00': 100.0}
        context = e.summarize(raw)['prices']['desk_context']
        self.assertIsNone(context['previous_official_settlement']['value'])
        self.assertIn('consistent rolls and coverage', context['unavailable']['historical_milestone'])

    def test_missing_optional_data_has_concise_reasons_without_session_narrative(self):
        raw = curve_fixture()
        context = e.summarize(raw)['prices']['desk_context']
        self.assertEqual(set(context['unavailable']), {
            'current_indicative_observation', 'intraday_range', 'session_sequence', 'historical_milestone'})
        self.assertIn('no movement or cause inferred', context['unavailable']['session_sequence'])
        raw['records'] = {key: record for key, record in raw['records'].items() if not key.startswith('p_')}
        missing = e.summarize(raw)['prices']['desk_context']
        self.assertIsNone(missing['contract'])
        self.assertIsNone(missing['previous_official_settlement']['value'])
        json.dumps(missing, allow_nan=False)

    def test_approved_forecast_and_drivers_are_not_inferred_from_archive_changes(self):
        raw = curve_fixture()
        for key, (sid, unit) in e.BALANCE.items():
            raw['records']['balance_' + key] = {'sid': sid,
                'fields': {'source': 'Energy Aspects', 'forecast_start_date': '2026-10-01',
                    'unit': unit, 'frequency': 'monthly', 'lifecycle_stage': 'forecast',
                    'api_obj': {'snap_uuid': key, 'snap_job_uuid': 'new', 'snap_shooju_job_id': 2}},
                'points': {f'{m}-01T00:00:00': 20 for m in ('2026-10', '2026-11', '2026-12', '2027-01', '2027-02', '2027-03')}}
        previous = copy.deepcopy(raw['records'])
        for key, record in previous.items():
            if key.startswith('balance_'):
                record['fields']['api_obj']['snap_job_uuid'] = 'old'
                record['points'] = {date: 10 for date in record['points']}
        raw['previous_balance'] = {'asof_utc': '2026-10-13T12:00:00', 'records': previous}
        forecast = e.summarize(raw)['forecasts']
        self.assertIsNotNone(forecast['unverified_archive']['revisions'])
        self.assertFalse(forecast['usable_for_drafting'])
        self.assertIsNone(forecast['revisions'])
        context = forecast['desk_context']
        self.assertEqual(context['status'], 'unavailable')
        for name in ('latest_approved_forecast', 'previous_approved_forecast', 'approved_revision', 'documented_revision_drivers'):
            self.assertIsNone(context[name])

    def test_replay_preserves_existing_settlement_data_and_provenance(self):
        raw = curve_fixture()
        original = copy.deepcopy(raw)
        result = e.summarize(raw)
        self.assertEqual(raw, original)
        self.assertEqual(result, e.summarize(json.loads(json.dumps(raw))))
        context = result['prices']['desk_context']
        self.assertEqual(context['official_settlement']['value'], result['prices']['contracts']['2026-11']['value'])
        self.assertEqual(context['official_settlement']['status'], 'verified_official_settlement')
        self.assertEqual(result['meta']['schema'], 3)


if __name__ == '__main__':
    unittest.main()

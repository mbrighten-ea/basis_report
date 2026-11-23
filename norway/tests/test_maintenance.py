"""Policy correction, explicit maintenance semantics and archived-vintage discipline."""
from report_outputs import temporary_directory
from datetime import datetime
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import pandas as pd

from norway import candidates, history, maintenance, policy, production, review, sources
from norway.workbooks import ROOT, cell, digest, opened


class MaintenanceMathTests(unittest.TestCase):
    def test_no_fixed_gap_policy(self):
        dates = [f'2026-10-{d:02d}' for d in range(1, 20)]
        for actual in (299, 300, 302, 331.285789):
            d = production.diagnostics(300, actual, '2026-10', dates)
            self.assertNotIn('intervention_threshold_exceeded', d)
            self.assertNotIn('residual_mcm_d', d['policy'])
            self.assertNotIn('required_direction', d)

    def test_sign_daily_volumes_monthly_volumes_rates(self):
        self.assertEqual(maintenance.normalize({'2026-10-01': -7}, {'unit': 'mcm', 'frequency': 'daily'}, sign=-1), {'2026-10-01': 7})
        self.assertEqual(maintenance.normalize({'2026-10-01': .31}, {'unit': 'bcm', 'frequency': 'monthly'}, monthly=True), {'2026-10-01': 10})
        self.assertEqual(maintenance.normalize({'2026-10-01': 7}, {'unit': 'mcm_d', 'frequency': 'monthly'}, monthly=True), {'2026-10-01': 7})
        for fields in ({'unit': 'MW', 'frequency': 'daily'}, {'unit': 'mcm_d', 'frequency': 'hourly'}):
            with self.assertRaises(ValueError):
                maintenance.normalize({'2026-10-01': 7}, fields)
        with self.assertRaises(ValueError):
            maintenance.normalize({'2026-10-01T12:00': 7}, {'unit': 'mcm_d', 'frequency': 'daily'})

    def test_event_hourly_integration_and_dst(self):
        hours = pd.date_range('2026-10-24T22:00', periods=25, freq='h')
        result = maintenance.event_daily(pd.Series(10., index=hours), {'unit': 'mcm_d', 'timezone': 'Europe/Oslo'}, '2026-10')
        self.assertEqual(result, {'2026-10-25': 10})
        partial = maintenance.event_daily(pd.Series(12., index=pd.date_range('2026-10-19T06:00', periods=6, freq='h')),
                                         {'unit': 'mcm_d', 'timezone': 'Europe/Oslo'}, '2026-10')
        self.assertEqual(partial, {'2026-10-19': 3})
        with self.assertRaises(ValueError):
            maintenance.event_daily(pd.Series([10., 10.], index=pd.to_datetime(['2026-10-19T00:00', '2026-10-19T02:00'])),
                                    {'unit': 'mcm_d', 'timezone': 'Europe/Oslo'}, '2026-10')

    def test_remaining_only_revisions_no_missing_zero_or_elapsed_hindsight(self):
        origin = {d: 10 for d in maintenance.calendar_dates('2025-10')}
        outcome = {d: (100 if d < '2025-10-20' else 12) for d in origin}
        sample = maintenance.revision_sample(origin, outcome, '2025-10', 19)
        self.assertAlmostEqual(sample['remaining_month_addition_mcm_d_equivalent'], 24 / 31)
        self.assertEqual(sample['remaining_days_rate_revision_mcm_d'], 2)
        self.assertNotEqual(sample['full_month_revision_mcm_d'], 24 / 31)
        del origin['2025-10-31']
        with self.assertRaises(ValueError):
            maintenance.revision_sample(origin, outcome, '2025-10', 19)

    def test_history_queries_frozen_origins_and_sufficient_sample_rule(self):
        calls = []
        def read(conn, sid, start, end, cutoff, **kw):
            calls.append((sid, start, cutoff))
            # One unavailable archive cannot silently become a zero revision sample.
            if start.startswith('2023'):
                raise ValueError('No archive')
            return {'points': {d: (10 if cutoff[8:10] == '19' else 12) for d in maintenance.calendar_dates(start[:7])}}
        book = {'sheets': {'Y+1 maintenance_additions': {'C3': {'value': '2021-10-01'}}}}
        def cache(state, category, identity, loader, force):
            self.assertEqual(category, 'historical')
            try:
                return {'available': True, 'data': loader()}
            except ValueError:
                return {'available': False, 'reason': 'Archive unavailable'}
        with patch('norway.maintenance.sources.connection', return_value=object()), \
                patch('norway.maintenance.events', return_value={'available': False}), \
                patch('norway.maintenance.read_series', side_effect=read), patch('norway.maintenance.sources.cached_read', side_effect=cache):
            r = maintenance.historical_additions(None, book, '2026-10', '2026-10-19')
        self.assertEqual(r['sample_count'], 4)
        self.assertFalse(r['summary_supported'])
        self.assertIsNone(r['median'])
        self.assertTrue(all(cutoff < '2026-10-19' for _, _, cutoff in calls))
        for sample in r['samples']:
            self.assertEqual(sample['origin_cutoff'], f"{sample['year']}-10-19T23:59:59")
            self.assertEqual(sample['outcome_cutoff'], f"{sample['year']}-11-07T23:59:59")
        self.assertFalse(r['event_attribution']['available'])

    def test_sid_identity_validation_and_no_write_calls(self):
        class Unexpected:
            def scroll(self, *args, **kwargs):
                return [{'series_id': 'unrelated', 'fields': {}, 'points': {}}]
        with self.assertRaises(ValueError):
            maintenance.read_many(Unexpected(), [maintenance.ORIGINAL], '2026-10', '2026-10-19')

    def test_event_unknown_classification_and_future_disclosure_excluded(self):
        meta = {'capacity_type': 'Unavailable Capacity', 'event_status': 'Active', 'event_id': 'test',
                'affected_asset_or_unit': 'Test asset', 'publication_date_time': '2026-10-18T10:00:00+00:00',
                'type_of_unavailability': 'Unspecified', 'revision': '001'}
        def row(info):
            return {'series_id': 'gassco\\past_events\\test',
                    'fields': {'source_obj': info, 'unit': 'mcm_d', 'timezone': 'Europe/Oslo'},
                    'points': pd.Series([10., 10.], index=pd.date_range('2026-10-19T10:00', periods=2, freq='h'))}
        conn = unittest.mock.Mock()
        conn.scroll.return_value = [row(meta), row({**meta, 'event_id': 'future', 'publication_date_time': '2026-10-20T10:00:00+00:00'})]
        with patch('norway.maintenance.sources.connection', return_value=conn), \
                patch('norway.maintenance.sources.cached_read', side_effect=lambda s, c, i, load, f: {'available': True, 'data': load()}):
            r = maintenance.events(None, '2026-10', '2026-10-19T12:00:00')['data']
        self.assertEqual(len(r['events']), 1)
        self.assertEqual(r['events'][0]['classification'], 'unknown')
        self.assertEqual(len(r['warnings']), 1)
        self.assertIn('@asof:2026-10-19T12:00:00', conn.scroll.call_args.args[0])

    def test_index_only_evaluates_selected_branch(self):
        from norway.formulas import evaluate, tree
        def resolve(sn, a):
            if a != 'B2':
                raise ValueError('Unselected cell must not be calculated')
            return 7
        self.assertEqual(evaluate(tree('=INDEX(A1:C3,2,2)'), resolve, 'Sheet'), 7)

    def test_maintenance_scenario_respects_capacity_and_zero_floor(self):
        sn = production.SHEET
        book = {'sheets': {sn: {'A1': {'value': 6}, 'B1': {'value': 10}, 'C1': {'value': 3, 'formula': '=5-2'}}}}
        deduction = {'deduction_cell': sn + '!C1', 'net_cell': sn + '!A1', 'manual_driver_supported': True,
                     'verified': True, 'deduction_formula': '=5-2', 'net_formula': '=MIN(MAX(B1-C1,0),6)'}
        with patch('norway.candidates.production.aggregate_check', return_value={'verified': True, 'recalculated': {'HN1': 6}}), \
                patch('norway.candidates.production.downstream', side_effect=lambda b, r, o: {'HN1': o['A1']}):
            for offset, expected in [(-3, 6), (1, 4), (9, 0)]:
                result = candidates.simulate(book, 1, [{'cell': sn + '!C1', 'after': offset}], [], [deduction])
                self.assertEqual(result['gassco_mcm_d'], expected)
            with self.assertRaises(ValueError):
                candidates.simulate(book, 1, [{'cell': sn + '!C1', 'after': -6}], [], [deduction])


class PolicyMigrationTests(unittest.TestCase):
    def test_old_recommendations_and_approvals_invalidated_append_only(self):
        with temporary_directory('norway') as tmp:
            history.save_run(tmp, {'run_id': 'old', 'configuration': {'policy': {'threshold_annualised_bcm': 2}}})
            with history.database(tmp) as db:
                db.execute('INSERT INTO proposals VALUES(?,?,?)', ('legacy', 'old', json.dumps({'kind': 'production'})))
                db.execute('INSERT INTO events(proposal_id,created,status,reason,payload) VALUES(?,?,?,?,?)',
                           ('legacy', '2026-10-18', 'accepted', 'Old assumption', '{}'))
            result = history.invalidate_legacy(tmp)
            self.assertEqual(result['invalidated_proposal_ids'], ['legacy'])
            self.assertEqual(result['invalidated_run_ids'], ['old'])
            self.assertEqual(result['invalidated_run_count'], 1)
            history.invalidate_legacy(tmp)
            self.assertEqual([e['status'] for e in history.history(tmp)], ['accepted', 'invalidated'])
            self.assertEqual(history.proposals(tmp)[0]['review_status'], 'invalidated')
            with self.assertRaises(ValueError):
                history.decide(tmp, 'legacy', 'accepted', 'Cannot revive')
            with self.assertRaises(ValueError):
                history.propose(tmp, 'old', {'kind': 'no-change'})
            self.assertFalse(history.approved_policy(tmp)['approved'])
            with self.assertRaises(ValueError):
                history.approve_policy(tmp, 2, 1, 2, 'Retired policy')
            self.assertEqual(history.approved_policy(tmp)['policy_version'], policy.VERSION)


class MaintenanceWorkbookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = [ROOT / 'excel_files' / f'Norwegian {role} model MB_COPY.xlsx' for role in ('production', 'flows')]
        if not all(p.exists() for p in cls.files):
            raise unittest.SkipTest('Private workbooks absent')
        cls.hashes = [digest(p) for p in cls.files]
        from norway.tests.reference import reference_opened
        with reference_opened() as (_, books):
            cls.book = books['production']
        cls.evidence = maintenance.analyse(None, cls.book, 465, '2026-10', '2026-10-19')

    @classmethod
    def tearDownClass(cls):
        assert cls.hashes == [digest(p) for p in cls.files], 'Source workbook bytes changed'

    def test_source_effective_manual_net_regressions(self):
        rows = {f['field']: f for f in self.evidence['field_maintenance']}
        ol, dv = rows['ORMEN LANGE'], rows['DVALIN']
        self.assertEqual(ol['source_cell'], 'maintenance!O96')
        self.assertAlmostEqual(ol['source_assumption_mcm_d'], 7.910618279569894)
        self.assertAlmostEqual(ol['effective_deduction_mcm_d'], 8.296351694066146)
        self.assertEqual(ol['manual_offset_mcm_d'], -4)
        self.assertAlmostEqual(ol['net_forecast_mcm_d'], 14.581686898785161)
        self.assertTrue(ol['verified'])
        self.assertIn('Y+1 maintenance_additions!EO27', ol['evidence'])
        self.assertEqual(dv['source_cell'], 'maintenance!F96')
        self.assertAlmostEqual(dv['source_assumption_mcm_d'], 3.17741935483871)
        self.assertAlmostEqual(dv['net_forecast_mcm_d'], 5.194951505929511)
        self.assertTrue(dv['verified'])
        self.assertEqual(maintenance.workbook_sources(self.book)['ORMENLANGE']['sid'],
                         r'teams\natural_gas\EUR\NO_maintenance_Ormen_Lange')

    def test_no_double_count_or_invented_freshness(self):
        evidence = self.evidence
        self.assertFalse(evidence['fresh_operational_data_available'])
        self.assertEqual(evidence['additional_maintenance_applied_mcm_d'], 0)
        self.assertTrue(all(d['unavailability_mcm_d'] is None and d['production_loss_mcm_d'] is None for d in evidence['daily_unavailability']))
        nyhamna = [d for d in evidence['dependencies'] if d['processing_facility'] == 'Nyhamna']
        self.assertGreaterEqual(len(nyhamna), 2)
        self.assertTrue(all('No cross-asset sums' in d['overlap_resolution'] for d in nyhamna))

    def test_failed_live_reads_do_not_present_stale_maintenance(self):
        failed = {'available': False, 'data': None, 'reason': 'Offline', 'stale_cache_available': True}
        with patch('norway.maintenance.sources.cached_read', return_value=failed):
            r = maintenance.analyse(None, self.book, 465, '2026-10', '2026-10-19', live=True)
        self.assertFalse(r['fresh_operational_data_available'])
        self.assertTrue(all(d['unavailability_mcm_d'] is None for d in r['daily_unavailability']))
        self.assertTrue(all(f['latest_operational'] is None for f in r['field_maintenance']))
        self.assertEqual(r['historical_additions']['sample_count'], 0)
        self.assertIsNone(r['historical_additions']['median'])

    def test_upward_and_combined_paths_formula_preservation(self):
        d = production.diagnostics(326.6342372265713, 331.2857894736842, '2026-10', [f'2026-10-{n:02d}' for n in range(1, 20)])
        fields = production.registry(self.book, 465)
        result = candidates.generate(self.book, 465, d, fields, self.evidence,
            {'difference_from_workbook_mcm_d': d['deviation_mcm_d']})
        scenarios = [s for s in result if s.get('changes')]
        self.assertTrue(scenarios)
        self.assertTrue(all(s['gassco_change_mcm_d'] > 0 and not s['applied'] and not s['published'] for s in scenarios))
        combo = next(s for s in scenarios if s['label'] == 'Balanced')
        self.assertGreater(len(combo['changes']), 1)
        labels = [c['label'] for c in combo['evidence']['components']]
        self.assertAlmostEqual(combo['gassco_change_mcm_d'], sum(s['gassco_change_mcm_d'] for s in scenarios if s['label'] in labels))
        ol = next(s for s in scenarios if s['changes'][0]['cell'] == 'Production mcm_d!BJ465')
        self.assertAlmostEqual(ol['gassco_change_mcm_d'], .385733414496252)
        for change in ol['changes']:
            _, old = maintenance.manual_component(change['before_formula'])
            _, new = maintenance.manual_component(change['after_formula'])
            self.assertEqual(change['before_formula'][:old.start()], change['after_formula'][:new.start()])
        self.assertEqual(cell(self.book, production.SHEET, 'BJ465', True), ol['changes'][0]['before_formula'])


if __name__ == '__main__':
    unittest.main()

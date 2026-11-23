"""Offline safety/branch tests; optional local benchmark files are never committed."""
from report_outputs import temporary_directory
from dataclasses import replace
import copy
import json
import math
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from norway import flows, history, production, review, sources
from norway.formulas import Unverified, evaluate, tree
from norway.workbooks import DEFAULT_STATE, ROOT, cell, digest, ingest, month_row, opened, parse, state_path, unchanged


class BranchTests(unittest.TestCase):
    def setUp(self):
        self.inputs = flows.Inputs(300, 0, 20, 30, 80, 120, .4, 100, .6, 180)

    def test_positive_residual_fr_then_uk(self):
        p = replace(self.inputs, x=.2, ad=.2)
        r = flows.calculate(p)
        self.assertEqual(r['stages']['AM'], 60)
        self.assertEqual(r['stages']['AP'], 40)
        self.assertEqual(r['residual'], 20)

    def test_negative_residual_is_not_silently_repaired(self):
        r = flows.calculate(replace(self.inputs, s=100, aa=50, ag=30))
        self.assertLess(r['residual'], 0)
        self.assertTrue(any('exceed supply' in w for w in r['warnings']))

    def test_adjustments_follow_capacity_minimum(self):
        r = flows.calculate(replace(self.inputs, q=200, s=10, aa=50))
        self.assertEqual(r['stages']['T'], 130)
        self.assertIn('UK: capacity exceeded', r['warnings'])

    def test_zero_allocation_and_zero_residual(self):
        p = flows.Inputs(0, 0, 0, 30, 0, 120, 0, 100, 0, 180)
        r = flows.calculate(p)
        self.assertEqual(sum(r['outputs'].values()), 0)
        self.assertEqual(r['residual'], 0)

    def test_k_reduces_nl_de_available_capacity(self):
        p = replace(self.inputs, ad=2)
        a, b = flows.calculate(p), flows.calculate(replace(p, k=2))
        self.assertEqual(b['capacities']['NL_DE'], a['capacities']['NL_DE'] - 2)
        self.assertEqual(b['stages']['AH'], a['stages']['AH'] - 2)

    def test_branch_changes_when_fr_capacity_binds(self):
        p = replace(self.inputs, x=.3, ad=.5)
        a = flows.calculate(p)
        b = flows.calculate(replace(p, aa=50))
        self.assertEqual(a['stages']['AL'], 'N')
        self.assertEqual(b['stages']['AL'], 'Y')
        self.assertGreater(a['stages']['AM'], 0)
        self.assertEqual(b['stages']['AM'], 0)

    def test_nonfinite_rejected(self):
        for value in (float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                flows.calculate(replace(self.inputs, total=value))

    def test_supply_balance_identity_for_bounded_enumeration(self):
        for total in (0, 100, 300, 500):
            for shift in (-200, -1, 0, 1, 200):
                r = flows.calculate(replace(self.inputs, total=total, aa=shift))
                self.assertAlmostEqual(total, sum(r['outputs'].values()) + r['residual'])


class ArithmeticTests(unittest.TestCase):
    def test_month_days_and_units(self):
        dates = [f'2026-10-{d:02d}' for d in range(1, 20)]
        r = production.diagnostics(326.6342372265713, 331.2857894736842, '2026-10', dates)
        self.assertAlmostEqual(r['deviation_mcm_d'], 4.6515522471129)
        self.assertAlmostEqual(r['observed_discrepancy_mcm_d'], 4.6515522471129)
        self.assertAlmostEqual(r['annualised_deviation_bcm'], 1.6978165701962)
        self.assertEqual(r['remaining_days'], 12)
        self.assertAlmostEqual(r['required_remaining_rate_to_hold_forecast_mcm_d'], 319.269279502)
        self.assertFalse(r['policy']['approved'])

    def test_gapped_days_unverified(self):
        r = production.diagnostics(300, 310, '2026-02', ['2026-02-01', '2026-02-03'])
        self.assertFalse(r['complete_daily_coverage'])
        self.assertIsNone(r['required_remaining_rate_to_hold_forecast_mcm_d'])

    def test_leap_year_and_completed_month(self):
        dates = [f'2028-02-{d:02d}' for d in range(1, 30)]
        r = production.diagnostics(300, 310, '2028-02', dates)
        self.assertEqual(r['days_in_month'], 29)
        self.assertIsNone(r['required_remaining_rate_to_hold_forecast_mcm_d'])

    def test_closed_interpreter_and_lazy_if(self):
        resolve = lambda sn, a: {'A1': 5, 'A2': 10}.get(a)
        self.assertEqual(evaluate(tree('=SUM(A1:A2)+IF(1=1,2,1/0)'), resolve, 'Sheet'), 17)
        self.assertAlmostEqual(evaluate(tree('=2+3*4+5%'), resolve, 'Sheet'), 14.05)
        for formula in ('=WEBSERVICE("https://example.org")', '=_xll.SJWrite(A1)', '=INDIRECT("A1")'):
            with self.assertRaises(Unverified):
                evaluate(tree(formula), resolve, 'Sheet')
        with self.assertRaises(Unverified):
            evaluate(tree('=IFERROR(UNKNOWN(A1),0)'), resolve, 'Sheet')


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = temporary_directory('norway')
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / 'review'
        state_path(self.state)
        self.run = {'run_id': 'test-run'}
        history.save_run(self.state, self.run)
        self.identifier = history.propose(self.state, 'test-run', {'kind': 'no-change'})

    def test_acceptance_does_not_apply(self):
        history.decide(self.state, self.identifier, 'accepted', 'retain baseline')
        self.assertEqual([e['status'] for e in history.history(self.state)], ['proposed', 'accepted'])
        with self.assertRaises(ValueError):
            history.decide(self.state, self.identifier, 'manually submitted', 'not applied')

    def test_verification_requires_manual_attestation_and_evidence(self):
        history.decide(self.state, self.identifier, 'accepted', 'reviewed')
        with self.assertRaises(ValueError):
            history.decide(self.state, self.identifier, 'verified', 'not yet', {'matches': True})
        history.decide(self.state, self.identifier, 'manually applied', 'analyst edited Excel')
        with self.assertRaises(ValueError):
            history.decide(self.state, self.identifier, 'verified', 'failed', {'matches': False})
        history.decide(self.state, self.identifier, 'verified', 'matching refresh', {'matches': True})
        history.decide(self.state, self.identifier, 'manually submitted', 'analyst attestation')
        self.assertEqual(history.history(self.state)[-1]['status'], 'manually submitted')

    def test_append_only_database(self):
        with history.database(self.state) as db:
            for sql in ('DELETE FROM events', 'UPDATE events SET reason="overwrite"', 'DELETE FROM runs', 'DELETE FROM proposals'):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(sql)

    def test_imported_decision_is_only_a_proposal(self):
        doc = {'schema_version': '1.0', 'run_id': 'test-run', 'recommendations': [
            {'reason': 'ChatGPT suggestion', 'decision': 'accepted', 'changes': [{'cell': 'Forecasts!AA134', 'after': -2}]}]}
        ids = history.import_feedback(self.state, 'test-run', doc)
        self.assertEqual(history.history(self.state)[-1]['status'], 'proposed')
        self.assertEqual(history.proposal(self.state, ids[0])[0]['suggested_decision'], 'accepted')
        doc['policy'] = {'threshold': 1}
        with self.assertRaises(ValueError):
            history.import_feedback(self.state, 'test-run', doc)

    def test_hash_guard_on_success_and_failure(self):
        path = Path(self.tmp.name) / 'original.xlsx'
        path.write_bytes(b'not an authored workbook')
        sha = digest(path)
        with unchanged([path]):
            self.assertEqual(digest(path), sha)
        with self.assertRaisesRegex(ValueError, 'Source changed'):
            with unchanged([path]):
                path.write_bytes(b'synthetic change')

    def test_source_cache_ttl_failure_and_force(self):
        load = unittest.mock.Mock(return_value={'value': 1})
        first = sources.cached_read(self.state, 'operational', {'sid': 'synthetic'}, load)
        sources.cached_read(self.state, 'operational', {'sid': 'synthetic'}, load)
        self.assertEqual(load.call_count, 1)
        load.side_effect = ValueError('unavailable')
        failed = sources.cached_read(self.state, 'operational', {'sid': 'synthetic'}, load, force=True)
        self.assertFalse(failed['available'])
        self.assertIsNone(failed['data'])
        self.assertTrue(failed['stale_cache_available'])

    def test_outside_state_rejected(self):
        with self.assertRaises(ValueError):
            state_path(ROOT / 'excel_files')

    def test_legacy_state_migrates_without_losing_snapshot_bytes(self):
        with temporary_directory('norway') as tmp:
            root = Path(tmp)
            legacy = root / 'snapshots'
            legacy.mkdir()
            original = legacy / 'synthetic.xlsx'
            original.write_bytes(b'immutable synthetic input')
            sha = digest(original)
            internal = state_path(root)
            self.assertEqual(internal, root / '.state')
            self.assertEqual(digest(internal / 'snapshots/synthetic.xlsx'), sha)
            self.assertFalse(legacy.exists())
            self.assertEqual(state_path(internal), internal)

    def test_conflicting_legacy_state_is_preserved(self):
        with temporary_directory('norway') as tmp:
            root = Path(tmp)
            (root / 'snapshots').mkdir()
            (root / '.state/snapshots').mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, 'Both old and new'):
                state_path(root)
            self.assertTrue((root / 'snapshots').exists())
            self.assertTrue((root / '.state/snapshots').exists())

    def test_direct_export_preserves_runs_and_keeps_one_visible_monthly_file(self):
        first = {'schema_version': '1.0', 'run_id': 'direct-first', 'reporting_month': '2026-10'}
        old = review.export(self.state, first)
        second = {**first, 'run_id': 'direct-second'}
        current = review.export(self.state, second)
        self.assertFalse(old.exists())
        self.assertEqual(list(self.state.glob('norway-2026-10_*.json')), [current])
        with history.database(self.state) as db:
            ids = {r[0] for r in db.execute('SELECT id FROM runs')}
        self.assertTrue({'direct-first', 'direct-second'} <= ids)
        with self.assertRaises(ValueError):
            review.export(self.state, {**second, 'bad': float('nan')})
        self.assertEqual(list(self.state.glob('norway-2026-10_*.json')), [current])

    def test_policy_requires_explicit_approval_and_stays_out_of_imports(self):
        self.assertFalse(history.approved_policy(self.state)['approved'])
        before = history.history(self.state)
        with self.assertRaises(ValueError):
            history.approve_policy(self.state, 2.5, 1.2, 1.8, 'Retired review limits')
        self.assertEqual(history.history(self.state), before)
        with self.assertRaises(ValueError):
            history.approve_policy(self.state, float('nan'), 2, 1, 'invalid')

    def test_verify_new_workbook_evidence_and_mismatches(self):
        from contextlib import contextmanager
        proposed = {'kind': 'flows', 'changes': [{'cell': 'Forecasts!AA134', 'after': -2}],
                    'predicted_cells': {'Forecasts!AX134': 90}}
        run = {'sources': {'flows': {'sha256': 'old'}}, 'reporting_month': '2026-10'}
        book = {'sheets': {'Forecasts': {'AA134': {'value': -2}, 'AX134': {'value': 90}}}}
        @contextmanager
        def refreshed(*args):
            yield {'id': 'new-registration', 'sources': {'flows': {'sha256': 'new'}}}, {'flows': book}
        with patch('norway.review.history.proposal', return_value=(proposed, run)), patch('norway.review.opened', refreshed), \
                patch('norway.review.validate', return_value={'flow_current': {'verified': True}}):
            self.assertTrue(review.verify(self.state, 'synthetic')['matches'])
            book['sheets']['Forecasts']['AX134']['value'] = 89
            self.assertFalse(review.verify(self.state, 'synthetic')['matches'])


class WorkbookBenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.production = ROOT / 'excel_files/Norwegian production model MB_COPY.xlsx'
        cls.flows = ROOT / 'excel_files/Norwegian flows model MB_COPY.xlsx'
        if not cls.production.exists() or not cls.flows.exists():
            raise unittest.SkipTest('Private reference workbooks absent; use local ingest and validate')
        cls.hashes = [digest(cls.production), digest(cls.flows)]
        from norway.tests.reference import reference_opened
        with reference_opened() as (_, books):
            cls.books = books

    @classmethod
    def tearDownClass(cls):
        assert cls.hashes == [digest(cls.production), digest(cls.flows)], 'Source workbook changed'

    def test_date_lookup_and_october_baseline(self):
        p, f = self.books['production'], self.books['flows']
        self.assertEqual(month_row(p, production.SHEET, 'E', '2026-10'), 465)
        self.assertEqual(month_row(f, 'Forecasts', 'D', '2026-10'), 134)
        self.assertEqual(month_row(p, production.SHEET, 'E', '2026-11'), 466)
        self.assertAlmostEqual(cell(p, production.SHEET, 'HN465'), 326.6342372265713)

    def test_at_least_37_consecutive_rows_and_all_intermediate_caches(self):
        checks = flows.benchmark(self.books['flows'])
        self.assertGreaterEqual(len(checks), 37)
        self.assertTrue(all(x['verified'] for x in checks), checks)
        self.assertTrue(all(b['row'] == a['row'] + 1 for a, b in zip(checks, checks[1:])))
        self.assertLessEqual(max(x['max_difference_mcm_d'] for x in checks), 1e-8)

    def test_aa_plus_one_critical_regression(self):
        f = self.books['flows']
        r = flows.simulate(f, 134, {'AA': cell(f, 'Forecasts', 'AA134') + 1})
        self.assertAlmostEqual(r['effects']['FR_BE'], 0, places=12)
        self.assertIn('Adjustment has no effect on final destinations', r['warnings'])

    def test_changed_formula_blocks_simulation(self):
        f = copy.deepcopy(self.books['flows'])
        f['sheets']['Forecasts']['AM134']['formula'] = '=AK134'
        with self.assertRaises(ValueError):
            flows.simulate(f, 134, {'AA': -2})

    def test_field_and_publication_paths(self):
        p = self.books['production']
        self.assertTrue(production.aggregate_check(p, 465)['verified'])
        result = production.simulate(p, 465, 'L', 9.3)
        self.assertAlmostEqual(result['effects']['HN465'], 1)
        self.assertAlmostEqual(result['effects']['HM465'], .031)
        self.assertAlmostEqual(result['effects']['IB465'], .031)
        self.assertFalse(result['published'])
        with self.assertRaises(ValueError):
            production.simulate(p, 465, 'Q', 1)

    def test_full_bundle_and_filtered_asof(self):
        daily = review.daily_observations(self.books['flows'], '2026-10', '2026-10-10')
        self.assertEqual(len(daily), 10)
        from norway.tests.reference import registration
        bundle = review.analyse(DEFAULT_STATE, '2026-10', '2026-10-19', registration()['id'])
        json.dumps(bundle, allow_nan=False)
        self.assertEqual(bundle['production']['diagnostics']['observed_days'], 19)
        self.assertAlmostEqual(bundle['production']['diagnostics']['actual_mtd_mcm_d'], 331.2857894736842)
        self.assertTrue(any('subtracts EB465 twice' in w for w in bundle['warnings']))
        self.assertFalse(bundle['prices']['available'])
        self.assertEqual(bundle['production']['candidates'][0]['kind'], 'no-change')
        compact = review.compact_bundle(bundle)
        self.assertLess(len(json.dumps(compact)), len(json.dumps(bundle)) / 3)
        self.assertNotIn('sid_lineage', compact)
        self.assertEqual(compact['production']['conditional_forecast'], bundle['production']['conditional_forecast'])
        reconciliation = compact['maintenance']['production_reconciliation']
        self.assertIsNone(reconciliation['incremental_expected_production_loss_mcm_d'])
        losses=compact['production']['conditional_forecast']['incremental_loss_transformations']
        if losses:
            self.assertAlmostEqual(reconciliation['specified_scenario_full_month_production_loss_mcm_d'],
                sum(r['lost_volume_mcm'] for r in losses)/31)
            self.assertTrue(any(r.get('frozen_replay') for r in bundle['maintenance']['retrieval_evidence']))
        else:
            self.assertIsNone(reconciliation['specified_scenario_full_month_production_loss_mcm_d'])
        from norway import forecast
        inputs = compact['production']['conditional_forecast']['inputs']
        replay = forecast.month_end(compact['production']['diagnostics'], inputs['daily_actuals'], inputs['assumptions'])
        self.assertEqual(replay, compact['production']['conditional_forecast'])
        halten = next(f for f in compact['production']['field_registry'] if f['column'] == 'GK')
        self.assertTrue({'2025-10', '2026-07', '2026-09', '2026-10', '2026-11'} <=
                        {h['month'] for h in halten['profile_diagnostics']['history']})

    def test_cli_simulation_and_export_in_isolated_state(self):
        import contextlib
        import io
        from norway.__main__ import main
        with temporary_directory('norway') as tmp:
            ingest(self.production, self.flows, tmp)
            capture = io.StringIO()
            with contextlib.redirect_stdout(capture):
                code = main(['--state', tmp, 'simulate', '--month', '2026-10', '--as-of', '2026-10-19', '--aa', '-2'])
            self.assertEqual(code, 0)
            result = json.loads(capture.getvalue())
            self.assertEqual(result['effects']['FR_BE'], 0)
            saved, run = history.proposal(tmp, result['proposal_id'])
            self.assertEqual(saved['kind'], 'flows')
            dest = review.export(tmp, run)
            self.assertTrue(dest.is_relative_to(Path(tmp)))
            self.assertEqual(dest.parent, Path(tmp))
            self.assertRegex(dest.name, r'^norway-2026-10_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}(?:_r\d+)?\.json$')
            self.assertEqual(json.loads(dest.read_text(encoding='utf-8'))['schema_version'], '1.3')
            newer = review.export(tmp, run)
            self.assertNotEqual(dest, newer)
            self.assertFalse(dest.exists())
            self.assertEqual(list(Path(tmp).glob('norway-2026-10_*.json')), [newer])
            self.assertTrue((Path(tmp) / '.state' / 'review.sqlite').exists())
            capture = io.StringIO()
            with contextlib.redirect_stdout(capture):
                code = main(['--state', tmp, 'simulate', '--month', '2026-10', '--as-of', '2026-10-19',
                             '--field', 'BI', '--maintenance-offset', '-4.385733414496252'])
            self.assertEqual(code, 0)
            maintenance_result = json.loads(capture.getvalue())
            self.assertAlmostEqual(maintenance_result['gassco_change_mcm_d'], .385733414496252)
            self.assertEqual(maintenance_result['changes'][0]['cell'], 'Production mcm_d!BJ465')
            invalid = {**run, 'invalid': float('nan')}
            with self.assertRaises(ValueError):
                review.export(tmp, invalid)
            self.assertEqual(list(Path(tmp).glob('norway-2026-10_*.json')), [newer])


if __name__ == '__main__':
    unittest.main()

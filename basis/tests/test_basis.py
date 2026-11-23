"""Offline regression checks for dated market quote fallback."""
import unittest
import tempfile
from pathlib import Path
from argparse import Namespace
from datetime import date, datetime, time, timezone
from unittest.mock import patch

import pandas as pd
from basis import extract as basis
import report_outputs


class LatestMarketTests(unittest.TestCase):
    months = pd.date_range('2027-01-01', periods=3, freq='MS')

    def quote(self, values):
        return pd.Series(values, index=['2027-01', '2027-02', '2027-03', 'Quarter'])

    def test_weekend_fallback_keeps_zero_and_same_date_fx(self):
        calls = []

        def fetch(conn, day, months, cutoff, sources):
            calls.append((day, cutoff))
            sources.update(fx=.85, ztp=['month', None, None, 'quarter'])
            if day == '2026-10-16':
                return self.quote([0., 1., 2., 1.]), self.quote([0., None, None, -.2])
            return self.quote([None] * 4), self.quote([None] * 4)

        sources = {}
        with patch.object(basis, 'market_on_date', side_effect=fetch):
            nbp, ztp = basis.market(None, '2026-10-19', self.months, '23:59:59', sources)
        self.assertEqual(sources['quote_dates'], ['2026-10-16'] * 2)
        self.assertEqual(sources['fx'], .85)
        self.assertEqual(nbp.iloc[0], 0.)
        self.assertEqual(ztp.iloc[0], 0.)
        self.assertTrue(pd.isna(ztp.iloc[1]))
        self.assertEqual(calls, [(f'2026-10-{d}', '23:59:59') for d in [19, 18, 17, 16]])

    def test_hubs_select_independent_sessions_without_partial_nbp_strip(self):
        def fetch(conn, day, months, cutoff, sources):
            if day == '2026-10-19':
                sources.update(fx=.9, ztp=[None, None, None, 'latest-quarter'])
                return self.quote([1., None, 3., None]), self.quote([None, None, None, -.3])
            sources.update(fx=.8, ztp=[None] * 4)
            return self.quote([1., 2., 3., 2.]), self.quote([None] * 4)

        sources = {}
        with patch.object(basis, 'market_on_date', side_effect=fetch):
            nbp, ztp = basis.market(None, '2026-10-19', self.months, '00:00:00', sources)
        self.assertEqual(sources['quote_dates'], ['2026-10-18', '2026-10-19'])
        self.assertEqual(sources['fx'], .8)
        self.assertEqual(sources['ztp'][3], 'latest-quarter')
        self.assertEqual(nbp.iloc[3], 2.)
        self.assertEqual(ztp.iloc[3], -.3)

    def test_exact_date_unchanged_and_no_future_reads(self):
        quotes = (self.quote([1.] * 4), self.quote([2.] * 4))
        with patch.object(basis, 'market_on_date', return_value=quotes) as fetch:
            actual = basis.market(None, '2026-09-16', self.months, '00:00:00', {})
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(fetch.call_args.args[1], '2026-09-16')
        for expected, result in zip(quotes, actual):
            pd.testing.assert_series_equal(expected, result)

    def test_no_quotes_remain_missing_after_bounded_search(self):
        empty = self.quote([None] * 4)
        sources = {}
        with patch.object(basis, 'market_on_date', return_value=(empty, empty)) as fetch:
            result = basis.market(None, '2026-10-19', self.months, '23:59:59', sources)
        self.assertEqual(fetch.call_count, 32)
        self.assertEqual(fetch.call_args.args[1], '2026-09-18')
        self.assertEqual(sources['quote_dates'], [None, None])
        self.assertTrue(all(s.isna().all() for s in result))

    def test_source_errors_are_not_hidden_by_fallback(self):
        with patch.object(basis, 'market_on_date', side_effect=ValueError('bad metadata')):
            with self.assertRaisesRegex(ValueError, 'bad metadata'):
                basis.market(None, '2026-10-19', self.months, '23:59:59', {})


    def test_intraday_cap_keeps_earlier_market_session_at_end_of_day(self):
        def fetch(conn, day, months, cutoff, sources):
            if day == '2026-10-19':
                self.assertEqual(cutoff, '10:46:14')
                return self.quote([None] * 4), self.quote([None] * 4)
            self.assertEqual(cutoff, '23:59:59')
            return self.quote([1.] * 4), self.quote([2.] * 4)

        sources = {}
        with patch.object(basis, 'market_on_date', side_effect=fetch):
            basis.market(None, '2026-10-19', self.months, '10:46:14', sources,
                         historical_cutoff='23:59:59')
        self.assertEqual(sources['quote_archive_cutoffs'], ['2026-10-18T23:59:59Z'] * 2)


class OutputPathTests(unittest.TestCase):
    def test_defaults_are_separate_timestamped_json_files(self):
        for report in ['basis', 'eod', 'weekly_balance']:
            path = report_outputs.output_path(report, 'report-2026-10-19')
            self.assertEqual(path.parent, report_outputs.ROOT / 'outputs' / report)
            self.assertRegex(path.name, r'^report-2026-10-19_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}(?:_r\d+)?\.json$')

    def test_readable_names_keep_existing_files_and_snapshot_pairs(self):
        at = datetime(2026, 10, 19, 14, 35, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as folder:
            first = report_outputs.dated_path(folder, 'eod-2026-10-19', at=at)
            self.assertEqual(first.name, 'eod_2026-10-19_14-35.json')
            first.with_suffix('.snapshot.json').write_text('preserve raw')
            second = report_outputs.dated_path(folder, 'eod-2026-10-19', at=at)
            self.assertEqual(second.name, 'eod_2026-10-19_14-35_r2.json')
            second.write_text('preserve report')
            third = report_outputs.dated_path(folder, 'eod-2026-10-19', at=at)
            self.assertEqual(third.name, 'eod_2026-10-19_14-35_r3.json')
            self.assertEqual(second.read_text(), 'preserve report')

    def test_custom_path_cannot_escape_report_folder_or_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            with patch.object(report_outputs, 'ROOT', root):
                for value in ['../outside.json', 'outputs/eod/wrong.json', 'outputs/basis/wrong.txt']:
                    with self.assertRaises(ValueError):
                        report_outputs.output_path('basis', 'basis', value)
                path = root / 'outputs/basis/existing.json'
                path.parent.mkdir(parents=True)
                path.write_text('preserve', encoding='utf-8')
                with self.assertRaises(ValueError):
                    report_outputs.output_path('basis', 'basis', str(path))
                self.assertEqual(path.read_text(encoding='utf-8'), 'preserve')
                self.assertEqual(report_outputs.output_path('basis', 'basis', 'outputs/basis/new.json'),
                                 root / 'outputs/basis/new.json')

    def test_html_and_csv_companions_reserve_the_timestamped_stem(self):
        at = datetime(2026, 11, 10, 16, 0, tzinfo=timezone.utc)
        for suffix in ['.html', '.csv']:
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as folder:
                first = report_outputs.dated_path(folder, 'basis', at=at)
                first.with_suffix(suffix).write_text('preserve companion')
                second = report_outputs.dated_path(folder, 'basis', at=at)
                self.assertEqual(second.stem, first.stem + '_r2')


class VintageCutoffTests(unittest.TestCase):
    now = datetime(2026, 10, 19, 10, 46, 14, tzinfo=timezone.utc)

    def args(self, current=date(2026, 10, 19), cutoff=time(23, 59, 59)):
        return Namespace(as_of=current, previous_as_of=date(2026, 9, 16), cutoff_time=cutoff)

    def test_today_is_capped_and_historical_comparison_is_preserved(self):
        args = self.args()
        args.vintage_cutoffs = basis.vintage_cutoffs(args, self.now)
        self.assertEqual(basis.vintage_timestamp(args, args.as_of), '2026-10-19T10:46:14Z')
        self.assertEqual(basis.vintage_timestamp(args, args.previous_as_of), '2026-09-16T23:59:59Z')
        self.assertTrue(all(value <= self.now for value in args.vintage_cutoffs.values()))

    def test_explicit_earlier_clock_is_preserved(self):
        args = self.args(cutoff=time(9))
        args.vintage_cutoffs = basis.vintage_cutoffs(args, self.now)
        self.assertEqual(basis.vintage_timestamp(args, args.as_of), '2026-10-19T09:00:00Z')

    def test_past_report_date_retains_end_of_day(self):
        args = self.args(current=date(2026, 10, 16))
        args.vintage_cutoffs = basis.vintage_cutoffs(args, self.now)
        self.assertEqual(basis.vintage_timestamp(args, args.as_of), '2026-10-16T23:59:59Z')


if __name__ == '__main__':
    unittest.main()

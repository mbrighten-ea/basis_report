"""Deterministic saved-value/formula doubles; never refresh or overwrite a workbook."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import Workbook
from openpyxl.utils import get_column_letter
import pandas as pd

from basis.evidence import model_error
from basis.source_quality import nbp_workbook_error


FORECAST_SOURCE = r'E:\2. Research - Gas\2. Spreadsheets\1. Europe\SO Data\UK\NBP-TTF forecaster.xlsx'
CUTOFF = '2026-11-10T15:05:32Z'


class WorkbookErrorTests(unittest.TestCase):
    def books(self, anchor=datetime(2026, 11, 1)):
        formulas, saved = Workbook(), Workbook()
        for book in [formulas, saved]:
            sheet = book.active
            sheet.title = 'NBP-TTF regression'
            for row, label in [(4, 'Forecast start'), (14, 'Actual'), (32, 'Regression'),
                               (33, 'error'), (34, 'error (abs)')]:
                sheet.cell(row, 1, label)
        saved.active['B4'] = anchor
        for col, name, value in [('BK', 'UK import', .02), ('BL', 'Seasonality', -1.1),
                                 ('BM', 'Bacton Utilisation', -37.), ('BN', 'UK export', .04)]:
            saved.active[col + '23'] = name
            saved.active[col + '24'] = value
        saved.active['BO24'] = 0
        formulas.active['BK24'] = '=LINEST(actuals,regressors,0)'
        upload = saved.create_sheet('SJ_upload')
        upload['C3'] = r'sid=teams\natural_gas\price\NBP-TTF'
        upload['C9'] = 'p_therm'
        upload['C12'] = FORECAST_SOURCE
        months = pd.date_range(end=anchor, periods=14, freq='MS')
        for i, month in enumerate(months):
            col = i + 59
            letter = get_column_letter(col)
            saved.active.cell(10, col, month.to_pydatetime())
            # Extra old/current columns must not affect the trailing 12 months.
            error = i - 1 if i < 13 else 0
            for row, value in [(14, 10), (32, 10 + error), (33, error), (34, abs(error))]:
                saved.active.cell(row, col, value)
            for row, value in [(14, f'=IF({letter}$10<$B$4,INDEX(regression_inputs!A1),{letter}$32)'),
                               (32, f'=SUM({letter}27:{letter}30)'),
                               (33, f'={letter}32-{letter}14'), (34, f'=ABS({letter}33)')]:
                formulas.active.cell(row, col, value)
        return formulas, saved

    def read(self, books=None, cutoff=CUTOFF, started=CUTOFF):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / 'excel_files' / 'Regression_NBP-TTF.xlsx'
            path.parent.mkdir()
            path.write_bytes(b'workbook bytes stand-in; loader patched below')
            stamp = datetime(2026, 11, 9, tzinfo=timezone.utc).timestamp()
            os.utime(path, (stamp, stamp))
            with patch('basis.source_quality.load_workbook', side_effect=books or self.books()) as reader:
                result = nbp_workbook_error(root, cutoff, started)
            return result, reader

    def test_twelve_complete_months_equal_weight_zero_valid_forecasts_excluded(self):
        result, reader = self.read()
        self.assertEqual(result['value'], 5.5)
        self.assertEqual(result['status'], 'available')
        self.assertEqual(result['window_start'], '2025-11-01')
        self.assertEqual(result['window_end'], '2026-10-31')
        self.assertEqual(len(result['observations']), 12)
        self.assertEqual(result['observations'][0]['absolute_error'], 0)
        self.assertFalse(result['independent_predictions'])
        self.assertFalse(result['point_in_time_usable'])
        self.assertIsNone(result['horizon'])
        self.assertEqual(result['regression_specification']['coefficients']['UK export'], .04)
        self.assertEqual(result['sha256'], hashlib.sha256(b'workbook bytes stand-in; loader patched below').hexdigest())
        self.assertEqual([c.kwargs['data_only'] for c in reader.call_args_list], [False, True])
        json.dumps(result, allow_nan=False)

    def test_month_rollover_changes_window_without_hardcoded_dates(self):
        result, _ = self.read(self.books(datetime(2026, 12, 1)),
                              cutoff='2026-12-10T12:00:00Z', started='2026-12-10T12:00:00Z')
        self.assertEqual(result['value'], 5.5)
        self.assertEqual(result['window_start'], '2025-12-01')
        self.assertEqual(result['window_end'], '2026-11-30')

    def test_incomplete_invalid_or_inconsistent_month_never_becomes_zero(self):
        cases = [('missing_month', 10, None), ('duplicate_month', 10, datetime(2025, 12, 1)),
                 ('missing_value', 34, None), ('excel_error', 14, '#N/A'),
                 ('boolean', 32, True), ('nonfinite', 33, float('nan')),
                 ('inconsistent', 34, 99), ('stale_start', 4, datetime(2026, 10, 1))]
        for name, row, value in cases:
            with self.subTest(name=name):
                books = self.books()
                books[1].active.cell(row, 2 if row == 4 else 60).value = value
                result, _ = self.read(books)
                self.assertIsNone(result['value'])
                self.assertEqual(result['observations'], [])
                self.assertTrue(result['reasons'])
                json.dumps(result, allow_nan=False)

    def test_wrong_unit_sid_or_forecast_alias_formula_is_unavailable(self):
        for target in ['unit', 'sid', 'formula']:
            with self.subTest(target=target):
                books = self.books()
                if target == 'formula':
                    books[0].active.cell(14, 60).value = '=BH32'
                else:
                    books[1]['SJ_upload']['C9' if target == 'unit' else 'C3'] = 'wrong'
                result, _ = self.read(books)
                self.assertIsNone(result['value'])

    def test_historical_cutoff_and_later_modified_workbook_are_not_read(self):
        for cutoff in ['2026-10-19T11:09:55Z', '2026-11-08T12:00:00Z']:
            with self.subTest(cutoff=cutoff):
                result, reader = self.read(cutoff=cutoff)
                self.assertIsNone(result['value'])
                reader.assert_not_called()

    def test_missing_file_is_explicit(self):
        with tempfile.TemporaryDirectory() as folder:
            result = nbp_workbook_error(Path(folder), CUTOFF, CUTOFF)
        self.assertIsNone(result['value'])
        self.assertTrue(result['reasons'])

    def test_analyst_choice_is_distinct_from_validated_metadata_and_requires_matching_source(self):
        statistic, _ = self.read()
        model = {'forecast_source': FORECAST_SOURCE}
        result = model_error({}, model, 'p/therm', CUTOFF, {'value': 1.38}, statistic)
        self.assertEqual(result['current']['value'], 5.5)
        self.assertEqual(result['status'], 'user_specified_workbook_mae')
        self.assertIsNone(result['source_metadata_validation']['current'])
        self.assertIsNone(result['classification'])
        for source in [None, 'a replacement model']:
            result = model_error({}, {'forecast_source': source}, 'p/therm', CUTOFF, None, statistic)
            self.assertIsNone(result['current'])
            self.assertEqual(result['status'], 'workbook_mae_unavailable')
        self.assertEqual(statistic['status'], 'available')  # No mutation of the reader's evidence.


if __name__ == '__main__':
    unittest.main()

"""Read-only workbook assumptions and the analyst-selected NBP regression MAE."""
from datetime import datetime, timedelta, timezone
import contextlib
import hashlib
import io
import math
import re
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
import pandas as pd


def nbp_workbook_error(root, archive_cutoff, extraction_started_at):
    """Read 12 completed months of saved residuals, without recalculating the model.

    The analyst selected this workbook measure. It is an in-sample fit statistic,
    not an independently evaluated forecast error or an archived MAE vintage.
    """
    path = root / 'excel_files' / 'Regression_NBP-TTF.xlsx'
    result = {
        'value': None, 'status': 'unavailable', 'metric': 'MAE', 'unit': 'p/therm',
        'file': 'excel_files/' + path.name, 'sheet': 'NBP-TTF regression',
        'window_months': 12, 'observations': [], 'reasons': [],
        'evaluation_type': 'in_sample_regression_residuals',
        'independent_predictions': False, 'horizon': None,
        'model_id': None, 'model_version': None, 'published_at': None,
        'point_in_time_usable': False,
        'selection_authority': 'Analyst instruction to use this workbook trailing 12-month MAE',
        'method': 'Equal-month mean of row 34, checked against ABS(row 32 - row 14); dates in row 10',
        'limitations': ['Saved workbook values; Excel/Shooju formulas are not refreshed by the scrape',
                        'No independent forecast horizon or model-owner out-of-sample approval established'],
    }
    try:
        cutoff = pd.Timestamp(archive_cutoff)
        run_start = pd.Timestamp(extraction_started_at)
        if cutoff.date() != run_start.date():
            raise ValueError('Current local workbook is not an archived MAE vintage for this historical cutoff')
        modified = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        result['file_modified_at'] = modified.isoformat().replace('+00:00', 'Z')
        result['read_at'] = extraction_started_at
        if modified > cutoff:
            raise ValueError('Workbook was modified after the extraction cutoff')
        # Read one immutable byte snapshot for both formulas and saved values.
        data = path.read_bytes()
        result['sha256'] = hashlib.sha256(data).hexdigest()
        with contextlib.ExitStack() as stack:
            books = []
            for cached in [False, True]:
                book = load_workbook(io.BytesIO(data), read_only=True, data_only=cached, keep_links=False)
                stack.callback(book.close)
                books.append(book)
            formulas, saved = books
            upload = saved['SJ_upload']
            result['forecast_sid'] = upload['C3'].value.removeprefix('sid=')
            result['forecast_source'] = upload['C12'].value
            if (result['forecast_sid'] != r'teams\natural_gas\price\NBP-TTF'
                    or upload['C9'].value != 'p_therm'):
                raise ValueError('Workbook upload SID or price unit does not match NBP-TTF')
            sheet = result['sheet']
            rows = list(saved[sheet].iter_rows(max_row=34, values_only=True))
            expressions = list(formulas[sheet].iter_rows(max_row=34, values_only=True))
            for row, label in [(4, 'Forecast start'), (14, 'Actual'), (32, 'Regression'),
                               (33, 'error'), (34, 'error (abs)')]:
                if rows[row - 1][0] != label:
                    raise ValueError(f'Unexpected workbook row {row}: expected {label}')
            coefficients = {}
            for column, name in [('BK', 'UK import'), ('BL', 'Seasonality'),
                                 ('BM', 'Bacton Utilisation'), ('BN', 'UK export')]:
                value = saved[sheet][column + '24'].value
                if (saved[sheet][column + '23'].value != name
                        or not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value)):
                    raise ValueError('Regression coefficient labels or values are unavailable')
                coefficients[name] = value
            intercept = saved[sheet]['BO24'].value
            if intercept != 0 or isinstance(intercept, bool):
                raise ValueError('Expected workbook regression with zero intercept')
            fit_formula = formulas[sheet]['BK24'].value
            result['regression_specification'] = {
                'coefficients': coefficients, 'intercept': intercept,
                'coefficient_cells': 'BK24:BO24',
                'fit_formula': getattr(fit_formula, 'text', fit_formula),
                'regressors': {
                    'UK import': 'Imports in mcm/d multiplied by Capacity_raw column DY import clearing price',
                    'UK export': 'Exports in mcm/d multiplied by Capacity_raw column CH export clearing price',
                    'Bacton Utilisation': 'Net exports / (71 - unavailable capacity), retained only when > 0.9',
                    'Seasonality': 'Workbook row 19 indicator, carried forward from the same month a year earlier'},
                'portability': 'Coefficients alone are insufficient: tariff-based clearing-price calculations must also be reproduced',
            }
            anchor = pd.Timestamp(cutoff.date()).replace(day=1)
            result['forecast_start'] = str(anchor.date())
            if pd.Timestamp(rows[3][1]) != anchor:
                raise ValueError('Workbook forecast-start month is stale or ahead of the extraction month')
            months = pd.date_range(end=anchor - pd.DateOffset(months=1), periods=12, freq='MS')
            result['window_start'] = str(months[0].date())
            result['window_end'] = str(anchor.date() - timedelta(days=1))
            columns = {}
            for index, day in enumerate(rows[9]):
                if not isinstance(day, datetime) or day not in months:
                    continue
                if day in columns:
                    raise ValueError('Duplicate monthly date in NBP regression table')
                columns[day] = index
            if set(columns) != set(months):
                raise ValueError('All 12 consecutive completed months are required for the workbook MAE')
            observations = []
            for month in months:
                index = columns[month]
                column = get_column_letter(index + 1)
                actual, fitted, error, absolute = [rows[row - 1][index] for row in [14, 32, 33, 34]]
                if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                           for v in [actual, fitted, error, absolute]):
                    raise ValueError(f'Missing or invalid saved regression values for {month:%Y-%m}')
                # Future row 14 aliases the fit, so date and formula checks must
                # precede accepting a zero residual as a real observation.
                actual_formula = expressions[13][index]
                if (not isinstance(actual_formula, str)
                        or not actual_formula.replace('$', '').startswith(f'=IF({column}10<B4,INDEX(regression_inputs!')
                        or expressions[31][index] != f'=SUM({column}27:{column}30)'
                        or expressions[32][index] != f'={column}32-{column}14'
                        or expressions[33][index] != f'=ABS({column}33)'):
                    raise ValueError(f'Unexpected actual/residual formulas for {month:%Y-%m}')
                if (not math.isclose(error, fitted - actual, rel_tol=1e-9, abs_tol=1e-9)
                        or not math.isclose(absolute, abs(error), rel_tol=1e-9, abs_tol=1e-9)):
                    raise ValueError(f'Saved regression residual does not reconcile for {month:%Y-%m}')
                observations.append({'period': month.strftime('%Y-%m'), 'actual': actual,
                                     'fitted': fitted, 'absolute_error': absolute, 'cell': f'{column}34'})
            result.update(value=sum(r['absolute_error'] for r in observations) / 12,
                          status='available', observations=observations,
                          error_range=f'{get_column_letter(columns[months[0]] + 1)}34:'
                                      f'{get_column_letter(columns[months[-1]] + 1)}34')
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, BadZipFile) as exc:
        result['reasons'].append(str(exc))
    return result


def storage_assumptions(sheet, months):
    records = []
    for row in sheet.iter_rows(min_row=6, max_col=16):
        day = row[0].value
        if not isinstance(day, datetime) or day not in months:
            continue
        # The workbook's optimiser result in J adds a separate adjustment cell P.
        formula = getattr(row[9].value, 'text', row[9].value)
        adjustment = row[15]
        if (isinstance(formula, str) and re.search(r'\+\$?P\$?' + str(adjustment.row) + r'\b', formula)
                and isinstance(adjustment.value, (int, float))):
            records.append({'period': day.strftime('%Y-%m'), 'cell': adjustment.coordinate,
                            'value': adjustment.value, 'unit': 'bcm', 'kind': 'hardcoded_storage_level_adjustment',
                            'affected_cell': row[9].coordinate, 'formula': formula,
                            'note': 'Storage-level adjustment; not a direct net-withdrawal adjustment'})
    return records


def workbook_quality(root, months, archive_cutoff, extraction_started_at):
    path = root / 'excel_files' / 'UK Gas balances MASTER NEW.xlsx'
    result = {'scope': 'Local workbook QA only; not an archived forecast input or vintage-aligned assumption',
              'file': path.name, 'status': 'unavailable', 'storage_adjustments': [],
              'limitations': ['France-Belgium future H-cal assumptions not fully traceable in Shooju metadata',
                              'No comprehensive workbook reconstruction; no cached values used']}
    if not path.exists():
        return result
    try:
        cutoff = datetime.fromisoformat(archive_cutoff.replace('Z', '+00:00'))
        run_start = datetime.fromisoformat(extraction_started_at.replace('Z', '+00:00'))
        modified = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        result['file_modified_at'] = modified.isoformat().replace('+00:00', 'Z')
        if cutoff.date() != run_start.date() or modified > cutoff:
            result['status'] = 'not_vintage_aligned; local assumptions omitted for historical cutoff'
            return result
        result['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
        workbook = load_workbook(path, read_only=True, data_only=False)
        try:
            result['storage_adjustments'] = storage_assumptions(workbook['Storage excl. Rough'], months)
            result['status'] = 'local_formulas_inspected'
        finally:
            workbook.close()
    except Exception as exc:
        result['error'] = type(exc).__name__
    return result

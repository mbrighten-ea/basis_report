"""Small dated Shooju fixtures; no network or workbook cache calculations."""
from argparse import Namespace
from contextlib import ExitStack, redirect_stdout
from copy import deepcopy
from datetime import date, datetime, time, timezone
import json
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import pandas as pd

from basis import evidence as sources
from basis import extract
from basis.source_quality import storage_assumptions, workbook_quality


FIXTURE = json.loads(Path(__file__).with_name('collection_fixture.json').read_text(encoding='utf-8'))
MONTHS = pd.date_range('2027-01-01', periods=3, freq='MS')
CURRENT, PREVIOUS = list(FIXTURE['forecasts'])


class ArgusConnection:
    def __init__(self, rows=None):
        self.rows = deepcopy(rows if rows is not None else FIXTURE['argus'])
        self.calls = []

    def scroll(self, query, **kwargs):
        self.calls.append((query, kwargs))
        stamp = query.split('@asof:')[1]
        day = stamp[:10]
        assert kwargs['df'] == kwargs['dt'] == day
        # Shooju supports a prefix wildcard, not a wildcard within the SID.
        assert '*\\8' not in query
        for row in self.rows.get(day, []):
            if ('25095' in query) != ('25095' in row['sid'] or '25096' in row['sid']):
                continue
            yield {'series_id': row['sid'], 'fields': row['fields'],
                   'points': pd.Series(list(row['points'].values()), index=pd.to_datetime(list(row['points'])))}


class ArgusTests(unittest.TestCase):
    def test_november_and_october_are_direct_distinct_assessments(self):
        conn = ArgusConnection()
        current = sources.argus_assessments(conn, '2026-11-09', MONTHS, '14:44:02', '23:59:59', 'NBP-TTF')
        self.assertEqual(current['assessment_date'], '2026-11-06')
        self.assertEqual([r['value'] for r in current['observations']], [4.569, 4.078, -1.278, 2.450])
        self.assertEqual([r['argus_id'] for r in current['observations']], ['250950602','250950603','250950604','250960601'])
        self.assertEqual(current['archive_cutoff'], '2026-11-06T23:59:59Z')
        self.assertEqual(current['observations'][3]['contract'], '2027Q1')
        self.assertNotEqual(current['observations'][3]['value'], sum(r['value'] for r in current['observations'][:3]) / 3)
        previous = sources.argus_assessments(conn, '2026-10-16', MONTHS, '23:59:59', '23:59:59', 'NBP-TTF')
        self.assertEqual(previous['observations'][3]['value'], 2.670)
        self.assertTrue(all(query.split('@asof:')[1][:10] <= '2026-11-09' for query, _ in conn.calls))

    def test_ztp_missing_month_and_zero_stay_distinct(self):
        conn = ArgusConnection()
        for row in conn.rows['2026-11-06']:
            if '110730602' in row['sid']:
                row['points'] = {'2026-11-06': 0.0}
        result = sources.argus_on_date(conn, '2026-11-06', MONTHS, '23:59:59', 'ZTP-TTF')
        self.assertEqual(result[0]['value'], 0.)
        self.assertIsNone(result[2])
        self.assertEqual(result[3]['value'], .275)

    def test_unavailable_is_not_zero_or_synthetic_and_search_is_bounded(self):
        conn = ArgusConnection({})
        result = sources.argus_assessments(conn, '2026-10-16', MONTHS, '09:00:00', '09:00:00', 'NBP-TTF')
        self.assertEqual(result['observations'], [None] * 4)
        self.assertEqual(len(conn.calls), 32)
        self.assertTrue(all('2026-10-16' >= q.split('@asof:')[1][:10] for q, _ in conn.calls))
        self.assertEqual(conn.calls[0][0].split('@asof:')[1], '2026-10-16T09:00:00')

    def test_metadata_mismatch_future_points_and_duplicates_fail(self):
        for change in ['unit', 'product', 'source', 'future_point', 'duplicate', 'ambiguous']:
            conn = ArgusConnection()
            row = next(r for r in conn.rows['2026-11-06'] if '250950602' in r['sid'])
            if change in ['unit', 'product', 'source']:
                row['fields'][change] = 'wrong'
            elif change == 'future_point':
                row['points'] = {'2026-11-09': 99.}
            elif change == 'duplicate':
                row['points'] = {'2026-11-06': 1., '2026-11-06 00:00:00': 2.}
            else:
                other = deepcopy(row)
                other['points'] = {'2026-11-06': 99.}
                conn.rows['2026-11-06'].append(other)
            with self.subTest(change=change), self.assertRaises(ValueError):
                sources.argus_on_date(conn, '2026-11-06', MONTHS, '23:59:59', 'NBP-TTF')

    def test_rolling_contract_metadata_overrides_suffix(self):
        conn = ArgusConnection()
        for row in conn.rows['2026-11-06']:
            row['fields']['contract_obj']['forward_year'] = '2028'
        self.assertEqual(sources.argus_on_date(conn, '2026-11-06', MONTHS, '23:59:59', 'NBP-TTF'), [None] * 4)


def saved_report(stamp, quarter='2027Q1'):
    months = pd.date_range(pd.Period(quarter, freq='Q').start_time, periods=3, freq='MS')
    return {'quarter': quarter, 'asof': {'current': stamp}, 'periods': [*months.strftime('%Y-%m'), quarter],
            'hubs': {hub: {'price_unit': unit, 'ea': {'sid': 'price\\' + hub, 'values': [[1.,2.,3.,2.]]}}
                     for hub, unit in [('NBP-TTF','p/therm'),('ZTP-TTF','EUR/MWh')]}}


class PreviousVintageTests(unittest.TestCase):
    def test_selects_previous_cycle_exact_intraday_cutoff_without_hardcoded_dates(self):
        for month, older, latest in [(11, '2026-09-16T23:59:59Z', '2026-10-19T11:09:55Z'),
                                      (12, '2026-10-19T11:09:55Z', '2026-11-09T14:44:02Z')]:
            with self.subTest(month=month), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                current = datetime(2026,month,20,tzinfo=timezone.utc)
                for i, stamp in enumerate([older, latest, current.isoformat()]):
                    (root / f'{i}.json').write_text(json.dumps(saved_report(stamp)))
                wrong_units = saved_report('2026-11-01T10:00:00Z','2027Q2')
                wrong_units['hubs']['NBP-TTF']['price_unit'] = 'EUR/MWh'
                (root / 'wrong-units.json').write_text(json.dumps(wrong_units))
                (root / 'malformed.json').write_text('{')
                conn = Mock()
                selected, details = sources.previous_vintage(root, '2027Q1', current, conn, [])
                self.assertEqual(selected.isoformat().replace('+00:00','Z'), latest)
                self.assertEqual(details['report_file'], '1.json')
                conn.get_reported_dates.assert_not_called()

    def test_delivery_quarter_rollover_reuses_cutoff_and_rereads_requested_periods(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'prior.json').write_text(json.dumps(saved_report(PREVIOUS+'Z','2027Q1')))
            # Research reports must not participate in operational vintage selection.
            study = root / 'example_20261030'
            study.mkdir(parents=True)
            (study / 'report.json').write_text(json.dumps(saved_report('2026-10-30T23:59:59Z','2027Q1')))
            selected, details = sources.previous_vintage(root,'2027Q2',datetime(2026,11,9,tzinfo=timezone.utc),Mock(),[])
            self.assertEqual(selected.isoformat().replace('+00:00','Z'),PREVIOUS+'Z')
            self.assertEqual(details['comparison_quarter'],'2027Q2')
            self.assertEqual(details['report_quarter'],'2027Q1')

    def test_no_archive_dates_is_explicitly_unavailable(self):
        with tempfile.TemporaryDirectory() as folder:
            conn = Mock()
            conn.get_reported_dates.return_value = []
            selected, details = sources.previous_vintage(Path(folder), '2027Q1', datetime(2026,11,9,tzinfo=timezone.utc), conn, ['nbp','ztp'])
            self.assertIsNone(selected)
            self.assertEqual(details['selection'], 'unavailable')

    def test_fallback_uses_common_reported_timestamp_and_rejects_future(self):
        with tempfile.TemporaryDirectory() as folder:
            conn = Mock()
            conn.get_reported_dates.side_effect = [[datetime(2026,10,19,11),datetime(2026,11,10)],
                                                   [datetime(2026,10,19,11),datetime(2026,10,20)]]
            selected, details = sources.previous_vintage(Path(folder), '2027Q1', datetime(2026,11,9,tzinfo=timezone.utc), conn, ['nbp','ztp'])
            self.assertEqual(selected, datetime(2026,10,19,11,tzinfo=timezone.utc))
            self.assertIn('common Shooju', details['selection'])


class ModelTests(unittest.TestCase):
    def test_legacy_to_ridge_is_cross_model_revision(self):
        previous = sources.provenance(FIXTURE['forecasts'][PREVIOUS]['ZTP EA basis']['fields'], PREVIOUS + 'Z')
        current = sources.provenance(FIXTURE['forecasts'][CURRENT]['ZTP EA basis']['fields'], CURRENT + 'Z')
        self.assertIn('Belgian Balance', previous['forecast_source'])
        self.assertEqual(current['model_id'], 'constrained_4_ridge_alpha1')
        self.assertEqual(current['training_evaluation'], {'training_rows': 107})
        self.assertEqual(current['documentation'], ['https://github.com/energyaspects/ztp_ttf_spread_model'])
        self.assertIsNone(current['published_at'])
        change = sources.provenance_change(current, previous)
        self.assertTrue(change['cross_model_revision'])
        self.assertIn('forecast_source', change['changed_fields'])
        self.assertIn('model_id', change['changed_fields'])
        self.assertIsNone(sources.provenance_change(current, None)['cross_model_revision'])

    def error_record(self):
        return {'value': .30, 'model_id': 'legacy', 'metric': 'MAE', 'horizon': 'M+1',
                'window_start': '2025-10-01', 'window_end': '2026-09-30', 'unit': 'EUR/MWh',
                'published_at': '2026-10-16T17:00:00Z', 'approved': True, 'rolling': True}

    def test_legacy_error_is_not_assigned_to_replacement(self):
        error = self.error_record()
        result = sources.model_error({'rolling_model_error': error}, {'model_id':'constrained_4_ridge_alpha1'}, 'EUR/MWh', CURRENT+'Z', {'value': .30})
        self.assertIsNone(result['current'])
        self.assertIsNone(result['classification'])
        self.assertEqual(result['unvalidated_source_statistic']['model_id'], 'legacy')
        self.assertEqual(result['historical_published_reference'], {'value': .30})

    def test_error_requires_all_provenance_approval_and_publication_before_cutoff(self):
        valid = self.error_record()
        model = {'model_id':'legacy'}
        self.assertEqual(sources.model_error({'rolling_model_error': valid}, model, 'EUR/MWh', CURRENT+'Z', None)['current'], valid)
        cases = [{**valid, 'published_at':'2026-11-10T00:00:00Z'}, {**valid, 'approved':False},
                 {**valid, 'window_start':'NaT'}, {**valid, 'window_end':'NaT'},
                 {**valid, 'value':float('nan')}, {**valid, 'unit':'bcm'}, {**valid, 'window_end':'2026-09-01', 'window_start':'2026-10-01'},
                 *[{k:v for k,v in valid.items() if k != missing} for missing in ['model_id','metric','horizon','window_start','window_end','unit','published_at']]]
        for record in cases:
            with self.subTest(record=record):
                result = sources.model_error({'rolling_model_error':record},model,'EUR/MWh',CURRENT+'Z',None)
                self.assertIsNone(result['current'])
                json.dumps(result, allow_nan=False)
        self.assertIsNone(sources.model_error({'rolling_model_error':valid},{**model,'model_version':'2'},'EUR/MWh',CURRENT+'Z',None)['current'])


class ReportTests(unittest.TestCase):
    def report(self, include_argus=True, previous=True):
        args = Namespace(quarter='2027Q1', as_of=date(2026,11,9), previous_as_of=date(2026,10,19) if previous else None,
                         cutoff_time=time(23,59,59), vintage_cutoffs={
                             '2026-11-09':datetime.fromisoformat(CURRENT+'+00:00'),
                             '2026-10-19':datetime.fromisoformat(PREVIOUS+'+00:00')})
        evidence, metadata = {}, {}
        for name, sid, unit, sign in extract.SERIES + extract.BALANCE_SERIES:
            if name.endswith('EA basis'):
                current = FIXTURE['forecasts'][CURRENT][name]
                earlier = FIXTURE['forecasts'][PREVIOUS][name]
                c = extract.periods(pd.Series(current['values'],index=MONTHS),MONTHS,unit)
                p = extract.periods(pd.Series(earlier['values'],index=MONTHS),MONTHS,unit)
                metadata[name] = [current['fields'],earlier['fields']] if previous else [current['fields']]
            else:
                # Deterministic physical totals exercise the existing sum and sign rules.
                c = extract.periods(pd.Series([1.,2.,3.],index=MONTHS),MONTHS,unit)
                p = extract.periods(pd.Series([.5,1.,1.5],index=MONTHS),MONTHS,unit)
            evidence[name] = pd.DataFrame({'Current': c, 'Previous': p if previous else float('nan'), 'YearAgo': p})
        markets = [(pd.Series([10.,10.,10.,10.],index=c.index), pd.Series([.45,.375,float('nan'),.275],index=c.index))] * (2 if previous else 1)
        assessments = {}
        for hub in ['NBP-TTF','ZTP-TTF']:
            conn = ArgusConnection() if include_argus else ArgusConnection({})
            assessments[hub] = [sources.argus_assessments(conn,day,MONTHS,'23:59:59','23:59:59',hub)
                                for day in (['2026-11-06','2026-10-16'] if previous else ['2026-11-06'])]
        return extract.structured_report(args, MONTHS, evidence, markets, [{}] * len(markets), [], {}, metadata, assessments)

    def test_known_revisions_preserve_price_and_balance_aggregation(self):
        report = self.report()
        nbp, ztp = (report['hubs'][hub] for hub in ['NBP-TTF','ZTP-TTF'])
        self.assertEqual(nbp['ea']['values'][0], [4.2218,3.0335,-1.3854,1.9567])
        self.assertEqual(nbp['ea']['values'][1], [3.9232,2.289,-1.4049,1.6024])
        self.assertEqual(nbp['ea']['values'][3], [.2987,.7445,.0195,.3542])
        self.assertEqual(ztp['ea']['values'][0], [.2108,.0888,-.2139,.0286])
        self.assertEqual(ztp['ea']['values'][1], [.0129,-.1462,-.4683,-.2005])
        self.assertEqual(ztp['ea']['values'][3], [.1979,.235,.2544,.2291])
        self.assertEqual(ztp['forecast_comparison']['previous_vintage'], PREVIOUS+'Z')
        self.assertTrue(ztp['forecast_comparison']['cross_model_revision'])
        self.assertEqual(report['physical']['UK LNG sendout']['values'][0], [1.,2.,3.,6.])
        self.assertEqual(report['physical']['UK LNG sendout']['values'][3], [.5,1.,1.5,3.])
        self.assertEqual(report['physical']['UK LNG sendout']['contributions'][1], [-.5,-1.,-1.5,-3.])
        self.assertEqual(nbp['balance']['reconstructed_net_imports']['values'][0], [1.,2.,3.,6.])

    def test_norwegian_total_is_dated_export_context_without_double_counting(self):
        report = self.report()
        total = report['physical']['Norway total pipeline exports']
        self.assertEqual(total['sid'], r'EUR\NO\gassco_total')
        self.assertEqual(total['values'], [[1.,2.,3.,6.], [.5,1.,1.5,3.],
                                          [.5,1.,1.5,3.], [.5,1.,1.5,3.]])
        self.assertNotIn('residual_sign', total)
        self.assertNotIn('contributions', total)
        for hub in report['hubs'].values():
            self.assertNotIn('Norway total pipeline exports', hub['balance']['components'])
        self.assertEqual(self.report(previous=False)['physical']['Norway total pipeline exports']['values'][1], [None]*4)
        self.assertEqual(self.report(previous=False)['physical']['Norway total pipeline exports']['values'][3], [None]*4)

    def test_argus_and_synthetic_remain_separate_with_no_missing_substitution(self):
        report = self.report()
        nbp = report['hubs']['NBP-TTF']
        self.assertEqual(nbp['market']['kind'], 'synthetic_exchange_spread')
        self.assertEqual(nbp['market']['role'], 'supplementary')
        self.assertEqual(nbp['market']['values'][0][-1], 10.)
        self.assertEqual(nbp['market_assessments']['current']['observations'][-1]['value'], 2.450)
        self.assertEqual(nbp['market_assessments']['revision'][-1], -.22)
        self.assertEqual(nbp['ea_minus_argus']['values'][0][-1], -.4933)
        absent = self.report(include_argus=False)['hubs']['NBP-TTF']
        self.assertEqual(absent['market']['values'][0][-1], 10.)
        self.assertEqual(absent['market_assessments']['current']['observations'], [None] * 4)
        self.assertEqual(absent['ea_minus_argus']['values'][0], [None] * 4)
        json.dumps(self.report(), allow_nan=False)

    def test_previous_unavailable_remains_null_and_no_classification(self):
        report = self.report(previous=False)
        for hub in report['hubs'].values():
            self.assertEqual(hub['ea']['values'][1], [None] * 4)
            self.assertEqual(hub['ea']['values'][3], [None] * 4)
            self.assertIsNone(hub['model_provenance']['previous'])
            self.assertEqual(hub['model_error']['status'],'current_validation_outstanding')
            self.assertIsNone(hub['model_error']['classification'])

    def test_storage_adjustment_requires_dated_formula_link_not_fixed_period(self):
        # Minimal cell objects, no workbook cache or file authoring.
        def row(day, number, value, formula):
            cells = [Namespace(value=None, row=number, coordinate=f'X{number}') for _ in range(16)]
            cells[0].value = day
            cells[9] = Namespace(value=Namespace(text=formula), coordinate=f'J{number}')
            cells[15] = Namespace(value=value, row=number, coordinate=f'P{number}')
            return cells
        sheet = Mock()
        sheet.iter_rows.return_value = [row(datetime(2027,2,1),127,.5,'=INDEX(StorageOpt!C:C,1)+P127'),
                                       row(datetime(2027,3,1),128,0.,'=INDEX(StorageOpt!C:C,1)+P128'),
                                       row(datetime(2026,2,1),115,.5,'=1+P115')]
        records = storage_assumptions(sheet,MONTHS)
        self.assertEqual([r['value'] for r in records],[.5,0.])
        self.assertEqual(records[0]['period'],'2027-02')
        self.assertEqual(records[0]['cell'],'P127')

    def test_historical_extraction_does_not_read_current_workbook_assumptions(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root/'excel_files'/'UK Gas balances MASTER NEW.xlsx'
            path.parent.mkdir()
            path.write_text('This must never be opened as an archived workbook')
            with patch('basis.source_quality.load_workbook') as reader:
                result = workbook_quality(root,MONTHS,PREVIOUS+'Z',CURRENT+'Z')
            reader.assert_not_called()
            self.assertEqual(result['storage_adjustments'],[])
            self.assertIn('not_vintage_aligned',result['status'])


class CliTests(unittest.TestCase):
    def run_cli(self, json_mode=True, fail_argus=False, workbook_error=None):
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026,11,9,14,44,2,tzinfo=timezone.utc)

        calls = []
        by_sid = {sid:(name,unit) for name,sid,unit,sign in extract.SERIES+extract.BALANCE_SERIES}

        def read(conn, query, origin, start, end, cutoff):
            sid = query.split('"')[1]
            name,unit = by_sid[sid]
            calls.append((origin,cutoff))
            values = pd.Series(1.,index=pd.date_range(start,end,freq='MS'))
            if name.endswith('EA basis'):
                row = FIXTURE['forecasts'][CURRENT if origin=='2026-11-09' else PREVIOUS][name]
                values.loc[MONTHS] = row['values']
                fields = row['fields']
            else:
                fields = {'unit':unit,'frequency':'monthly'}
            return values,fields

        def argus(conn, origin, months, cutoff, historical, hub):
            if fail_argus and hub=='NBP-TTF':
                raise ValueError('metadata not verified')
            day = '2026-11-06' if origin=='2026-11-09' else '2026-10-16'
            return sources.argus_assessments(ArgusConnection(),day,months,cutoff,historical,hub)

        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            path = Path(folder)/'report.json'
            argv = ['basis','2027Q1','--as-of','2026-11-09'] + (['--json'] if json_mode else [])
            for target, value in [('datetime',Clock),('load_dotenv',Mock()),('output_path',Mock(return_value=path)),
                                  ('read',read),('previous_vintage',Mock(return_value=(datetime.fromisoformat(PREVIOUS+'+00:00'),{'selection':'retained fixture cutoff'}))),
                                  ('workbook_quality',Mock(return_value={'status':'not present'})),('argus_assessments',argus),
                                  ('nbp_workbook_error',Mock(return_value=workbook_error or {
                                      'status':'unavailable', 'value':None, 'reasons':['fixture has no workbook']})),
                                  ('market',Mock(return_value=(pd.Series([10.]*4,index=['2027-01','2027-02','2027-03','Quarter']),)*2))]:
                stack.enter_context(patch.object(extract,target,value))
            stack.enter_context(patch.object(extract.shooju,'Connection',Mock()))
            stack.enter_context(patch.object(extract.sys,'argv',argv))
            stack.enter_context(patch.dict(os.environ,{'SHOOJU_SERVER':'fixture','SHOOJU_USER':'fixture','SHOOJU_KEY':'fixture'}))
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = extract.cli()
            report = json.loads(path.read_text(encoding='utf-8'))
            return status,report,stdout.getvalue(),calls

    def test_json_cli_automatically_retrieves_exact_previous_cutoff(self):
        status,report,stdout,calls = self.run_cli()
        self.assertEqual(status,0)
        self.assertEqual(json.loads(stdout),report)
        self.assertEqual(report['asof']['previous'],PREVIOUS+'Z')
        self.assertEqual(set(calls),{('2026-11-09','14:44:02'),('2026-10-19','11:09:55')})
        self.assertEqual(report['hubs']['ZTP-TTF']['ea']['values'][3][-1],.2291)

    def test_console_cli_remains_available_and_saves_same_structure(self):
        status,report,stdout,_ = self.run_cli(json_mode=False)
        self.assertEqual(status,0)
        self.assertIn('JSON saved:',stdout)
        self.assertIn('model_provenance',report['hubs']['ZTP-TTF'])

    def test_workbook_mae_is_collected_without_changing_forecasts_or_ztp_validation(self):
        source = FIXTURE['forecasts'][CURRENT]['NBP EA basis']['fields']['source_file']
        statistic = {'status':'available', 'value':1.5, 'reasons':[], 'unit':'p/therm',
                     'window_start':'2025-11-01', 'window_end':'2026-10-31', 'forecast_source':source}
        status, report, stdout, _ = self.run_cli(workbook_error=statistic)
        self.assertEqual(status,0)
        self.assertEqual(report['hubs']['NBP-TTF']['model_error']['current']['value'],1.5)
        self.assertEqual(report['hubs']['NBP-TTF']['ea']['values'][0],[4.2218,3.0335,-1.3854,1.9567])
        self.assertIsNone(report['hubs']['ZTP-TTF']['model_error']['current'])
        self.assertTrue(report['hubs']['ZTP-TTF']['forecast_comparison']['cross_model_revision'])

    def test_argus_failure_is_visible_without_losing_legacy_extraction(self):
        status,report,stdout,_ = self.run_cli(fail_argus=True)
        self.assertEqual(status,1)
        hub = report['hubs']['NBP-TTF']
        self.assertEqual(hub['market']['values'][0],[10.]*4)
        self.assertEqual(hub['ea']['values'][0][-1],1.9567)
        self.assertEqual(hub['ea_minus_argus']['values'][0],[None]*4)
        self.assertEqual(hub['market_assessments']['current']['status'],'retrieval_or_metadata_validation_failed')
        self.assertTrue(report['retrieval_errors'])


if __name__ == '__main__':
    unittest.main()

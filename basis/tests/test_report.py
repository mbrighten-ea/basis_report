"""Browser-free checks of report tables, Plotly specifications and companion files."""
import csv
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import tempfile
import unittest

from basis import report
from basis.tests import test_collection


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.ids, self.links, self.external_scripts, self.payload = [], [], [], ''
        self.capturing = False
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if 'id' in attrs:
            self.ids.append(attrs['id'])
        if tag == 'a':
            self.links.append(attrs['href'])
        if tag == 'script':
            if 'src' in attrs:
                self.external_scripts.append(attrs['src'])
            self.capturing = attrs.get('id') == 'basis-figures'

    def handle_endtag(self, tag):
        if tag == 'script':
            self.capturing = False

    def handle_data(self, data):
        if self.capturing:
            self.payload += data


def fixture():
    source = test_collection.ReportTests().report()
    source['hubs']['NBP-TTF']['model_error']['current'] = {
        'metric': 'MAE', 'value': 1.5, 'window_start': '2025-11-01', 'window_end': '2026-10-31',
        'file': 'excel_files/example.xlsx', 'sheet': 'NBP-TTF regression',
        'limitations': ['In-sample regression residuals'],
        'observations': [{'period': '2025-11', 'actual': 2., 'fitted': 1., 'absolute_error': 1.},
                         {'period': '2025-12', 'actual': 0., 'fitted': 2., 'absolute_error': 2.}],
        'regression_specification': {'coefficients': {'UK export': .04}, 'intercept': 0.,
                                    'regressors': {'UK export': 'Tariff-weighted flow'},
                                    'coefficient_cells': 'BK24:BO24', 'portability': 'Requires clearing prices'}}
    return source


class ReportTests(unittest.TestCase):
    def test_all_physical_tables_preserve_source_sids_and_named_axes(self):
        data = fixture()
        content = report.sections(data)
        tables = {t['title']: t for section in content for t in section['tables']}
        for name, item in data['physical'].items():
            table = tables[name]
            self.assertEqual(table['columns'], ['SID', 'Tenor', 'Value', 'Previous', 'Revision', 'Y/y'])
            for i, row in enumerate(table['rows']):
                self.assertEqual(row, [data['sid_prefix'] + item['sid'], data['periods'][i],
                                       item['values'][0][i], item['values'][1][i],
                                       item['values'][3][i], item['values'][2][i]])
        self.assertNotIn('Item', report.COLUMNS)
        self.assertNotIn('M/m', report.COLUMNS)

    def test_direct_quotes_keep_quarter_and_missing_contracts_without_synthetic_fill(self):
        data = fixture()
        tables = {t['title']: t for s in report.sections(data) for t in s['tables']}
        nbp = tables['NBP-TTF · direct Argus assessment']
        self.assertEqual(nbp['rows'][3][2], 2.45)
        self.assertIn('Argus\\Prices\\250960601\\8', nbp['rows'][3][0])
        self.assertEqual(tables['NBP-TTF · EA less Argus']['rows'][3][2], -.4933)
        ztp = tables['ZTP-TTF · direct Argus assessment']
        self.assertIsNone(ztp['rows'][2][2])
        self.assertEqual(ztp['rows'][2][0], 'Not assessed')
        self.assertEqual(tables['NBP-TTF · supplementary exchange spread']['rows'][3][2], 10.)
        self.assertEqual(report.quote_sid({'sid':'new'}, {'sid':'old'}), 'new; previous: old')

    def test_csv_contains_exactly_the_html_tables_with_blank_missing_values(self):
        content = report.sections(fixture())
        rows = list(csv.reader(io.StringIO(report.render_csv(content))))
        cursor = 0
        for section in content:
            for table in section['tables']:
                unit = f' ({table["unit"]})' if table.get('unit') else ''
                self.assertEqual(rows[cursor], [table['title'] + unit])
                self.assertEqual(rows[cursor + 1], table['columns'])
                for actual, expected in zip(rows[cursor + 2:], table['rows']):
                    self.assertEqual(actual, ['' if v is None else str(v) for v in expected])
                cursor += len(table['rows']) + 3
        self.assertEqual(cursor, len(rows))

    def test_chart_traces_and_switches_use_the_table_values_including_nulls(self):
        content = report.sections(fixture())
        price = content[0]
        figure = price['figure'].to_plotly_json()
        for table_index, table in enumerate(price['tables'][:2]):
            for index, column in enumerate([2, 3, 4, 5]):
                trace = figure['data'][4 * table_index + index]
                self.assertEqual(trace['y'], [r[column] for r in table['rows']])
                self.assertEqual(trace['x'], [r[1] for r in table['rows']])
        buttons = figure['layout']['updatemenus'][0]['buttons']
        self.assertEqual(buttons[1]['args'][0]['visible'], [False, False, True, False] * 2)
        self.assertEqual(buttons[2]['args'][0]['visible'], [False, False, False, True] * 2)
        self.assertFalse(price['figure'].layout.yaxis.fixedrange)
        fit = next(s for s in content if s['title'] == 'NBP-TTF · model validation')['figure']
        self.assertEqual(list(fit.data[0].y), [2., 0.])
        self.assertEqual(list(fit.data[1].y), [1., 2.])

    def test_html_is_self_contained_with_valid_figure_ids_and_escaped_source_text(self):
        data = fixture()
        data['physical']['UK LNG sendout']['sid'] = '</script><script>unsafe()</script>'
        text = report.render_html(data, 'report.json', 'report.csv')
        page = Page(text)
        self.assertEqual(len(page.ids), len(set(page.ids)))
        figures = json.loads(page.payload)
        self.assertEqual(set(page.ids) - {'basis-figures'}, set(figures))
        self.assertFalse(page.external_scripts)
        self.assertEqual(page.links, ['report.json', 'report.csv'])
        self.assertIn('&lt;/script&gt;', text)
        self.assertNotIn('<script>unsafe()', text)
        self.assertIn('grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr)', text)
        self.assertIn('@media (max-width: 1050px)', text)
        self.assertIn('2026-11-06', text)
        self.assertIn('2026-10-16', text)
        self.assertIn('Forecast revisions span a model change', text)
        self.assertIn('In-sample regression residuals', text)
        self.assertIn('Not assessed', text)
        self.assertIn('Plotly.newPlot', text)
        json.dumps(figures, allow_nan=False)

    def test_companions_share_a_stem_and_never_overwrite_an_orphan(self):
        data = fixture()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / 'report.json'
            paths = report.write_outputs(data, path)
            self.assertEqual([p.suffix for p in paths], ['.json', '.html', '.csv'])
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), data)
            self.assertTrue(paths[2].read_bytes().startswith(b'\xef\xbb\xbf'))
            page = Page(paths[1].read_text(encoding='utf-8'))
            self.assertTrue(all((root / link).is_file() for link in page.links))
            for suffix in ['.html', '.csv']:
                other = root / ('orphan' + suffix)
                other.write_text('preserve', encoding='utf-8')
                with self.assertRaises(ValueError):
                    report.write_outputs(data, root / 'orphan.json')
                self.assertEqual(other.read_text(encoding='utf-8'), 'preserve')
                self.assertFalse((root / 'orphan.json').exists())

    def test_empty_comparisons_and_zero_are_distinct_and_summary_uses_real_revisions(self):
        data = test_collection.ReportTests().report(previous=False, include_argus=False)
        content = report.sections(data)
        self.assertTrue(all(r[3] is None and r[4] is None for r in content[0]['tables'][0]['rows']))
        source = fixture()
        lines = report.summary(source)
        self.assertIn('NBP-TTF: 1.957 p/therm; revision 0.3542; EA less Argus -0.4933.', lines)
        self.assertEqual(report.display(0.), '0')
        self.assertEqual(report.display(None), '—')


if __name__ == '__main__':
    unittest.main()

"""HTML and CSV views of the same saved Basis report; no provider reads."""
import argparse
import csv
from html import escape
import io
import json
import math
from pathlib import Path

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs


COLUMNS = ['SID', 'Tenor', 'Value', 'Previous', 'Revision', 'Y/y']
COLOURS = ['#AC0B3D', '#50729F', '#7AA64E', '#A255B3', '#CDB946', '#E17D8E']


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def display(value):
    if value is None:
        return '—'
    if numeric(value):
        return '0' if value == 0 else f'{value:,.4g}'
    return str(value)


def packed_table(report, title, unit, item, sids='Derived'):
    """Keep the display and CSV on the existing, explicitly named JSON axes."""
    values = dict(zip(report['value_rows'], item['values']))
    rows = []
    for index, tenor in enumerate(report['periods']):
        sid = sids[index] if isinstance(sids, list) else sids
        rows.append([sid, tenor, *[values[key][index] for key in
                                  ['current', 'previous', 'revision', 'yoy_change']]])
    return {'title': title, 'unit': unit, 'columns': COLUMNS, 'rows': rows}


def quote_sid(current, previous):
    now = current.get('sid') if current else None
    before = previous.get('sid') if previous else None
    label = now or 'Not assessed'
    return label + (f'; previous: {before}' if before and before != now else '')


def argus_table(report, hub, item):
    assessments = item['market_assessments']
    current = (assessments.get('current') or {}).get('observations', [None] * 4)
    previous = (assessments.get('previous') or {}).get('observations', [None] * 4)
    observations = {'current': [r['value'] if r else None for r in current],
                    'previous': [r['value'] if r else None for r in previous],
                    'revision': assessments['revision'], 'yoy_change': [None] * 4}
    pack = {'values': [observations[key] for key in report['value_rows']]}
    return packed_table(report, f'{hub} · direct Argus assessment', item['price_unit'], pack,
                        [quote_sid(c, p) for c, p in zip(current, previous)])


def style_figure(figure, unit, height=360):
    figure.update_layout(
        template='plotly_white', height=height, font={'family': 'Arial, sans-serif', 'size': 13, 'color': '#0A1728'},
        margin={'l': 65, 'r': 18, 't': 54, 'b': 85}, paper_bgcolor='white', plot_bgcolor='white',
        yaxis={'title': unit, 'zeroline': True, 'zerolinecolor': '#9BA7B3', 'gridcolor': '#E7EBEF'},
        xaxis={'type': 'category', 'fixedrange': False},
        legend={'orientation': 'h', 'y': -0.22, 'x': 0, 'font': {'size': 12}},
        hovermode='closest', barmode='group')
    return figure


def comparison_figure(tables, unit, mode='levels'):
    """Interactive views use only the exact values already shown in the tables."""
    figure = go.Figure()
    for index, table in enumerate(tables):
        for metric, column in [('current', 2), ('previous', 3), ('revision', 4), ('yoy', 5)]:
            visible = metric in (['current', 'previous'] if mode == 'levels' else [mode])
            name = table['title'] + ({'current': '', 'previous': ' · previous', 'revision': ' · revision', 'yoy': ' · y/y'}[metric])
            figure.add_bar(name=name, x=[row[1] for row in table['rows']],
                           y=[row[column] for row in table['rows']], visible=visible,
                           marker={'color': COLOURS[index % len(COLOURS)],
                                   'pattern': {'shape': '/' if metric == 'previous' else ''}},
                           hovertemplate='%{x}<br>%{y:.4g} ' + escape(unit) + '<extra>%{fullData.name}</extra>')
    buttons = []
    for name, metrics in [('Values', ['current', 'previous']), ('Revision', ['revision']), ('Y/y', ['yoy'])]:
        buttons.append({'label': name, 'method': 'update',
                        'args': [{'visible': [m in metrics for _ in tables for m in ['current', 'previous', 'revision', 'yoy']]},
                                 {'yaxis.autorange': True}]})
    style_figure(figure, unit, min(620, 320 + 35 * len(tables)))
    figure.update_layout(margin={'b': min(190, 65 + 25 * len(tables))})
    figure.update_layout(updatemenus=[{'type': 'buttons', 'direction': 'right', 'x': 0, 'y': 1.16,
                                       'active': {'levels': 0, 'revision': 1, 'yoy': 2}[mode],
                                       'buttons': buttons, 'font': {'size': 12}}])
    return figure


def sections(report):
    """Formal tables grouped by analytical ownership; item names are captions."""
    result = []
    prefix = report['sid_prefix']
    for hub, item in report['hubs'].items():
        ea = packed_table(report, f'{hub} · EA forecast', item['price_unit'], item['ea'], prefix + item['ea']['sid'])
        argus = argus_table(report, hub, item)
        gap_sids = [f"{prefix + item['ea']['sid']} minus {row[0]}" for row in argus['rows']]
        gap = packed_table(report, f'{hub} · EA less Argus', item['price_unit'], item['ea_minus_argus'], gap_sids)
        dates = item['market_assessments']
        now = (dates.get('current') or {}).get('assessment_date') or 'unavailable'
        before = (dates.get('previous') or {}).get('assessment_date') or 'unavailable'
        note = f'Argus sessions: current {now}; previous {before}. Quarter is a direct assessment. Missing contracts remain unavailable.'
        if item['forecast_comparison'].get('cross_model_revision'):
            note += ' Forecast revisions span a model change; they are not solely revisions to physical fundamentals.'
        result.append({'title': hub, 'tables': [ea, argus, gap],
                       'figure': comparison_figure([ea, argus], item['price_unit']), 'note': note})
        synthetic_market = item['market'].get('kind') == 'synthetic_exchange_spread'
        legacy_differs = any(row[2:5] != [item['market']['values'][j][i] for j in [0, 1, 3]]
                             for i, row in enumerate(argus['rows']))
        if synthetic_market or legacy_differs:
            label = 'exchange spread' if synthetic_market else 'legacy Argus representation'
            synthetic = packed_table(report, f'{hub} · supplementary {label}', item['price_unit'], item['market'])
            difference = packed_table(report, f'{hub} · EA less {label}', item['price_unit'], item['ea_minus_market'])
            source = item['market']['source']
            result.append({'title': f'{hub} · supplementary comparison', 'tables': [synthetic, difference],
                           'figure': comparison_figure([synthetic], item['price_unit']),
                           'note': ('Synthetic exchange spread; separate from the primary Argus benchmark.' if synthetic_market else
                                    'Legacy Argus representation differs from direct assessments; the direct Argus table remains the primary benchmark.'),
                           'source': source})

    physical = report['physical']
    groups = [
        ('Norwegian pipeline exports', ['Norway total pipeline exports', 'Norway to UK', 'Norway to Belgium (ZPT)']),
        ('UK supply and storage', ['UKCS production', 'UK LNG sendout', 'UK storage withdrawals']),
        ('UK demand', ['UK local distribution demand', 'UK industrial demand', 'UK power demand', 'UK own use/losses', 'UK total demand']),
        ('UK cross-border flows', ['UK continental imports', 'UK continental exports', 'UK exports to Ireland', 'UK imports from Ireland']),
        ('Belgian LNG and storage', ['Belgian LNG sendout', 'Belgian storage withdrawals']),
        ('Belgian demand', ['Belgian local distribution demand', 'Belgian industrial demand', 'Belgian power demand', 'Belgian total demand']),
        ('Belgian DE/NL transit', ['Belgian exports to DE/NL', 'Belgian DE/NL net imports',
                                  'Belgian DE net imports (unallocated)', 'Belgian NL net imports (unallocated)']),
        ('Belgian bilateral flows', ['Belgian net imports from UK', 'Belgian net imports from Luxembourg',
                                     'Belgian net imports from France (H-cal)', 'Belgian net imports from France (L-cal)',
                                     'Belgian net imports from NL (L-cal)']),
    ]
    covered = set()
    for title, names in groups:
        tables = [packed_table(report, name, 'bcm', physical[name], prefix + physical[name]['sid'])
                  for name in names if name in physical]
        covered.update(name for name in names if name in physical)
        if not tables:
            continue
        notes = ['Volumes in bcm; quarter is the sum of its three months.']
        if title.startswith('Norwegian'):
            notes.append('National pipeline exports provide context; UK and Belgian receipts are subsets and must not be added to the total. Excludes LNG and gross production.')
        for name in names:
            if name in physical:
                flag_labels = {'forecast_country_split_unallocated': 'Country forecasts are unallocated; zero values do not establish zero physical flows.',
                               'future_flow_assumptions_not_fully_traceable': 'Future France-Belgium flow assumptions are not fully traceable.'}
                notes.extend(flag_labels.get(flag, flag) for flag in physical[name].get('flags', []))
                if 'definition' in physical[name] and not title.startswith('Norwegian'):
                    notes.append(physical[name]['definition'])
        result.append({'title': title, 'tables': tables, 'figure': comparison_figure(tables, 'bcm', 'revision'),
                       'note': ' '.join(dict.fromkeys(notes))})
    # A future physical series must not silently disappear from the companions.
    for name in physical:
        if name in covered:
            continue
        table = packed_table(report, name, 'bcm', physical[name], prefix + physical[name]['sid'])
        result.append({'title': name, 'tables': [table], 'figure': comparison_figure([table], 'bcm', 'revision')})

    quarter = report['periods'].index(report['quarter'])
    for hub, item in report['hubs'].items():
        balance = item['balance']
        tables = [packed_table(report, title, 'bcm', balance[key]) for key, title in
                  [('reconstructed_net_imports', 'Reconstructed net imports'),
                   ('reported_net_imports', 'Reported net imports'), ('gap', 'Reported less reconstructed')]]
        contributions = [(name, physical[name]['contributions'][1][quarter]) for name in balance['components']]
        contributions.sort(key=lambda row: abs(row[1]) if numeric(row[1]) else -1)
        figure = go.Figure(go.Bar(x=[r[1] for r in contributions], y=[r[0] for r in contributions],
                                  orientation='h', marker_color='#AC0B3D',
                                  hovertemplate='%{y}<br>%{x:.4g} bcm<extra></extra>'))
        style_figure(figure, '', max(360, 35 * len(contributions) + 130))
        figure.update_layout(title={'text': 'Q1 revision contributions' if report['quarter'].endswith('Q1') else 'Quarter revision contributions',
                                    'font': {'size': 14}},
                             margin={'l': 225, 'r': 18, 't': 48, 'b': 45},
                             xaxis={'type': 'linear', 'title': 'bcm · positive raises import requirement'},
                             yaxis={'type': 'category', 'title': None})
        result.append({'title': f'{hub} · physical balance', 'tables': tables, 'figure': figure,
                       'note': 'Positive net flows are imports; negative values are exports. Gaps are diagnostics, not applied adjustments. '
                               + ' '.join(balance.get('flags', [])),
                       'source': {'component_sids': {name: prefix + physical[name]['sid'] for name in balance['components']},
                                  'reconciliation_status': balance['reconciliation_status'],
                                  'historical_gaps': balance['gap'].get('year_ago')}})
        result[-1]['tables'].append({
            'title': f'{hub} · {report["quarter"]} import requirement contributions', 'unit': 'bcm',
            'columns': ['Balance component', 'SID', 'Revision contribution', 'Y/y contribution'],
            'rows': [[name, prefix + physical[name]['sid'], physical[name]['contributions'][1][quarter],
                      physical[name]['contributions'][0][quarter]] for name in balance['components']]})
    if report.get('checks'):
        tables = [packed_table(report, name, 'bcm', item) for name, item in report['checks'].items()]
        result.append({'title': 'Balance checks', 'tables': tables,
                       'note': 'Nonzero historical balancing differences and unallocated country splits remain visible.'})

    for hub, item in report['hubs'].items():
        error = item['model_error']
        current = error.get('current') or {}
        reference = error.get('historical_published_reference') or {}
        window = f"{current.get('window_start', '—')} to {current.get('window_end', '—')}"
        error_table = {'title': f'{hub} · model error', 'unit': item['price_unit'],
                       'columns': ['Measure', 'Value', 'Period / status', 'Source'],
                       'rows': [[current.get('metric', 'Current model error'), current.get('value'),
                                 window if current else error['status'],
                                 f"{current.get('file', 'Source metadata')} · {current.get('sheet', '')}"],
                                ['Historical published reference', reference.get('value'),
                                 'Historical only; current-model applicability unvalidated', reference.get('source', '')]]}
        tables, figure = [error_table], None
        observations = current.get('observations', [])
        if observations:
            tables.append({'title': f'{hub} · historical regression fit', 'unit': item['price_unit'],
                           'columns': ['Tenor', 'Actual', 'Fitted', 'Absolute error'],
                           'rows': [[r['period'], r['actual'], r['fitted'], r['absolute_error']] for r in observations]})
            figure = go.Figure()
            for key, label, colour in [('actual', 'Actual', '#50729F'), ('fitted', 'Fitted regression', '#AC0B3D')]:
                figure.add_scatter(name=label, x=[r['period'] for r in observations], y=[r[key] for r in observations],
                                   mode='lines+markers', line={'color': colour}, connectgaps=False)
            style_figure(figure, item['price_unit'], 410)
        note = ' '.join(current.get('limitations', error.get('reasons', [])))
        result.append({'title': f'{hub} · model validation', 'tables': tables, 'figure': figure, 'note': note,
                       'source': {'model_provenance': item['model_provenance'],
                                  'error_provenance': {k: v for k, v in error.items() if k != 'workbook_statistic'}}})
        specification = current.get('regression_specification') or {}
        if specification:
            tables = [{'title': f'{hub} · regression specification', 'unit': '',
                       'columns': ['Regressor', 'Coefficient', 'Definition'],
                       'rows': [[name, value, specification['regressors'].get(name, '')]
                                for name, value in specification['coefficients'].items()]
                               + [['Intercept', specification['intercept'], '']]}]
            result.append({'title': f'{hub} · regression coefficients', 'tables': tables,
                           'note': f"Source: {current['file']} · {current['sheet']} · {specification['coefficient_cells']}. "
                                   + specification['portability']})
    return result


def summary(report):
    result = []
    quarter = report['periods'].index(report['quarter'])
    for hub, item in report['hubs'].items():
        rows = dict(zip(report['value_rows'], item['ea']['values']))
        gap = dict(zip(report['value_rows'], item['ea_minus_argus']['values']))['current'][quarter]
        result.append(f"{hub}: {display(rows['current'][quarter])} {item['price_unit']}; "
                      f"revision {display(rows['revision'][quarter])}; EA less Argus {display(gap)}.")
    for country, names in [
        ('UK', ['UK LNG sendout', 'Norway to UK', 'UKCS production', 'UK total demand', 'UK storage withdrawals']),
        ('Belgium', ['Belgian LNG sendout', 'Norway to Belgium (ZPT)', 'Belgian total demand',
                     'Belgian storage withdrawals', 'Belgian net imports from UK', 'Belgian net imports from France (H-cal)'])]:
        changes = [(name, dict(zip(report['value_rows'], report['physical'][name]['values']))['revision'][quarter])
                   for name in names if name in report['physical']]
        changes = sorted((r for r in changes if numeric(r[1])), key=lambda r: abs(r[1]), reverse=True)
        if changes:
            result.append(f"Largest {country} component revisions: " + '; '.join(f'{n} {v:+.3g} bcm' for n, v in changes[:3]) + '.')
    names = ['Norway total pipeline exports', 'Norway to UK', 'Norway to Belgium (ZPT)']
    if all(name in report['physical'] for name in names):
        values = [dict(zip(report['value_rows'], report['physical'][name]['values']))['revision'][quarter] for name in names]
        result.append('Norwegian export revisions: total ' + display(values[0]) + ' bcm; UK receipts '
                      + display(values[1]) + ' bcm; Belgian receipts ' + display(values[2]) + ' bcm.')
    return result


def table_html(table):
    headings = ''.join(f'<th scope="col">{escape(h)}</th>' for h in table['columns'])
    body = []
    for row in table['rows']:
        cells = []
        for value in row:
            css = 'number' if value is None or numeric(value) else ''
            attribute = f' data-value="{value}"' if numeric(value) else ''
            cells.append(f'<td class="{css}"{attribute}>{escape(display(value))}</td>')
        body.append('<tr>' + ''.join(cells) + '</tr>')
    unit = f' ({table["unit"]})' if table.get('unit') else ''
    return (f'<div class="table-wrap"><table><caption>{escape(table["title"] + unit)}</caption>'
            f'<thead><tr>{headings}</tr></thead><tbody>{"".join(body)}</tbody></table></div>')


CSS = """
:root { color-scheme: light; font-family: Arial, sans-serif; color: #0A1728; background: white; }
* { box-sizing: border-box; } body { margin: 0; font-size: 14px; line-height: 1.45; }
main { max-width: 1780px; margin: auto; padding: 24px 30px 48px; }
h1 { font-size: 25px; margin: 0 0 6px; } h2 { font-size: 19px; margin: 0 0 12px; font-weight: 600; }
p { margin: 8px 0; } a { color: #AC0B3D; } .muted, .note { color: #475565; }
.summary { max-width: 1200px; padding-left: 20px; margin: 16px 0; } .summary li { margin: 5px 0; }
.overview { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 26px; }
.section { border-top: 1px solid #CDD4DB; padding-top: 20px; margin-top: 24px; }
.columns { display: grid; grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr); gap: 28px; align-items: start; }
.columns > *, .overview > * { min-width: 0; } .chart { position: sticky; top: 12px; }
.plot { width: 100%; min-height: 300px; } .table-wrap { overflow-x: auto; margin-bottom: 22px; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
caption { text-align: left; font-size: 14px; font-weight: 600; margin-bottom: 8px; }
th { text-align: left; font-size: 12px; color: #475565; background: #F1F4F6; }
th, td { padding: 8px 9px; border-bottom: 1px solid #E2E7EB; vertical-align: top; overflow-wrap: anywhere; }
td:first-child { max-width: 230px; } td.number { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
.note { font-size: 13px; margin-top: 10px; } details { margin-top: 12px; font-size: 13px; }
summary { cursor: pointer; color: #475565; } pre { white-space: pre-wrap; overflow-wrap: anywhere; }
.no-chart .table-wrap { max-width: 1100px; } .notice { border-left: 3px solid #AC0B3D; padding-left: 10px; }
@media (max-width: 1050px) { .columns, .overview { grid-template-columns: 1fr; } .chart { position: static; } main { padding: 18px; } }
@media print { .chart { position: static; } .section { break-inside: avoid; } }
"""


def render_html(report, json_name, csv_name, content=None):
    content = content if content is not None else sections(report)
    figures, blocks = {}, []

    def chart(figure):
        identity = f'figure-{len(figures) + 1}'
        figures[identity] = json.loads(figure.to_json())
        return f'<div id="{identity}" class="plot" role="img" aria-label="Interactive analytical chart"></div>'

    overview = []
    for hub, item in report['hubs'].items():
        table = packed_table(report, hub, item['price_unit'], item['ea'])
        figure = comparison_figure([table], item['price_unit'], 'revision')
        overview.append(f'<div><h2>{escape(hub)} forecast revision</h2>{chart(figure)}</div>')
    for section in content:
        figure = section.get('figure')
        tables = ''.join(table_html(t) for t in section['tables'])
        layout = f'<div class="columns"><div>{tables}</div><div class="chart">{chart(figure)}</div></div>' if figure is not None else f'<div class="no-chart">{tables}</div>'
        note = f'<p class="note">{escape(section["note"])}</p>' if section.get('note') else ''
        source = ('<details><summary>Source details</summary><pre>' + escape(json.dumps(section['source'], indent=2, ensure_ascii=False)) + '</pre></details>') if section.get('source') else ''
        blocks.append(f'<section class="section"><h2>{escape(section["title"])}</h2>{layout}{note}{source}</section>')
    payload = json.dumps(figures, ensure_ascii=False, allow_nan=False).replace('<', '\\u003c')
    headlines = ''.join(f'<li>{escape(line)}</li>' for line in summary(report))
    previous = report['asof'].get('previous') or 'Unavailable'
    issues = []
    for hub, item in report['hubs'].items():
        current = item['market_assessments'].get('current') or {}
        missing = [report['periods'][i] for i, point in enumerate(current.get('observations', [None] * 4)) if point is None]
        if missing:
            issues.append(f'{hub} Argus not assessed: {", ".join(missing)}.')
        if item['forecast_comparison'].get('cross_model_revision'):
            issues.append(f'{hub} forecast comparison spans a model change.')
    if report.get('retrieval_errors'):
        issues.append('Some source retrievals failed; see data quality below. Unavailable values remain blank.')
    notice = f'<p class="notice">{escape(" ".join(issues))}</p>' if issues else ''
    quality = escape(json.dumps({'data_quality': report.get('data_quality'), 'retrieval_errors': report.get('retrieval_errors')}, indent=2, ensure_ascii=False))
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Basis Outlook · {escape(report['quarter'])}</title><style>{CSS}</style></head><body><main>
<h1>European gas Basis Outlook · {escape(report['quarter'])}</h1>
<p class="muted">EA forecast cutoff: {escape(report['asof']['current'])} · Previous forecast: {escape(previous)}</p>
<p><a href="{escape(json_name, quote=True)}">JSON data</a> · <a href="{escape(csv_name, quote=True)}">Tables for Excel (CSV)</a></p>
<ul class="summary">{headlines}</ul>{notice}<div class="overview">{''.join(overview)}</div>
<p class="note">Changes are absolute in each table’s units. Y/y compares the same delivery periods one year earlier at the current forecast cutoff. — means unavailable or not applicable; zero is valid. Chart controls switch values, revisions and y/y.</p>
{''.join(blocks)}
<details class="section"><summary>Data quality and retrieval details</summary><pre>{quality}</pre></details>
<noscript>Interactive charts require JavaScript. All tables remain available.</noscript></main>
<script>{get_plotlyjs()}</script><script type="application/json" id="basis-figures">{payload}</script>
<script>const figures = JSON.parse(document.getElementById('basis-figures').textContent);
for (const [id, figure] of Object.entries(figures)) {{
  Plotly.newPlot(id, figure.data, figure.layout, {{responsive:true, displaylogo:false, scrollZoom:false,
    modeBarButtonsToRemove:['toImage','lasso2d','select2d']}});
}}</script></body></html>'''


def render_csv(content):
    """One headed block per HTML table; blank numeric cells stay missing."""
    buffer = io.StringIO(newline='')
    writer = csv.writer(buffer)
    for section in content:
        for table in section['tables']:
            unit = f' ({table["unit"]})' if table.get('unit') else ''
            writer.writerow([table['title'] + unit])
            writer.writerow(table['columns'])
            for row in table['rows']:
                # Excel must treat retrieved identifiers as text, never formulas.
                writer.writerow(["'" + value if isinstance(value, str) and value.startswith(('=', '+', '-', '@')) else value
                                 for value in row])
            writer.writerow([])
    return buffer.getvalue()


def write_outputs(report, json_path):
    json_path = Path(json_path)
    paths = [json_path, json_path.with_suffix('.html'), json_path.with_suffix('.csv')]
    for path in paths:
        if path.exists():
            raise ValueError(f'Output already exists: {path}')
    content = sections(report)
    html = render_html(report, paths[0].name, paths[2].name, content)
    text = [json.dumps(report, allow_nan=False, separators=(',', ':')), html, render_csv(content)]
    json_path.parent.mkdir(parents=True, exist_ok=True)
    for path, value in zip(paths, text):
        with path.open('x', encoding='utf-8-sig' if path.suffix == '.csv' else 'utf-8', newline='') as handle:
            handle.write(value)
    return paths


def main():
    parser = argparse.ArgumentParser(description='Render HTML and CSV from a retained Basis JSON without retrieving data')
    parser.add_argument('report', type=Path)
    args = parser.parse_args()
    content = json.loads(args.report.read_text(encoding='utf-8'))
    paths = [args.report.with_suffix('.html'), args.report.with_suffix('.csv')]
    if any(path.exists() for path in paths):
        parser.error('Companion output already exists; existing reports are never overwritten')
    tables = sections(content)
    for path, value in zip(paths, [render_html(content, args.report.name, paths[1].name, tables), render_csv(tables)]):
        with path.open('x', encoding='utf-8-sig' if path.suffix == '.csv' else 'utf-8', newline='') as handle:
            handle.write(value)
        print(path)


if __name__ == '__main__':
    main()

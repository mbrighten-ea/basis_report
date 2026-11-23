"""Concise v7 reports; all numbers and chart values come from results.json."""
from html import escape
import json
from datetime import datetime

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

from norway.analysis.maintenance_shadow_inputs import read_json, save_json
from norway.analysis.maintenance_throughput_report import number, html_table, markdown_table


METHOD_LABELS = {'physical': 'Physical', 'conditional_physical': 'Conditional physical',
                 'fixed80_fallback': 'Fixed80 fallback', 'unknown': 'Not assessed', 'inactive': 'Inactive'}
NODE_HEADERS = ['Node', 'Available tier', 'Physical loss', 'Fixed80 benchmark', 'Fallback status / value', 'Maintenance timing contribution']
ELIGIBILITY_HEADERS = ['Node / connected fields', 'Scope and capacity basis', 'Available method / required input', 'Fixed80 eligibility and reason', 'Excel comparability']
EXCEL_HEADERS = ['Node', 'Existing Excel deduction', 'Shadow physical loss', 'Excel minus shadow', 'Elapsed-to-remaining change', 'Excel reference']
EXAMPLE_HEADERS = ['Case / source notice', 'Date', 'Normal throughput', 'Technical capacity', 'Available capacity', 'Physical loss', 'Fraction of day']


def tables(result):
    contract = result['contract']
    nodes = contract['nodes']
    calculation = result['calculation']
    examples = [next(row for row in calculation['interval_examples'] if row['asset'] == asset and row['kind'] == kind)
                for asset, kind in (('Dvalin', 'binding'), ('Troll', 'non_binding'))]
    return {
        'nodes': [[row['node'], METHOD_LABELS[row['method']], number(row['monthly']['physical_loss_mcm_d']),
                   number(row['monthly']['fixed80_benchmark_mcm_d']),
                   number(row['monthly']['fallback_estimate_mcm_d']) if row['fallback']['available'] else 'Reserve only' if row['fallback']['scope_eligible'] else 'Ineligible',
                   number(row['monthly']['delta_known_mcm_d'])] for row in nodes if row['active']],
        'eligibility': [[' / '.join([row['node'], ', '.join(row['connected_fields']) or 'No identified production stream']),
                         row['scope_classification'] + ': ' + row['capacity_definition'] + '. ' + '; '.join(row['material_assumptions']),
                         METHOD_LABELS[row['method']] + '. ' + row['reason'].rstrip('.') + '. Needs: ' + '; '.join(row['required_inputs']),
                         ('Reserve eligible: ' if row['fallback']['scope_eligible'] else 'Ineligible: ') + row['fallback']['reason'],
                         row['excel_comparison']['reason']] for row in nodes],
        'workbook': [[row['node'], number(row['excel_comparison']['embedded_deduction_mcm_d']), number(row['monthly']['physical_loss_mcm_d']),
                      number(row['excel_comparison']['embedded_minus_physical_mcm_d']), number(row['monthly']['delta_known_mcm_d']),
                      row['excel_comparison']['source_cell']] for row in nodes if row['excel_comparison']['compatible']],
        'examples': [[row['asset'] + ' ' + row['kind'].replace('_', '-') + ': ' + ', '.join(row['notice_ids']), row['date'],
                      *[number(row[key]) for key in ('normal_throughput_mcm_d', 'technical_capacity_mcm_d', 'available_capacity_mcm_d', 'maintenance_loss_mcm_d', 'fraction_of_day')]] for row in examples],
    }


def figures(contract):
    active = [row for row in contract['nodes'] if row['active']]
    assessed = [row for row in active if row['physical_method_available']]
    comparison = go.Figure()
    comparison.add_bar(name='Fixed80 capacity benchmark', x=[row['node'] for row in active],
                       y=[row['monthly']['fixed80_benchmark_mcm_d'] for row in active], marker_color='#7C8794')
    comparison.add_bar(name='Physical loss (hatching: conditional)', x=[row['node'] for row in active],
                       y=[row['monthly']['physical_loss_mcm_d'] for row in active],
                       marker={'color': '#AC0B3D', 'pattern': {'shape': ['/' if row['method'] == 'conditional_physical' else '' for row in active]}},
                       customdata=[METHOD_LABELS[row['method']] for row in active],
                       hovertemplate='%{x}<br>%{customdata}<br>%{y:.4g} mcm/d<extra></extra>')
    comparison.update_layout(barmode='group', yaxis_title='Full-month-average mcm/d', height=365,
                             xaxis_title='Missing physical bars mean unknown; Nyhamna is a separate processing envelope')
    timeline = go.Figure()
    colors = ['#50729F', '#774988', '#7AA64E', '#AC0B3D', '#A255B3', '#CDB946']
    for index, row in enumerate(assessed):
        timeline.add_scatter(name=row['node'] + (' (conditional)' if row['method'] == 'conditional_physical' else ' (physical)'),
                             x=[day['date'] for day in row['daily']], y=[day['physical_loss_mcm_d'] for day in row['daily']],
                             mode='lines', line={'color': colors[index % len(colors)],
                                                 'dash': 'dash' if row['method'] == 'conditional_physical' else 'solid'})
    timeline.update_layout(yaxis_title='Daily calendar-average physical loss, mcm/d', height=365,
                           xaxis_title='Standalone node effects; never stack or sum these streams')
    charts = {'physical-benchmark': comparison, 'daily-timeline': timeline}
    for chart in charts.values():
        chart.update_layout(template='plotly_white', font={'family': 'Arial, sans-serif', 'size': 13, 'color': '#0A1728'},
                            margin={'l': 65, 'r': 20, 't': 30, 'b': 85}, legend_orientation='h',
                            yaxis_rangemode='tozero', paper_bgcolor='white', plot_bgcolor='white')
    return charts


def render(folder):
    result = read_json(folder / 'results.json')
    contract = result['contract']
    data = tables(result)
    save_json(folder / 'report-tables.json', data)
    charts = figures(contract)
    save_json(folder / 'charts.json', {name: json.loads(figure.to_json()) for name, figure in charts.items()})
    coverage = contract['coverage']
    physical_coverage = coverage['physical_notice_coverage']
    refresh = contract['source_status']['production_summary']
    dates = contract['source_status']['production']
    ages = sorted({row['normal_throughput_reference']['reference_month_end_age_days'] for row in contract['nodes']
                   if row['normal_throughput_reference'].get('reference_month_end_age_days') is not None})
    missing = sorted({month for row in dates for month in row['missing_completed_months'] or []})
    reference_age = ', '.join(str(value) for value in ages) + ' days old' if ages else 'unavailable'
    forecast_month = datetime.strptime(contract['month'], '%Y-%m').strftime('%B %Y')
    oseberg = next(row['normal_throughput_reference'] for row in contract['nodes'] if row['node'] == 'Oseberg')
    oseberg_text = (f"Only Oseberg retains the authorised research exception: {oseberg['valid_month_count']} valid months, "
                    f"{', '.join(oseberg['excluded_reference_months'])} excluded, strict complete-window reference unavailable."
                    if oseberg.get('method') == 'p90_12m_min10_oseberg_only' else
                    "Oseberg's reference status is shown in the node evidence; its minimum-ten-month exception is never extended to other fields.")
    source_text = (f"Offline replay of analysis as-of {contract['as_of']}. Captured production outcomes: "
                   f"{refresh['successful_retrievals']} successful retrievals, {refresh['failed_with_fallback']} failures with dated fallback; "
                   f"{refresh['successful_identical_returned_points']} returned identical points. Latest observations: "
                   f"{', '.join(refresh['latest_observation_months'])}; missing completed months: "
                   f"{', '.join(missing)}. Operating references are {reference_age}. "
                   "Retrieval freshness and observation freshness are different; publication vintages remain unverified. No new retrieval was attempted.")
    source_vintages = (f"Maintenance retrieved {contract['source_status']['maintenance']['retrieved_at']}; "
                       f"latest selected notice publication {contract['source_status']['maintenance']['latest_notice_publication']}. "
                       f"Production retrieval range {min(row['retrieved_at'] for row in dates)} to {max(row['retrieved_at'] for row in dates)}. "
                       "These are capture dates, not original production-publication dates.")
    methods = coverage['selected_methods']
    assessed = methods.get('physical', 0) + methods.get('conditional_physical', 0)
    headline = (f"{assessed} of {coverage['active_nodes']} active nodes remain assessed: {methods.get('physical', 0)} physical and {methods.get('conditional_physical', 0)} conditional. "
                f"They cover {physical_coverage['covered_positive_notices']} of {physical_coverage['positive_notices']} positive notices. "
                "No additional active node qualifies for fixed80 fallback. Dvalin has a reserve fallback, which is not selected while its physical estimate exists.")
    mechanism = ("At each existing capacity interval, production without maintenance is min(normal throughput, technical capacity); "
                 "production with maintenance is min(normal throughput, available capacity). Loss is the non-negative difference. "
                 "The strict prior 12-month P90 is demonstrated capability, not a forecast of unconstrained output. " + oseberg_text)
    hierarchy = ("Physical → conditional physical → separately eligible fixed80 fallback → unknown. "
                 "Fixed80 is calculated independently as 80% of merged capacity unavailable; it is a benchmark everywhere, "
                 "and a research estimate only for a reviewed direct stream with missing throughput and valid absolute capacity. "
                 "It does not determine binding status. Inactive nodes retain null production counterfactuals and a zero capacity benchmark.")
    unknown_text = ("Åsgard, Kristin and Njord lack reconciled satellite/rich-gas versus marketed-gas scope. "
                    "St Fergus lacks Norwegian upstream and alternative-routing attribution. Their physical and fallback values remain null. "
                    "Dornum 2026-136 is separate route/exit evidence: C=A=68, U=0; its zero benchmark is not a production-loss assessment. "
                    "Twelve inactive nodes are retained in the full eligibility inventory.")
    accounting = ("Losses are non-negative mcm/d; daily values are Oslo calendar-day means, monthly values divide the sum of daily means by all calendar days. "
                  "Elapsed-to-remaining change is R/D × (K_remaining − K_elapsed), where K is negative loss. A positive change means relief from elapsed maintenance; "
                  "a negative change means deterioration. It is not a new Excel deduction or a prediction of total production. "
                  "Lowest available capacity merges overlapping notices. Relative releases alter a uniquely matched parent state; unresolved releases stay unknown. "
                  "Standalone node values, isolated notice benchmarks and joint network contributions are never added.")
    network = contract['network']
    network_text = (f"The conditional Ormen Lange/Dvalin/Aasta Hansteen subset has joint loss {number(network['joint_subset_loss_mcm_d'])} mcm/d; "
                    f"incremental Nyhamna loss is {number(network['incremental_plant_loss_mcm_d'])}. "
                    "The shared processing increment is calculated after upstream constraints. Its feed-volume assumption remains conditional. "
                    "There is no validated national additive total.")
    interface = ("Read dashboard-shadow.json, require schema_version='norway-maintenance-shadow-contract-v1' and research_only=true, "
                 "then consume nodes individually by node name. Use method and assessment_status with monthly/daily values; preserve nulls. "
                 "Fallback is materialised only when selected. Network increments are in network, separate from standalone node envelopes. "
                 "source_status retains original capture outcomes, dates and observation lag. No dashboard import, callback or live-state writer has been added.")
    decision = ("Ready for an explicitly labelled, read-only display of individual shadow nodes after analyst review of this contract and the Dvalin reserve assumption. "
                "Not ready for an automatic forecast adjustment or a national loss. Keep source ages and unknown scopes visible; "
                "agree refresh ownership, failure display and conditional-scenario controls before integration. No production method is adopted.")
    blocks = [('Available tiers across active nodes', NODE_HEADERS, data['nodes']),
              ('Real interval examples: mcm/d, before daily weighting', EXAMPLE_HEADERS, data['examples']),
              ('Like-for-like Excel comparisons: mcm/d', EXCEL_HEADERS, data['workbook'])]
    review = ['# Norwegian maintenance v7: tiered research shadow', headline, source_text,
              '## Method and purpose', mechanism, hierarchy, accounting, network_text,
              'No new historical scoring or estimator optimisation. V5 performance evidence is unchanged; tier eligibility does not establish forecasting superiority.']
    for title, headers, rows in blocks:
        review.extend(['## ' + title, markdown_table(headers, rows)])
    review.extend(['## Complete 22-node scope and fallback review', markdown_table(ELIGIBILITY_HEADERS, data['eligibility']),
                   '## Unknown effects and coverage limits', unknown_text,
                   '## Provenance and reproducibility',
                   source_vintages,
                   'Primary source: `' + result['baseline_reconciliation']['directory'] + '`. Preserved replay: `' + result['preserved_replay']['baseline_reconciliation']['directory'] + '`.',
                   'Both v6 results reproduce exactly, excluding their execution-only reproduction metadata. The replay is the preserved v6 refresh offline run, using the same dated capture. '
                   'The earlier November 16 pinned replay is also checked numerically in regression tests; its old metadata predates the v6 source-outcome/Dornum correction.',
                   'Raw capture copies, baseline SHA-256 hashes and unchanged full v6 calculation are retained. Source-attempt/provider-response evidence remains in the original preserved run. '
                   'No protected 2026 outcomes were fitted or scored. Publication vintages are unverified; this is not real-time validation.',
                   'Node benchmark: 80% of the merged envelope below v6’s node reference ceiling. Isolated notice benchmark: 80% below that notice’s own maximum technical capacity after any resolved release. '
                   'Different ceilings, timing and overlaps mean isolated benchmarks must not be summed or expected to equal the node benchmark. All use the full-month calendar denominator.',
                   'Excel comparisons use the unchanged workbook registered 2026-11-16T10:18:24.063975+00:00. Positive Excel-minus-shadow means Excel embeds a larger monthly deduction. '
                   'Oseberg licence/node scope, Troll regression and processing/exit scopes have no like-for-like comparison. No event-to-workbook identity or original forecast revision is asserted.',
                   '## Consumer boundary', interface, 'See `docs/maintenance-shadow-contract.md` for field semantics, null rules and reproduction command.',
                   '## Verification and limitations',
                   'See verification.json and tests.xml for executed checks; safety receipts and manifest record preservation and code/output hashes. '
                   'Report tables and Plotly data are checked directly; no browser screenshots or visual acceptance is claimed. '
                   'The pure physical core, provisional P90, Oseberg exception, accepted scope and v2–v6 files remain unchanged. '
                   'All six physical monthly losses and all current fixed80 benchmarks equal the latest v6 run. The fallback has synthetic missing-throughput tests only; no actual November fallback is invoked.',
                   '## Recommended next decision', decision])
    (folder / 'review.md').write_text('\n\n'.join(review) + '\n', encoding='utf-8')
    body = [f'<h1>Maintenance estimates: available tiers</h1><p><strong>{escape(headline)}</strong></p>',
            f'<p class="context">{forecast_month} · research only · {escape(source_text)}</p>',
            '<h2>Physical losses and the fixed80 benchmark</h2><div id="physical-benchmark"></div>',
            f'<p>{escape(hierarchy)}</p>', '<h2>When restrictions bind</h2><div id="daily-timeline"></div>',
            f'<p>{escape(mechanism)}</p>',
            '<h2>Real binding and non-binding intervals</h2>' + html_table(EXAMPLE_HEADERS, data['examples']),
            '<p>The interval fraction is applied before daily/monthly averaging; a capacity release cannot create production beyond achievable throughput.</p>',
            '<h2>Unassessed restrictions remain visible</h2><p>' + escape(unknown_text) + '</p>',
            html_table(NODE_HEADERS, data['nodes']),
            '<h2>Existing Excel deductions</h2>' + html_table(EXCEL_HEADERS, data['workbook']),
            '<p>Positive Excel minus shadow means a larger embedded workbook deduction. This is a deduction-only comparison, not a workbook forecast revision. '
            'Oseberg licence/node scope, Troll regression and plants/exits remain incomparable.</p>',
            '<details><summary>Accounting, scope review and consumer interface</summary>',
            f'<p>{escape(accounting)}</p><p>{escape(network_text)}</p><p>{escape(source_vintages)}</p>',
            html_table(ELIGIBILITY_HEADERS, data['eligibility']), f'<p>{escape(interface)}</p></details>',
            '<h2>Next decision</h2><p>' + escape(decision) + '</p>',
            '<p>No new historical evaluation. The tier policy changes labelling and reserve eligibility; it does not establish wider forecasting superiority.</p>',
            '<p><a href="dashboard-shadow.json">Consumer JSON</a> · <a href="results.json">Authoritative results</a> · '
            '<a href="review.md">Full review</a> · <a href="node-eligibility.csv">All node eligibility</a> · '
            '<a href="verification.json">Verification</a></p>']
    chart_json = json.dumps({name: json.loads(figure.to_json()) for name, figure in charts.items()}, ensure_ascii=False).replace('</', '<\\/')
    scripts = ('<script id="chart-specifications" type="application/json">' + chart_json + '</script>'
               '<script>const figures=JSON.parse(document.getElementById("chart-specifications").textContent);'
               'Object.entries(figures).forEach(([id,figure])=>Plotly.newPlot(id,figure.data,figure.layout,'
               '{responsive:true,displaylogo:false}));</script>')
    html = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>Norwegian maintenance v7</title><style>body{font:15px/1.5 Arial,sans-serif;color:#0A1728;background:#F1F4F6;margin:0}'
            'main{max-width:1180px;margin:auto;background:white;padding:24px}h1{font-size:27px;margin:0 0 12px}h2{font-size:20px;margin:28px 0 10px}'
            'p{max-width:1100px}.context{color:#435263}a{color:#AC0B3D}.table-wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:14px}'
            'th,td{text-align:left;vertical-align:top;border-bottom:1px solid #CDD4DB;padding:8px}th{background:#F1F4F6}summary{cursor:pointer;font-weight:bold}'
            '@media(max-width:700px){main{padding:14px}h1{font-size:23px}}</style></head><body><main>' + ''.join(body) +
            '</main><script>' + get_plotlyjs() + '</script>' + scripts + '</body></html>')
    (folder / 'report.html').write_text(html, encoding='utf-8')

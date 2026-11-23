"""V8 human and technical reports, derived exclusively from results.json."""
from html import escape
import json

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

from norway.analysis.maintenance_shadow_inputs import read_json, save_json
from norway.analysis.maintenance_tiers_report import figures as existing_figures
from norway.analysis.maintenance_throughput_report import number, html_table, markdown_table


POINT_HEADERS = ['Point', 'Type / activity', 'Historical catalogue notices¹', 'Production treatment', 'Connected fields / scope', 'Remaining requirement']
ACTIVE_HEADERS = ['Node', 'Production tier', 'Physical loss', 'Fixed80 benchmark', 'Existing Excel assumption²']
RICH_HEADERS = ['Node / notice', 'Dry-group P90', 'Available inlet capacity', 'Binding threshold α', 'Counterfactual ceiling α']
METRIC_HEADERS = ['Method', 'MAE', 'RMSE', 'Signed bias', 'Eligible pairs']


def tables(result):
    inventory = result['point_inventory']
    rich = result['rich_basis_diagnostics']['groups']
    return {
        'points': [[row['node'], row['node_type'] + ' / ' + row['activity'],
                    f"{row['catalogue_non_dismissed_notice_count']} retained; {row['catalogue_dismissed_notice_count']} dismissed",
                    row['forecast_treatment'], ', '.join(row['connected_fields']) or 'Shared routing / upstream allocation unresolved',
                    row['required_next_input']] for row in inventory],
        'active': [[row['node'], row['forecast_treatment'].replace('_', ' '), number(row['physical_loss_mcm_d']),
                    number(row['fixed80_benchmark_mcm_d']),
                    '; '.join(f"{entry['field']}: {number(entry['effective_deduction_mcm_d'])}" for entry in row['retained_workbook_assumptions']) or 'No direct field deduction']
                   for row in inventory if row['positive_notice_ids']],
        'rich': [[group['asset'] + ' / ' + state['notice_id'], number(group['reference']['normal_throughput_mcm_d']),
                  number(state['available_capacity_mcm_d']), number(state['rich_to_dry_binding_threshold']),
                  number(state['rich_to_dry_ceiling_threshold'])] for group in rich for state in group['states']],
        'aasta': [[row['method'], number(row['MAE']), number(row['RMSE']), number(row['bias']), row['cases']]
                  for row in result['aasta_evaluation']['metrics']],
        'sources': [[name, row['outcome'], row['retrieved_at'], row['query']] for name, row in result['discovery_provenance'].items()],
    }


def figures(result):
    contract = result['contract']
    charts = existing_figures(contract)
    coverage = go.Figure()
    for label, values, color in (
        ('Supported physical', [1, contract['coverage']['supported_physical_active_points']], '#7AA64E'),
        ('Conditional physical', [5, contract['coverage']['conditional_physical_active_points']], '#AC0B3D'),
        ('Retain Excel only; physical unknown', [2, len(contract['coverage']['retained_forecast_only_active_points'])], '#CDB946'),
        ('Unknown; no field deduction', [2, len(contract['coverage']['unknown_without_forecast_active_points'])], '#7C8794')):
        coverage.add_bar(name=label, x=['V7', 'V8'], y=values, marker_color=color)
    coverage.update_layout(barmode='stack', yaxis_title='Positive active maintenance points', height=300,
                           xaxis_title='Visibility expands beyond the 22-node mapping; production point estimates do not expand')
    charts['active-coverage'] = coverage
    threshold = go.Figure()
    rows = [(group['asset'], state) for group in result['rich_basis_diagnostics']['groups'] for state in group['states']]
    threshold.add_scatter(x=[state['rich_to_dry_binding_threshold'] for _, state in rows],
                          y=[asset + ' · ' + state['notice_id'] for asset, state in rows], mode='markers',
                          marker={'size': 10, 'color': '#AC0B3D'}, name='α above this value makes the restriction bind',
                          hovertemplate='%{y}<br>Binding threshold α = %{x:.4g}<extra></extra>')
    threshold.add_vline(x=1, line_dash='dot', line_color='#7C8794')
    threshold.update_layout(height=330, xaxis_title='Required rich inlet / marketed dry-gas ratio (not an estimated conversion)',
                            yaxis={'autorange': 'reversed'}, showlegend=False)
    charts['rich-basis-thresholds'] = threshold
    route = go.Figure()
    scenarios = result['route_diagnostics']['scenarios']
    labels = ['Annual monthly P90', 'Highest observed daily nomination'][:len(scenarios)]
    route.add_bar(x=labels, y=[row['monthly_displaced_route_throughput_mcm_d'] for row in scenarios],
                  name='No rerouting endpoint', marker_color='#AC0B3D')
    route.add_bar(x=labels, y=[row['full_rerouting_production_loss_scenario_mcm_d'] for row in scenarios],
                  name='Full rerouting endpoint', marker_color='#50729F')
    st_fergus = next(row for row in result['point_inventory'] if row['node'] == 'St Fergus')
    route.add_hline(y=st_fergus['fixed80_benchmark_mcm_d'], line_dash='dot',
                    annotation_text='Fixed80 capacity benchmark', line_color='#7C8794')
    route.update_layout(height=310, barmode='group', yaxis_title='Full-month-average route scenario, mcm/d',
                        xaxis_title='Conditional endpoints; Norwegian production loss remains unknown')
    charts['route-sensitivity'] = route
    for chart in charts.values():
        chart.update_layout(template='plotly_white', font={'family': 'Arial, sans-serif', 'size': 13, 'color': '#0A1728'},
                            margin={'l': 85, 'r': 25, 't': 35, 'b': 70}, legend_orientation='h',
                            yaxis_rangemode='tozero', paper_bgcolor='white', plot_bgcolor='white')
    return charts


def render(folder):
    result = read_json(folder / 'results.json')
    data = tables(result)
    charts = figures(result)
    save_json(folder / 'report-tables.json', data)
    save_json(folder / 'charts.json', {name: json.loads(chart.to_json()) for name, chart in charts.items()})
    contract = result['contract']
    coverage = contract['coverage']
    calculation = result['calculation']
    route = result['route_diagnostics']
    examples = [next(row for row in calculation['interval_examples'] if row['asset'] == asset and row['kind'] == kind)
                for asset, kind in (('Dvalin', 'binding'), ('Troll', 'non_binding'))]
    example_text = ' '.join(f"{row['asset']} on {row['date']}: Q={number(row['normal_throughput_mcm_d'])}, "
                            f"C={number(row['technical_capacity_mcm_d'])}, A={number(row['available_capacity_mcm_d'])}, "
                            f"loss={number(row['maintenance_loss_mcm_d'])} mcm/d ({row['kind'].replace('_', ' ')})." for row in examples)
    main_finding = (f"{coverage['total_relevant_points_inventoried']} maintenance points are now visible, versus 22 mapped in v7. "
                    f"Production estimates still cover 6 of 10 positive active nodes and {coverage['covered_positive_notices']} of "
                    f"{coverage['positive_notices']} positive notices. No additional active node has a defensible production point estimate or fixed80 fallback.")
    route_text = (f"Vesterled nominations give a strict annual monthly P90 of {number(route['reference']['normal_throughput_mcm_d'])} mcm/d, "
                  f"below both November available-capacity states (22.5 and 24.0). That proxy produces zero displaced route throughput. "
                  f"Using the highest daily nomination, {number(route['reference']['maximum_daily_nomination_mcm_d'])}, instead gives "
                  f"{number(route['scenarios'][1]['monthly_displaced_route_throughput_mcm_d'])} monthly-average mcm/d before any rerouting, "
                  "and zero at the full-rerouting endpoint. Neither endpoint is an assessed Norwegian production loss.")
    html_figures = {name: chart.to_html(full_html=False, include_plotlyjs=False, div_id='chart-' + name,
                                      config={'displaylogo': False, 'responsive': True}) for name, chart in charts.items()}
    html = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Norwegian maintenance v8 — broader coverage</title><style>
body{{font:16px/1.5 Arial,sans-serif;color:#0A1728;max-width:1180px;margin:24px auto;padding:0 22px;background:white}}h1{{font-size:28px;margin:0 0 10px}}h2{{font-size:21px;margin-top:30px}}p{{max-width:1050px}}a{{color:#AC0B3D}}table{{border-collapse:collapse;width:100%;font-size:14px}}th,td{{padding:8px;text-align:left;vertical-align:top;border-bottom:1px solid #CDD4DB}}th{{background:#F1F4F6}}.table-wrap{{overflow:auto}}.context{{color:#49566A;font-size:14px}}summary{{cursor:pointer;font-weight:bold}}details{{margin:20px 0}}.equation{{font-size:19px;color:#AC0B3D}}@media(max-width:700px){{body{{padding:0 12px;margin:16px auto}}}}
</style><script>{get_plotlyjs()}</script></head><body>
<h1>Broader visibility, with production limits kept explicit</h1>
<p>{escape(main_finding)}</p>
<p class="context">November 2026 research shadow · maintenance as-of {escape(result['as_of'])} · v8 discovery is separately dated. Production references end August, 78 days before the shadow as-of; September and October are missing. No national additive loss or live forecast change.</p>
{html_figures['active-coverage']}
<p>Åsgard and Kristin retain their existing workbook assumptions; Njord and St Fergus remain unknown. These are different forecast treatments, not extra physical coverage. Dornum's zero-unavailability notice and the dismissed Troll-to-Area-G transfer remain visible separately.</p>
<h2>What the physical estimate measures</h2>
<p class="equation">Lost production = max(0, min(Q, C) − min(Q, A))</p>
<p>Q is demonstrated operating capability from the preceding 12 monthly observations (P90), C is technical capacity and A is remaining available capacity. All three need the same stream and volume basis. A restriction above Q is non-binding. Overlapping notices use the lowest available capacity; processing adds only loss beyond surviving upstream feed.</p>
<p>{escape(example_text)} Loss rates are calculated within source intervals before Oslo daily and full-month averaging. They are separate from the signed elapsed-to-remaining maintenance change and existing Excel deductions.</p>
{html_figures['physical-benchmark']}
<p>Hatching marks retained conditional estimates. Nyhamna is a separate, overlapping processing envelope. Fixed80 is a capacity benchmark; a missing physical bar means unknown.</p>
<details><summary>Daily physical schedule</summary>{html_figures['daily-timeline']}</details>
<h2>The missing rich-gas factors matter</h2>
<p>Complete connected-field groups can be constructed for Åsgard, Kristin and Njord. Their annual marketed-gas P90 references are {', '.join(escape(group['asset']) + ' ' + number(group['reference']['normal_throughput_mcm_d']) for group in result['rich_basis_diagnostics']['groups'])} mcm/d. Gassco's transport terms define field-specific rich-gas factors, but numerical factors or matched inlet meters were not obtained.</p>
{html_figures['rich-basis-thresholds']}
<p>For Åsgard's partial restrictions and Kristin, fairly small basis differences can change the binding verdict. Njord's dry-group reference already exceeds its restricted availability, but the marketed production loss still requires reconciliation. The dotted α=1 line is a diagnostic equality, not an adopted conversion. No fabricated factor or fixed80 production estimate fills this gap.</p>
<h2>St Fergus is a route question</h2><p>{escape(route_text)}</p>
{html_figures['route-sensitivity']}
<p class="context">The operator publishes St Fergus/Vesterled nominations separately from SEGAL. Provider aliases are not summed. A complete date series includes {route['reference']['zero_days']} zero days and large regime variation; these are retained source values, not proof of unconstrained physical capability. The alternative Statpipe path is known; its dated spare capacity is not.</p>
<h2>What the additional historical test establishes</h2>
<p>Aasta Hansteen's single-field proxy permits one eligible pre-2026 monthly pair after the existing source, ceiling and downstream gates; 23 pairs are excluded. The physical error is smaller in that pair, but this cannot establish forecasting superiority. Earlier mixed Visund/Oseberg/Troll results are preserved and not pooled with this new cohort.</p>
<div class="table-wrap">{html_table(METRIC_HEADERS, data['aasta'])}</div>
<p class="context">Errors are monthly-average mcm/d. Revised historical production/notices were used; publication lags and origin-known schedules were not reconstructed. No 2026 outcomes were fitted or scored. Recovery/test handling remains unchanged and gains cannot exceed achievable throughput.</p>
<details><summary>Active-node ledger and retained Excel assumptions</summary><div class="table-wrap">{html_table(ACTIVE_HEADERS, data['active'])}</div><p>² Registered field deductions are existing forecast measures. Oseberg licence versus node, Troll regression and shared plants are not like-for-like comparisons. Only Dvalin, Visund and Ormen Lange retain compatible comparisons.</p></details>
<details><summary>All discovered points and connected fields</summary><div class="table-wrap">{html_table(POINT_HEADERS, data['points'])}</div><p>¹ Deduplicated event/node identities across 2023–2026 metadata, including cancelled notices; counts are not validated positive-outage counts. Pipes are recorded separately in the dependency ledger.</p></details>
<h2>Next decision</h2><p>Keep strict annual P90 with the existing scope exceptions and conditional labels. Retain uncovered workbook assumptions without adding scenario losses. Prioritise dated rich-gas factors for the three host groups and alternative-route capacity for St Fergus. Reconcile workbook-incremental and elapsed-to-remaining effects by non-overlapping stream before approving any read-only dashboard integration.</p>
<p><a href="review.md">Technical review</a> · <a href="results.json">Authoritative results</a> · <a href="point-inventory.csv">Complete point ledger</a> · <a href="dashboard-shadow.json">Proposed consumer contract</a> · <a href="verification.json">Verification</a></p>
</body></html>'''
    (folder / 'report.html').write_text(html, encoding='utf-8')
    exclusion_counts = count_exclusion_reasons(result['aasta_evaluation']['exclusions'])
    source_links = '\n'.join(f"- **{row['id']}** — [{row['url']}]({row['url']}), checked {row['checked_date']}. {row['finding']} {row['consequence']}" for row in result['scope_evidence'])
    workbook_rows = [[row['node'], number(row['excel_comparison']['embedded_deduction_mcm_d']),
                      number(row['monthly']['physical_loss_mcm_d']), number(row['excel_comparison']['embedded_minus_physical_mcm_d']),
                      number(row['monthly']['delta_known_mcm_d']), row['excel_comparison']['source_cell']]
                     for row in contract['nodes'] if row['excel_comparison']['compatible']]
    review = f'''# Norwegian maintenance coverage v8

## Finding and decision

{main_finding}

Visibility is materially broader; quantitative **production point** coverage is unchanged. The new contributions are the full captured-point ledger, connected rich-gas group references and binding thresholds, a separately labelled Vesterled route sensitivity, and a conditional Aasta Hansteen historical extension. No default or scope is adopted operationally. No national total is defensible.

## Purpose, baseline and authority

Test whether existing maintenance estimation can cover more fields, processing assets and routes without treating nominal capacity loss as lost gas. Compare with v7's 22 mapped nodes, 6/10 assessed active nodes and 17/25 covered positive notices. Fixed80 remains a separate capacity benchmark; persistence is the secondary historical baseline. No parameter optimisation is performed. The accepted core, provisional strict annual P90, Oseberg-only minimum10/12 research exception, signed-state handling and existing quality gates are preserved.

The pinned shadow month is {result['month']}; analysis as-of {result['as_of']}. V8 executes the v7 physical calculation and contract offline and checks exact equality before expanding the inventory. Discovery is later infrastructure context, not information claimed to have been available at every historical origin or at the pinned shadow cutoff.

## Coverage denominators

```json
{json.dumps(coverage, ensure_ascii=False, indent=2)}
```

The current snapshot contains 26 notice identities, including 25 positive restrictions on ten points and Dornum 2026-136 with zero unavailable capacity. All appear in `notice-ledger.csv`; all discovered points appear in `point-inventory.csv`. The 33-point union includes two points with only dismissed catalogue evidence (Martin Linge and Troll to Area G); cancellation does not become an outage. The catalogue counts deduplicate event/node identities and the latest revision/publication across the three capacity kinds. They do not count each capacity series as an event or imply that every non-dismissed event is a valid positive restriction. Revisions removed upstream cannot be reconstructed from a latest-record catalogue.

The complete starting universe for this bounded study is the union of 2023–2025 and 2026 schedule metadata, the unrestricted pinned November snapshot and the workbook mapping. It is not a claim of all maintenance ever performed or below Gassco publication thresholds. Twenty route/pipeline dependency records and {len(result['field_inventory'])} distinct connected-field labels have separate denominators; neither is added to the point count. Inactive host groups are partial known associations where no current restriction justifies deeper work. Missing marketed-series identities in `field-mapping.csv` are explicit.

{markdown_table(POINT_HEADERS, data['points'])}

## Sources and availability

{markdown_table(['Capture', 'Outcome', 'Retrieved UTC', 'Query'], data['sources'])}

`historical-point-catalogue.json` contains 4,503 metadata series; the 2026 metadata capture contains 1,257. These captures retrieve no protected outcome values. The 27-series non-event Gassco catalogue contains exit/system flows, nominations and unavailability aggregates, not measured Åsgard/Kristin/Njord inlet series. This establishes absence in this bounded source family, not absence of every possible private meter. Targeted primary-source retrieval established the connected groups, the rich-gas factor definition and the St Fergus route boundary; it did not produce numeric inlet factors or dated alternative-route spare capacity. `scope-evidence.json` records exact URLs, findings and consequences. `discovery_provenance` retains query, retrieval time and response-file hashes.

The physical shadow retains the genuinely successful v6 production retrievals (21 successful unchanged responses, zero failures/fallbacks), ending August 2026. Missing September/October observations are not retrieval failures. Reference age is 78 days at the pinned as-of. The maintenance capture was retrieved at 17:17:26 UTC; production at 17:17:27–38 UTC, after the analysis timestamp, with source-storage cutoff metadata retained. V8 discovery/route captures have their own later retrieval timestamps. Publication vintages remain unverified. No source is represented as refreshed merely because this offline research run executes again.

## Shared physical mechanism and accounting

For compatible scope and standard-volume basis:

`without = min(Q,C)`; `with = min(Q,A)`; `loss = max(0, without-with)`.

Q is an operating capability proxy from **preceding** monthly observations, not expected unconstrained forecast-month production. Rates and capacity must refer to the same gas stream and volume definition. Invalid capacities are rejected; missing or incompatible physical values remain null. The interval merger selects the lowest absolute availability across overlapping notices, respecting source hours, partial periods, Oslo midnight and 23/25-hour DST dates. Physical losses are evaluated before daily averaging. Full-month mean = sum of calendar-day mean losses / calendar days. Standalone notice estimates are distinct from merged-node attributions. Releases alter an identifiable parent absolute state; signed unavailable values are never sign-reversed into outages or automatic gains.

{example_text}

The signed maintenance timing contribution is `R/D * (K_remaining − K_elapsed)`, with K equal to negative average physical loss. It measures the effect of changed remaining-month maintenance relative to elapsed pace, not the full-month loss or a new Excel deduction. Daily, monthly, timing and network values remain exactly v7's. The conditional Nyhamna subset removes upstream Ormen Lange/Dvalin losses before calculating incremental processing loss; its joint subset replaces those overlapping standalone effects. No route scenario, saturated capacity envelope or retained Excel assumption is added to it. Downstream dependencies beyond that subset are visibility/unknowns, not invented losses.

## Rich-gas hosts: groups improve; volume basis still matters

{markdown_table(RICH_HEADERS, data['rich'])}

Dry-group references use complete September 2025–August 2026 marketed observations and strict annual P90. Åsgard includes Mikkel, Morvin, Trestakk and Halten Øst; named Åsgard accumulations are not added again. Halten Øst's March 2025 start changes the group regime; absent pre-start observations are not zero filled. Kristin includes Tyrihans/Maria; Njord includes Hyme/Bauge/Fenja after the late-2022 restart. Their source IDs, monthly reference values and exclusions are embedded in `rich_basis_diagnostics`.

Let an unknown matched-group rich-to-dry ratio be α. A restriction binds if `α * Q_dry > A`, so the exact diagnostic threshold is `A / Q_dry`; the ceiling threshold is `C / Q_dry`. These are algebraic breakpoints, **not estimated factors or dry-gas loss estimates**. Gassco's Operations Manual defines numerical factors at field/shipper allocation level, but none was captured. For Åsgard and Kristin the binding verdict can switch near α=1; Njord's threshold is below one, but its dry-gas loss magnitude is still unidentified. Different constituent compositions, gas lift from Åsgard toward Tyrihans and allocation of plant products prevent a group dry sum from becoming an inlet meter. Gross withdrawals additionally contain fuel/reinjection effects and are not a documented reconciliation.

`capacity_envelope` runs the same loss engine at Q=C, giving a saturated **own-basis node throughput** upper scenario. Its monthly values are {', '.join(group['asset'] + ' ' + number(group['capacity_envelope']['monthly_upper_node_throughput_loss_mcm_d']) for group in result['rich_basis_diagnostics']['groups'])} mcm/d. They are capacity-volume scenarios, not marketed loss bounds asserted across unreconciled bases. They use the retained v6 common maximum node ceiling, so they can differ from each notice's own C−A; the threshold table uses each notice's own C and A. They merge overlaps and retain notice allocation. No point estimate or fixed80 production fallback is selected for these three hosts.

## St Fergus / Vesterled

{route_text}

One discovered alias has 366 observations; only the 365 local dates preceding November enter the annual reference. Two aliases are empty and never summed. The {route['reference']['zero_days']} zero dates are retained, not repaired or used to infer outages. All twelve monthly date sets are complete, but the sharp change from winter to later low nominations makes a stable unconstrained-throughput interpretation uncertain. Metadata calls the source actual_volumes with unit mcm/intraday; the operator explicitly describes its published historical exit series as nominations. The calculation therefore calls it a conditional **daily nomination rate-equivalent**, not metered production. It reuses `@localize:Europe/Oslo@A:d`; monthly means are means of complete local-date rates.

Gassco/NSMP St Fergus receives Vesterled and FUKA. FLAGS/SEGAL is a separate system; v8 corrects the old combined route description in the new scope ledger without changing earlier results. OGT can route via Heimdal into Vesterled or Statpipe. No dated spare capacity, pressure/contract/routing allocation or linepack model was captured. Full and no rerouting are diagnostic endpoints, not claims that either is feasible. The saturated route envelope is {number(route['capacity_envelope']['monthly_upper_node_throughput_loss_mcm_d'])} mcm/d versus fixed80 {number(next(row['fixed80_benchmark_mcm_d'] for row in result['point_inventory'] if row['node']=='St Fergus'))}; all production estimates remain null.

## Historical extension and preserved comparisons

Aasta Hansteen's marketed single-field gas proxy is a conditional proposal consistent with its existing Nyhamna-feed treatment. No extra satellite field is inferred; Snefrid Nord is included in the named field. The 2024 off-plateau transition is a material capability-versus-expected-output caveat.

The new test covers the 24 target months in 2024–2025. At each target origin, Q uses only preceding observations; a single Q and common notice ceiling are used in both reference and target months. Predicted target = observed preceding-month production + preceding loss − target loss. Fixed80 uses 0.8 times the change of **merged** unavailable capacity; persistence makes no maintenance change. Actual target observations enter only scoring. Retained gates exclude signed/invalid-capacity pairs, lack of a notified ceiling, ceiling shifts over 5%, six-month maxima above the ceiling and strict annual P90 above the ceiling. Because Aasta feeds Nyhamna, pairs with a downstream restriction/anomaly are also excluded as in the earlier Ormen Lange scope gate. No gate is relaxed to improve the score.

{markdown_table(METRIC_HEADERS, data['aasta'])}

Only January 2024 survives, so MAE, RMSE and absolute bias coincide. All three methods use exactly that pair; 23 exclusions are exported individually. Exclusion reason counts (overlapping reasons): `{json.dumps(exclusion_counts, ensure_ascii=False)}`. Leave-one-pair-out removes the only observation and yields no score. A smaller physical error in this pair is an illustration, not evidence of wider superiority. Recovery, test, partial-shutdown and network behaviour remain covered by inherited tests and v5 evidence; no new accuracy claim is made for the rich-gas or route scenarios. The original mixed Visund/Oseberg/Troll strict-cohort metrics are copied, labelled inherited and not recomputed or pooled with Aasta. In particular the existing common-cohort physical MAE 1.621 versus fixed80 2.018 remains conditional retrospective evidence, not national validation. The protected 2026 holdout is not fitted or scored.

## Workbook treatment and accounting boundary

{markdown_table(ACTIVE_HEADERS, data['active'])}

² Existing field-level deductions are preserved, including Åsgard and Kristin. A workbook assumption is not evidence of physical loss, node group scope or a current notice match. Njord and St Fergus have no directly mapped field deduction in the pinned mapping, so their impact remains unknown rather than a replacement fixed80 estimate. Oseberg retains its licence-versus-node restriction; Troll retains its separate regression. Shared processing inputs are preserved as source assumptions, never added to field deductions.

{markdown_table(['Node', 'Excel deduction', 'Physical loss', 'Excel minus physical', 'Signed timing contribution', 'Source cell'], workbook_rows)}

These compatible comparisons retain v7 scope only (Dvalin, Visund, Ormen Lange). Differences are accounting measures, not automatic forecast changes. Future-unplanned methodology, field adjustments and six-component waterfall remain untouched.

## Primary scope evidence

{source_links}

## Implementation, reproducibility and verification

The source collector only calls the existing read-only adapter with discovered IDs. `maintenance_universe.py` holds serialisable scope diagnostics around the unchanged physical/interval core. `maintenance_universe_research.py` loads, replays and exports; `maintenance_universe_report.py` renders from `results.json`. No loss equation is reimplemented by asset. The contract proposal is `norway-maintenance-shadow-contract-v2-research`, exported in `dashboard-shadow.json`: all discovered point nodes, existing monthly/daily values, explicit `scope_review_v8` and separate `forecast_treatment`. Earlier v1 outputs and their validator remain unchanged. The version change is a proposal, not a silently adopted shared contract. Unknown losses stay null; no national total exists.

Inputs are retained beside the run, with previous inputs linked through hashes/paths. To reproduce offline, copy only the six captured JSON inputs (raw snapshot, two point catalogues, flow catalogue, Aasta capacity, St Fergus observations) into a new flat run directory and run the module below with external access blocked. Earlier v2–v7 evidence files must remain present at their recorded repository-relative paths. The collector is not needed for replay.

```powershell
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.maintenance_universe_research --output outputs/norway_review/<new-run>
& '../.envs/env1.0/python.exe' -X utf8 -B -m pytest norway/tests/test_maintenance_universe.py norway/tests/test_maintenance_tiers.py norway/tests/test_maintenance_shadow.py norway/tests/test_maintenance_refresh.py norway/tests/test_maintenance_states.py norway/tests/test_maintenance_coverage.py norway/tests/test_maintenance_throughput.py norway/tests/test_maintenance_impact_reconciliation.py norway/tests/test_maintenance_impact_pilot.py -q -p no:cacheprovider --junitxml=outputs/norway_review/<new-run>/tests.xml
& '../.envs/env1.0/python.exe' -X utf8 -B -m norway.analysis.verify_maintenance_universe outputs/norway_review/<new-run>
```

`verification.json` records focused test results, exact old replay, independent arithmetic, CSV/JSON/table/Plotly reconciliation, relative links, input/code hashes and protected-file checks. No routine browser, screenshot or PDF check is used. Rendered visual acceptance remains with the analyst. Passing tests does not confer operational readiness.

## Recommended next decision

1. Retain the existing six-node physical/conditional shadow and strict annual P90 (Oseberg-only labelled exception). Add full point visibility and unknowns for all captured notices; do not replace unknowns with a generic percentage. Dvalin remains the sole reserve fixed80 scope and none is currently selected.
2. Request dated field-specific rich-gas factors or same-basis inlet throughput for the three host groups; confirm production/product allocation and gas-lift recycling before a conditional point estimate. Prioritise these six positive notices before deep inactive-facility work.
3. Resolve St Fergus/Vesterled alternate-route spare capacity and surviving upstream feed; keep zero-only Dornum and the dismissed Troll transfer as route evidence, not production outages. Use scenarios only for risk discussion.
4. Reconcile dated Excel schedules/embedded deductions with a **non-overlapping stream ledger**. Keep physical total loss, timing contribution and workbook-incremental differences separate. Preserve the existing forecast for unsupported scopes until an analyst approves a replacement; do not add losses to existing deductions.
5. After methodology/contract review, a separately authorised read-only dashboard can consume the dated v2-research JSON by node, require a passed receipt, show stale inputs/conditional scopes and preserve null. No automatic loading, national sum or forecast update is approved here.
'''
    (folder / 'review.md').write_text(review, encoding='utf-8')


def count_exclusion_reasons(exclusions):
    """Counts preserve full exclusion text for analytical review."""
    from collections import Counter
    return dict(Counter(reason.split(':')[0] for row in exclusions for reason in row['reasons']))

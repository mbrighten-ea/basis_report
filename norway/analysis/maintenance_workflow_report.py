"""Two views of the saved authoritative workflow; no loss calculations here."""
import html
import json
from pathlib import Path

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

from .maintenance_throughput_report import markdown_table, html_table


def number(value, signed=False):
    return ('{:+.3f}' if signed else '{:.3f}').format(value) if value is not None else 'Unavailable'


def figures(result):
    from norway import ui
    w=result['waterfall'];m=result['maintenance']
    charts={'waterfall':ui.decision_bridge_chart(w,compact=True)}
    charts['daily']=ui.workflow_maintenance_chart({'maintenance_workflow':m,'production':{'diagnostics':result['diagnostics']}},w)
    streams=m['accounting']['streams']
    charts['drivers']=go.Figure(go.Bar(x=[s['node'] for s in streams],
        y=[s['timing']['delta_known_mcm_d'] for s in streams],
        marker_color=['#7AA64E' if s['timing']['delta_known_mcm_d']>=0 else '#AC0B3D' for s in streams],
        hovertemplate='%{x}<br>%{y:+.6f} mcm/d<extra>Full-month timing effect</extra>'))
    charts['drivers'].update_layout(height=310,yaxis_title='Change relative to MTD, mcm/d')
    charts['sensitivity']=go.Figure(go.Scatter(x=[s['alpha'] for s in result['rich_sensitivity_accounting']],
        y=[s['outlook_mcm_d'] for s in result['rich_sensitivity_accounting']],mode='lines+markers',
        line_color='#A255B3',hovertemplate='Alpha %{x:.2f}<br>Outlook %{y:.6f} mcm/d<extra>Conditional scenario</extra>'))
    charts['sensitivity'].update_layout(height=270,xaxis_title='Assumed inlet / marketed-gas ratio, alpha',
        yaxis_title='Full-month outlook, mcm/d')
    for key,fig in charts.items():
        if key=='waterfall':continue
        fig.update_layout(template='plotly_white',font=dict(family='Arial',size=13,color='#0A1728'),
            margin=dict(l=65,r=25,t=30,b=85),legend=dict(orientation='h',y=-.28))
    return charts


def example(result,binding):
    for node,effect in result['maintenance']['physical_effects'].items():
        for row in effect['intervals']:
            if (row['loss_mcm_d']>1e-9)==binding and row['available_capacity_mcm_d']<row['technical_capacity_mcm_d']:
                return {'node':node,**row}
    return None


def tables(result):
    streams=result['maintenance']['accounting']['streams']
    return {
        'drivers':[[s['node'],number(s['monthly_loss_mcm_d']),number(s['timing']['observed_loss_rate_mcm_d']),
            number(s['timing']['remaining_loss_rate_mcm_d']),number(s['timing']['delta_known_mcm_d'],True)] for s in streams],
        'points':[[n['node'],n['method'],number(n['selected_loss_mcm_d']),n['reason']] for n in result['maintenance']['nodes']],
        'waterfall':[[s['label'],number(s['display_mcm_d'],True)] for s in result['waterfall']['waterfall_steps']],
        'comparison':[[r['node'],'Included' if r['v11_included'] else 'Separate scenario',number(r['v11_p90_timing_mcm_d'],True),
            number(r['workbook_reference_timing_mcm_d'],True)] for r in result['matched_v11_reference_comparison']],
    }


def render(folder):
    folder=Path(folder)
    result=json.loads((folder/'results.json').read_text(encoding='utf-8'))
    w=result['waterfall'];d=result['diagnostics'];m=result['maintenance'];timing=m['accounting']['timing'];risk=w['future_unknown_forecast']
    tab=tables(result);charts=figures(result)
    headers=['Stream','Month loss','MTD loss rate','Remaining loss rate','Monthly change']
    future_method=risk['method']+(' (daily-exposure fallback)' if risk.get('fallback') else ' / '+risk['sample_scope']+' / exact remaining horizon')
    standard=w['future_unknown_standard'];conversion=w['maintenance_production_assumption']
    examples=[example(result,True),example(result,False)]
    example_text=[]
    for e in examples:
        if e:
            example_text.append(f"{e['node']} on {e['date']}: Q={number(e['normal_throughput_mcm_d'])}, "
                f"C={number(e['technical_capacity_mcm_d'])}, A={number(e['available_capacity_mcm_d'])}; "
                f"interval production loss={number(e['loss_mcm_d'])} mcm/d, applied for {number(e['hours'])} hours.")
    refresh=m['production_refresh_summary']
    reference_months=', '.join(refresh['latest_observation_months'])
    missing_months=sorted({month for source in m['source_status'] for month in source['missing_completed_months']})
    source_summary=(f"{refresh['successful_retrievals']} of {refresh['sources']} production-source retrievals succeeded; "
        f"{refresh['successful_identical_returned_points']} returned unchanged observations and "
        f"{refresh['failed_with_fallback']} failed with dated fallback. Latest capability month: {reference_months}. "
        f"Missing completed capability months: {', '.join(missing_months) or 'none'}. "
        "The registered workbook predates the fresh actuals/notices. Retrieval freshness is distinct from observation freshness.")
    summary=f"""Actual MTD is {number(d['actual_mtd_mcm_d'])} mcm/d through {d['data_as_of']}, compared with workbook HN {number(d['forecast_mcm_d'])}.
Known maintenance changes the monthly outlook by {number(w['planned_maintenance_effect_mcm_d'],True)} mcm/d;
additional future unknown outages contribute {number(w['extra_unplanned_risk_full_month_change_mcm_d'],True)}.
The conditional monthly outlook is {number(w['scenario_outlook']['expected_month_end_mcm_d'])},
requiring {number(w['remaining_difference_mcm_d'],True)} mcm/d versus the unchanged workbook.
With no selected field changes, the residual equals that target. Selected field changes reduce the residual once and do not alter the physical outlook."""
    review=f"""# Completed Norwegian production maintenance waterfall

{summary}

Implementation and consolidation, not a new accuracy experiment. The Production dashboard now consumes the same workbook-reference backend as these outputs. Excel/published forecasts remain unchanged. The prior v11 calculation and all earlier outputs are preserved.

## Calculation and accounting

The existing physical engine evaluates `max(0,min(Q,C)-min(Q,A))` at every merged restriction interval. Q is the complete maintenance-free workbook field/group reference when available. Separate maintenance deductions are neutralised through the workbook expression path; clipping, caps, decline and manual offsets remain. Troll's active regression maintenance input is neutralised explicitly. A cached field forecast with no demonstrated separate term is treated as maintenance-free, as instructed. This monthly expected rate is constant within each restriction interval; it is not a daily Excel forecast.

Oseberg's complete four-field workbook group is unavailable. Its historical annual P90 uses the explicitly authorised minimum-10-valid-of-12 exception, without imputing its invalid May 2026 observation. Strict annual P90 remains unavailable. Other comparable historical annual P90 calculations are independent diagnostics, not replacements for the primary workbook Q. Invalid/missing source data remain explicit.

Each notice is revised/merged before losses, with releases applied only to identified parent reference states. Equal shares among simultaneous binding notices allocate an already calculated loss for bookkeeping. Scheduled and already-announced unplanned restrictions enter the same known profile once. Dismissed records and captured revisions remain in raw-snapshot.json and notice-history.csv; they do not create additional active losses.

Nine production/processing nodes enter the conditional scenario: {', '.join(m['accounting']['selected_nodes'])}. Own production groups have disjoint marketed-field membership. Nyhamna contributes only its surviving-feed incremental plant loss, which is zero in this capture; its standalone plant estimate is not added. Rich groups use alpha=1 centrally and 0.90/1.00/1.10/1.20 scenarios: Qin=alpha*Qdry, Ldry=Lin/alpha. Cross-node induced gas-lift losses are not estimated and remain an explicit scenario risk. No licence allocation is invented. St Fergus displacement and other exits are separate risks, not national production deductions. Dornum 2026-136 is a zero-unavailability route item with unknown production attribution.

The actual observation window is {timing['observed_days']} contiguous dates, ending {d['data_as_of']}; the remaining horizon is {timing['remaining_days']} dates, not calendar days since notice retrieval. MTD loss rate is {number(timing['observed_loss_rate_mcm_d'])}; remaining loss rate is {number(timing['remaining_loss_rate_mcm_d'])} mcm/d.

`P = r/D * (L_MTD-L_remaining) = {number(w['planned_maintenance_effect_mcm_d'],True)}`.
`U = -r/D * U_remaining = {number(w['extra_unplanned_risk_full_month_change_mcm_d'],True)}`.
`T = MTD-F+P+U = {number(w['remaining_difference_mcm_d'],True)}`; `residual=T-selected`.

No full-month substitution or Excel maintenance deduction is applied alongside the MTD correction. The current MTD baseline already contains realised losses. Selected analyst field changes affect the workbook scenario and residual, not the physical monthly outlook.

{markdown_table(headers,tab['drivers'])}

## Future unknown outages

{future_method}. Eligible historical sample outcomes precede the origin, use the same season/month and exact {d['remaining_days']}-day horizon, and classify new unplanned event families net of origin-known same-asset restrictions. Capacity exposure is {number(risk['central_remaining_mcm_d'])} mcm/d over the remaining horizon. Existing conversion: {standard['provenance']['origin']}; selected method {conversion['method']}, loss share {conversion.get('assumed_effective_loss_share_pct')}%. Remaining production-loss rate is {number(conversion['assumed_production_loss_remaining_mcm_d'])} mcm/d. It is weighted by r/D exactly once.

If exact samples are unavailable, the deterministic fallback pools eligible same-season classified daily envelopes, keeps zero-exposure days, selects one longest complete window per historical month, and transfers the daily rate to the current horizon before the same loss conversion. It excludes protected-year outcomes, requires at least three eligible months and never substitutes net revisions. It is tested but not used in this fresh run. No predicted event dates are fabricated. Missing evidence leaves the allowance unavailable.

## Source vintages and reproducibility

Analysis as-of: {result['analysis_as_of']}. Actuals retrieval: {result['actuals_snapshot']['retrieved_at']}; last complete actual date {d['data_as_of']}. The source is the existing same-date-Tracking-validated national series, not an independently established gas-day meter. Its source ID, original response, request, publication evidence, exclusions and provider update timestamp are preserved in input-capture.json / actuals-refresh.json.

Gassco retrieval: {m['source_context']['maintenance_retrieved_at']}; full-month capture includes elapsed and future events and dismissed records. All {len(m['notices'])} current ledger notices are visible across {m['coverage']['inventoried_points']} inventoried points; raw history has {len(m['notice_history'])} captured event/revision states. The 21 production sources returned {refresh['successful_retrievals']} successful retrievals, {refresh['failed_with_fallback']} failures with fallback and {refresh['successful_identical_returned_points']} unchanged responses. Latest capability observation month: {reference_months}; September/October remain missing. Retrieval freshness is not observation freshness or a verified publication vintage.

Current workbook bytes were checked against the registered production/flows snapshots. Their hashes, parsed formula caches, exact cell traces, registration date and source IDs are preserved. The workbook remains the existing forecast baseline; its registration predates the fresh actuals/notices. No new forecast is published. Historical source responses and cache identities are saved in historical-source-captures.json; the original .state store is unchanged.

Offline reproduction (network connections are blocked by the runner):
`../.envs/env1.0/python.exe -X utf8 -B -m norway.analysis.maintenance_workflow_run replay --output <new folder>`.
The retained input-capture.json and raw-snapshot.json are reused; original workbook snapshot hashes are rechecked. results.json is authoritative; all CSVs, figures, this review and HTML derive from it. Code hashes and exact checks are in verification.json / manifest.json.

## Real mechanisms

{chr(10).join('- '+text for text in example_text)}

## V10/v11 continuity and explained differences

Pinned v10 full-month compatible substitution remains +0.11652685244922001 mcm/d, three-node MTD timing remains -1.7922277771804063 with its 15-date cutoff. V11's original P90 subset remains +0.8766323770694658. The unchanged v11 calculation is reproduced exactly apart from its creation timestamp. These are regression evidence, not components added to the new waterfall.

On v11's same 15 actual dates and notices, the workbook-reference expanded scenario is {number(result['pinned_workbook_reference_change_mcm_d'],True)} mcm/d. The difference reflects primary Q, explicit rich-group inclusion and the bounded network feed. The fresh 17-date cutoff changes the conditioning window to the actual complete-observation horizon; source notices/capability observations did not change. A historical accuracy or point-in-time forecasting superiority claim is not made, and protected 2026 production outcomes are not fitted/scored.

{markdown_table(['Stream','V11 scope','V11 P90 timing','New workbook timing (same dates)'],tab['comparison'])}

## Limitations and handoff

This is a usable conditional central scenario, not a validated additive national maintenance-loss estimate. Rich/dry factors are assumptions; gas lift, corridor response and exit attribution remain risks. Oseberg's historical reference is older and incomplete under its labelled exception. Expected workbook Q is not verified achievable inlet flow. National actuals' exact gas-day/volume boundary and revised historical vintages remain qualified. These do not silently become zero risk.

The existing six-component waterfall and manual field selection/edit/remove/reset controls are retained. Physical losses are calculated in maintenance_workflow.calculate, never in Streamlit; maintenance_waterfall.workflow_review calls the established forecast engine. maintenance_loading.workflow_context uses the existing read-only snapshot adapter/cache once per context, with explicit refresh/retry and dated fallback. Earlier v11 research evidence remains linked and immutable. No dedicated Maintenance page, workbook write or forecast persistence was added.

Verification evidence records focused numerical tests, the actual captured response, offline replay, v10/v11 continuity, daily/notice/network identities, AppTest interaction checks, charts/assets and protected-file hashes. Final rendered visual acceptance remains with the analyst. Next action: review the qualified outlook in the existing Production page; any Excel revision remains a deliberate analyst action.
"""
    (folder/'review.md').write_text(review,encoding='utf-8')
    chart_data={k:json.loads(f.to_json()) for k,f in charts.items()}
    (folder/'chart-data.json').write_text(json.dumps(chart_data,ensure_ascii=False,indent=2),encoding='utf-8')
    sections=''.join('<section><h2>'+title+'</h2><p>'+description+'</p><div id="'+key+'" class="chart"></div></section>'
        for key,title,description in (
            ('waterfall','From observed production to the remaining adjustment','The workbook forecast stays fixed. Known maintenance changes are relative to MTD conditions; selected field changes reduce the residual.'),
            ('daily','Known losses and additional unknown risk','Known losses include scheduled and already-announced unplanned restrictions. The dashed future allowance is a period average, not predicted events. The vertical line marks the last actual date.'),
            ('drivers','Why production should change from MTD','Positive means less loss over the remaining month; negative means tighter restrictions. Only incremental Nyhamna loss is included.'),
            ('sensitivity','How the rich-gas assumption changes the outlook','All three rich groups share the indicated alpha. This grid is an assumption sensitivity, not a confidence interval. Central alpha=1.00; induced gas-lift effects remain outside it.')))
    metrics=''.join('<div><span>'+label+'</span><strong>'+number(value,signed)+'</strong><small>mcm/d</small></div>'
        for label,value,signed in (('Actual MTD',d['actual_mtd_mcm_d'],False),('Workbook forecast',d['forecast_mcm_d'],False),
            ('Conditional monthly outlook',w['scenario_outlook']['expected_month_end_mcm_d'],False),('Required adjustment',w['remaining_difference_mcm_d'],True)))
    payload=json.dumps(chart_data,ensure_ascii=False).replace('</','<\\/')
    html_text='''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Norwegian production maintenance waterfall</title><style>
body{font:16px Arial,sans-serif;color:#0A1728;background:#F1F4F6;margin:0}main{max-width:1200px;margin:auto;padding:32px 24px}h1{font-size:30px;margin:8px 0}h2{font-size:21px}p,li{line-height:1.5}section,details{background:white;padding:20px 24px;margin:18px 0;border-radius:6px}.kicker{color:#50729F}.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}.metrics div{background:white;padding:18px;border-top:3px solid #AC0B3D}.metrics strong{display:block;font-size:30px;margin:8px 0}.metrics small,.metrics span{display:block}.qualification{border-left:4px solid #A255B3;padding:14px;background:white}.chart{min-height:270px}table{border-collapse:collapse;width:100%;font-size:14px}td,th{padding:8px;text-align:left;border-bottom:1px solid #CDD4DB}th{background:#E4EDF5}a{color:#225b9f}summary{cursor:pointer;font-weight:bold} @media(max-width:700px){main{padding:16px}.metrics{grid-template-columns:repeat(2,1fr)}section{padding:14px}table{display:block;overflow:auto}}
</style><script>'''+get_plotlyjs()+'''</script></head><body><main>
<div class="kicker">Norwegian gas • Production decision support • '''+html.escape(result['month'])+'''</div>
<h1>The maintenance-adjusted monthly outlook</h1><p>Actuals through '''+d['data_as_of']+''' · Notices as of '''+html.escape(result['analysis_as_of'][:16])+''' UTC</p>
<div class="metrics">'''+metrics+'''</div><p class="qualification"><b>Conditional central scenario.</b> Workbook production references, alpha=1 rich-gas groups and incremental processing restrictions share one backend. Export-routing attribution and additional gas-lift response remain separate risks. Excel and the published forecast are unchanged.</p>
<p>MTD production plus <b>'''+number(w['planned_maintenance_effect_mcm_d'],True)+'''</b> known-maintenance change and <b>'''+number(w['extra_unplanned_risk_full_month_change_mcm_d'],True)+'''</b> additional unknown-outage allowance yields the outlook. These are full-month-average effects. No Excel maintenance deduction is applied again.</p>
'''+sections+'''<section><h2>What the calculation covers</h2><p>'''+str(m['coverage']['inventoried_points'])+''' inventoried points; '''+str(len(m['accounting']['streams']))+''' non-overlapping production/processing contributions, with conditional assumptions visible. St Fergus remains a routing scenario. Dornum's zero-unavailability notice is retained as an exit item, not a production outage.</p>
'''+html_table(headers,tab['drivers'])+'''<p>'''+html.escape(' '.join(example_text))+'''</p></section>
<section><h2>Source dates and unknowns</h2><p>'''+html.escape(source_summary)+'''</p><p>Future unknown outages: '''+html.escape(future_method)+'''; existing '''+html.escape(str(conversion.get('assumed_effective_loss_share_pct')))+'''% loss-conversion assumption. The exact remaining horizon is '''+str(d['remaining_days'])+''' days. This allowance covers newly announced historical unplanned families, net of origin-known restrictions.</p><p>Oseberg retains its labelled incomplete historical P90 exception because a complete workbook node group cannot be reconstructed. Rich/dry conversion, induced gas lift and export attribution are not independently validated.</p></section>
<details><summary>Complete point treatments and calculation evidence</summary>'''+html_table(['Point','Method','Monthly selected loss','Reason'],tab['points'])+'''</details>
<p><a href="review.md">Technical review</a> · <a href="results.json">Authoritative results</a> · <a href="verification.json">Verification</a> · <a href="daily-accounting.csv">Daily accounting</a> · <a href="notices.csv">Notice ledger</a> · <a href="../maintenance-backend_20261118-v11/review.md">Preserved v11 evidence</a></p>
</main><script id="chart-data" type="application/json">'''+payload+'''</script><script>
const charts=JSON.parse(document.getElementById('chart-data').textContent);for(const [id,fig] of Object.entries(charts)){Plotly.newPlot(id,fig.data,fig.layout,{responsive:true,displaylogo:false});}
</script></body></html>'''
    (folder/'report.html').write_text(html_text,encoding='utf-8')

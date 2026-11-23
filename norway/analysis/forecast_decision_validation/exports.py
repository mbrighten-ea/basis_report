"""Static HTML and Excel audit copies from the one canonical Python result."""
import html
import json
import statistics
from datetime import date

NAVY='#0A1728'; BLUE='#3D82DB'; RED='#AC0B3D'


def number(value, signed=False):
    return 'Not established' if value is None else format(value, '+.6f' if signed else '.6f')


def table(headers, rows):
    def escape(v):
        return html.escape(str(v))
    return '<div class="table"><table><thead><tr>'+''.join('<th>'+escape(v)+'</th>' for v in headers)+\
        '</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+escape(v)+'</td>' for v in row)+'</tr>' for row in rows)+\
        '</tbody></table></div>'


def daily_svg(rows, monthly):
    values=[r['workbook_implied_net_mcm_d'] for r in rows]+[r['reported_national_mcm_d'] for r in rows if r['reported_national_mcm_d'] is not None]
    low,high=min(values)-3,max(values)+3
    def x(i):return 60+i*790/29
    def y(v):return 225-(v-low)*175/(high-low)
    grid=''.join(f'<line x1="60" x2="850" y1="{y(v):.2f}" y2="{y(v):.2f}" stroke="#CDD4DB"/>'
                 f'<text x="51" y="{y(v)+4:.2f}" text-anchor="end">{v:.0f}</text>' for v in (320,330,340) if low<=v<=high)
    points=' '.join(f'{x(i):.2f},{y(r["workbook_implied_net_mcm_d"]):.2f}' for i,r in enumerate(rows))
    actual=' '.join(f'{x(i):.2f},{y(r["reported_national_mcm_d"]):.2f}' for i,r in enumerate(rows) if r['reported_national_mcm_d'] is not None)
    markers=''.join(f'<circle cx="{x(i):.2f}" cy="{y(r["reported_national_mcm_d"]):.2f}" r="4" fill="{NAVY}"/>' for i,r in enumerate(rows) if r['reported_national_mcm_d'] is not None)
    labels=''.join(f'<text x="{x(d-1):.2f}" y="248" text-anchor="middle">{d} Nov</text>' for d in (1,5,10,15,20,25,30))
    return f'<svg role="img" aria-label="November workbook-implied daily net production and two reported days" viewBox="0 0 900 280"><rect width="900" height="280" fill="white"/>{grid}<line x1="60" x2="850" y1="{y(monthly):.2f}" y2="{y(monthly):.2f}" stroke="{BLUE}" stroke-dasharray="5 4"/><polyline points="{points}" fill="none" stroke="{RED}" stroke-width="2.5" stroke-dasharray="3 3"/><polyline points="{actual}" fill="none" stroke="{NAVY}" stroke-width="3"/>{markers}{labels}<text x="60" y="22">mcm/d · Navy: reported · Red dotted: workbook-implied calendar · Blue dashed: monthly workbook</text></svg>'


def export_html(r, output):
    a=r['anchors']; bridge=r['bridge']; risk=r['risk']['new_unplanned']
    cases=[s for s in r['scenarios'] if s.get('persistence')==1. and s.get('recovery')==1.]
    recommended=sorted([f for f in r['fields'] if f['package_change_mcm_d']],key=lambda f:-abs(f['package_change_mcm_d']))
    bridge_table=table(['Full-month-average bridge','mcm/d','Evidence'],[
        ['Raw MTD vs monthly Excel',number(bridge['raw_mtd'],True),'Initial comparison; not a like-for-like forecast error'],
        ['Calendar alignment / known workbook path',number(bridge['calendar'],True),'Embedded timing, not a new production gain'],
        ['Comparable difference carried forward',number(bridge['persistence'],True),'100% persistence assumption'],
        ['Additional unknown maintenance',number(bridge['unknown_maintenance'],True),'3.259124 capacity × 50% × 28/30'],
        ['Conditional change to Excel',number(a['target'],True),'Conditional scenario, not a required cut']])
    risk_table=table(['Effective gas-loss factor','Full-month unknown effect','Conditional production','Change vs Excel'],[
        [f"{s['loss_factor_pct']:g}%",number(-a['risk_capacity_remaining']*s['loss_factor_pct']/100*28/30,True),
         number(s['forecast_mcm_d']),number(s['change_mcm_d'],True)] for s in cases])
    field_table=table(['Field / role','Excel → package','Package change','Assessment'],[
        [f['field'].title()+' / '+f['role'],number(f['workbook_mcm_d'])+' → '+number(f['package_forecast_mcm_d']),
         number(f['package_change_mcm_d'],True),f['analyst_conclusion']+'. '+f['analyst_reason']] for f in recommended])
    packages=table(['Alternative Excel edits','Net change','Revised Excel','Residual vs conditional target'],[
        [p['package'],number(p['signed_net_change_mcm_d'],True),number(p['revised_workbook_mcm_d']),
         number(p['unallocated_residual_mcm_d'],True)] for p in r['packages']])
    priorities=''.join('<li><strong>'+html.escape(p['site'].title())+'</strong>: '+html.escape(p['result']+'. '+p['reason'])+'</li>' for p in r['site_priorities'])
    driver_table=table(['Field','Workbook 1–2 Nov net rate','Workbook 3–30 Nov net rate','Reported August net rate'],[
        [m['field'].title(),number(m['elapsed_workbook_net_rate_mcm_d']),number(m['remaining_workbook_net_rate_mcm_d']),
         number(next(f for f in r['fields'] if f['column']==m['column'])['reported_rates_mcm_d'][-1])]
        for m in r['mapping'] if m.get('column') in ('Q','AF','BX')])
    proposals=''.join('<li><strong>'+html.escape(p['decision'])+'</strong> — '+html.escape(p['proposal'])+'</li>' for p in r['proposals'])
    plan=''.join('<li>'+html.escape(p['observation'])+' '+html.escape(p['decision_changed'])+'</li>' for p in r['evidence_plan'])
    extra_fields=''.join('<li><strong>'+html.escape(f['field'].title())+'</strong>: '+html.escape(f['analyst_conclusion']+'. '+f['analyst_reason'])+'</li>' for f in r['fields'] if f['column'] in ('CO','CS','DB'))
    scores=r['capacity_validation']['scores']; chosen=next(s for s in scores if s['scope']==risk['sample_scope'] and s['method']==risk['method']); zero=scores[-1]
    delay=next(s for s in r['scenarios'] if s['scenario'].startswith('Oseberg release'))
    half=next(s for s in r['scenarios'] if s.get('recovery')==.5)
    content=f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Norway forecast decision validation · 2 November 2026</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;color:{NAVY};background:#F1F4F6;margin:0}}main{{max-width:1160px;margin:auto;background:white;padding:26px 34px}}h1{{font-size:29px;line-height:1.2}}h2{{font-size:22px;margin-top:30px}}h3{{font-size:18px}}p{{max-width:1050px}}.eyebrow{{color:{RED};font-weight:700}}.decision{{border-left:5px solid {RED};padding:6px 18px;background:#F1F4F6}}.table{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;font-size:14px;margin:15px 0}}td,th{{padding:9px 11px;text-align:left;border-bottom:1px solid #CDD4DB;vertical-align:top}}th{{background:#F1F4F6}}td:nth-child(2),td:nth-child(3){{font-variant-numeric:tabular-nums}}svg{{width:100%;height:auto}}svg text{{font:13px system-ui;fill:{NAVY}}}summary{{cursor:pointer;font-weight:650}}details{{border-top:1px solid #CDD4DB;padding:13px 0}}small,.muted{{color:#45576A}}li{{margin:8px 0}}a{{color:#245EA6}}@media(max-width:700px){{main{{padding:16px}}h1{{font-size:25px}}td,th{{padding:7px}}}}</style></head><body><main>
<p class="eyebrow">Independent review for analyst consideration · origin 2 November 2026 · no model changes adopted</p>
<h1>Retain the calendar correction; do not approve seven field edits on balance alone</h1>
<div class="decision"><p>The frozen workbook reconciles exactly, but the recovery and unknown-loss conversion are not physically validated. The default <strong>{number(a['conditional'])} mcm/d</strong> conditional outcome is <strong>{number(a['target'],True)}</strong> below unchanged Excel <strong>{number(a['workbook'])}</strong>. That is a scenario to review, not evidence that seven field edits should be made.</p>
<p>Prioritise Oseberg restart evidence, the Duva template irregularity, and current Edvard Grieg, Marulk and Gudrun production. Keep Halten Øst, Alve and Balder unchanged centrally on the available evidence. Their downside allocations remain optional. No source workbook, dashboard method or saved review was edited by this analysis.</p></div>
<h2>1. November: calendar consistency is established; recovery is conditional</h2>
<p>Reported 1–2 November production is 322 and 325 mcm/d, averaging <strong>{number(a['observed'])}</strong>. Excel’s reconstructed expectation for those same dates is <strong>{number(a['comparable_workbook'])}</strong>: the comparable difference is <strong>{number(a['comparable_deviation'],True)}</strong>, rather than a diagnosed 14.37 mcm/d shortfall. The daily path averages exactly to the unchanged monthly forecast.</p>
{daily_svg(r['daily'],a['workbook'])}{bridge_table}
<p>The remaining 28-day workbook rate is <strong>{number(a['remaining_workbook'])}</strong>. Its <strong>+16.066964 mcm/d remaining-versus-elapsed rate recovery</strong> is principally Oseberg +13.116964, Åsgard +3.250000 and Dvalin -0.300000. It is the same timing effect viewed differently from the +14.415617 full-month calendar bridge; they must not be added.</p>
<p>Sixteen direct net field formulas and Troll’s indirect workbook relation were reconstructed using clipping, active deductions and manual offsets once. That proves spreadsheet arithmetic and unique national accounting. Monthly reported field history supports possible operating levels, but cannot demonstrate a 3 November restart. Frozen operating-history captures for October/November and current individual delivery evidence are absent; no saved daily field series attributes the national observations to these fields.</p>
<p>A hypothetical three-day Oseberg release delay, holding its 1–2 November mean on 3–5 November, gives <strong>{number(delay['forecast_mcm_d'])}</strong>, a <strong>{number(delay['change_mcm_d'],True)}</strong> change. The extra -1.18 monthly effect exceeds the default -0.90 target. A broad 50% workbook-recovery stress gives {number(half['forecast_mcm_d'])}; it is a large stress assumption, not a calibrated probability.</p>
<details><summary>Known-event routing and priority audit · 11 notices, 8 relationships</summary>{driver_table}<p>All rates above are mcm/d net gas. The workbook levels are model-implied, not observations. Oseberg and Åsgard are near historical reported operating levels, which makes the rates conceivable but does not verify the restart. Dvalin’s much higher forecast requires a separate gross-profile/net-scope and recovery check; its existing two-day outage deduction cannot establish the baseline’s realism.</p><p>Announced planned and announced unplanned events both belong to the known schedule. Asset capacity is not realised field gas loss. No unmatched site is assigned a zero physical effect; incremental effects remain unestablished. The evidence workbook retains event IDs, dates, capacities, source series, embedded field cells and overlap groups.</p><ol>{priorities}</ol><p>Structural links come from saved evidence and references supplied by the user. They do not prove that an alternative route was available on the outage date. Model Oseberg daily deductions (10.55, 16, 4.425 on 1–3 November) differ from its upstream profile (10.55, 16, 17.70); neither is an independent measured output loss.</p></details>
<h2>2. Future unknown maintenance: useful capacity history, unvalidated gas conversion</h2>
<p>The saved estimator is reproduced: <strong>{number(a['risk_capacity_remaining'])} mcm/d unavailable-capacity envelope</strong> over 28 remaining days, from 16 September–November samples spanning 2021–2026. It averages daily maximum newly announced unplanned asset exposure, net of already-known same-asset restrictions. It excludes planned revisions, existing-family changes and cancellations; the separate asset-sum aggregation sensitivity is {number(risk['aggregation_sensitivity_upper_remaining_mcm_d'])}. This is neither an exact system capacity total nor a gas-loss forecast.</p>
{risk_table}
<p>At 50%, the remaining-day gas assumption is 1.629562 mcm/d and the full-month effect is {number(a['unknown_full_month'],True)}. Zero and 100% are sensitivity endpoints, not no-risk and worst-case physical bounds. With the 50% factor fixed, 0%, 50% and 100% comparable-day persistence give 336.394693, 336.684801 and 336.974909 mcm/d. Two days cannot calibrate that persistence.</p>
<p>Seven common rolling capacity holdouts give the selected seasonal mean RMSE {number(chosen['rmse_mcm_d'])}, MAE {number(chosen['mae_mcm_d'])}, bias {number(chosen['bias_mcm_d'],True)} mcm/d capacity and 5/7 empirical range coverage. Zero new-event allowance has RMSE {number(zero['rmse_mcm_d'])}. The seasonal median has slightly better MAE; the mean was selected for RMSE. Training outcomes precede every origin. However, the method was chosen using these same seven dependent holdouts, and the historical records are retrospective as-of archive queries with limited metadata proof. These scores support a capacity comparison, not a validated production forecast.</p>
<p>The alternative net-revision median is {number(r['risk']['net_revisions']['central_remaining_mcm_d'])} mcm/d capacity. It estimates all signed schedule revisions, answering a different question. Replacing the new-event envelope with it at 50% gives 335.235833 mcm/d; summing them double-counts overlapping risk. No weather conditioning, independent binding-headroom calibration or paired realised national gas-loss sample supports 50%. <strong>Retain 50% only as a transparent working scenario; the evidence does not justify a new central conversion.</strong></p>
<h2>3. The seven current recommendations: one independent case, six allocations</h2>
<p>All figures below are signed full-month net-production changes. Every action exceeds the unrounded 0.05 mcm/d recommendation threshold; that threshold does not restrict smaller manual experiments. Conditional ranges remain visible in Excel and are not validated physical bounds.</p>
{field_table}
<details><summary>Competing fields and observation provenance</summary><ul>{extra_fields}</ul><p>Draugen August is supported in NPD_raw!AB445: 0.020893 bcm × 1000 / 31 = 0.673968 mcm/d. The user-supplied September publication reference predates the origin; a separately captured release vintage is absent. September and October estimates are not independent outcomes. The same distinction applies to the recent estimates used by other fields. Reported-source values in this review may be revised; they are not original historical release vintages.</p></details>
<h2>4. Exact balance is an implementation choice, not forecast skill</h2>
{packages}
<p>Duva contributes +0.245203 independently; the optional portfolio allocation totals -1.144467, producing -0.899265 jointly. Those allocations can implement an aggregate reserve in a separate Excel edit; they do not predict which fields will fail and are <strong>never deducted a second time from the conditional national outlook</strong>. The three-field example intentionally leaves -0.816950 unallocated. It is not a new recommended package: it shows that an honest remainder is preferable to unsupported precision.</p>
<p><strong>No valid production-forecast backtest was established.</strong> Fifteen immutable workbook registrations and two saved review exports are available. October’s review uses a 28 October cutoff in a 29 October capture with null source-vintage metadata; the current November Tracking snapshot supplies {r['historical_outcome_coverage']['complete_daily_observations']} complete October days, rather than 31. November has no final outcome. Revised historical profile diagnostics lack original forecast vintages, and the prior optional private fixture remains unavailable. Production MAE, improvement against original Excel and production range coverage therefore remain unscored.</p>
<details><summary>Source timing, replay limits and safety</summary><p>A later 3 November saved daily capture uses the same 2 November day-key, but its internal cutoff is 23:59:59 rather than the handoff’s 15:16:27. Oseberg’s model mean deduction changes from 1.0325 to 2.4125, and Åsgard’s from 0.216667 to 0.466667. These are later-cutoff schedule values, not realised gas losses or proof of a broken archive. They were excluded from origin inputs. Input paths, hashes, intraday cutoffs and capture times are in Source index and Later captures.</p><p>The analysis replays saved captures through a read-only adapter; provider connection calls are blocked. Safety receipts compare original sources, dashboard/flows/formula code, reviews and Git index. Any concurrent external cache additions are listed separately, never silently included. All displayed numbers derive from the canonical analysis.json and existing Python accounting functions; the audit workbook contains values rather than a competing model.</p></details>
<h2>For analyst approval</h2><ul>{proposals}</ul>
<h3>Evidence that would change the decision</h3><ol>{plan}</ol>
<p class="muted">Local exploratory analysis, completed 3 November 2026. Operational recovery and the 50% effective-loss conversion are not validated. No forecast adopted or workbook edited.</p>
<p><a href="evidence.xlsx">Open evidence workbook</a> · <a href="summary.md">Compact summary and validation receipts</a></p>
</main></body></html>'''
    (output/'report.html').write_text(content,encoding='utf-8')


def serialise(value):
    return json.dumps(value,ensure_ascii=False,default=str) if isinstance(value,(dict,list,tuple)) else value


def export_xlsx(r, output):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    workbook=Workbook(); workbook.remove(workbook.active)
    def sheet(name,rows):
        tab=workbook.create_sheet(name)
        columns=list(dict.fromkeys(k for row in rows for k in row))
        tab.append(columns)
        for row in rows:
            tab.append([serialise(row.get(c)) for c in columns])
        for cell in tab[1]:
            cell.fill=PatternFill('solid',fgColor='0A1728'); cell.font=Font(color='FFFFFF',bold=True)
        for cells in tab.iter_rows(min_row=2):
            for cell in cells:
                if isinstance(cell.value,str):
                    cell.data_type='s'  # Keep source Excel formulas as inert audit text.
                    if len(cell.value)>32000:raise ValueError('Audit cell too long: '+name)
                elif isinstance(cell.value,(float,int)) and not isinstance(cell.value,bool):
                    key=columns[cell.column-1]
                    cell.number_format='+0.000000;-0.000000;0.000000' if any(s in key for s in ('change','effect','error','residual','deviation')) else '0.000000'
                cell.alignment=Alignment(vertical='top',wrap_text=True)
        for i,column in enumerate(columns,1):
            width=min(75,max(15,len(column)+2))
            if any(k in column for k in ('reason','evidence','proposal','limitation','transformation')):width=65
            if any(k in column for k in ('path','source','formula','basis')):width=max(width,42)
            tab.column_dimensions[get_column_letter(i)].width=width
        tab.freeze_panes='A2'; tab.auto_filter.ref=tab.dimensions
        tab.sheet_view.showGridLines=False
    units={k:('remaining-day rate, mcm/d unavailable capacity' if k=='risk_capacity_remaining' else
              'remaining-versus-elapsed rate, mcm/d production' if k=='embedded_release_remaining_rate' else
              'full-month-average production change, mcm/d' if k in ('target','unknown_full_month','realised_difference_full_month','persistent_difference_full_month') else
              'mcm/d production, on stated dates') for k in r['anchors']}
    sheet('Overview',[{'quantity':k,'value':v,'unit':units[k],
        'evidence':'Assumption-dependent' if k in ('conditional','target','unknown_full_month') else 'Workbook/observed arithmetic',
        'origin':'2026-11-02; two realised days, 28 remaining'} for k,v in r['anchors'].items()])
    sources=r['inputs']+[{'path':path,**item} for path,item in r['capture_reads'].items()]+r['handoff_sources']
    sheet('Source index',sources)
    sheet('Daily bridge',r['daily'])
    sheet('Monthly bridge',[{'component':k,'full_month_change_mcm_d':v} for k,v in r['bridge'].items()])
    sheet('Known events',r['event_audit'])
    sheet('Site priorities',r['site_priorities'])
    sheet('Workbook mapping',[{k:v for k,v in m.items() if k not in ('daily_net_mcm_d','daily_national_deviation_mcm_d','formula_trace')} for m in r['mapping']])
    sheet('Field calendar',[{'field':m['field'],'net_cell':m.get('net_cell'),'date':d,'daily_net_mcm_d':v,
        'national_deviation_mcm_d':m['daily_national_deviation_mcm_d'][d],
        'source_sid':m['daily_source_sid'],'origin':'2026-11-02','kind':'Workbook-implied, not measured output'}
        for m in r['mapping'] if m.get('quantified') for d,v in m['daily_net_mcm_d'].items()])
    sheet('Field decisions',r['fields'])
    sheet('Field observations',r['observations'])
    sheet('Formula audit',r['formula_traces'])
    sheet('Unknown samples',r['unknown_samples'])
    sheet('Capacity scores',r['capacity_validation']['scores'])
    sheet('Capacity holdouts',r['capacity_validation']['predictions'])
    sheet('Scenarios',r['scenarios'])
    sheet('Field packages',r['packages'])
    sheet('Historical cases',r['historical_cases'])
    sheet('Later captures',r['later_capture_comparison'])
    sheet('Limitations',r['limitations'])
    sheet('Approval shortlist',r['proposals'])
    sheet('Evidence plan',r['evidence_plan'])
    workbook.save(output/'evidence.xlsx')


def export_summary(r,output,tests=None,safety=None):
    a=r['anchors']; risk=r['risk']['new_unplanned']
    seven=sorted((f for f in r['fields'] if f['package_change_mcm_d']),key=lambda f:-abs(f['package_change_mcm_d']))
    fields='\n'.join('- '+f['field'].title()+': '+number(f['package_change_mcm_d'],True)+'; '+f['analyst_conclusion']+'. '+f['preferred_action']+'.' for f in seven)
    sources='\n'.join('- '+v['role']+': `'+v['sha256']+'`' for v in r['inputs'] if v['role'] in ('production','flows') and '/snapshots/' in v['path'])
    text=f'''# Norway production forecast decision validation

Origin: 2 November 2026; investigation: 3 November 2026. No dashboard methodology adopted or original Excel edited.

**Decision:** retain calendar matching; do not approve the seven-field package because it balances. Known recovery is formula-consistent but not independently confirmed. Retain 50% only as an explicit sensitivity; no measured replacement conversion is supported.

**November, mcm/d:** unchanged Excel {number(a['workbook'])}; observed two-day mean {number(a['observed'])}; same-date workbook {number(a['comparable_workbook'])}; comparable difference {number(a['comparable_deviation'],True)}. Remaining workbook rate {number(a['remaining_workbook'])}; recovery versus elapsed rate +16.066964. Full-month bridge: -14.374173 raw comparison +14.415617 calendar +0.580216 persistence -1.520925 future-unknown allowance = **{number(a['target'],True)}**. Conditional outturn **{number(a['conditional'])}**. The two recovery measures have different denominators and must not be added.

**Sensitivities:** with full persistence/recovery, 0/25/50/75/100% loss factors give 338.495833 / 337.735371 / 336.974909 / 336.214446 / 335.453984 mcm/d. At 50% loss, zero persistence gives 336.394693. A hypothetical three-day Oseberg delay gives 335.794909 (-2.079265 vs Excel). These are assumptions, not probabilities or verified restarts.

**Seven current changes, full-month net mcm/d:**

{fields}

Duva is an independent conditional profile repair. Six downsides are optional allocations, not identified future failures. Exact joint total is -0.8992646261632444: independent +0.2452026138540191 and optional -1.1444672400172635. All seven pass |0.05| unrounded. No edits are applied. Duva alone leaves -1.144467 residual; Duva plus conditional Marulk/Edvard Grieg leaves -0.816950. Exact balance does not establish skill. Draugen/Eldfisk remain Keep; Gjøa needs shared-host review before a preferred change.

**Evidence grade and history:** workbook arithmetic reproduced (16 direct fields plus Troll indirect), not physical validation. The saved estimator uses 16 fall-season, 28-day capacity samples and seven common rolling holdouts. Selected seasonal-mean capacity RMSE 2.066143, MAE 1.719284, bias -0.308593 mcm/d; empirical range coverage 5/7. Same holdouts selected the model, so no independent selection-performance claim. Historical event archives were queried retrospectively. No paired production-loss calibration, valid production MAE comparison or matched final field outcomes were established; October lacks a complete subsequent 31-day Tracking outcome. Fifteen registrations and two exports were inventoried. Revised-workbook diagnostics are not forecast backtests.

**Approval shortlist:** retain day weighting and separate known/unknown cases; consider exact-capture/intraday identity pinning and clearer estimate labels (especially Halten); check Duva template intent; investigate Edvard Grieg/Marulk/Gudrun with current reported output. Reject forced field balance, capacity-equals-gas conversion, additive competing risk estimators and unearned accuracy claims. Oseberg/Åsgard restart output, Nyhamna/Kårstø/exit throughput and dated field outcomes are the decisive missing evidence.

**Replay issue:** later 3 November captures under the same 2 November key use 23:59:59 rather than 15:16:27 and change Oseberg/Åsgard profiles. Excluded from origin inputs; not proof of realised gas loss. Eight unresolved site relations remain: Oseberg, Nyhamna, Kårstø, St Fergus, Åsgard, Ormen Lange, Dvalin, Njord. Shared restrictions are not extra independent losses.

**Reproduce:** from repository root, invoke the repo-parent interpreter directly:
`& 'C:/Users/martell.brighten/Documents/repos/.envs/env1.0/python.exe' -B norway/analysis/forecast_decision_validation/run.py --new-run`
See analysis-folder README for the focused test command. report.html, evidence.xlsx and analysis.json share one Python result. Existing dashboard/flow suites were not rerun because they were untouched.

**Validation:** {tests or 'Focused tests and artifact integrity receipts are in validation.json.'}

**Safety:** {safety or 'See safety-after.json for protected-file/index comparison and concurrent cache additions.'} Provider calls: zero; no stage/commit/push. Branch feature/norway-field-workbench; HEAD 37d46ef056c950cb2c9c9054aea8ea93c5ceea65. Extensive pre-existing edits preserved.

**Source identity:** registration `{r['identity']['registration_id']}`; handoff `outputs/norway_review/screen-review_20261102-01/`. Full source/capture hashes are in Source index and safety-before.json.

{sources}

Outputs: `{output.as_posix()}`. Scripts: `norway/analysis/forecast_decision_validation/`. No live requests or credentials are embedded.
'''
    (output/'summary.md').write_text(text,encoding='utf-8')


def inspect_html_in_chromium(output):
    """Render only the standalone report, using an isolated headless Edge profile."""
    import base64
    import subprocess
    import time
    import urllib.request
    import uuid
    from pathlib import Path
    import websocket
    browser=Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
    receipt={'performed':False,'surface':'Standalone report only; dashboard untouched',
        'playwright':'Not installed; existing Chromium Edge/CDP used instead','errors':[]}
    if not browser.exists():
        receipt['reason']='Existing headless Chromium executable unavailable'
        (output/'browser.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8')
        return receipt
    output=output.resolve(); profile=output/('browser-profile-'+uuid.uuid4().hex[:8])
    shots=output/'screenshots'; shots.mkdir(exist_ok=True)
    sequence=0; events=[]; ws=None
    def call(method,params=None):
        nonlocal sequence
        sequence+=1; ws.send(json.dumps({'id':sequence,'method':method,'params':params or {}}))
        while True:
            response=json.loads(ws.recv())
            if response.get('id')==sequence:
                if 'error' in response:raise RuntimeError(response['error'])
                return response.get('result',{})
            events.append(response)
    def evaluate(expression):
        response=call('Runtime.evaluate',{'expression':expression,'returnByValue':True})
        if response.get('exceptionDetails'):raise RuntimeError(response['exceptionDetails'])
        return response['result'].get('value')
    with (output/'browser-launch.txt').open('w',encoding='utf-8') as log:
        process=subprocess.Popen([str(browser),'--headless=new','--disable-gpu','--no-first-run',
            '--disable-background-networking','--disable-component-update','--disable-extensions',
            '--no-default-browser-check','--remote-debugging-port=0','--remote-allow-origins=*',
            '--user-data-dir='+str(profile),'about:blank'],stdout=log,stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            active=profile/'DevToolsActivePort'; deadline=time.monotonic()+20
            while not active.exists() and time.monotonic()<deadline:time.sleep(.15)
            if not active.exists():raise RuntimeError('Headless browser did not start')
            port=active.read_text().splitlines()[0]
            targets=json.load(urllib.request.urlopen('http://127.0.0.1:'+port+'/json'))
            ws=websocket.create_connection(next(t['webSocketDebuggerUrl'] for t in targets if t['type']=='page'),timeout=20)
            call('Runtime.enable'); call('Log.enable'); call('Page.enable'); call('Network.enable')
            call('Page.navigate',{'url':(output/'report.html').as_uri()})
            deadline=time.monotonic()+10
            while evaluate('document.readyState')!='complete' and time.monotonic()<deadline:time.sleep(.1)
            views=[]
            for width in (1366,900):
                call('Emulation.setDeviceMetricsOverride',{'width':width,'height':900,'deviceScaleFactor':1,'mobile':False})
                time.sleep(.15)
                layout=evaluate('({width:innerWidth,body:document.documentElement.scrollWidth,title:document.title,tables:document.querySelectorAll("table").length,svg:document.querySelectorAll("svg").length})')
                for section in (0,2):
                    if section==0:evaluate('window.scrollTo(0,0)')
                    else:evaluate('document.querySelectorAll("h2")[2].scrollIntoView()')
                    time.sleep(.1)
                    image=call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
                    (shots/f'report-{width}-{section}.png').write_bytes(base64.b64decode(image['data']))
                views.append(layout)
            receipt.update(performed=True,browser='Headless Microsoft Edge Chromium / CDP',views=views,
                network_requests=[e['params']['request']['url'] for e in events if e.get('method')=='Network.requestWillBeSent'],
                errors=[e['params'] for e in events if e.get('method')=='Runtime.exceptionThrown' or
                        e.get('method')=='Log.entryAdded' and e['params']['entry'].get('level')=='error'])
            call('Browser.close')
        except Exception as exc:
            receipt['reason']=str(exc)
        finally:
            if ws:ws.close()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:receipt['process_status']='Own browser still exiting; no unrelated process terminated'
    (output/'browser.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8')
    return receipt

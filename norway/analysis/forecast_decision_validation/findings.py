"""Bounded evidence assessment and auditable summaries of the reproduced result."""
import csv
import json
import statistics
from pathlib import Path


# Conclusions are analyst judgements about saved evidence, not new model rules.
FIELD_JUDGEMENTS = {
    'FU': ('Conditional', 'Consider +0.245203 after checking the template',
           'The November age factor dips between adjacent factors. Repairing that core while retaining +2.5 once gives 3.009552; July/August reported rates were about 3.25–3.29. This supports investigation, not a confirmed November uplift.',
           'Template author intent, scope-matched current Duva output and Gjøa headroom.'),
    'GK': ('Keep', '0; do not infer a plateau from October',
           'The 7.003021 October reference is a formula estimate with +5 manual input; November uses +4. Reported June–August output was 8.82–9.13, above both forecasts. The -0.345648 allocation is feasible bookkeeping, with weak independent support.',
           'Reported September/October and current Åsgard B throughput; reason for the manual offset change.'),
    'CF': ('Keep', '0; optional reserve only',
           'Workbook 3.120662 is close to reported June–August 3.15–3.23. The -0.314171 comes from revised-workbook deviations, not an identified outage. September/October low values are model estimates.',
           'Current reported Alve output and dated host restriction with net field allocation.'),
    'CQ': ('Consider change', 'Conditional downside; size not established',
           'Workbook 0.764431 materially exceeds reported June–August 0.351, 0.329 and 0.049. The optional -0.158359 is modest against that discrepancy, but August may be an interruption and November may already assume recovery. No verified November output is saved.',
           'Dated cause of August weakness, restart status and post-restart net gas.'),
    'DQ': ('Consider change', 'Conditional downside; size not established',
           'Reported June–August declines from 0.376 to 0.235, below workbook 0.814999 and package 0.645841. The -0.169158 is a plausible review scenario; the annual recurrence/recovery and September/October estimates do not establish a measured rebound.',
           'Current reported Marulk and shared-host production; maintenance versus underlying decline attribution.'),
    'DF': ('Consider change', 'Conditional downside; size not established',
           'Workbook 1.780116 exceeds reported June–August 0.856–1.373. The -0.073978 is small relative to this mismatch, but historical seasonal reference and possible recovery must be checked. A precise P20/P80 allocation is not a field forecast.',
           'Dated November programme and recent reported Gudrun net gas, with interruption/restart reconciliation.'),
    'CI': ('Keep', '0; optional reserve only',
           'Workbook 0.500000 sits within recent reported 0.120–0.624 and below August 0.593. One weak July does not justify -0.083154 centrally. September/October 0.5 values are analyst estimates.',
           'Current net saleable gas and explanation of July interruption/recovery.'),
    'CO': ('Keep', '0; retain two-sided exploration',
           'Workbook 0.738581 lies among reported June–August 0.674–0.902. August 0.020893 bcm / 31 days is reported-source data; September 0.657985 and October 0.904685 are estimates. The current conditional upside endpoint is exploratory, not verified capability.',
           'Reported September/October, original release timestamp and independent restart/capability evidence.'),
    'CS': ('Keep', '0; no superior reserve evidence',
           'Workbook 1.061440 is close to reported August 1.073355. The larger downside alternative borrows a lower recent month; replacing selected fields with it would change bookkeeping without stronger evidence.',
           'Current Eldfisk output and dated operational reason for a sustained change.'),
    'DB': ('Conditional', 'Investigate; no preferred numerical change',
           'Workbook 3.857139 exceeds June–August 3.007–3.595, but a larger downside intersects Duva’s shared Gjøa processing. Unquantified common headroom prevents treating these as independent physical opportunities.',
           'Gjøa and Duva contemporaneous net production, host throughput and common operating limits.'),
    'Q': ('Conditional', 'Retain workbook recovery as a conditional path',
          'The largest calendar release is formula-backed. Three Oseberg notices overlap; model and upstream profiles differ. No saved daily field output verifies the restart date or +13.116964 remaining-rate change.',
          '3–5 November field/host output, event-family revisions and OGT flow/route constraints.'),
    'AF': ('Conditional', 'Retain workbook recovery as a conditional path',
           'The embedded field deduction ends on 2 November and implies +3.25 remaining-rate recovery. Announced end timing is not realised production; Kårstø and Halten share infrastructure.',
           'Åsgard B field/feed output and Kårstø binding throughput on 3–4 November.'),
    'BX': ('Conditional', 'No new deduction for the same event',
           'The 24–25 November deduction is embedded and lowers remaining-versus-elapsed rate by 0.30. The 7.891796 remaining net rate also exceeds reported August 4.897516, so the underlying gross recurrence and net scope need review separately from this outage.',
           'Matched field/host throughput, gross-profile/net-scope justification and production response to event 2026-170.')}

SITE_JUDGEMENTS = {
    'OSEBERG': (1, 'Plausible bounded scenario; physical timing unresolved',
        'Use one mapped net field release, not three overlapping event deductions. Three-day delay stress changes the monthly result by -1.18.',
        'Field / host → OGT corridor; structural link supplied, dated available route not verified.'),
    'NYHAMNA': (2, 'Overlap; no independent incremental loss established',
        'Shared plant restriction overlaps Ormen Lange and Polarled feeds. No feed split or binding throughput. Do not add 19.8 asset capacity to the embedded field deduction.',
        'Shared processing for Ormen Lange / Polarled; user-supplied structural reference only.'),
    'KARSTO': (3, 'Genuinely unresolved incremental gas effect',
        '3–4 November restriction may bind Åsgard/Halten flows. No contemporaneous throughput or verified diversion. Keep an explicit analyst scenario, not 50% known capacity.',
        'Åsgard Transport → Kårstø shared processing; dated field allocation unverified.'),
    'STFERGUS': (4, 'Overlap; upstream allocation unresolved',
        'Two 4–5 November terminal records overlap. Receiving capacity is not Norwegian production; upstream split, linepack and alternative exits are unverified.',
        'Receiving / exit terminal, not a unique upstream field.'),
    'ASGARD': (5, 'Model-implied release; realised impact unresolved',
        'Deduction through 2 November is embedded. Avoid adding the same host/processing restriction again. No daily field observation verifies release magnitude.',
        'Field / Åsgard B → Åsgard Transport → Kårstø; structural links only.'),
    'ORMENLANGE': (6, 'Embedded overlap; no independent incremental loss',
        'Six mcm/d workbook deduction all November; no calendar release. Nyhamna and the upstream model path are not extra independent cuts.',
        'Field → Nyhamna shared processing; dated physical share/headroom missing.'),
    'DVALIN': (7, 'Embedded field change; host attribution unresolved',
        '24–25 November deduction already contributes -0.30 remaining-rate change. Technical capacity is not the field gas deduction.',
        'Field / host / export path not reconciled by the saved observations.'),
    'NJORD': (8, 'Elapsed event; no independently quantified future release',
        '1–2 November lies in actual national production. No direct mapped Njord deduction or daily field output. Do not subtract elapsed loss again or assume a new release.',
        'Field / shared host and route unresolved in saved inputs.')}


def normalise_site(value):
    import unicodedata
    value = value.upper().replace('Ø', 'O').replace('.', '').replace('Å', 'A')
    return ''.join(c for c in unicodedata.normalize('NFKD', value) if c.isalnum())


def complete_results(result, root, handoff, state, sha256):
    r = result
    flows_parse=next(v['path'] for v in r['inputs'] if v['role']=='flows parsed OOXML')
    parsed=json.loads((root/flows_parse).read_text(encoding='utf-8'))
    for row in r['daily']:
        matching=[a[1:] for a,item in parsed['sheets']['Tracking'].items()
            if a.startswith('B') and a[1:].isdigit() and isinstance(item['value'],str)
            and item['value'][:10]==row['date']]
        row['source_cells']=('|'.join('Tracking!'+col+n for n in matching for col in 'DEFGHIJK')
            if row['reported_national_mcm_d'] is not None else 'Production mcm_d!HN466 plus unique mapped daily field deviations')
    from norway import review
    october=review.daily_observations(parsed,'2026-10','2026-10-31')
    r['historical_outcome_coverage']={'month':'2026-10','complete_daily_observations':len(october),
        'dates':[p['date'] for p in october],'required_days':31,'source':flows_parse,
        'scope':'Same reconstructed Tracking raw route groups; no missing-day zero fill'}
    del parsed
    for field in r['fields']:
        decision, preferred, reason, needed = FIELD_JUDGEMENTS[field['column']]
        field.update(analyst_conclusion=decision, preferred_action=preferred,
                     analyst_reason=reason, decisive_missing_evidence=needed)
    for mapped in r['mapping']:
        if not mapped.get('quantified'):continue
        points=mapped['daily_net_mcm_d']
        mapped['elapsed_workbook_net_rate_mcm_d']=statistics.mean(v for d,v in points.items() if d<='2026-11-02')
        mapped['remaining_workbook_net_rate_mcm_d']=statistics.mean(v for d,v in points.items() if d>'2026-11-02')
    old_network = {}
    with (handoff/'event-network-mapping.csv').open(encoding='utf-8-sig',newline='') as stream:
        old_network = {v['event_id']:v for v in csv.DictReader(stream)}
    mapping_by_col = {v.get('column'):v for v in r['mapping']}
    current_events=[]
    for event in r['events']['data']['events']:
        prior = old_network[event['event_id']]
        site = normalise_site(event['asset'])
        priority, outcome, reason, network = SITE_JUDGEMENTS[site]
        col = (prior.get('net_cell') or '').split('!')[-1].removesuffix('466') or None
        mapped = mapping_by_col.get(col,{})
        future = [v for d,v in event['daily_unavailable_mcm_d'].items() if d>'2026-11-02']
        current_events.append({**event,'capacity_unit':'mcm/d asset unavailability, not net field gas',
            'capture_timestamp':r['events']['retrieved_at'], 'available_at_handoff':event['publication_at'][:10]<='2026-11-02',
            'priority':priority, 'network_link':network, 'link_evidence_grade':prior['evidence_status'],
            'workbook_net_cell':mapped.get('net_cell'), 'workbook_deduction_cell':mapped.get('deduction_cell'),
            'embedded_monthly_model_deduction_mcm_d':mapped.get('effective_deduction_mcm_d'),
            'mapped_release_remaining_rate_mcm_d':mapped.get('remaining_less_elapsed_net_rate_mcm_d'),
            'future_asset_exposure_mcm':sum(future),
            'incremental_physical_loss_mcm_d':None, 'physical_evidence':'No verified scope-matched daily field/throughput response in frozen inputs',
            'bounded_conclusion':outcome,'decision_reason':reason,
            'network_source':'Prior local network audit; public structural references supplied by user, not fetched',
            'calculation_source':mapped.get('daily_source_sid'),
            'overlap_group':site})
    r['event_audit']=sorted(current_events,key=lambda e:(e['priority'],e['event_id']))
    r['site_priorities']=[{'site':site,'priority':v[0],'result':v[1],'reason':v[2],'network':v[3],
        'incremental_physical_effect_mcm_d':None} for site,v in sorted(SITE_JUDGEMENTS.items(),key=lambda v:v[1][0])]
    risk=r['risk']['new_unplanned']; validation=risk['backtest']
    predictions=[p for p in validation['predictions'] if p['scope']==risk['sample_scope'] and p['method']==risk['method']]
    errors=[-p['realised_remaining_mcm_d'] for p in predictions]
    r['capacity_validation']={'sample_count':risk['sample_count'],'common_holdout_count':len(predictions),
        'selected_method':risk['sample_scope']+' '+risk['method'],
        'scores':validation['scores']+[{'scope':'No new-event allowance','method':'Zero baseline',
            'holdout_count':len(errors),'mae_mcm_d':statistics.mean(abs(e) for e in errors),
            'rmse_mcm_d':statistics.mean(e*e for e in errors)**.5, 'bias_mcm_d':statistics.mean(errors)}],
        'predictions':validation['predictions'],
        'all_training_outcomes_precede_origin':all(p['latest_training_outcome']<p['review_cutoff'] for p in validation['predictions']),
        'grade':'Retrospectively queried archived as-of CAPACITY test; conditional on archive completeness/semantics',
        'limitation':'Seven dependent holdouts; model choice scored on these same holdouts, so selection performance is optimistic. No independent production-loss score, weather conditioning or gas conversion calibration.'}
    r['unknown_samples']=[{k:s.get(k) for k in ('month','review_date','origin_cutoff','outcome_cutoff','remaining_days',
        'complete','new_unplanned_remaining_mcm_d','new_unplanned_upper_remaining_mcm_d',
        'remaining_days_rate_revision_mcm_d','elapsed_days_revision_mcm_d_equivalent','source_sid','retrieved_at','event_family_inventory')}
        | {'new_event_count':s['classification']['new_event_count'],
           'exposed_days':s['classification']['exposed_days'],
           'unclassified_revisions':s['classification']['unclassified_event_revisions'],
           'definition':'Daily maximum new-asset exposure net of same-asset known envelope; not a summed national gas loss'}
        for s in risk['samples']]
    # Inspect later captures only as separately dated evidence of replay identity
    # drift, not as a predictor available at the earlier handoff.
    later=[]
    for relative, used in r['capture_reads'].items():
        if used['identity'].get('kind')!='daily' or used['identity'].get('month')!='2026-11':continue
        old=json.loads((root/relative).read_text(encoding='utf-8'))
        newer=[p for p in (root/relative).parent.glob('*.json') if p.name>(root/relative).name]
        for path in sorted(newer):
            fresh=json.loads(path.read_text(encoding='utf-8'))
            for sid,item in fresh['data']['records'].items():
                if not item['sid'].endswith(('NO_maintenance_Oseberg','NO_maintenance_Asgard')):continue
                previous=old['data']['records'][sid]
                later.append({'series':item['sid'],'origin_capture':old['retrieved_at'],
                    'origin_internal_cutoff':previous['vintage_cutoff'],
                    'later_capture':fresh['retrieved_at'],'later_internal_cutoff':item['vintage_cutoff'],
                    'original_mean_model_deduction_mcm_d':statistics.mean(previous['points'].values()),
                    'later_mean_model_deduction_mcm_d':statistics.mean(item['points'].values()),
                    'later_source_path':path.relative_to(root).as_posix(),'later_sha256':sha256(path),
                    'status':'Outcome-side schedule revision only; same day cache key, different intraday cutoff. Not proof of realised gas loss or broken provider archive.'})
    r['later_capture_comparison']=later
    r['historical_cases'].append({'case':'October completed national outcome check','grade':'Not scoreable',
        'reason':f"Current November flows snapshot has {len(october)} complete October daily observations, not 31. No final field outcomes matched to original vintages."})
    r['limitations']=[
        {'issue':'Known recovery','finding':'Sixteen direct field formulas plus one active indirect relation reconcile arithmetic. No saved daily field observations independently verify Oseberg/Åsgard restart magnitude or timing.'},
        {'issue':'Network attribution','finding':'Eight routing/throughput relationships unresolved. Known asset capacity cannot be converted wholesale into net gas loss; overlapping fields, hosts and exits are not independent.'},
        {'issue':'Unknown loss conversion','finding':'50% is a provisional heuristic. Zero usable paired aggregate production observations and unverified binding headroom prevent a measured coefficient.'},
        {'issue':'Historical capacity sample','finding':'16 fall-season, 28-day-horizon samples; seven common rolling holdouts. Archived metadata semantics were empirically probed, not exhaustively proven. Final outcome revisions are labels only, never origin features.'},
        {'issue':'Field range quality','finding':'Reported monthly gas is revised workbook source data; original publication vintages are generally absent. P20/P80 diagnostics are not calibrated forecast ranges or physical limits.'},
        {'issue':'Production accuracy','finding':'No admissible matched original forecast / final net-production outcome test was established. No production MAE improvement, range coverage or 50% calibration is claimed.'},
        {'issue':'Later same-key captures','finding':'A 3 November capture for the same 2 November key uses a later intraday cutoff and revised profiles. Freeze source file identity and capture timestamp as well as review date.'},
        {'issue':'Portfolio arithmetic','finding':'An independent upward correction plus chosen downside allocations can match a national reserve. Exact balance gives no evidence about which field will fail. No recommendations applied.'}]
    r['proposals']=[
        {'decision':'Retain','proposal':'Calendar-matched workbook path and distinct future-unknown reserve; exact joint field simulator and manual analyst choice.',
         'support':'Reproduced formulas, units, day weighting and no-double-count identity.'},
        {'decision':'Revise for approval','proposal':'Label Halten October reference as an estimate; prevent estimated operating plateaus from appearing as independently reported evidence.',
         'support':'October GK465 is a template formula with +5; latest reported August is 9.061387.'},
        {'decision':'Revise for approval','proposal':'Freeze exact capture and intraday cutoff identities in analytical replays; disclose source/workbook mismatch before offering a correction.',
         'support':'Later same-day cache identity contains different Oseberg and Åsgard profiles.'},
        {'decision':'Investigate','proposal':'Check Duva template intent, then consider +0.245203 separately from reserve allocations. Prioritise Edvard Grieg, Marulk and Gudrun current output/restart evidence.',
         'support':'Field-specific workbook and reported-source mismatches; precise corrections remain conditional.'},
        {'decision':'Retain as scenario only','proposal':'Keep 50% as a visible reversible comparison, with 0–100% sensitivity; no evidence supports adopting a replacement central factor.',
         'support':'Capacity archive scores do not identify net production losses. 0% is not a no-risk conclusion.'},
        {'decision':'Reject','proposal':'Automatic field cuts to force zero residual; treating terminal/plant capacity as equal gas loss; adding new-event and net-revision estimators; production-accuracy claims from revised workbooks.',
         'support':'Unsupported attribution, overlapping targets and absent independent outcome validation.'}]
    r['evidence_plan']=[
        {'priority':1,'observation':'Oseberg / Åsgard daily net field and host output on 1–5 Nov, plus event revisions available at each decision time.',
         'decision_changed':'Verify release or select dated delay; default 3-day Oseberg stress is -1.18 full-month mcm/d.'},
        {'priority':2,'observation':'Nyhamna/Kårstø/exit throughput, technical and available capacity, feed shares, alternative routes and gas-day alignment.',
         'decision_changed':'Distinguish binding incremental net loss from overlap/non-binding restrictions.'},
        {'priority':3,'observation':'Reported Sept/Oct and current Duva, Halten, Edvard Grieg, Marulk, Gudrun gas, with publication timestamps.',
         'decision_changed':'Confirm field trajectory/corrections; replace estimate-driven optional allocations.'},
        {'priority':4,'observation':'A modest fixed set of origin workbook snapshots and subsequent independent final net-production outcomes around outages, plus archived capacity origins.',
         'decision_changed':'Score production error/coverage and effective loss conversion without tuning to November.'}]
    return r

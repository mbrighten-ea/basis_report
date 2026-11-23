"""Capture and verify the consolidated Production maintenance workflow."""
from pathlib import Path
import hashlib
import json

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "outputs/norway_review/maintenance-workflow_20261118"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def capture_protection():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    target = OUTPUT / "safety-before.json"
    if target.exists():
        raise ValueError("Preserve the original protection receipt")
    paths = []
    for directory in ("norway", "docs", "verification", "excel_files", "outputs/norway_review"):
        paths.extend(p for p in (ROOT / directory).rglob("*") if p.is_file()
                     and OUTPUT not in p.parents and "__pycache__" not in p.parts)
    paths += [ROOT / ".git/index", ROOT / ".git/HEAD"]
    save(target, {p.relative_to(ROOT).as_posix(): digest(p) for p in sorted(set(paths))})
    print("Protected", len(paths), "pre-existing files")


def capture():
    """Bounded approved reads in isolated cache; original state stays read-only."""
    from datetime import datetime, timezone
    import shutil
    from report_outputs import temporary_directory
    from norway import maintenance, production_actuals
    from norway.workbooks import state_path, write_json
    from .maintenance_accounting_inputs import load_inputs, STATE
    from .maintenance_shadow_inputs import refresh_snapshot
    target = OUTPUT / 'input-capture.json'
    if target.exists():
        raise ValueError('Preserve captured inputs; replay instead')
    inputs = load_inputs()
    as_of = datetime.now(timezone.utc).isoformat()
    with temporary_directory('norway') as temporary:
        state = state_path(temporary)
        history_folder = STATE / 'source_cache/historical'
        if history_folder.exists():
            shutil.copytree(history_folder, state/'source_cache/historical')
        prior = production_actuals.latest(STATE, production_actuals.NATIONAL_SOURCE, '2026-11') or inputs['actuals']
        write_json(production_actuals.folder(state, prior['source'], prior['month'])/(prior['snapshot_id']+'.json'), prior)
        actuals = production_actuals.refresh(state, production_actuals.NATIONAL_SOURCE, '2026-11', force=True)
        save(OUTPUT/'actuals-refresh.json', actuals)
        snapshot = refresh_snapshot(as_of, '2026-11', fallback=inputs['snapshot'], include_dismissed=True)
        save(OUTPUT/'raw-snapshot.json', snapshot)
        observed = actuals['snapshot']
        if observed is None:
            raise ValueError('No verifiable actual production observations')
        remaining = 30-len(observed['observations'])
        history = maintenance.historical_forecast_data(state, '2026-11', observed['observation_cutoff'], remaining)
        save(OUTPUT/'history.json', history)
        # Captures are raw source evidence, never executable files.
        save(OUTPUT/'historical-source-captures.json', {p.relative_to(state).as_posix():json.loads(p.read_text(encoding='utf-8'))
             for p in (state/'source_cache/historical').rglob('*.json')})
    source_checks = {}
    for role, source in inputs['pilot']['registration']['sources'].items():
        path = ROOT/'excel_files'/('Norwegian '+role+' model.xlsx')
        source_checks[role] = {'path': path.relative_to(ROOT).as_posix(), 'sha256': digest(path),
            'registered_sha256': source['sha256'], 'matches_registered': digest(path)==source['sha256']}
    if not all(r['matches_registered'] for r in source_checks.values()):
        raise ValueError('Current workbooks differ from the selected registration; use the existing registration loader')
    save(target, {'as_of':as_of, 'month':'2026-11','actuals':observed, 'actuals_outcome':actuals['status'],
        'history':history,'exposure_history':inputs['old_export']['maintenance']['forecast_history'],
        'workbook_sources':inputs['workbook_sources'], 'current_workbook_checks':source_checks,
        'registration': inputs['pilot']['registration'], 'original_input_provenance': inputs['provenance']})
    print('Captured actuals', actuals['status'], observed['observation_cutoff'],
          '; production sources', len(snapshot['production']), '; historical samples', len(history['samples']))


def replay(folder=OUTPUT, *, regression=True):
    """Reproduce saved responses offline; the dashboard consumes the same boundary."""
    folder = Path(folder)
    if folder.resolve() != OUTPUT.resolve() and folder.exists() and any(folder.iterdir()):
        raise ValueError('Preserve existing runs: choose an empty output directory')
    import statistics
    from norway import production
    from norway.maintenance_workflow import calculate, VERSION
    from norway.maintenance_waterfall import workflow_review
    from norway.workbooks import cell, month_row
    from .maintenance_shadow_inputs import read_json
    from .maintenance_accounting_inputs import load_inputs
    from .maintenance_accounting import timing_account
    from .maintenance_tiers_research import write_csv
    inputs=load_inputs()
    captured=read_json(OUTPUT/'input-capture.json')
    snapshot=read_json(OUTPUT/'raw-snapshot.json')
    actuals=captured['actuals']
    daily=actuals['observations']
    dates=[r['date'] for r in daily]
    month=captured['month']
    row=month_row(inputs['book'],production.SHEET,'E',month)
    d=production.diagnostics(cell(inputs['book'],production.SHEET,'HN'+str(row)),
        statistics.mean(r['actual_mcm_d'] for r in daily),month,dates)
    evidence={**inputs['frozen_bundle']['maintenance'], 'forecast_history':captured['history'],
              'exposure_history':captured['exposure_history']}
    workflow=calculate(snapshot,inputs['book'],dates)
    workflow['source_context']={'maintenance_as_of':snapshot['as_of'],
        'maintenance_retrieved_at':snapshot['events']['retrieved_at'], 'maintenance_fallback':snapshot['events']['fallback'],
        'actuals_retrieved_at':actuals['retrieved_at'],'actuals_cutoff':d['data_as_of'],
        'workbook_sources':inputs['frozen_bundle']['sources'],
        'notice':'Independent workbook, actual, notice and capability vintages; retrieval is not publication'}
    workflow['context']=[VERSION,inputs['pilot']['registration']['id'],actuals['snapshot_id'],snapshot['as_of'][:10]]
    bridge=workflow_review(workflow,d,daily,evidence)
    variations=[]
    for alpha in (.9,1.,1.1,1.2):
        profile=dict(workflow['accounting']['daily_loss_mcm_d'])
        for scenario in workflow['rich_sensitivities']:
            if scenario['alpha']!=alpha:continue
            old=next(s for s in workflow['accounting']['streams'] if s['node']==scenario['node'])
            for r in scenario['daily']:
                profile[r['date']]+=r['marketed_equivalent_loss_mcm_d']-old['daily_loss_mcm_d'][r['date']]
        account=timing_account(profile,month,dates)
        known=account['delta_known_mcm_d']
        unknown=bridge['extra_unplanned_risk_full_month_change_mcm_d']
        variations.append({'alpha':alpha,'monthly_loss_mcm_d':account['monthly_loss_mcm_d'],
            'known_change_mcm_d':known,'outlook_mcm_d':d['actual_mtd_mcm_d']+known+unknown if unknown is not None else None})
    previous=read_json(ROOT/'outputs/norway_review/maintenance-backend_20261118-v11/results.json')
    old_dates=[r['date'] for r in inputs['actuals']['observations']]
    pinned_new=calculate(inputs['snapshot'],inputs['book'],old_dates)
    matched=[]
    old_streams={s['node']:s for s in previous['maintenance']['streams']}
    for stream in pinned_new['accounting']['streams']:
        old=old_streams.get(stream['node'])
        matched.append({'node':stream['node'], 'v11_included':bool(old and old['joint_eligible']),
            'v11_p90_timing_mcm_d':old['timing']['delta_known_mcm_d'] if old else None,
            'workbook_reference_timing_mcm_d':stream['timing']['delta_known_mcm_d'],
            'reason':'Rich complete-group alpha=1 included as conditional own-entry scenario; induced gas lift excluded' if old and not old['joint_eligible'] else
                     'Reference changed to maintenance-free workbook where complete; otherwise historical reference retained'})
    regressions=previous['v10_regression']
    if regression:
        from .maintenance_backend_research import load_inputs as load_v11, calculate as calculate_v11
        rebuilt=calculate_v11(load_v11())
        if {k:v for k,v in rebuilt.items() if k!='created_at'}!={k:v for k,v in previous.items() if k!='created_at'}:
            raise ValueError('Pinned v11 reproduction differs')
    result={'schema_version':'norway-production-maintenance-workflow-1','analysis_as_of':captured['as_of'],
        'month':month,'diagnostics':d,'waterfall':bridge,'maintenance':workflow,
        'rich_sensitivity_accounting':variations,'matched_v11_reference_comparison':matched,
        'pinned_workbook_reference_change_mcm_d':pinned_new['accounting']['timing']['delta_known_mcm_d'],
        'v10_v11_regression':{**regressions,'v11_exact_excluding_created_at':regression,
            'v11_subset_change_mcm_d':previous['waterfall']['quantified_subset_adjustment_mcm_d']},
        'source_provenance':{k:captured[k] for k in ('actuals_outcome','workbook_sources','current_workbook_checks','original_input_provenance')},
        'actuals_snapshot':actuals,
        'retained_v11_evidence':{'path':'../maintenance-backend_20261118-v11/results.json',
            'sha256':digest(ROOT/'outputs/norway_review/maintenance-backend_20261118-v11/results.json'),
            'historical_comparisons':previous['maintenance']['historical_evidence'],
            'routing_scenarios':previous['maintenance']['routing_scenarios'],
            'infrastructure':previous['maintenance']['infrastructure'],
            'scope_evidence':previous['maintenance']['scope_evidence'],
            'status':'Preserved prior evidence and source vintages, not relabelled as freshly retrieved routing flow'},
        'formula':'T=(MTD-F)+(r/D)*(L_MTD-L_remaining)-(r/D)*U_remaining; residual=T-selected_fields',
        'applied_to_workbook':False,'published':False}
    folder.mkdir(parents=True,exist_ok=True)
    save(folder/'results.json',result)
    tables={
        'nodes':[{k:v for k,v in n.items() if k not in ('daily','p90_diagnostic')} for n in workflow['nodes']],
        'node-daily':[{'node':n['node'],**r} for n in workflow['nodes'] for r in n['daily']],
        'notices':workflow['notices'],'notice-history':workflow['notice_history'],
        'notice-benchmarks':workflow['notice_benchmarks'],
        'physical-intervals':[{'node':n,**r} for n,e in workflow['physical_effects'].items() for r in e['intervals']],
        'stream-daily':[{'node':s['node'],'date':d,'loss_mcm_d':v,'effect_basis':s['effect_basis']}
            for s in workflow['accounting']['streams'] for d,v in s['daily_loss_mcm_d'].items()],
        'stream-accounting':[{k:v for k,v in s.items() if k not in ('daily_loss_mcm_d','category_profiles','notice_profiles')}
            for s in workflow['accounting']['streams']],
        'daily-accounting':[{'date':d,'known_loss_mcm_d':v,**{k:p[d] for k,p in workflow['accounting']['category_profiles'].items()}}
            for d,v in workflow['accounting']['daily_loss_mcm_d'].items()],
        'notice-daily':[{'node':s['node'],'notice_id':n,'date':d,'loss_mcm_d':v}
            for s in workflow['accounting']['streams'] for n,p in s['notice_profiles'].items() for d,v in p.items()],
        'network-intervals':workflow['network']['intervals'] if workflow['network'] else [],
        'rich-sensitivity-accounting':variations,'v11-comparison':matched,
        'source-status':workflow['source_status'],'waterfall':bridge['waterfall_steps']}
    for name,records in tables.items():write_csv(folder/(name+'.csv'),records)
    from .maintenance_workflow_report import render
    render(folder)
    return result


if __name__ == "__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['protect','capture','replay'])
    parser.add_argument('--output',type=Path,default=OUTPUT)
    action=parser.parse_args()
    if action.action=='protect':capture_protection()
    elif action.action=='capture':capture()
    else:
        import socket
        from unittest.mock import patch
        from .maintenance_tiers_research import blocked_connection
        with patch.object(socket.socket,'connect',blocked_connection),patch.object(socket,'create_connection',blocked_connection):
            result=replay(action.output)
        print({k:result['waterfall'][k] for k in ('planned_maintenance_effect_mcm_d','extra_unplanned_risk_full_month_change_mcm_d','remaining_difference_mcm_d')})

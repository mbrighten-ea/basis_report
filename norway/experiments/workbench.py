"""Reproducible all-field workbench handoff using the sole application engine."""
import csv
import json
from pathlib import Path
import time
from zipfile import ZipFile,ZIP_DEFLATED

from norway import field_scenarios,flows,maintenance_loading,reporting,review,sources,ui_session
from norway.workbooks import DEFAULT_STATE,ROOT,digest,opened
from .compare_cases import compact_decisions,saved_context


def all_fields(bundle,package,selected=None):
    ranks={r['column']:r for r in package['inventory']}; rows=[]
    for record in bundle['production']['field_reviews']:
        col=record['column']; g=record['generated_evidence']; d=record['decision']; c=g['construction']
        row=ranks.get(col,{}); a=row.get('allocation') or {}; bounds=d.get('executable_control_range') or {}
        historical=g['historical_evidence_range']; deduction=c.get('explicit_deduction') or {}
        maintenance=c.get('maintenance_comparison') or {}
        recovery=g.get('recovery',{}); reported=g.get('source',{}).get('history',[])
        ranges=d.get('adjustment_ranges',{})
        endpoint=a or (row.get('case_options') or [{}])[0]
        rows.append({'field':record['field'],'column':col,
            'workbook_forecast_mcm_d':next(case['forecast_mcm_d'] for case in d['cases'] if case['id']=='workbook'),
            'construction':c['forecast_construction'],'operating_behaviour':g['operating']['operating_behaviour'],
            'maintenance_treatment':c['maintenance_mechanism'],'active_branch':c['active_maintenance_branch'],
            'underlying_mcm_d':deduction.get('gross_mcm_d'),'effective_maintenance_mcm_d':deduction.get('effective_deduction_mcm_d'),
            'existing_manual_mcm_d':c.get('existing_manual_mcm_d'),'maintenance_offset_mcm_d':deduction.get('manual_offset_mcm_d'),
            'latest_maintenance_source_mcm_d':maintenance.get('latest_model_assumption_mcm_d'),
            'maintenance_source_vintage':maintenance.get('vintage_cutoff'),
            'historical_evidence_lower_mcm_d':historical['lower_mcm_d'],'historical_evidence_upper_mcm_d':historical['upper_mcm_d'],
            'history_directly_comparable_to_forecast':historical['directly_comparable_to_forecast'],
            'comparison_explanation':historical['explanation'],
            'independent_suggested_change_mcm_d':d['suggested_change_mcm_d'],
            'optional_down_change_mcm_d':ranges.get('down',{}).get('change_mcm_d'),
            'optional_up_change_mcm_d':ranges.get('up',{}).get('change_mcm_d'),
            'down_binding_reason':ranges.get('down',{}).get('binding_reason'),
            'up_binding_reason':ranges.get('up',{}).get('binding_reason'),
            'two_sided_range_trace':json.dumps(ranges,ensure_ascii=False),
            'latest_reported_month':reported[-1]['month'] if reported else None,
            'latest_reported_mcm_d':reported[-1]['mcm_d'] if reported else None,
            'estimated_actuals':'; '.join(p['month']+'='+format(p['mcm_d'],'.12g')+' ('+p['estimate_origin']+')' for p in recovery.get('estimated_history',[])),
            'independent_observations_added':recovery.get('independent_observations_added',0),
            'maintenance_recovery_finding':recovery.get('finding'),
            'reported_only_directions':str(recovery.get('reported_only_directions',[])),
            'reported_plus_estimated_directions':str(recovery.get('effective_directions',[])),
            'possible_forecast_lower_mcm_d':d['lower_review_mcm_d'],'possible_forecast_upper_mcm_d':d['upper_review_mcm_d'],
            'suitability_rank':row.get('rank'),'preferred_full_case_rank':row.get('preferred_case_rank'),
            'priority':row.get('priority'),'maximum_scenario_change_mcm_d':row.get('maximum_scenario_change_mcm_d'),
            'recommended_change_mcm_d':row.get('recommended_change_mcm_d',0.),
            'recommended_forecast_mcm_d':row.get('recommended_forecast_mcm_d'),
            'allocated_case':a.get('case_id'),'allocation_mode':a.get('mode'),
            'unbounded_case_forecast_mcm_d':endpoint.get('unbounded_forecast_mcm_d'),
            'executable_endpoint_mcm_d':endpoint.get('executable_endpoint_mcm_d'),
            'limiting_factor':endpoint.get('limiting_factor'),
            'evidence_operating_limit':json.dumps(endpoint.get('evidence_operating_limit')),
            'shared_restriction':json.dumps(endpoint.get('shared_restriction')),
            'selected_change_mcm_d':((selected or {})[col]-next(case['forecast_mcm_d'] for case in d['cases'] if case['id']=='workbook')) if col in (selected or {}) else 0.,
            'ranking_reason':a.get('ranking_reason') or (row.get('case_options') or [{}])[0].get('ranking_reason'),
            'changed_assumption':a.get('assumption'),'allocation_reason':a.get('allocation_reason'),
            'needs_verification':'; '.join(a.get('counter_evidence',[])),
            'software_minimum_forecast_mcm_d':bounds.get('minimum_forecast_mcm_d'),
            'software_maximum_forecast_mcm_d':bounds.get('maximum_forecast_mcm_d'),
            'physical_limit_established':d['physical_limit'] is not None,
            'analytical_status':d['status'],'execution_status':d['execution_status'],
            'exclusions':'; '.join(row.get('excluded_reasons',[])),'reason':d['reason'],'finding_ids':';'.join(d['findings']),
            'evidence_identity':record['evidence_identity']})
    return rows


def package(folder):
    dest=folder/'field-workbench-handoff.zip'
    names=('all-fields.csv','package.json','decisions.json','identity.json','maintenance-refresh.json',
        'test-results.json','application-tests.txt','protected-checks.json','run-report.md','range-reconciliation.csv',
        'frozen-comparison.csv','frozen-identity.json','frozen-package.json','retired-test-contracts.json',
        'visual-evidence.json','flows-benchmark.json','unsupported-paths.json','supplemental-checks.json',
        'code-version.json')
    # Results identify the repository code; they must never bundle source copies.
    version=review.code_version()
    version['files_sha256'].update({p.relative_to(ROOT).as_posix():digest(p)
        for p in [Path(__file__),*(ROOT/'norway/tests').glob('*.py')]})
    (folder/'code-version.json').write_text(json.dumps(version,indent=2),encoding='utf-8')
    with ZipFile(dest,'w',ZIP_DEFLATED) as archive:
        for name in names:
            if (folder/name).is_file(): archive.write(folder/name,name)
        for name in ('norwegian-field-methods.md','norwegian-model-findings.md','norwegian-review.md'):
            archive.write(ROOT/'docs'/name,'docs/'+name)
        for p in sorted((folder/'visual').glob('*.png')):
            if p.name in ('production-final.png','production-workspace-final.png','production-manual-return.png','fields-manual.png','fields-unticked.png'):
                archive.write(p,'visual/'+p.name)
    return dest


def run(output,state=DEFAULT_STATE,registration=None,month=None,as_of=None,refresh=False,replay=False):
    output=Path(output).resolve()
    if not output.is_relative_to(ROOT/'outputs'): raise ValueError('Output must stay within repository outputs/')
    output.mkdir(parents=True,exist_ok=True)
    active={r:digest(p) for r,p in [('production',reporting.DEFAULT_PRODUCTION),('flows',reporting.DEFAULT_FLOWS)]}
    if replay and (refresh or month or as_of):
        raise ValueError('Saved evidence replay retains its original dates and forbids refresh')
    saved=saved_context(state,registration) if replay else None
    if saved: registration=saved['registration_id']
    if not registration:
        match=next((r for r in ui_session.registrations(state) if {k:v['sha256'] for k,v in r['sources'].items()}==active),None)
        if not match: raise ValueError('Register the current pair using the existing ingest command first')
        registration=match['id']
    if refresh:
        with opened(state,registration) as (_,books): month,as_of,_=reporting.select(books,month,as_of)
        captured=maintenance_loading.refresh_fields(state,{'registration_id':registration,'reporting_month':month,'requested_as_of':as_of})
        (output/'maintenance-refresh.json').write_text(json.dumps(captured,indent=2),encoding='utf-8')
    start=time.perf_counter()
    if saved:
        with opened(state,registration) as (_,books),sources.read_policy(False):
            bundle=field_scenarios.method_bundle(saved,books)
    else:
        bundle=review.analyse(state,month,as_of,registration)
    cold=time.perf_counter()-start
    with opened(state,registration) as (_,books),sources.read_policy(False):
        start=time.perf_counter()
        recommendation=field_scenarios.recommended_package(bundle,books,bundle['production']['conditional_forecast'])
        allocation_seconds=time.perf_counter()-start
        benchmark=flows.benchmark(books['flows'])
    rows=all_fields(bundle,recommendation)
    with (output/'all-fields.csv').open('w',newline='',encoding='utf-8-sig') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    for name,value in [('package.json',recommendation),('decisions.json',compact_decisions(bundle)),('flows-benchmark.json',benchmark)]:
        (output/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    identity={'sources':bundle['sources'],'method':bundle['production']['field_method'],
        'evidence_mode':'Immutable saved review replay' if saved else 'Current cached evidence at selected cutoff',
        'saved_review_id':saved['run_id'] if saved else None,
        'registration_id':registration,'reporting_month':bundle['reporting_month'],'as_of':bundle['requested_as_of'],
        'active_sources_match':{k:v['sha256'] for k,v in bundle['sources'].items()}==active,
        'component_count':len(rows),'workbook_pipeline_mcm_d':bundle['production']['diagnostics']['forecast_mcm_d'],
        'conditional_expected_full_month_mcm_d':bundle['production']['conditional_forecast']['expected_month_end_mcm_d'],
        'actual_mtd_mcm_d':bundle['production']['diagnostics']['actual_mtd_mcm_d'],
        'target_mcm_d':recommendation['target_mcm_d'],'recommended_total_mcm_d':recommendation['recommended_total_mcm_d'],
        'remaining_mcm_d':recommendation['remaining_mcm_d'],'review_cold_seconds':cold,'package_lookup_or_allocation_seconds':allocation_seconds,
        'flow_cases':len(benchmark),'flow_verified':sum(r['verified'] for r in benchmark),
        'code_files':{p.name:digest(p) for p in (ROOT/'norway').glob('*.py')}}
    (output/'identity.json').write_text(json.dumps(identity,indent=2),encoding='utf-8')
    if active!={r:digest(p) for r,p in [('production',reporting.DEFAULT_PRODUCTION),('flows',reporting.DEFAULT_FLOWS)]}:
        raise ValueError('Source workbook changed during calculation')
    return {'output':str(output),'components':len(rows),'target_mcm_d':recommendation['target_mcm_d'],
        'recommended_total_mcm_d':recommendation['recommended_total_mcm_d'],'remaining_mcm_d':recommendation['remaining_mcm_d'],
        'handoff':str(package(output))}

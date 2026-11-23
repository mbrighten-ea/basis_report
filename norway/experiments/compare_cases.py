"""Offline, all-component legacy/case comparison from existing immutable reviews.

No source registration, live refresh or historical-review mutation. The current
Excel identities must match the selected saved review unless replay is explicit.
"""
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from zipfile import ZIP_DEFLATED, ZipFile

from norway import flows, reporting, review_methods, sources
from norway.workbooks import DEFAULT_STATE, ROOT, digest, opened

AUDITED_SHA='4a90b6e0a511e6cba6ddc1bfe263c4edbd29e31bff974319959b14d93e956d33'


def saved_context(state=DEFAULT_STATE,registration=None):
    path=Path(state)
    path=path if path.name=='.state' else path/'.state'
    db=sqlite3.connect((path/'review.sqlite').resolve().as_uri()+'?mode=ro',uri=True)
    try:
        query='SELECT payload FROM runs '
        params=()
        if registration: query+="WHERE json_extract(payload,'$.registration_id')=? "; params=(registration,)
        for row in db.execute(query+'ORDER BY rowid DESC',params):
            bundle=json.loads(row[0])
            if review_methods.selected(bundle)=='legacy' and 'field_registry' in bundle.get('production',{}): return bundle
    finally:
        db.close()
    raise ValueError('No compatible saved legacy review; use the existing ingest/analyse workflow first')


def comparison(legacy,alternative):
    old={e['column']:e for c in legacy['production']['candidates'] if not c.get('package_type')
        for e in c.get('field_evaluations',[])}
    rows=[]
    for record in alternative['production']['field_reviews']:
        e=record['generated_evidence']; d=record['decision']; c=e['construction']; col=record['column']
        baseline=next((p['forecast_mcm_d'] for p in d['cases'] if p['id']=='workbook'),None)
        before=old.get(col,{})
        rows.append({'field':record['field'],'column':col,'current_forecast_mcm_d':baseline,
            'pipeline_coefficient':e['pipeline_coefficient'],'construction':c['forecast_construction'],
            'operating_behaviour':e['operating']['operating_behaviour'],
            'maintenance_mechanism':c['maintenance_mechanism'],'active_maintenance_branch':c['active_maintenance_branch'],
            'selected_case':d['selected_case'],'old_suggested_forecast_mcm_d':before.get('proposed_output_mcm_d'),
            'old_change_mcm_d':before.get('field_change_mcm_d'),
            'old_status':before.get('adjustment_outcome','No emitted directional candidate'),
            'new_suggested_forecast_mcm_d':d['suggested_forecast_mcm_d'],'new_change_mcm_d':d['suggested_change_mcm_d'],
            'lower_review_mcm_d':d['lower_review_mcm_d'],'upper_review_mcm_d':d['upper_review_mcm_d'],
            'balancing_lower_mcm_d':d['balancing_only']['lower_mcm_d'],'balancing_upper_mcm_d':d['balancing_only']['upper_mcm_d'],
            'analytical_status':d['status'],'execution_status':d['execution_status'],
            'physical_limit_established':d['physical_limit'] is not None,
            'reason':d['reason'],'findings':';'.join(d['findings']),'method':record['method'],
            'evidence_identity':record['evidence_identity']})
    return rows


def write_csv(path,rows):
    with path.open('w',newline='',encoding='utf-8-sig') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)


def compact_decisions(bundle):
    # Handoff retains calculations/cases and curated facts, not bulk licensed
    # monthly source histories or the original workbooks.
    records=[]
    for r in bundle['production']['field_reviews']:
        generated=r['generated_evidence']
        deduction=generated['construction'].get('explicit_deduction') or {}
        records.append({'field':r['field'],'column':r['column'],'context':r['context'],
            'evidence_identity':r['evidence_identity'],'curated_context':r['curated_context'],
            'construction':{k:v for k,v in generated['construction'].items() if k not in ('reproduction','explicit_deduction')},
            'maintenance':{k:deduction.get(k) for k in ('gross_mcm_d','effective_deduction_mcm_d','manual_offset_mcm_d',
                'model_before_manual_mcm_d','net_forecast_mcm_d','source_cell','source_sid','verified')},
            'scope_issues':generated['scope_issues'],'counter_evidence':generated['counter_evidence'],
            'references':generated['operating']['references'],'decision':{k:v for k,v in r['decision'].items() if k!='simulator_result'}})
    return {'method':bundle['production']['field_method'],'records':records}


def package(folder):
    dest=folder/'field-review-handoff.zip'
    names=['comparison-current.csv','comparison-frozen.csv','decisions-current.json','source-coverage.json','unsupported-paths.json',
        'identity.json','acceptance-coverage.json','test-results.txt','run-report.md','flows-benchmark.json','protected-checks.json',
        'historical-reference-summary-revised.csv']
    docs=['norwegian-field-methods.md','norwegian-model-findings.md']
    with ZipFile(dest,'w',ZIP_DEFLATED) as z:
        for name in names:
            if (folder/name).is_file(): z.write(folder/name,name)
        for name in docs:
            if (ROOT/'docs'/name).is_file(): z.write(ROOT/'docs'/name,'docs/'+name)
    return dest


def run(output,state=DEFAULT_STATE,registration=None,replay=False):
    output=Path(output).resolve()
    if not output.is_relative_to(ROOT/'outputs'): raise ValueError('Comparison output must stay under repository outputs/')
    output.mkdir(parents=True,exist_ok=True)
    legacy=saved_context(state,registration)
    inputs={role:digest(path) for role,path in [('production',reporting.DEFAULT_PRODUCTION),('flows',reporting.DEFAULT_FLOWS)]}
    if not replay and inputs!={role:v['sha256'] for role,v in legacy['sources'].items()}:
        raise ValueError('Active workbooks differ from saved review; register and analyse using existing workflow before current comparison')
    with opened(state,legacy['registration_id']) as (_,books),sources.read_policy(False):
        start=time.perf_counter()
        alternative=review_methods.activate(legacy,books,'case-based')
        cold=time.perf_counter()-start
        rows=comparison(legacy,alternative)
        write_csv(output/'comparison-current.csv',rows)
        (output/'decisions-current.json').write_text(json.dumps(compact_decisions(alternative),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
        (output/'source-coverage.json').write_text(json.dumps(alternative['production']['source_coverage'],ensure_ascii=False,indent=2),encoding='utf-8')
        unsupported=[{'field':r['field'],'column':r['column'],
            'construction_limitation':r['generated_evidence']['construction']['reproduction'].get('limitation'),
            'scope_issues':r['generated_evidence']['scope_issues'],'execution_status':r['decision']['execution_status']}
            for r in alternative['production']['field_reviews'] if r['generated_evidence']['scope_issues']]
        (output/'unsupported-paths.json').write_text(json.dumps(unsupported,ensure_ascii=False,indent=2),encoding='utf-8')
        benchmark=flows.benchmark(books['flows'])
        (output/'flows-benchmark.json').write_text(json.dumps(benchmark,indent=2),encoding='utf-8')
        # Frozen/current identity equivalence is explicit; never replace inputs.
        if legacy['sources']['production']['sha256']==AUDITED_SHA:
            write_csv(output/'comparison-frozen.csv',rows)
        identity={'sources':legacy['sources'],'method':alternative['production']['field_method'],
            'registration_id':legacy['registration_id'],'as_of':legacy['requested_as_of'],
            'audited_production_sha256':AUDITED_SHA,'current_matches_audit':inputs['production']==AUDITED_SHA,
            'comparison':'Same saved source/date context for both engines',
            'historical_label':'Supplied fixed historical reference experiment is revised-data/component comparison, not original forecast validation',
            'cold_seconds':cold,'component_count':len(rows),'flows_cases':len(benchmark),
            'flows_verified':sum(b['verified'] for b in benchmark),
            'calculation_files':{p.name:digest(p) for p in (ROOT/'norway').glob('*.py')}}
        (output/'identity.json').write_text(json.dumps(identity,indent=2),encoding='utf-8')
    if inputs!={role:digest(path) for role,path in [('production',reporting.DEFAULT_PRODUCTION),('flows',reporting.DEFAULT_FLOWS)]}:
        raise ValueError('Source workbook changed during comparison')
    return {'output':str(output),'components':len(rows),'cold_seconds':cold,'handoff':str(package(output))}

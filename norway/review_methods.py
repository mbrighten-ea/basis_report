"""Identity and cache boundaries for the sole construction-aware field engine."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
from . import case_review, field_case_adapter, field_knowledge

METHOD = 'case-based'
LABEL = 'Construction-aware field review'


@lru_cache(maxsize=8)
def _implementation(signature):
    return hashlib.sha256(b''.join(Path(name).read_bytes() for name,_,_ in signature)).hexdigest()


def implementation_identity():
    names=('case_review','field_case_adapter','field_construction','field_knowledge','field_maintenance',
        'field_allocation','field_scenarios','review_methods','candidates','candidate_rules','candidate_options',
        'production','formulas','profiles','maintenance','forecast','maintenance_forecast','flows','observation_quality',
        'known_maintenance','workbook_calendar','site_impacts','field_ranges','net_field_scenarios','field_actuals','workbooks')
    paths=[Path(__file__).parent/(name+'.py') for name in names]
    return _implementation(tuple((str(p),p.stat().st_size,p.stat().st_mtime_ns) for p in paths))


def selected(bundle):
    return bundle.get('production',{}).get('field_method',{}).get('id','legacy')


def identity(bundle):
    return bundle.get('production',{}).get('field_method') or {'id':'legacy','version':'historical record only'}


def scope(bundle):
    return ':'.join(str(identity(bundle).get(k,'')) for k in ('id','version','configuration_identity',
        'knowledge_identity','implementation_identity','maintenance_identity'))


def maintenance_identity(bundle):
    return hashlib.sha256(json.dumps({**{k:bundle['maintenance'].get(k) for k in
        ('field_maintenance','events','operating_history','site_impact','workbook_calendar','requested_vintage_cutoff')},
        'field_actuals':((bundle.get('field_actuals') or {}).get('data') or {}).get('sources')},sort_keys=True).encode()).hexdigest()


def activate(bundle,books,method=METHOD,config=None,knowledge=None):
    if method!=METHOD:
        raise ValueError('Legacy recommendations are retired; saved evidence remains readable')
    code=implementation_identity()
    maintenance_id=maintenance_identity(bundle)
    if knowledge is None and selected(bundle)==METHOD and identity(bundle).get('implementation_identity')==code and (
            identity(bundle).get('knowledge_identity')==field_knowledge.identity() and
            identity(bundle).get('configuration_identity')==case_review.configuration_identity(config) and
            identity(bundle).get('maintenance_identity')==maintenance_id):
        return bundle
    fields=[{k:v for k,v in f.items() if k not in ('candidate_diagnostics','case_review')}
        for f in bundle['production']['field_registry']]
    context={'registration_id':bundle['registration_id'],'reporting_month':bundle['reporting_month'],
        'as_of':bundle['requested_as_of'],'source_hashes':{k:v['sha256'] for k,v in bundle['sources'].items()},
        'maintenance_identity':maintenance_id,'implementation_identity':code}
    result=field_case_adapter.analyse(books['production'],bundle['validation']['production_row'],
        bundle['production']['diagnostics'],fields,{**bundle['maintenance'],'field_actuals':bundle.get('field_actuals')},context,config,knowledge)
    result['method'].update(implementation_identity=code,maintenance_identity=maintenance_id)
    base=exportable(bundle)
    return {**base,'configuration':{**base.get('configuration',{}),'field_method':result['method']},
        'production':{**base['production'],'field_registry':result['fields'],'field_reviews':result['records'],
            'field_method':result['method'],'source_coverage':result['source_coverage'],
            'candidates':result['candidates'],'candidate_coverage':result['candidates'][0]['candidate_coverage'],
            'candidate_selection':{'method':result['method'],
                'interpretation':'Independent field cases followed by transparent suitability allocation'}}}


def exportable(bundle):
    return {k:v for k,v in bundle.items() if k!='_legacy_review_bundle'}


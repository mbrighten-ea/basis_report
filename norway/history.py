"""One local SQLite log: immutable runs, proposals and append-only analyst events."""
from contextlib import contextmanager
import json
import math
import re
import sqlite3
import uuid

from .workbooks import now, opened, state_path
from . import policy

STATUSES = ('proposed', 'accepted', 'rejected', 'revised', 'manually applied', 'verified', 'manually submitted', 'invalidated')


@contextmanager
def database(state):
    path = state_path(state) / 'review.sqlite'
    db = sqlite3.connect(path)
    try:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, created TEXT NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS proposals(id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, proposal_id TEXT NOT NULL,
            created TEXT NOT NULL, status TEXT NOT NULL, reason TEXT NOT NULL, payload TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS no_event_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'append-only'); END;
        CREATE TRIGGER IF NOT EXISTS no_event_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'append-only'); END;
        CREATE TRIGGER IF NOT EXISTS no_run_update BEFORE UPDATE ON runs BEGIN SELECT RAISE(ABORT,'immutable'); END;
        CREATE TRIGGER IF NOT EXISTS no_run_delete BEFORE DELETE ON runs BEGIN SELECT RAISE(ABORT,'immutable'); END;
        CREATE TRIGGER IF NOT EXISTS no_proposal_update BEFORE UPDATE ON proposals BEGIN SELECT RAISE(ABORT,'immutable'); END;
        CREATE TRIGGER IF NOT EXISTS no_proposal_delete BEFORE DELETE ON proposals BEGIN SELECT RAISE(ABORT,'immutable'); END;
        ''')
        db.execute('PRAGMA foreign_keys=ON')
        yield db
        db.commit()
    finally:
        db.close()


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def save_run(state, bundle):
    with database(state) as db:
        db.execute('INSERT INTO runs VALUES(?,?,?)', (bundle['run_id'], now(), encode(bundle)))


def propose(state, run_id, proposal):
    if not isinstance(proposal, dict) or proposal.get('kind') not in ('production', 'flows', 'maintenance', 'no-change', 'imported', 'policy'):
        raise ValueError('Invalid proposal kind')
    identifier = str(uuid.uuid4())
    proposal = {**proposal, 'policy_version': policy.VERSION}
    with database(state) as db:
        run = db.execute('SELECT payload FROM runs WHERE id=?', (run_id,)).fetchone()
        if run and proposal['kind'] in ('production', 'no-change', 'imported'):
            config = json.loads(run[0]).get('configuration', {}).get('policy')
            if config and config.get('policy_version') != policy.VERSION:
                raise ValueError('Run uses superseded production policy; generate a new review first')
        db.execute('INSERT INTO proposals VALUES(?,?,?)', (identifier, run_id, encode(proposal)))
        db.execute('INSERT INTO events(proposal_id,created,status,reason,payload) VALUES(?,?,?,?,?)',
                   (identifier, now(), 'proposed', 'Scenario recorded; no workbook or forecast changed', '{}'))
    return identifier


def proposal(state, identifier):
    with database(state) as db:
        row = db.execute('SELECT run_id,payload FROM proposals WHERE id=?', (identifier,)).fetchone()
        if row is None:
            raise ValueError('Unknown proposal')
        run = json.loads(db.execute('SELECT payload FROM runs WHERE id=?', (row[0],)).fetchone()[0])
        return json.loads(row[1]), run


def decide(state, identifier, status, reason, evidence=None):
    if status not in STATUSES or status == 'proposed' or not reason.strip():
        raise ValueError('A valid decision and a nonempty analyst reason are required')
    with database(state) as db:
        stored = db.execute('SELECT payload FROM proposals WHERE id=?', (identifier,)).fetchone()
        if stored is None:
            raise ValueError('Unknown proposal')
        item = json.loads(stored[0])
        if 'field_adjustments' in item and status in ('manually applied', 'verified', 'manually submitted'):
            raise ValueError('Dashboard field scenarios cannot attest Excel application or publication')
        if item.get('kind') == 'maintenance' and status in ('manually applied','verified','manually submitted'):
            raise ValueError('Maintenance drafts change review assumptions only; they cannot attest Excel application or publication')
        if item.get('kind') == 'maintenance' and status in ('accepted','revised'):
            with opened(state) as (registration, _):
                if registration['id'] != item.get('registration_id') or {r:s['sha256'] for r,s in registration['sources'].items()} != item.get('source_hashes'):
                    raise ValueError('Maintenance draft source version differs from the registered workbook')
        if item.get('kind') == 'imported' and status in ('accepted', 'revised'):
            run_id = db.execute('SELECT run_id FROM proposals WHERE id=?', (identifier,)).fetchone()[0]
            run = json.loads(db.execute('SELECT payload FROM runs WHERE id=?', (run_id,)).fetchone()[0])
            checked = (validate_field_import(state, run, item['field_adjustments'], item['input_validation']['context'])
                if 'field_adjustments' in item else
                validate_import(state, run, [{'cell': c['cell'], 'after': c['after']} for c in item.get('changes', [])]))
            if not checked.get('verified'):
                raise ValueError('Imported proposal lacks a validated workbook/scenario context; regenerate the analysis')
        if item.get('kind') in ('production', 'no-change', 'imported', 'policy') and item.get('policy_version') != policy.VERSION:
            raise ValueError('Proposal uses superseded production policy; regenerate before making a decision')
        previous = [r[0] for r in db.execute('SELECT status FROM events WHERE proposal_id=? ORDER BY id', (identifier,))]
        latest = previous[-1]
        if latest == 'invalidated':
            raise ValueError('Proposal invalidated by policy correction; recalculate before making a decision')
        if status == 'verified' and (latest != 'manually applied' or not evidence or evidence.get('matches') is not True):
            raise ValueError('Verification requires a manually applied record and matching refreshed workbook evidence')
        if status == 'manually applied' and latest not in ('accepted', 'revised'):
            raise ValueError('Record accepted or revised before attesting manual application')
        if status == 'manually submitted' and latest != 'verified':
            raise ValueError('Verify the refreshed workbook before attesting manual submission')
        if status in ('accepted', 'rejected', 'revised') and latest in ('manually applied', 'verified', 'manually submitted'):
            raise ValueError('Record a new proposal to revise an applied change')
        db.execute('INSERT INTO events(proposal_id,created,status,reason,payload) VALUES(?,?,?,?,?)',
                   (identifier, now(), status, reason.strip(), encode(evidence or {})))


def history(state):
    with database(state) as db:
        return [{'id': r[0], 'proposal_id': r[1], 'created': r[2], 'status': r[3], 'reason': r[4],
                 'evidence': json.loads(r[5])} for r in db.execute('SELECT * FROM events ORDER BY id')]


def proposals(state, run_id=None):
    with database(state) as db:
        sql = 'SELECT id,run_id,payload FROM proposals'
        rows = db.execute(sql + (' WHERE run_id=?' if run_id else '') + ' ORDER BY rowid', (run_id,) if run_id else ())
        result = [{'proposal_id': r[0], 'run_id': r[1], **json.loads(r[2])} for r in rows]
        for item in result:
            last = db.execute('SELECT status FROM events WHERE proposal_id=? ORDER BY id DESC LIMIT 1', (item['proposal_id'],)).fetchone()
            item['review_status'] = last[0] if last else 'unknown'
        return result


def approved_policy(state):
    with database(state) as db:
        row = db.execute('''SELECT p.id,p.payload,e.reason,e.created FROM proposals p JOIN events e ON p.id=e.proposal_id
            WHERE e.id=(SELECT MAX(id) FROM events WHERE proposal_id=p.id) AND e.status='accepted'
            AND json_extract(p.payload,'$.kind')='policy' ORDER BY e.id DESC LIMIT 1''').fetchone()
        if row:
            config = json.loads(row[1])['configuration']
            if policy.valid(config):
                return {**config, 'approved': True, 'proposal_id': row[0], 'reason': row[2], 'approved_at': row[3]}
    return {**policy.DEFAULT}


def approve_policy(state, threshold, residual_min, residual_max, reason):
    raise ValueError('Fixed threshold/residual policies have been retired; use conditional production assumptions')


def validate_import(state, run, changes, context=None):
    """Reproduce legacy numeric controls against their immutable saved snapshot."""
    from . import candidates, flows, production
    if not run.get('registration_id') or not run.get('sources') or not run.get('validation'):
        if context:
            raise ValueError('Run has no verifiable workbook identity')
        return {'verified': False, 'reason': 'Legacy run lacks source/scenario context; acceptance is blocked'}
    expected = {'registration_id': run['registration_id'], 'reporting_month': run['reporting_month'],
        'source_hashes': {role: source['sha256'] for role, source in run['sources'].items()}}
    if context is not None and context != expected:
        raise ValueError('Recommendation workbook version, source hashes or reporting period mismatch')
    with opened(state, run['registration_id']) as (record, books):
        if record['id'] != expected['registration_id'] or any(record['sources'][r]['sha256'] != sha for r, sha in expected['source_hashes'].items()):
            raise ValueError('Recommendation snapshot identity mismatch')
        if len({c['cell'] for c in changes}) != len(changes) or any(not production.numeric(c['after']) for c in changes):
            raise ValueError('Recommended inputs must be unique finite numeric scenario controls')
        if not changes:
            return {'verified': True, 'context': expected, 'scenario': {'kind': 'no-change', 'changes': [], 'gassco_change_mcm_d': 0}}
        sheets = {c['cell'].rsplit('!', 1)[0] for c in changes}
        if sheets == {production.SHEET}:
            scenario = candidates.simulate(books['production'], run['validation']['production_row'], changes,
                run['production']['field_registry'], run['maintenance']['field_maintenance'])
        elif sheets == {'Forecasts'}:
            row = run['validation']['flows_row']
            allowed = {f'Forecasts!{c}{row}': c for c in flows.CONTROLS}
            if any(c['cell'] not in allowed for c in changes):
                raise ValueError('Only the four destination controls for this reporting period may be imported')
            scenario = {'kind': 'flows', **flows.simulate(books['flows'], row, {allowed[c['cell']]: c['after'] for c in changes})}
        else:
            raise ValueError('One recommendation must target either production or destination controls')
    return {'verified': True, 'context': expected, 'scenario': scenario}


def field_import_template(run):
    return {'schema_version': '1.2', 'run_id': run['run_id'],
        'context': {'registration_id': run['registration_id'], 'reporting_month': run['reporting_month'],
            'source_hashes': {role: source['sha256'] for role, source in run['sources'].items()}},
        'recommendations': [{'reason': 'Explain the proposed field adjustments', 'field_adjustments': []}]}


def validate_field_import(state, run, adjustments, context):
    """Map signed net-field adjustments into a dashboard-only scenario."""
    from . import field_scenarios, maintenance, production, review_methods
    if not run.get('registration_id') or not run.get('sources') or not run.get('validation'):
        raise ValueError('Run has no verifiable saved forecast context')
    expected = field_import_template(run)['context']
    if context != expected:
        raise ValueError('Recommendation workbook version, source hashes or reporting period mismatch')
    with opened(state, run['registration_id']) as (record, books):
        if record['id'] != expected['registration_id'] or any(
                record['sources'][role]['sha256'] != sha for role, sha in expected['source_hashes'].items()):
            raise ValueError('Recommendation snapshot identity mismatch')
        bundle = review_methods.activate(run, books)
        fields = bundle['production']['field_registry']
        options = field_scenarios.catalogue(bundle['production']['candidates'])
        model = {}
        field_scenarios.prepare(model, options)
        selected = set()
        for adjustment in adjustments:
            matches = [field for field in fields if maintenance.key(field['field']) == maintenance.key(adjustment['field'])]
            if len(matches) != 1:
                raise ValueError('Unknown or ambiguous field: '+adjustment['field'])
            field = matches[0]
            column = field['column']
            if column in selected:
                raise ValueError('Duplicate field adjustment: '+field['field'])
            if not production.numeric(field['cached_mcm_d']):
                raise ValueError('Field baseline unavailable: '+field['field'])
            selected.add(column)
            model['field_choices'][column] = {'include': True, 'edited': True, 'excluded': False,
                'forecast': field['cached_mcm_d']+adjustment['adjustment_mcm_d'],
                'workbook_mcm_d': field['cached_mcm_d'], 'input_semantics': field_scenarios.INPUT_SEMANTICS}
        scenario = field_scenarios.simulate_choices(bundle, books, model['field_choices'], options)
        scenario['field_workspace'] = field_scenarios.workspace_export(model)
    return {'verified': True, 'context': expected, 'scenario': scenario}


def import_feedback(state, run_id, document):
    # Recommendations are always new proposals. Imported statuses cannot attest physical actions.
    expected = {'schema_version', 'run_id', 'recommendations'}
    if not isinstance(document, dict) or document.get('schema_version') not in ('1.0', '1.1', '1.2') or set(document) != (expected | {'context'} if document.get('schema_version') in ('1.1', '1.2') else expected):
        raise ValueError('Expected recommendation schema 1.2 for dashboard field adjustments, or legacy 1.0/1.1 controls')
    if document['run_id'] != run_id or not isinstance(document['recommendations'], list):
        raise ValueError('Recommendation run ID mismatch')
    if document['schema_version'] in ('1.1', '1.2') and not isinstance(document['context'], dict):
        raise ValueError('Recommendation requires explicit saved forecast context')
    field_mode = document['schema_version'] == '1.2'
    rows = document['recommendations']
    for row in rows:
        allowed = {'reason', 'decision', 'proposal_id', 'field_adjustments' if field_mode else 'changes'}
        if not isinstance(row, dict) or set(row) - allowed:
            raise ValueError('Unexpected recommendation fields; policies cannot be imported')
        if not isinstance(row.get('reason'), str) or not row['reason'].strip():
            raise ValueError('Recommendation needs a reason')
        if row.get('decision', 'proposed') not in ('proposed', 'accepted', 'rejected', 'revised'):
            raise ValueError('Imported recommendations cannot attest manual application, verification or submission')
        if field_mode:
            adjustments = row.get('field_adjustments')
            if not isinstance(adjustments, list) or any(not isinstance(adjustment, dict)
                    or set(adjustment) != {'field', 'adjustment_mcm_d'}
                    or not isinstance(adjustment['field'], str) or not adjustment['field'].strip()
                    or not isinstance(adjustment['adjustment_mcm_d'], (int, float))
                    or isinstance(adjustment['adjustment_mcm_d'], bool)
                    or not math.isfinite(adjustment['adjustment_mcm_d']) for adjustment in adjustments):
                raise ValueError('Expected field names and finite signed adjustment_mcm_d values')
            continue
        changes = row.get('changes', [])
        if not isinstance(changes, list) or any(not isinstance(c, dict) or set(c) != {'cell', 'after'} or
               not isinstance(c['cell'], str) or not re.fullmatch(r'(Forecasts|Production mcm_d)![A-Z]+\d+', c['cell'])
               or not isinstance(c['after'], (int, float)) or isinstance(c['after'], bool)
               or (isinstance(c['after'], (int, float)) and not math.isfinite(c['after'])) for c in changes):
            raise ValueError('Invalid recommended changes')
    with database(state) as db:
        stored = db.execute('SELECT payload FROM runs WHERE id=?', (run_id,)).fetchone()
    if not stored:
        raise ValueError('Unknown analysis run')
    run = json.loads(stored[0])
    # Validate the entire document before persisting any recommendation.
    checked = [validate_field_import(state, run, row['field_adjustments'], document['context']) if field_mode else
        validate_import(state, run, row.get('changes', []), document.get('context')) for row in rows]
    return [propose(state, run_id, {**check.get('scenario', {}), 'kind': 'imported',
             'scenario_kind': check.get('scenario', {}).get('kind'),
             'reason': r['reason'], 'changes': check.get('scenario', {}).get('changes', r.get('changes', [])),
             'input_validation': {k: v for k, v in check.items() if k != 'scenario'},
             'suggested_decision': r.get('decision', 'proposed'), 'status': 'proposed',
             **({'field_adjustments': r['field_adjustments']} if field_mode else {}),
             'applied': False, 'published': False,
             'verification': 'Dashboard scenario checked against saved forecast; no Excel changes' if check['verified'] else check['reason']}) for r, check in zip(rows, checked)]


def invalidate_legacy(state):
    """Append invalidations; never rewrite old analyses, decisions or submissions."""
    invalid = []
    with database(state) as db:
        old_runs = [r[0] for r in db.execute('''SELECT id FROM runs
            WHERE json_type(payload,'$.configuration.policy')='object'
            AND COALESCE(json_extract(payload,'$.configuration.policy.policy_version'),'')<>?
            ORDER BY rowid''', (policy.VERSION,))]
        for identifier, payload in db.execute('SELECT id,payload FROM proposals').fetchall():
            item = json.loads(payload)
            if item.get('kind') not in ('production', 'no-change', 'imported', 'policy') or item.get('policy_version') == policy.VERSION:
                continue
            last = db.execute('SELECT status FROM events WHERE proposal_id=? ORDER BY id DESC LIMIT 1', (identifier,)).fetchone()
            if last and last[0] == 'invalidated':
                invalid.append(identifier)
                continue
            db.execute('INSERT INTO events(proposal_id,created,status,reason,payload) VALUES(?,?,?,?,?)',
                       (identifier, now(), 'invalidated', 'Fixed-gap production policy superseded by conditional month-end methodology',
                        encode({'replacement_policy_version': policy.VERSION})))
            invalid.append(identifier)
    return {'policy_version': policy.VERSION, 'invalidated_proposal_ids': invalid,
            'invalidated_run_count': len(old_runs), 'invalidated_run_ids': old_runs[-20:],
            'prior_runs': 'Any run without this policy version is obsolete for production recommendations; immutable evidence retained'}

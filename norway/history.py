"""One local SQLite log: immutable runs, proposals and append-only analyst events."""
from contextlib import contextmanager
import json
import math
import re
import sqlite3
import uuid

from .workbooks import now, state_path

STATUSES = ('proposed', 'accepted', 'rejected', 'revised', 'manually applied', 'verified', 'manually submitted')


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
    if not isinstance(proposal, dict) or proposal.get('kind') not in ('production', 'flows', 'no-change', 'imported', 'policy'):
        raise ValueError('Invalid proposal kind')
    identifier = str(uuid.uuid4())
    with database(state) as db:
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
        if db.execute('SELECT 1 FROM proposals WHERE id=?', (identifier,)).fetchone() is None:
            raise ValueError('Unknown proposal')
        previous = [r[0] for r in db.execute('SELECT status FROM events WHERE proposal_id=? ORDER BY id', (identifier,))]
        latest = previous[-1]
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
        return [{'proposal_id': r[0], 'run_id': r[1], **json.loads(r[2])} for r in rows]


def approved_policy(state):
    with database(state) as db:
        row = db.execute('''SELECT p.id,p.payload,e.reason,e.created FROM proposals p JOIN events e ON p.id=e.proposal_id
            WHERE e.id=(SELECT MAX(id) FROM events WHERE proposal_id=p.id) AND e.status='accepted'
            AND json_extract(p.payload,'$.kind')='policy' ORDER BY e.id DESC LIMIT 1''').fetchone()
        if row:
            return {**json.loads(row[1])['configuration'], 'approved': True,
                    'proposal_id': row[0], 'reason': row[2], 'approved_at': row[3]}
    return {'threshold': 2.0, 'residual_range': [1.0, 2.0], 'approved': False}


def approve_policy(state, threshold, residual_min, residual_max, reason):
    if not reason.strip() or not all(math.isfinite(v) for v in [threshold, residual_min, residual_max]) or not (
            threshold > 0 and 0 <= residual_min <= residual_max):
        raise ValueError('Policy requires finite positive threshold, ordered nonnegative residuals and an analyst reason')
    run_id = str(uuid.uuid4())
    save_run(state, {'run_id': run_id, 'kind': 'explicit analyst policy approval', 'created_at': now()})
    identifier = propose(state, run_id, {'kind': 'policy', 'configuration': {
        'threshold': threshold, 'residual_range': [residual_min, residual_max]}})
    decide(state, identifier, 'accepted', reason)
    return approved_policy(state)


def import_feedback(state, run_id, document):
    # Recommendations are always new proposals. Imported statuses cannot attest physical actions.
    if set(document) != {'schema_version', 'run_id', 'recommendations'} or document['schema_version'] != '1.0':
        raise ValueError('Expected recommendation schema 1.0 with run_id and recommendations only')
    if document['run_id'] != run_id or not isinstance(document['recommendations'], list):
        raise ValueError('Recommendation run ID mismatch')
    rows = document['recommendations']
    for row in rows:
        if not isinstance(row, dict) or set(row) - {'reason', 'changes', 'decision', 'proposal_id'}:
            raise ValueError('Unexpected recommendation fields; policies cannot be imported')
        if not isinstance(row.get('reason'), str) or not row['reason'].strip():
            raise ValueError('Recommendation needs a reason')
        if row.get('decision', 'proposed') not in ('proposed', 'accepted', 'rejected', 'revised'):
            raise ValueError('Imported recommendations cannot attest manual application, verification or submission')
        changes = row.get('changes', [])
        if not isinstance(changes, list) or any(not isinstance(c, dict) or set(c) != {'cell', 'after'} or
               not isinstance(c['cell'], str) or not re.fullmatch(r'(Forecasts|Production mcm_d)![A-Z]+\d+', c['cell'])
               or not isinstance(c['after'], (int, float, str)) or isinstance(c['after'], bool)
               or (isinstance(c['after'], (int, float)) and not math.isfinite(c['after'])) for c in changes):
            raise ValueError('Invalid recommended changes')
    return [propose(state, run_id, {'kind': 'imported', 'reason': r['reason'], 'changes': r.get('changes', []),
             'suggested_decision': r.get('decision', 'proposed'), 'status': 'proposed',
             'verification': 'unverified imported suggestion; recalculate and decide locally'}) for r in rows]

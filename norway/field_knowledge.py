"""Versioned curated facts alongside the registry, separate from dated decisions."""
import hashlib
import json
from pathlib import Path

from .maintenance import key

PATH = Path(__file__).with_name('field_knowledge.json')


def load():
    return json.loads(PATH.read_text(encoding='utf-8'))


def identity():
    return hashlib.sha256(PATH.read_bytes()).hexdigest()


def applicable(field, as_of, records=None):
    facts=(records if records is not None else load())['facts']
    return [dict(f) for f in facts if key(field) in {key(n) for n in f['fields']}
        and f['published_at'][:10]<=as_of and f['effective_from'][:10]<=as_of
        and (not f.get('effective_to') or as_of<=f['effective_to'][:10])]

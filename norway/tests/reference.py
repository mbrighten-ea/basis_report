"""Pin fixed October regressions to their immutable, validated input vintage.

Never ingest mutable analyst originals into the shared review store from a test.
"""
import json
import shutil
import unittest

from norway.workbooks import DEFAULT_STATE, PARSER_VERSION, opened, state_path

REFERENCE_PRODUCTION = 'f83e8eaf05eba2075f878c51a829d08a6627546cd10f75276dc166ea05119a9a'


def registration():
    internal = DEFAULT_STATE / '.state'
    for p in (internal / 'registrations').glob('*.json'):
        r = json.loads(p.read_text(encoding='utf-8'))
        if r['sources']['production']['sha256'] == REFERENCE_PRODUCTION:
            return r
    raise unittest.SkipTest('Immutable October reference vintage absent')


def reference_opened():
    return opened(DEFAULT_STATE, registration()['id'])


def copy_reference(state):
    record = registration()
    internal = state_path(state)
    for source in record['sources'].values():
        for folder, name in [('snapshots', source['sha256'] + '.xlsx'),
                             ('parsed', source['sha256'] + '-' + PARSER_VERSION + '.json')]:
            dest = internal / folder / name
            dest.parent.mkdir(exist_ok=True)
            shutil.copyfile(DEFAULT_STATE / '.state' / folder / name, dest)
    dest = internal / 'registrations' / (record['id'] + '.json')
    dest.parent.mkdir(exist_ok=True)
    shutil.copyfile(DEFAULT_STATE / '.state/registrations' / dest.name, dest)
    return record

"""Audit force analysis and snapshot ingestion on disposable input files only."""
from report_outputs import temporary_directory
from contextlib import ExitStack
import json
import builtins
import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch

import pandas as pd

from norway import history, review, sources
from norway.workbooks import ROOT, digest, ingest


class ReadOnlySource:
    def __init__(self):
        self.calls = []

    def get_series(self, query, **kwargs):
        self.calls.append(('get_series', query))
        return {'fields': {'unit': 'mcm', 'frequency': 'daily'}, 'points': pd.Series(dtype=float)}

    def scroll(self, query, **kwargs):
        self.calls.append(('scroll', query))
        return iter([])

    def __getattr__(self, name):
        raise AssertionError('Unapproved source operation: ' + name)


class RefreshSafetyTests(unittest.TestCase):
    def test_legacy_force_analysis_uses_only_reads_and_local_outputs(self):
        originals = [ROOT / 'excel_files' / f'Norwegian {role} model MB_COPY.xlsx' for role in ('production', 'flows')]
        if not all(p.exists() for p in originals):
            self.skipTest('Private reference files absent; no real workbook refresh is attempted')
        original_hashes = [digest(p) for p in originals]
        with temporary_directory('norway') as tmp:
            root = Path(tmp)
            copies = [root / p.name for p in originals]
            for source, target in zip(originals, copies):
                shutil.copyfile(source, target)
            hashes = [digest(p) for p in copies]
            state = root / 'review'
            client = ReadOnlySource()
            git_calls = []
            protected = {p.resolve() for p in copies + originals}
            guard = {'active': True}
            def audit(event, arguments):
                if not guard['active'] or event != 'open' or not isinstance(arguments[0], (str, bytes, os.PathLike)):
                    return
                path, mode, flags = arguments
                if Path(os.fsdecode(path)).resolve() in protected and (
                        mode and any(c in mode for c in 'wax+') or flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)):
                    raise AssertionError('Source workbook opened for writing')
            sys.addaudithook(audit)
            original_import = builtins.__import__
            def safe_import(name, *args, **kwargs):
                if name.split('.')[0] in ('win32com', 'xlwings', 'pythoncom'):
                    raise AssertionError('Excel automation import forbidden')
                return original_import(name, *args, **kwargs)
            def provenance(cmd, **kwargs):
                git_calls.append(cmd)
                self.assertTrue(cmd[0].endswith('git.exe'))
                self.assertIn(cmd[-2:], [['rev-parse', 'HEAD'], ['status', '--porcelain']])
                return 'audit-test\n' if cmd[-1] == 'HEAD' else ''
            with ExitStack() as stack:
                stack.callback(guard.update, active=False)
                stack.enter_context(patch('builtins.__import__', side_effect=safe_import))
                stack.enter_context(patch('norway.sources.connection', return_value=client))
                stack.enter_context(patch('norway.review.subprocess.check_output', side_effect=provenance))
                for target in ('subprocess.Popen', 'os.system', 'os.startfile'):
                    stack.enter_context(patch(target, side_effect=AssertionError('Process launch is forbidden in audit'), create=True))
                ingest(*copies, state)
                self.assertFalse(client.calls, 'Snapshot registration must not request external data')
                self.assertEqual(hashes, [digest(p) for p in copies])
                stack.enter_context(patch('norway.workbooks.parse', side_effect=AssertionError('Force analysis must not reparse Excel')))
                stack.enter_context(patch('norway.workbooks.ingest', side_effect=AssertionError('Force analysis must not ingest Excel')))
                with self.assertRaises(AssertionError):
                    copies[0].open('ab')
                # Exactly the removed button's backend branch; all original_path values refer to copies.
                bundle = review.analyse(state, '2026-10', '2026-10-19', live=True, force=True)
                history.save_run(state, bundle)
            self.assertTrue(client.calls)
            self.assertEqual({kind for kind, _ in client.calls}, {'get_series', 'scroll'})
            self.assertEqual(len(git_calls), 2)
            self.assertTrue(list((state / '.state/source_cache').rglob('*.json')))
            self.assertTrue((state / '.state/review.sqlite').is_file())
            self.assertFalse(list(state.glob('norway-*.json')), 'Refresh must not export a handoff')
            self.assertEqual(hashes, [digest(p) for p in copies])
            self.assertEqual(original_hashes, [digest(p) for p in originals])
            self.assertFalse(bundle['safety']['workbook_writes'])
            self.assertFalse(bundle['safety']['shooju_writes'])
            # Workbook-only force mode must never even request a connection.
            with patch('norway.sources.connection', side_effect=AssertionError('Unexpected external retrieval')):
                offline = review.analyse(state, '2026-10', '2026-10-19', live=False, force=True)
            self.assertEqual(offline['configuration']['mode'], 'workbook-only')


if __name__ == '__main__':
    unittest.main()

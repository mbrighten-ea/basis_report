"""Shared output scratch: ownership, isolation, failure cleanup and child scope."""
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

import report_outputs


def test_scratch_runs_are_isolated_and_removed_on_exception(tmp_path, monkeypatch):
    monkeypatch.setattr(report_outputs, 'ROOT', tmp_path)
    with report_outputs.temporary_directory('basis') as first:
        first = Path(first)
        assert first.parent == tmp_path / 'outputs/.tmp/basis'
        with pytest.raises(RuntimeError), report_outputs.temporary_directory('basis') as second:
            second = Path(second)
            assert second != first
            (second / 'evidence.txt').write_text('disposable')
            raise RuntimeError('failed run')
        assert not second.exists()
        assert first.exists()
    assert not first.exists()
    assert not (tmp_path / '.agent').exists()


@pytest.mark.parametrize('owner', ['../norway_review/.state', '/outside', 'basis/other', '.', ''])
def test_invalid_owner_is_rejected_before_creating_paths(tmp_path, monkeypatch, owner):
    monkeypatch.setattr(report_outputs, 'ROOT', tmp_path)
    with pytest.raises(ValueError):
        report_outputs.temporary_directory(owner)
    assert not (tmp_path / 'outputs').exists()


@pytest.mark.parametrize('exit_code', [0, 7])
def test_child_uses_repository_and_own_temp_without_changing_parent(tmp_path, monkeypatch, exit_code):
    monkeypatch.setattr(report_outputs, 'ROOT', tmp_path)
    (tmp_path / 'basis/tests').mkdir(parents=True)
    monkeypatch.setenv('TEMP', 'user-temp')
    monkeypatch.setenv('TMP', 'user-tmp')
    monkeypatch.setenv('TMPDIR', 'user-tmpdir')
    before = dict(os.environ)
    folders = []

    def child(command, *, cwd, env):
        assert command == [report_outputs.sys.executable, '-m', 'basis', '--help']
        assert cwd == tmp_path
        folder = Path(env['TEMP'])
        assert folder.is_dir()
        assert folder.parent == tmp_path / 'basis/tests'
        assert not folder.is_relative_to(tmp_path / 'outputs')
        assert env['TMP'] == env['TMPDIR'] == str(folder)
        assert env['PYTHONDONTWRITEBYTECODE'] == '1'
        (folder / 'generated.py').write_text('value = 1')
        folders.append(folder)
        return SimpleNamespace(returncode=exit_code)

    monkeypatch.setattr(report_outputs.subprocess, 'run', child)
    assert report_outputs.run('basis', ['-m', 'basis', '--help']) == exit_code
    assert dict(os.environ) == before
    assert not folders[0].exists()


def test_child_start_failure_also_removes_scratch(tmp_path, monkeypatch):
    monkeypatch.setattr(report_outputs, 'ROOT', tmp_path)
    (tmp_path / 'eod/tests').mkdir(parents=True)
    folders = []

    def child(*args, **kwargs):
        folders.append(Path(kwargs['env']['TEMP']))
        raise OSError('child unavailable')

    monkeypatch.setattr(report_outputs.subprocess, 'run', child)
    with pytest.raises(OSError, match='child unavailable'):
        report_outputs.run('eod', ['-m', 'eod'])
    assert not folders[0].exists()


def test_launching_source_from_outputs_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(report_outputs, 'ROOT', tmp_path)
    (tmp_path / 'norway/tests').mkdir(parents=True)
    with pytest.raises(ValueError, match='must not be executed from outputs'):
        report_outputs.run('norway', ['outputs/example.py'])

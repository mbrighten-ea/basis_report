"""Offline interface checks; all mutable application state stays in pytest scratch."""
from pathlib import Path
from contextvars import ContextVar
import socket
from tempfile import TemporaryDirectory

import pytest
from streamlit.testing.v1 import AppTest

from norway.tests.test_workbook_refresh import fixture, write_book
from norway.workbooks import ROOT


def pytest_addoption(parser):
    parser.addoption('--verification-artifacts', help='Keep inspectable evidence in this directory')


@pytest.fixture
def evidence_dir(request, tmp_path):
    value = request.config.getoption('--verification-artifacts')
    path = Path(value).resolve() if value else tmp_path / 'evidence'
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('Interface verification must not use network or launch processes')

    # Windows asyncio implements socketpair with a loopback handshake. Permit
    # that interpreter-owned IPC only; application connections still fail.
    in_socketpair = ContextVar('in_socketpair', default=False)
    original_pair, original_connect = socket.socketpair, socket.socket.connect

    def socketpair(*args, **kwargs):
        token = in_socketpair.set(True)
        try:
            return original_pair(*args, **kwargs)
        finally:
            in_socketpair.reset(token)

    def connect(sock, address):
        if in_socketpair.get():
            return original_connect(sock, address)
        return forbidden()

    monkeypatch.setattr('norway.sources.connection', forbidden)
    monkeypatch.setattr('socket.socketpair', socketpair)
    monkeypatch.setattr('socket.socket.connect', connect)
    monkeypatch.setattr('socket.socket.connect_ex', forbidden)
    monkeypatch.setattr('subprocess.Popen', forbidden)
    monkeypatch.setattr('os.system', forbidden)
    monkeypatch.setattr('os.startfile', forbidden)


@pytest.fixture
def dashboard(tmp_path, monkeypatch):
    # Reuse the established synthetic OOXML fixture, including cached formula
    # values. These small numbers are test inputs, never production findings.
    books = fixture()
    paths = {role: tmp_path / f'{role}.xlsx' for role in books}
    for role, path in paths.items():
        write_book(path, books[role])
        monkeypatch.setattr(f'norway.reporting.DEFAULT_{role.upper()}', path)
    monkeypatch.setattr('norway.review.code_version', lambda: {'files_sha256': {'fixture': 'v1'}})
    # Actuals and maintenance availability remain honest offline states. Disable
    # the optional live feed at its configuration boundary, not the UI/calculation.
    monkeypatch.setattr('norway.production_actuals.NATIONAL_SOURCE', None)
    # The application deliberately restricts review stores to outputs/. Keep
    # that safety boundary intact rather than patching its path validator.
    with TemporaryDirectory(dir=ROOT / 'outputs', prefix='browser-free-test-') as state:
        monkeypatch.setattr('norway.workbooks.DEFAULT_STATE', Path(state))
        app = AppTest.from_file(str(ROOT / 'norway/dashboard.py'), default_timeout=30)
        app.run()
        assert not app.exception, list(app.exception)
        yield app, paths

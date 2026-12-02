"""Tests may start fixture CLIs, never the user's agents or SSH services."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile

import pytest

# Isolate collection-time imports as well as each test's history lookups.
_suite_home = tempfile.TemporaryDirectory(prefix='ask-suite-home-')
os.environ['HOME'] = _suite_home.name
os.environ['CODEX_HOME'] = str(Path(_suite_home.name) / '.codex')


def pytest_collection_modifyitems(items):
    for item in items:
        if item.name == 'test_stream_worker_receives_another_message_while_work_is_still_running':
            item.add_marker(pytest.mark.skip(reason='Unix socket integration is excluded from the isolated suite'))


@pytest.fixture(autouse=True)
def history_roots(monkeypatch, tmp_path):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('CODEX_HOME', str(tmp_path / '.codex'))


@pytest.fixture(autouse=True)
def fixture_clis_only(monkeypatch, tmp_path):
    child_guard = tmp_path / 'python-guard'
    child_guard.mkdir()
    (child_guard / 'sitecustomize.py').write_text(
        'import socket\n'
        'def forbidden(*args, **kwargs):\n raise AssertionError("Real sockets are forbidden in /ask tests")\n'
        'socket.socket.connect = forbidden\nsocket.socket.bind = forbidden\n')
    monkeypatch.setenv('PYTHONPATH', str(child_guard) + os.pathsep + os.environ.get('PYTHONPATH', ''))
    def guarded(call):
        def invoke(argv, *args, **kwargs):
            if isinstance(argv, (list, tuple)) and argv:
                program = Path(str(argv[0])).name
                if program in {'claude', 'codex', 'ssh'}:
                    env = kwargs.get('env') or os.environ
                    executable = shutil.which(str(argv[0]), path=env.get('PATH'))
                    root = Path(env.get('HOME', '')).resolve()
                    temporary = root.is_relative_to(Path(tempfile.gettempdir()).resolve()) or root.is_relative_to(Path('/tmp').resolve())
                    assert program != 'ssh' and temporary and executable and Path(executable).resolve().is_relative_to(root), \
                        f'real {program} is forbidden in /ask tests; mock the adapter or supply a fixture CLI'
            return call(argv, *args, **kwargs)
        return invoke
    def no_service_connection(*args, **kwargs):
        raise AssertionError('real service connections are forbidden in /ask tests; supply a fake transport')
    monkeypatch.setattr(socket.socket, 'connect', no_service_connection)
    monkeypatch.setattr(socket.socket, 'bind', no_service_connection)
    monkeypatch.setattr(subprocess, 'run', guarded(subprocess.run))
    monkeypatch.setattr(subprocess, 'Popen', guarded(subprocess.Popen))

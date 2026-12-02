"""Collection and transfer tests use temporary homes and cannot reach agent services."""
import os
from pathlib import Path
import socket
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / 'test-support'))
import isolated_home

import pytest

@pytest.fixture(autouse=True)
def isolated_services(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / ".codex"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / ".claude"))
    monkeypatch.setenv("MOVE_SESSION_QUIET", "1")
    child_guard = tmp_path / "python-guard"
    child_guard.mkdir()
    (child_guard / "sitecustomize.py").write_text(
        'import isolated_home\nimport socket\n'
        'def forbidden(*args, **kwargs):\n raise AssertionError("Real sockets are forbidden in transfer tests")\n'
        'socket.socket.connect = forbidden\nsocket.socket.bind = forbidden\n')
    monkeypatch.setenv("PYTHONPATH", str(child_guard) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    def forbidden(*args, **kwargs):
        raise AssertionError("Real sockets are forbidden; mock the transport")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "bind", forbidden)
    def guard(call):
        def run(argv, *args, **kwargs):
            if isinstance(argv, (tuple, list)) and argv:
                assert Path(str(argv[0])).name not in {"ssh", "claude", "codex", "node"}, "Mock agent, SSH and text adapters"
            return call(argv, *args, **kwargs)
        return run
    monkeypatch.setattr(subprocess, "run", guard(subprocess.run))
    monkeypatch.setattr(subprocess, "Popen", guard(subprocess.Popen))

if __package__:
    from . import environment
else:
    import environment
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import session_registry as registry
import ask

SID = "11111111-1111-4111-8111-111111111111"


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))
    path.chmod(0o600)


@pytest.mark.parametrize("kind", ["claude", "codex"])
def test_contract_routes_without_move_skill(tmp_path, monkeypatch, kind):
    registry.machines(add=['worker'])
    registry.publish_location(SID, "worker", kind)
    monkeypatch.setattr(ask, "native_roster", lambda: [])
    monkeypatch.setattr(ask, "session_continuation", lambda *a: None)
    monkeypatch.setattr(ask, "native_self_identity", lambda: None)
    def send(args, body):
        assert args.host == "worker" and args.session == SID and body == "hello"
        raise SystemExit(0)
    monkeypatch.setattr(ask, "remote_ask", send)
    monkeypatch.setattr(sys, "argv", ["ask.py", "--session", SID, "--exact", "--message", "hello"] + (["--codex", "--host", "stale"] if kind == "codex" else []))
    with pytest.raises(SystemExit) as result:
        ask.main()
    assert result.value.code == 0
    assert not (tmp_path / ".devdroid/move-session").exists()
    assert registry.moved_id(SID[:8]) == SID


@pytest.mark.parametrize("kind", ["claude", "codex"])
def test_contract_and_legacy_move_return_and_unfinished(tmp_path, kind):
    registry.machines(add=['worker','origin'])
    record = tmp_path / ".devdroid/move-session" / SID / "record.json"
    write(record, {"host": "worker", "state": "away", "kind": kind})
    assert registry.moved_destination(SID[:8], kind) == "worker"
    registry.publish_location(SID, "", kind)
    assert registry.moved_destination(SID, kind) == ""  # neutral contract wins
    registry.publish_location(SID, "", kind, "moving")
    with pytest.raises(registry.RegistryError, match="unfinished"):
        registry.moved_destination(SID, kind)
    (tmp_path / ".devdroid/sessions" / SID / "location.json").unlink()
    write(record, {"host": "worker", "state": "sending", "kind": kind})
    with pytest.raises(registry.RegistryError, match="unfinished"):
        registry.moved_destination(SID, kind)
    write(record, {"host": "worker", "state": "home", "kind": kind})
    assert registry.moved_destination(SID, kind) == ""
    record.unlink()
    write(record.with_name("home.json"), {"kind": kind, "returned": True, "home": "user@origin"})
    assert registry.moved_destination(SID, kind) == "origin"


def test_machine_migration_is_lossless_and_only_reads_legacy_once(tmp_path):
    root = tmp_path / ".devdroid"
    write(root / "machines.json", {"version": 1, "hosts": ["existing"]})
    write(root / "text/config.json", {"host": "origin", "homeHost": "origin", "machines": ["origin", "relay", "bad host"]})
    write(root / "text/accounts/us/config.json", {"machines": ["second"]})
    write(root / "move-session" / SID / "record.json", {"host": "worker"})
    write(root / "move-session/broken/record.json", None)
    result = registry.machines(add=["new"])
    assert result["hosts"] == ["existing", "new", "origin", "relay", "second", "worker"]
    assert result["localHost"] == "origin"
    write(root / "text/config.json", {"host": "changed", "machines": ["changed"]})
    assert registry.machines() == result


def test_machine_corruption_is_not_overwritten(tmp_path):
    file = tmp_path / ".devdroid/machines.json"
    write(file, {"version": 99, "hosts": ["existing"]})
    before = file.read_bytes()
    with pytest.raises(registry.RegistryError, match="INVALID_MACHINES"):
        registry.machines(add=["new"])
    assert file.read_bytes() == before


def test_location_prefix_ambiguity_and_kind_do_not_guess(tmp_path):
    registry.publish_location(SID, "worker", "codex")
    assert registry.moved_destination(SID, "claude") is None
    registry.publish_location("11111111-2222-4222-8222-222222222222", "other", "codex")
    assert registry.moved_id(SID[:8]) is None
    assert registry.moved_destination(SID[:8], "codex") is None
    assert registry.moved_destination("../elsewhere") is None


def test_published_location_rejects_unsafe_host(tmp_path):
    write(tmp_path / ".devdroid/sessions" / SID / "location.json", {"host": "-bad", "kind": "codex", "updatedAt": 1})
    with pytest.raises(registry.RegistryError, match="INVALID_LOCATION"):
        registry.moved_destination(SID, "codex")


@pytest.mark.parametrize("value", [None, ["worker"], {"host": "worker"}])
def test_invalid_published_location_never_falls_back_to_legacy(tmp_path, value):
    write(tmp_path / ".devdroid/sessions" / SID / "location.json", value)
    write(tmp_path / ".devdroid/move-session" / SID / "record.json", {"state": "home"})
    with pytest.raises(registry.RegistryError, match="INVALID_LOCATION"):
        registry.moved_destination(SID)


def test_concurrent_python_and_node_additions_are_preserved(tmp_path):
    import os
    import subprocess
    node_adapter = Path(__file__).resolve().parents[4] / "text/engine/lib/machines.cjs"
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    processes = []
    for i in range(6):
        host = "worker" + str(i)
        if i % 2:
            argv = ["node", "-e", "require(process.argv[1]).machines({add:[process.argv[2]]})", str(node_adapter), host]
        else:
            argv = [sys.executable, "-c", "import sys;sys.path.insert(0,sys.argv[1]);from session_registry import machines;machines(add=[sys.argv[2]])", str(scripts), host]
        processes.append(subprocess.Popen(argv, env={**os.environ, "HOME": str(tmp_path)}, stdout=subprocess.PIPE, stderr=subprocess.PIPE))
    for process in processes:
        output, error = process.communicate(timeout=15)
        assert process.returncode == 0, error.decode()
    assert registry.machines()["hosts"] == ["worker" + str(i) for i in range(6)]

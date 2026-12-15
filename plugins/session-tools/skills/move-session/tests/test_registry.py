if __package__:
    from . import environment
else:
    import environment
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import move_session as move
import session_registry as registry

SID = "11111111-1111-4111-8111-111111111111"


def test_save_publishes_location_and_keeps_shared_machines(tmp_path):
    with patch.object(move, "LEDGER", tmp_path / "ledger"):
        record = {"id": SID, "host": "worker", "state": "sending", "kind": "codex"}
        move.save_record(record)
        assert (tmp_path / 'ledger' / SID / 'record.json').stat().st_mode & 0o777 == 0o600
        file = tmp_path / ".devdroid/sessions" / SID / "location.json"
        assert json.loads(file.read_text())["state"] == "moving"
        record["state"] = "away"
        move.save_record(record)
        assert registry.moved_destination(SID, "codex") == "worker"
        record["state"] = "home"
        move.save_record(record)
        assert registry.moved_destination(SID, "codex") == ""
        assert registry.machines()["hosts"] == ["worker"]
        record.pop("kind")
        record["provider"] = "codex"
        move.save_record(record)
        assert json.loads(file.read_text())["kind"] == "codex"


def test_remote_contract_writer_needs_no_installed_skills(tmp_path):
    payload = registry.location_payload("origin", "claude")
    subprocess.run([sys.executable, "-c", registry.WRITE_LOCATION_PY, SID, json.dumps(payload), '["origin"]'],
                   input=Path(registry.__file__).read_text(), text=True, check=True)
    assert registry.moved_destination(SID) == "origin"
    assert registry.read_machines()['hosts'] == ['origin']
    assert (tmp_path / '.devdroid/machines.json').stat().st_mode & 0o777 == 0o600


def test_home_note_and_return_publish_the_visited_machine_location(tmp_path):
    record = {"id": SID, "host": "worker", "remote_home": "/home/visitor", "kind": "codex"}
    calls = []
    with patch.object(move, "ssh", side_effect=lambda host, command, **kw: calls.append((host, command)) or "marked returned"), \
         patch.object(move.subprocess, "run", return_value=type("Done", (), {"stdout": '{"Self":{"DNSName":"origin.example"}}'})()), \
         patch.object(move, "text_host", return_value="origin"):
        record["home_note"] = move.home_note(record)
        move.mark_returned(record)
    import shlex
    publications = [shlex.split(cmd) for host, cmd in calls if cmd.startswith("python3 -c") and "publish_location" in cmd]
    assert [json.loads(args[-2])["host"] for args in publications] == ["", "origin"]
    assert [json.loads(args[-1]) for args in publications] == [["origin"], ["origin"]]


def test_stale_text_config_without_runtime_is_optional(tmp_path):
    with patch.object(move, "TEXT_HOME", tmp_path / ".devdroid/text"), \
         patch.object(move, "text_config", return_value={"host": "origin", "homeHost": "origin"}), \
         patch.object(move, "text_request") as request:
        assert "not installed" in move.retarget_chats(SID, "worker")["skipped"]
        request.assert_not_called()

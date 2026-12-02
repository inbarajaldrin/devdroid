"""The /ask distribution reopens sessions without any transfer skill installed."""
import json
import shutil
import subprocess
import sys
from pathlib import Path


def test_standalone_ask_carries_crons(tmp_path, monkeypatch):
    scripts = tmp_path / "ask/scripts"
    shutil.copytree(Path(__file__).resolve().parents[1] / "scripts", scripts,
                    ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setenv("HOME", str(tmp_path))
    transcript = tmp_path / ".claude/projects/p/11111111-session.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text(json.dumps({"type": "attachment", "uuid": "leaf", "cwd": str(tmp_path),
        "attachment": {"type": "session_cron_carry", "tasks": [{"id": "abcdef", "prompt": "hi"}]}}) + "\n")
    code = "import ask; assert ask.carry_crons('11111111-session') == 1"
    subprocess.run([sys.executable, "-c", code], cwd=scripts, check=True, capture_output=True)
    assert json.loads(transcript.read_text().splitlines()[-1])["attachment"]["tasks"][0]["id"] == "abcdef"
    assert not (tmp_path / "move-session").exists()

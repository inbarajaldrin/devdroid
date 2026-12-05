"""Exercise the public workspace entrances against a live-harness shaped fixture."""
import environment
import json
import subprocess
from pathlib import Path

import pytest
import runtime
from career import main
from doctor import inspect
from runtime import CODE, Refused, locked, write_json
from setup import prepare, select_workspace
from workflow import Workflow
from workspace import Workspace


@pytest.fixture
def harness(tmp_path):
    root = tmp_path / "Career"
    for part in ("harness/data/postings", "harness/data/questions", "harness/data/chat", "applications/acme/2026-11_robot-intern"):
        (root / part).mkdir(parents=True)
    def put(part, value):
        (root / part).write_text(json.dumps(value))
    put("harness/data/postings/acme--robot-intern.json", {"id": "acme--robot-intern", "company": "Acme", "status": "applied",
        "materials": {"application_dir": "applications/acme/2026-11_robot-intern"}})
    for status in ("open", "answered", "dismissed"):
        put(f"harness/data/questions/{status}.json", {"id": status, "status": status, "events": [{"delivered_at": None}]})
    (root / "harness/data/chat/thread.jsonl").write_text('{"n":1,"text":"hello"}\n{"n":2')
    for name in ("profile.yml", "STATE.md", "WRITING.md"):
        (root / "harness" / name).write_text("Owner's " + name)
    return root


def snapshot(root):
    return {str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}


def test_listings_and_health_never_write_or_deliver(harness, capsys):
    before = snapshot(harness)
    assert main(["--home", str(harness), "list", "postings"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["status"] == "applied"
    assert main(["--home", str(harness), "list", "questions", "--open"]) == 0
    assert [q["id"] for q in json.loads(capsys.readouterr().out)] == ["open"]
    reader = Workspace(harness / "harness")
    assert reader.listing("applications") == [{"path": "applications/acme/2026-11_robot-intern", "company": "acme", "posting_ids": ["acme--robot-intern"]}]
    assert reader.listing("chat") == [{"n": 1, "text": "hello"}]
    for kind, name in (("profile", "profile.yml"), ("rulings", "STATE.md"), ("writing", "WRITING.md")):
        assert reader.listing(kind)["text"] == "Owner's " + name
    result = inspect(harness, offline=True, run=lambda *a, **k: pytest.fail("No external command allowed"))
    assert result["ok"] and not result["live_verified"] and result["read_only"]
    assert result["counts"] == dict(postings=1, applications=1, questions=3, chat=1, open_questions=1)
    assert before == snapshot(harness)


def test_setup_selects_in_place_and_all_workflow_writes_refuse(harness, tmp_path):
    before = snapshot(harness)
    config = tmp_path / "private/workspace.json"
    with pytest.raises(Refused) as error:
        select_workspace(harness, existing=True, config=config)
    assert error.value.code == 'MIGRATION_REQUIRED'
    assert not config.exists()
    for action in (lambda: prepare(harness), lambda: Workflow(harness),
                   lambda: write_json(harness / "data/test.json", {})):
        with pytest.raises(Refused, match="read-only"):
            action()
    with pytest.raises(Refused):
        with locked(harness / ".private"):
            pytest.fail("Lock must never be acquired")
    assert before == snapshot(harness)
    assert not (harness / "data").exists() and not (harness / ".private").exists()


def test_workspace_resolution_default_selection_override_and_invalid_config(tmp_path, monkeypatch):
    config = tmp_path / "workspace.json"
    monkeypatch.setattr(runtime, "WORKSPACE_CONFIG", config)
    monkeypatch.delenv("CAREER_HOME")
    assert runtime.workspace_home() == Path.home() / ".devdroid/career"
    selected = tmp_path / "selected"
    config.write_text(json.dumps({"version": 1, "workspace": str(selected)}))
    assert runtime.workspace_home() == Path.home() / ".devdroid/career"
    monkeypatch.setenv("CAREER_HOME", str(tmp_path / "override"))
    assert runtime.workspace_home() == tmp_path / "override"
    monkeypatch.delenv("CAREER_HOME")
    config.write_text('{"version":1,"workspace":"relative"}')
    with pytest.raises(ValueError):
        runtime.workspace_home()


def test_existing_career_users_keep_records_and_chat_shape(tmp_path):
    prepare(tmp_path, platform="linux")
    write_json(tmp_path / "data/postings/a.json", {"id": "a"})
    write_json(tmp_path / "data/chat.json", [{"n": 1, "text": "hello"}])
    (tmp_path / "data/applications/a").mkdir()
    assert Workspace(tmp_path).layout == "career"
    assert Workspace(tmp_path).listing("chat")[0]["text"] == "hello"
    assert Workspace(tmp_path).listing("applications")[0]["posting_ids"] == ["a"]


def test_missing_corrupt_and_escaping_data_refuse(harness, tmp_path):
    with pytest.raises(Refused):
        Workspace(tmp_path / "missing")
    path = harness / "harness/data/postings/acme--robot-intern.json"
    path.write_text("[]")
    with pytest.raises(Refused):
        Workspace(harness).listing("postings")
    path.unlink()
    outside = tmp_path / "outside.json"
    outside.write_text('{"id":"outside"}')
    path.symlink_to(outside)
    with pytest.raises(Refused):
        Workspace(harness).listing("postings")


def test_missing_collection_and_malformed_chat_are_not_reported_as_empty(harness):
    path = harness / "harness/data/chat/thread.jsonl"
    path.write_text('broken completed message\n')
    with pytest.raises(Refused, match="chat message"):
        Workspace(harness).listing("chat")
    assert not inspect(harness, offline=True)["ok"]
    path.write_text('')
    for q in (harness / "harness/data/questions").glob("*.json"):
        q.unlink()
    (harness / "harness/data/questions").rmdir()
    with pytest.raises(Refused, match="Missing questions"):
        Workspace(harness).listing("questions")
    assert not inspect(harness, offline=True)["ok"]


def test_browser_and_nonlisting_cli_entrances_refuse_on_harness(harness):
    from integrations import OpenCLIBrowser
    before = snapshot(harness)
    browser = OpenCLIBrowser({"account": "jobs", "live_browser_writes": "Enabled"}, root=harness,
                             runner=lambda *a: pytest.fail("No browser command allowed"))
    with pytest.raises(Refused, match="read-only"):
        browser._proof("jobs", "employer", "https://employer.invalid/apply")
    with pytest.raises(Refused, match="read-only"):
        main(["--home", str(harness), "open"])
    assert snapshot(harness) == before


def test_cli_mutation_refuses_before_any_harness_change(harness):
    before = snapshot(harness)
    result = subprocess.run(["python3", str(CODE / "tools/career.py"), "--home", str(harness), "fill", "acme--robot-intern"], capture_output=True, text=True)
    assert result.returncode == 1 and json.loads(result.stderr)["code"] == "WORKSPACE_READ_ONLY"
    assert before == snapshot(harness)


def test_opencli_version_has_only_the_sign_in_pin():
    assert "opencli" not in json.loads((CODE / "dependencies.json").read_text())["runtime"]
    runtime_script = (CODE / "scripts/browser-runtime.mjs").read_text()
    assert "pins.opencli.version" in runtime_script


@pytest.mark.parametrize("site", ["employer-one", "employer-two"])
def test_shared_jobs_login_uses_each_sites_own_proof(tmp_path, monkeypatch, site):
    from integrations import OpenCLIBrowser
    entry = tmp_path / "sign-in.mjs"
    entry.write_text("// fixture")
    monkeypatch.setenv("SIGN_IN_SCRIPT", str(entry))
    settings = {"account": "jobs", "live_browser_writes": "Enabled"}
    calls = []
    def runner(argv):
        calls.append(argv)
        if argv[1].endswith("browser-runtime.mjs"):
            return json.dumps({"ok": True, "data": {"binary": "/fixture/opencli", "version": "2.0.3"}})
        return json.dumps({"ok": True, "data": {"account": "jobs", "site": site, "status": "browser-context", "contextId": "shared-context", "origin":"https://employer.invalid", "resource":"https://employer.invalid/apply", "action":"read", "granted":False}})
    browser = OpenCLIBrowser(settings, root=tmp_path, runner=runner)
    assert browser._proof("jobs", site, "https://employer.invalid/apply") == "shared-context"
    assert calls[-1][2:] == ["context", "jobs", "--site", site, "--url", "https://employer.invalid/apply", "--action", "read"]
    with pytest.raises(Refused, match="owned browser"):
        browser._proof("jobs", "uncovered-site", "https://employer.invalid/apply")


def test_open_question_listing_excludes_retained_merged_threads(harness):
    from workspace import Workspace
    source=harness/'harness/data/questions/merged-thread.json'
    source.write_text(json.dumps({'id':'merged-thread','status':'open','merged_into':'current-thread'}))
    before=snapshot(harness)
    workspace=Workspace(harness)
    assert 'merged-thread' in {row['id']for row in workspace.listing('questions')}
    assert 'merged-thread' not in {row['id']for row in workspace.listing('questions',open_only=True)}
    assert snapshot(harness)==before

"""Transfer boundary tests use temporary Codex homes; never the user's sessions."""
import base64
import fcntl
import importlib.util
import json
from pathlib import Path
import sqlite3
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/codex_move.py"
SPEC = importlib.util.spec_from_file_location("codex_move", SCRIPT)
codex = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(codex)

SID = "019abcdef-1234-7123-8123-123456789abc"[1:]
MAC = "/Users/test/a project"
REMOTE = "/home/test/a project"


def rollout(cwd=MAC):
    return [
        {"type": "session_meta", "ordinal": 0, "payload": {"id": SID, "cwd": cwd,
            "runtime_workspace_roots": [cwd], "model_provider": "openai", "history_mode": "paginated"}},
        {"type": "turn_context", "ordinal": 1, "payload": {"cwd": cwd, "turn_id": "turn-1",
            "model": "gpt-test", "effort": "high", "approval_policy": "never",
            "sandbox_policy": {"type": "workspace-write", "writable_roots": [cwd + "/extra"]}}},
        {"type": "response_item", "ordinal": 2, "payload": {"type": "message", "role": "user",
            "content": [{"type": "input_text", "text": cwd + "/do not rewrite history"}]}},
        {"type": "response_item", "ordinal": 3, "payload": {"type": "reasoning", "encrypted_content": "OPAQUE"}},
    ]


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.home = self.root / "codex"
        self.path = self.home / "sessions/2026/11/27" / ("rollout-test-" + SID + ".jsonl")
        self.backup = self.root / "trip/before.jsonl"

    def tearDown(self):
        self.temp.cleanup()

    def append(self, store, before, tail, path=None):
        return store.append(str(path or self.path), codex.digest(before), base64.b64encode(tail).decode(), str(self.backup))

    def test_create_then_append_keeps_exact_original_bytes_and_backup(self):
        before = b'{"spacing": true, "unicode": "\\u00e9"}\n'
        with codex.Store(self.home, SID) as store:
            self.append(store, b"", before)
        self.backup = self.root / "trip/second-before.jsonl"
        self.path.chmod(0o640)
        with codex.Store(self.home, SID) as store:
            self.append(store, before, b'{"next":2}\n')
        self.assertEqual(self.path.read_bytes(), before + b'{"next":2}\n')
        self.assertEqual(self.backup.read_bytes(), before)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o640)

    def test_open_thread_is_refused_across_processes(self):
        with codex.Store(self.home, SID):
            code = "import sys;sys.path.insert(0,sys.argv[1]);from codex_move import Store;Store(sys.argv[2],sys.argv[3]).__enter__()"
            result = subprocess.run([sys.executable, "-c", code, str(SCRIPT.parent), str(self.home), SID], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("is open", result.stderr)
        self.assertFalse(self.path.exists())

    def test_native_cleanup_coordination_is_respected(self):
        directory = self.home / "thread-writer-locks"
        directory.mkdir(parents=True)
        with (directory / ".coordination.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaisesRegex(codex.Refused, "maintenance"):
                with codex.Store(self.home, SID):
                    self.fail("acquired while native cleanup owns coordination")

    def test_changed_snapshot_refuses_without_creating_backup(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b'{"changed":true}\n')
        with codex.Store(self.home, SID) as store:
            with self.assertRaisesRegex(codex.Refused, "changed"):
                self.append(store, b"", b'{"extra":true}\n')
        self.assertEqual(self.path.read_bytes(), b'{"changed":true}\n')
        self.assertFalse(self.backup.exists())

    def test_partial_last_line_is_refused_without_touching_it(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b'{"partial":')
        with codex.Store(self.home, SID) as store:
            with self.assertRaisesRegex(codex.Refused, "incomplete"):
                self.append(store, self.path.read_bytes(), b'{}\n')
        self.assertEqual(self.path.read_bytes(), b'{"partial":')

    def test_symlink_to_another_thread_is_refused(self):
        self.path.parent.mkdir(parents=True)
        other = self.path.with_name("other.jsonl")
        other.write_bytes(b'{"user":true}\n')
        self.path.symlink_to(other)
        with codex.Store(self.home, SID) as store:
            with self.assertRaisesRegex(codex.Refused, "symlink"):
                self.append(store, other.read_bytes(), b'{}\n')
        self.assertEqual(other.read_bytes(), b'{"user":true}\n')

    def test_cannot_write_outside_sessions_or_to_another_uuid(self):
        with codex.Store(self.home, SID) as store:
            for target in [self.root / self.path.name, self.path.with_name("other.jsonl")]:
                with self.assertRaises(codex.Refused):
                    self.append(store, b"", b'{}\n', target)
        self.assertFalse(self.path.exists())

    def test_duplicate_active_and_archived_rollout_is_refused(self):
        for directory in ("sessions", "archived_sessions"):
            path = self.home / directory / self.path.name
            path.parent.mkdir(parents=True)
            path.write_bytes(codex.encode(rollout()))
        with codex.Store(self.home, SID) as store:
            with self.assertRaisesRegex(codex.Refused, "multiple"):
                store.snapshot()


class RoundTripTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.home = self.root / "home/.codex"
        self.remote_home = self.root / "host"
        self.remote_codex = self.remote_home / ".codex"
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.cwd = str(self.workspace)
        self.path = self.home / "sessions/2026/11/27" / ("rollout-test-" + SID + ".jsonl")
        self.path.parent.mkdir(parents=True)
        # Noncanonical JSON proves back preserves the exact source prefix.
        self.before = b"".join((json.dumps(row, indent=None) + "\n").encode() for row in rollout(self.cwd))
        self.path.write_bytes(self.before)
        self.patches = [
            patch.object(codex, "CODEX_HOME", self.home),
            patch.object(codex.move, "LEDGER", self.root / "ledger"),
            patch.object(codex.move, "rsync_binary", return_value="rsync"),
            patch.object(codex, "facts", return_value={"home": str(self.remote_home), "codex_home": str(self.remote_codex)}),
            patch.object(codex.move, "at", side_effect=self.at),
            patch.object(codex, "sync_folder", return_value=[]),
            patch.object(codex, "preflight_runtime"),
            patch.object(codex, "validate_remote_folders", side_effect=lambda host, pairs, remote, cwd: cwd),
        ]
        for mock in self.patches:
            mock.start()
        remote_home = self.remote_codex

        class TestRemoteStore(codex.Store):
            def __init__(self, host, home, sid):
                super().__init__(remote_home, sid)

        self.remote_patch = patch.object(codex, "RemoteStore", TestRemoteStore)
        self.remote_patch.start()

    def tearDown(self):
        self.remote_patch.stop()
        for mock in reversed(self.patches):
            mock.stop()
        self.temp.cleanup()

    def at(self, host, argv, **kwargs):
        if argv[:2] == ["mkdir", "-p"]:
            for path in argv[2:]:
                Path(path).mkdir(parents=True, exist_ok=True)
            return 0, "", ""
        self.fail("unexpected host operation " + repr(argv))

    def out(self, **kwargs):
        return codex.move_out(SID, "test-host", start=False, **kwargs)

    def remote_turn(self, record):
        path = Path(record["remote_transcript"])
        turn = {"type": "turn_context", "ordinal": 4, "payload": {"cwd": record["remote_cwd"], "turn_id": "remote-turn"}}
        answer = {"type": "response_item", "ordinal": 5, "payload": {"type": "message", "role": "assistant",
            "content": [{"type": "output_text", "text": "I remember the first turn"}]}}
        with path.open("ab") as stream:
            stream.write(codex.encode([turn, answer]))

    def test_round_trip_appends_only_host_turns_with_cwd_remapped(self):
        record = self.out(workspace=str(self.workspace), to_dir="~/moved-sessions/test")
        self.assertEqual(self.path.read_bytes(), self.before)
        sent = codex.records(Path(record["remote_transcript"]).read_bytes())
        self.assertEqual(sent[0]["payload"]["cwd"], record["remote_cwd"])
        self.assertEqual(sent[2], rollout(self.cwd)[2])
        self.remote_turn(record)
        result = codex.move_back(SID, start=False)
        self.assertEqual(result["returned_lines"], 2)
        self.assertTrue(self.path.read_bytes().startswith(self.before))
        self.assertEqual(codex.records(self.path.read_bytes())[-2]["payload"]["cwd"], self.cwd)
        self.assertEqual(Path(result["append"]["backup"]).read_bytes(), self.before)
        self.assertEqual(codex.load(SID)["state"], "home")

    def test_both_sides_continuing_refuses_and_keeps_both(self):
        record = self.out()
        self.remote_turn(record)
        self.path.write_bytes(self.before + codex.encode([{"type": "local-turn"}]))
        local, remote = self.path.read_bytes(), Path(record["remote_transcript"]).read_bytes()
        with self.assertRaisesRegex(codex.Refused, "continued or changed"):
            codex.move_back(SID, start=False)
        self.assertEqual(self.path.read_bytes(), local)
        self.assertEqual(Path(record["remote_transcript"]).read_bytes(), remote)
        self.assertEqual(codex.load(SID)["state"], "away")

    def test_remote_rewrites_earlier_history_refuses(self):
        record = self.out()
        path = Path(record["remote_transcript"])
        rows = codex.records(path.read_bytes())
        rows[2]["payload"]["content"][0]["text"] = "changed"
        path.write_bytes(codex.encode(rows))
        with self.assertRaisesRegex(codex.Refused, "diverge"):
            codex.move_back(SID, start=False)
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_local_open_refuses_before_remote_session_write(self):
        with codex.Store(self.home, SID):
            with self.assertRaisesRegex(codex.Refused, "is open"):
                self.out()
        self.assertEqual(list((self.remote_codex / "sessions").rglob("*.jsonl")), [])

    def test_remote_open_refuses_before_workspace_transfer(self):
        with codex.Store(self.remote_codex, SID):
            with self.assertRaisesRegex(codex.Refused, "is open"):
                self.out(workspace=str(self.workspace))
        codex.sync_folder.assert_not_called()
        self.assertIsNone(codex.move.load_record(SID))

    def test_back_refuses_if_remote_is_open(self):
        self.out()
        with codex.Store(self.remote_codex, SID):
            with self.assertRaisesRegex(codex.Refused, "is open"):
                codex.move_back(SID, start=False)
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_repeated_trip_extends_existing_remote_never_replaces_it(self):
        record = self.out()
        self.remote_turn(record)
        codex.move_back(SID, start=False)
        path = Path(record["remote_transcript"])
        before = path.read_bytes()
        result = self.out()
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(result["state"], "away")

    def test_unfinished_append_retry_does_not_duplicate_turns(self):
        record = self.out()
        self.remote_turn(record)
        original = codex.move.save_record

        def fail_after_append(value):
            if value["state"] == "home":
                raise OSError("simulated ledger failure after append")
            original(value)

        with patch.object(codex.move, "save_record", side_effect=fail_after_append):
            with self.assertRaises(OSError):
                codex.move_back(SID, start=False)
        after = self.path.read_bytes()
        result = codex.move_back(SID, start=False)
        self.assertEqual(self.path.read_bytes(), after)
        self.assertEqual(result["append"]["appended_bytes"], 0)

    def test_partial_outbound_write_recovers_by_append_only(self):
        original = codex.Store.write_tail

        def interrupt(store, path, tail):
            original(store, path, tail[:13])
            raise OSError("interrupted write")

        with patch.object(codex.Store, "write_tail", interrupt):
            with self.assertRaisesRegex(OSError, "interrupted"):
                self.out()
        failed = codex.load(SID)
        self.assertEqual(failed["state"], "sending")
        remote_path = Path(failed["remote_transcript"])
        partial = remote_path.read_bytes()
        self.assertFalse(partial.endswith(b"\n"))
        result = self.out()
        self.assertEqual(result["state"], "away")
        self.assertTrue(remote_path.read_bytes().startswith(partial))
        self.assertEqual(len(codex.records(remote_path.read_bytes())), 4)
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_partial_return_write_recovers_by_append_only(self):
        self.remote_turn(self.out())
        original = codex.Store.write_tail

        def interrupt(store, path, tail):
            original(store, path, tail[:11])
            raise OSError("interrupted return")

        with patch.object(codex.Store, "write_tail", interrupt):
            with self.assertRaisesRegex(OSError, "interrupted"):
                codex.move_back(SID, start=False)
        partial = self.path.read_bytes()
        self.assertTrue(codex.load(SID)["returning"])
        self.assertEqual(codex.load(SID)["state"], "away")
        result = codex.move_back(SID, start=False)
        self.assertEqual(result["state"], "home")
        self.assertTrue(self.path.read_bytes().startswith(partial))
        self.assertEqual(len(codex.records(self.path.read_bytes())), 6)

    def test_return_retry_can_append_more_remote_turns_after_interrupted_ledger_save(self):
        record = self.out()
        self.remote_turn(record)
        original = codex.move.save_record

        def fail_after_append(value):
            if value["state"] == "home":
                raise OSError("interrupted ledger save")
            original(value)

        with patch.object(codex.move, "save_record", side_effect=fail_after_append):
            with self.assertRaises(OSError):
                codex.move_back(SID, start=False)
        partial_result = self.path.read_bytes()
        path = Path(record["remote_transcript"])
        with path.open("ab") as stream:
            stream.write(codex.encode([{"type": "event_msg", "payload": {"type": "new-remote-record"}}]))
        result = codex.move_back(SID, start=False)
        self.assertEqual(result["state"], "home")
        self.assertTrue(self.path.read_bytes().startswith(partial_result))
        self.assertEqual(len(codex.records(self.path.read_bytes())), 7)

    def test_second_interruption_during_retry_preserves_the_previous_journal(self):
        record = self.out(workspace=str(self.workspace))
        self.remote_turn(record)
        original = codex.move.save_record

        def fail_after_append(value):
            if value["state"] == "home":
                raise OSError("interrupted ledger save")
            original(value)

        with patch.object(codex.move, "save_record", side_effect=fail_after_append):
            with self.assertRaises(OSError):
                codex.move_back(SID, start=False)
        previous_journal = codex.load(SID)["pending_append_backup"]
        before_retry = self.path.read_bytes()
        with Path(record["remote_transcript"]).open("ab") as stream:
            stream.write(codex.encode([{"type": "event_msg", "payload": {"type": "new-remote-record"}}]))
        with patch.object(codex, "sync_folder", side_effect=OSError("workspace sync interrupted")):
            with self.assertRaisesRegex(OSError, "workspace sync"):
                codex.move_back(SID, start=False)
        self.assertEqual(codex.load(SID)["pending_append_backup"], previous_journal)
        self.assertEqual(codex.move_back(SID, start=False)["state"], "home")
        self.assertTrue(self.path.read_bytes().startswith(before_retry))
        self.assertEqual(len(codex.records(self.path.read_bytes())), 7)

    def test_return_revalidates_local_workspace_symlinks(self):
        record = self.out(workspace=str(self.workspace))
        archived = self.home / "archived_sessions"
        archived.mkdir()
        user_file = archived / "another-thread.jsonl"
        user_file.write_bytes(b"protected fixture")
        self.workspace.rmdir()
        self.workspace.symlink_to(archived, target_is_directory=True)
        with self.assertRaisesRegex(codex.Refused, "session storage"):
            codex.move_back(SID, start=False)
        self.assertEqual(user_file.read_bytes(), b"protected fixture")
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_start_uses_latest_returned_model_and_permissions(self):
        record = self.out()
        row = {"type": "turn_context", "payload": {"cwd": record["remote_cwd"], "approval_policy": "never",
            "sandbox_policy": {"type": "read-only"}, "model": "new-model", "effort": "low"}}
        with Path(record["remote_transcript"]).open("ab") as stream:
            stream.write(codex.encode([row]))
        result = codex.move_back(SID, start=False)
        with patch.object(codex, "app_request", return_value={"threadId": SID}) as request:
            codex.start_thread(result)
        params = request.call_args.args[2]
        self.assertEqual(params["model"], "new-model")
        self.assertEqual(params["sandbox"], "read-only")
        self.assertEqual(params["config"]["model_reasoning_effort"], "low")

    def test_interactive_policy_changed_on_host_is_not_escalated_on_return(self):
        record = self.out()
        with Path(record["remote_transcript"]).open("ab") as stream:
            stream.write(codex.encode([{"type": "turn_context", "payload": {"cwd": record["remote_cwd"],
                "approval_policy": "on-request", "sandbox_policy": {"type": "read-only"}}}]))
        result = codex.move_back(SID, start=False)
        with patch.object(codex, "app_request") as request:
            with self.assertRaisesRegex(codex.Refused, "approval_policy=never"):
                codex.start_thread(result)
        request.assert_not_called()

    def test_start_keeps_ledger_locked_until_receipt_is_saved(self):
        def concurrent_back(record, **kwargs):
            with self.assertRaisesRegex(codex.Refused, "another move"):
                codex.move_back(SID, start=False)
            return {"status": "inProgress"}

        with patch.object(codex, "start_thread", side_effect=concurrent_back):
            codex.move_out(SID, "test-host")
        self.assertEqual(codex.load(SID)["state"], "away")

    def test_new_image_under_cwd_returns_even_without_workspace(self):
        record = self.out(cwd="~/moved-sessions/already-there")
        image = Path(record["remote_cwd"]) / "image.png"
        image.write_bytes(b"a disposable image fixture")
        row = {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [
            {"type": "input_image", "image_url": "file://" + str(image)}]}}
        with Path(record["remote_transcript"]).open("ab") as stream:
            stream.write(codex.encode([row]))

        def copy_asset(*args):
            source, destination = args[-2:]
            self.assertTrue(source.startswith("test-host:"))
            Path(destination).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source.split(":", 1)[1], destination)
            return ["copied image fixture"]

        with patch.object(codex.move, "rsync", side_effect=copy_asset):
            codex.move_back(SID, start=False)
        url = codex.records(self.path.read_bytes())[-1]["payload"]["content"][0]["image_url"]
        self.assertEqual(Path(url.removeprefix("file://")).read_bytes(), image.read_bytes())
        self.assertIn("/assets/from-host-", url)

    def test_common_ledger_shape(self):
        record = self.out(workspace=str(self.workspace))
        self.assertEqual(record["kind"], "codex")
        self.assertEqual(record["workspace"], record["folders"][0])
        for key in ("id", "title", "state", "host", "moved_at"):
            self.assertTrue(record[key])
        self.assertEqual(codex.move_back(SID, start=False)["state"], "home")
        self.assertTrue(codex.load(SID)["returned_at"])

    def test_preflight_auth_failure_sends_no_files(self):
        with patch.object(codex, "facts", side_effect=codex.Refused("not signed in")):
            with self.assertRaisesRegex(codex.Refused, "signed in"):
                self.out(workspace=str(self.workspace))
        codex.sync_folder.assert_not_called()
        self.assertFalse(self.remote_home.exists())

    def test_wrong_workspace_and_mutually_exclusive_destination_refuse(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        with self.assertRaisesRegex(codex.Refused, "contain"):
            self.out(workspace=str(elsewhere))
        with self.assertRaisesRegex(codex.Refused, "cannot be combined"):
            self.out(workspace=str(self.workspace), cwd="~/there")

    def test_runtime_owned_dynamic_tools_refuse_before_transfer(self):
        db = sqlite3.connect(self.home / "state_5.sqlite")
        db.execute("create table thread_dynamic_tools(thread_id text)")
        db.execute("insert into thread_dynamic_tools values (?)", (SID,))
        db.commit()
        db.close()
        with self.assertRaisesRegex(codex.Refused, "thread_dynamic_tools"):
            self.out()
        codex.sync_folder.assert_not_called()

    def test_pending_goal_or_input_is_not_silently_lost(self):
        for database, schema, insertion in [
            ("goals_1.sqlite", "create table thread_goals(thread_id text,status text)",
             "insert into thread_goals values (?, 'paused')"),
            ("queue_1.sqlite", "create table queued_items(thread_id text)",
             "insert into queued_items values (?)")]:
            with self.subTest(database=database):
                db = sqlite3.connect(self.home / database)
                db.execute(schema)
                db.execute(insertion, (SID,))
                db.commit()
                db.close()
                with self.assertRaisesRegex(codex.Refused, "pending"):
                    self.out()
                # Only these temporary fixtures are removed between subtests.
                (self.home / database).unlink()

    def test_subagent_source_metadata_requires_its_parent_runtime(self):
        rows = rollout(self.cwd)
        rows[0]["payload"]["source"] = {"subagent": {"thread_spawn": {"parent_thread_id": "parent"}}}
        self.path.write_bytes(codex.encode(rows))
        with self.assertRaisesRegex(codex.Refused, "owning runtime"):
            self.out()

    def test_child_and_attached_runtime_rows_are_refused(self):
        database = self.home / "state_5.sqlite"
        for schema, insertion in [
            ("create table thread_spawn_edges(parent_thread_id text,child_thread_id text)",
             "insert into thread_spawn_edges values ('another-parent',?)"),
            ("create table threads(id text,attached_thread_parent_id text)",
             "insert into threads values (?,'another-parent')")]:
            with self.subTest(schema=schema):
                db = sqlite3.connect(database)
                db.execute(schema)
                db.execute(insertion, (SID,))
                db.commit()
                db.close()
                with self.assertRaisesRegex(codex.Refused, "runtime"):
                    self.out()
                database.unlink()  # this test's temporary database only


class PolicyTests(unittest.TestCase):
    def test_structured_paths_travel_and_history_stays_written(self):
        before = rollout()
        before[0]["payload"]["base_instructions"] = {"text": MAC + "/this is instruction text"}
        after = codex.remap(before, [(MAC, REMOTE)])
        self.assertEqual(after[0]["payload"]["runtime_workspace_roots"], [REMOTE])
        self.assertEqual(after[1]["payload"]["sandbox_policy"]["writable_roots"], [REMOTE + "/extra"])
        self.assertEqual(after[2:], before[2:])
        self.assertEqual(after[0]["payload"]["base_instructions"], before[0]["payload"]["base_instructions"])
        self.assertEqual(before[0]["payload"]["cwd"], MAC)

    def test_image_assets_are_remapped_without_rewriting_text(self):
        before = rollout()
        before[2]["payload"]["content"].append({"type": "input_image", "image_url": "file:///tmp/a.png"})
        after = codex.remap(before, [("/tmp/a.png", "/host/b.png")])
        self.assertEqual(codex.asset_paths(before), ["/tmp/a.png"])
        self.assertEqual(after[2]["payload"]["content"][-1]["image_url"], "file:///host/b.png")
        self.assertEqual(after[2]["payload"]["content"][0], before[2]["payload"]["content"][0])

    def test_settings_keep_permission_model_and_effort(self):
        result = codex.settings(rollout())
        self.assertEqual(result["sandbox"], "workspace-write")
        self.assertEqual(result["approvalPolicy"], "never")
        self.assertEqual(result["model"], "gpt-test")
        self.assertEqual(result["config"]["model_reasoning_effort"], "high")
        self.assertEqual(result["config"]["thread_unload_delay_secs"], 0)

    def test_nonstandard_sandbox_and_runtime_tools_are_refused(self):
        rows = rollout()
        rows[1]["payload"]["sandbox_policy"]["type"] = "custom"
        with self.assertRaisesRegex(codex.Refused, "sandbox"):
            codex.settings(rows)
        rows = rollout()
        rows[0]["payload"]["dynamic_tools"] = [{"name": "editor_tool"}]
        with self.assertRaisesRegex(codex.Refused, "dynamic tools"):
            codex.settings(rows)

    def test_no_git_directory_is_copied_for_ordinary_folders(self):
        with patch.object(codex.move, "is_repo", return_value=False), patch.object(codex.move, "rsync") as rsync:
            codex.sync_folder({"local": "/tmp/source", "remote": "/tmp/target"}, "host", Path("/tmp/trip"), "/tmp/backup")
        self.assertIn("--exclude=.git", rsync.call_args.args)

    def test_existing_repositories_use_shared_git_sync(self):
        with patch.object(codex.move, "is_repo", return_value=True), patch.object(codex.move, "git", return_value=(0, "refs/heads/main\n", "")), patch.object(codex.move, "git_sync") as sync:
            codex.sync_folder({"local": "/repo/a", "remote": "/repo/b"}, "host", Path("/tmp/trip"), "/backup")
        self.assertEqual(sync.call_args.args[:2], ((None, "/repo/a"), ("host", "/repo/b")))

    def test_wrong_account_refuses_before_any_rollout_is_sent(self):
        with patch.object(codex, "app_request", return_value={"userId": "other", "workspaceRouting": {"chatgptAccountId": "other"}}):
            with self.assertRaisesRegex(codex.Refused, "account differs"):
                codex.preflight_runtime({"resume": {}, "owner": {"user": "me", "account": "mine"}}, "host")

    def test_unavailable_model_refuses_before_any_rollout_is_sent(self):
        with patch.object(codex, "app_request", return_value={"data": [{"model": "another-model"}]}):
            with self.assertRaisesRegex(codex.Refused, "does not advertise"):
                codex.preflight_runtime({"resume": {"model": "missing"}}, "host")

    def test_local_archived_session_folder_is_never_a_workspace(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / ".codex"
            archived = home / "archived_sessions"
            archived.mkdir(parents=True)
            with patch.object(codex, "CODEX_HOME", home):
                with self.assertRaisesRegex(codex.Refused, "session storage"):
                    codex.folder_pair(str(archived), None, "/host")

    def test_remote_symlink_into_archived_sessions_is_refused(self):
        remote = {"home": "/home/test", "codex_home": "/home/test/.codex"}
        canonical = ["/home/test/.codex/archived_sessions", "/home/test/.codex/archived_sessions",
                     "/home/test/.codex/sessions", "/home/test/.codex/archived_sessions", "/home/test/.claude/projects"]
        with patch.object(codex.move, "at", return_value=(0, json.dumps(canonical), "")):
            with self.assertRaisesRegex(codex.Refused, "session storage"):
                codex.validate_remote_folders("host", [{"local": "/tmp/x", "remote": "/symlink"}], remote, "/symlink")

    def test_unattended_start_refuses_interactive_approvals(self):
        # Checked against the latest rollout, rather than an outbound ledger snapshot.
        rows = rollout()
        rows[1]["payload"]["approval_policy"] = "on-request"
        self.assertEqual(codex.settings(rows)["approvalPolicy"], "on-request")


class ObserverTests(unittest.TestCase):
    def test_detached_observer_keeps_subscription_until_real_completion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            events, release = root / "events.jsonl", root / "release.json"
            protocol = root / "protocol.py"
            protocol.write_text("""
import json,time
from pathlib import Path
events=Path(EVENT_PATH)
def log(method):
 with events.open('a') as stream: stream.write(json.dumps(method)+'\\n')
class Client:
 def request(self,method,params):
  log(method)
  if method=='thread/resume':return {'thread':{'id':THREAD_ID}}
  if method=='turn/start':return {'turn':{'id':'test-turn','status':'inProgress'}}
  return {}
 def receive(self,deadline):
  end=time.monotonic()+10
  while not Path(RELEASE_PATH).exists():
   if time.monotonic()>end:raise RuntimeError('test release never arrived')
   time.sleep(0.02)
  return json.loads(Path(RELEASE_PATH).read_text())
 def close(self):log('close')
def connect_app_server():return Client()
""".replace("EVENT_PATH", repr(str(events))).replace("RELEASE_PATH", repr(str(release)))
                .replace("THREAD_ID", repr(SID)))
            with patch.object(codex.codex_fork, "__file__", str(protocol)):
                result = codex.app_request(None, "thread/resume", {"threadId": SID}, text="continue",
                                           background_dir=str(root / "observer"))
            self.assertEqual(result["status"], "inProgress")
            self.assertEqual(events.read_text().splitlines(), ['"thread/resume"', '"turn/start"'])
            release.write_text(json.dumps({"method": "turn/completed", "params": {"turn": {
                "id": "test-turn", "status": "completed", "items": []}}}))
            deadline = time.monotonic() + 10
            while not events.read_text().endswith('"close"\n'):
                if time.monotonic() > deadline:
                    self.fail("observer never closed its completed subscription")
                time.sleep(0.02)
            completed = json.loads(Path(result["completionFile"]).read_text())
            self.assertEqual(completed["status"], "completed")
            self.assertIn('"thread/unsubscribe"', events.read_text())


if __name__ == "__main__":
    unittest.main()

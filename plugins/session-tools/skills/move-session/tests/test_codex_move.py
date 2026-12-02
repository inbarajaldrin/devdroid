"""Transfer boundary tests use temporary Codex homes; never the user's sessions."""
import base64
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import shlex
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
        before = ('{"type":"session_meta", "payload":{"id":"' + SID +
                  '"}, "spacing": true, "unicode": "\\u00e9"}\n').encode()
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

    def test_native_revision_pointer_and_inherited_history_are_exported_without_replacing_files(self):
        self.path.parent.mkdir(parents=True)
        old = codex.encode(rollout())
        self.path.write_bytes(old)
        revised = self.path.with_name(self.path.stem + "_00000001-0001-7000-8000-000000000003.jsonl")
        header = rollout()[0]
        header["ordinal"] = 3
        header["payload"]["history_base"] = {"thread_id": SID, "end_ordinal_exclusive": 3}
        revised.write_bytes(codex.encode([header, {"type": "event_msg", "ordinal": 4, "payload": {"type": "settings"}}]))
        db = sqlite3.connect(self.home / "state_5.sqlite")
        db.execute("create table threads(id text,rollout_path text)")
        db.execute("insert into threads values (?,?)", (SID, str(revised)))
        db.commit()
        db.close()
        before_revision = revised.read_bytes()
        store = codex.Store(self.home, SID)
        exported = store.export()
        portable = codex.records(base64.b64decode(exported["portable_data"]))
        self.assertEqual(store.path(), revised)
        self.assertNotIn("history_base", portable[0]["payload"])
        self.assertEqual(portable[2]["payload"]["content"], rollout()[2]["payload"]["content"])
        self.assertEqual([row["ordinal"] for row in portable], list(range(len(portable))))
        self.assertEqual(self.path.read_bytes(), old)
        self.assertEqual(revised.read_bytes(), before_revision)

    def test_wrong_uuid_in_rollout_header_is_refused(self):
        self.path.parent.mkdir(parents=True)
        data = rollout()
        data[0]["payload"]["id"] = "00000001-0001-7000-8000-000000000099"
        self.path.write_bytes(codex.encode(data))
        with self.assertRaisesRegex(codex.Refused, "metadata"):
            codex.Store(self.home, SID).snapshot()


    def test_hard_link_cannot_append_to_another_rollout(self):
        self.path.parent.mkdir(parents=True)
        other = self.path.with_name("real-other.jsonl")
        before = codex.encode(rollout())
        other.write_bytes(before)
        self.path.hardlink_to(other)
        with codex.Store(self.home, SID) as store:
            with self.assertRaisesRegex(codex.Refused, "one link"):
                self.append(store, before, b'{}\n')
        self.assertEqual(other.read_bytes(), before)

    def test_change_between_journal_and_write_is_refused(self):
        self.path.parent.mkdir(parents=True)
        before = codex.encode(rollout())
        self.path.write_bytes(before)
        original = codex.Store.write_tail
        def race(store, path, tail):
            with path.open("ab") as stream:
                stream.write(b'{"external":true}\n')
            original(store, path, tail)
        with codex.Store(self.home, SID) as store, patch.object(codex.Store, "write_tail", race):
            with self.assertRaisesRegex(codex.Refused, "changed at append"):
                self.append(store, before, b'{"move":true}\n')
        self.assertEqual(self.path.read_bytes(), before + b'{"external":true}\n')
        self.assertEqual(self.backup.read_bytes(), before)

    def test_creation_race_never_appends_to_the_new_file(self):
        original = codex.Store.write_tail
        unexpected = codex.encode(rollout()) + b'{"external":true}\n'
        def race(store, path, tail):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(unexpected)
            original(store, path, tail)
        with codex.Store(self.home, SID) as store, patch.object(codex.Store, "write_tail", race):
            with self.assertRaises(FileExistsError):
                self.append(store, b"", codex.encode(rollout()))
        self.assertEqual(self.path.read_bytes(), unexpected)

    def test_write_boundary_rejects_wrong_thread_metadata(self):
        rows = rollout()
        rows[0]["payload"]["id"] = "another-thread"
        with codex.Store(self.home, SID) as store:
            with self.assertRaisesRegex(codex.Refused, "metadata"):
                self.append(store, b"", codex.encode(rows))
        self.assertFalse(self.path.exists())

    def test_service_analysis_reads_complete_calls_without_altering_a_live_partial_tail(self):
        self.path.parent.mkdir(parents=True)
        before = codex.encode(rollout())
        partial = before + b'{"type":"response_item","payload":'
        self.path.write_bytes(partial)
        store = codex.Store(self.home, SID)
        self.assertEqual(base64.b64decode(store.analysis()["portable_data"]), before)
        with self.assertRaisesRegex(codex.Refused, "incomplete"):
            codex.records(base64.b64decode(store.export()["portable_data"]))
        self.assertEqual(self.path.read_bytes(), partial)

    def test_an_active_ancestor_partial_tail_after_the_fork_cutoff_is_not_needed(self):
        self.path.parent.mkdir(parents=True)
        before = codex.encode(rollout()) + b'{"still_writing":'
        self.path.write_bytes(before)
        revised = self.path.with_name(self.path.stem + "_00000001-0001-7000-8000-000000000003.jsonl")
        header = rollout()[0]
        header["ordinal"] = 3
        header["payload"]["history_base"] = {"thread_id": SID, "end_ordinal_exclusive": 3}
        revised.write_bytes(codex.encode([header]))
        with sqlite3.connect(self.home / "state_5.sqlite") as db:
            db.execute("create table threads(id text,rollout_path text)")
            db.execute("insert into threads values (?,?)", (SID, str(revised)))
        exported = codex.Store(self.home, SID).export()
        self.assertEqual(len(codex.records(base64.b64decode(exported["portable_data"]))), 3)
        self.assertEqual(self.path.read_bytes(), before)

    def test_prefix_revision_is_new_and_recovers_a_partial_copy_by_append(self):
        self.path.parent.mkdir(parents=True)
        before = codex.encode(rollout())
        self.path.write_bytes(before)
        selected = codex.encode(rollout()[:3])
        revision = self.path.with_name(self.path.stem + "_00000001-0001-7000-8000-000000000003.jsonl")
        original = codex.Store.write_tail
        def interrupt(store, path, tail):
            original(store, path, tail[:11])
            raise OSError("interrupted prefix copy")
        args = {"path": str(revision), "data": base64.b64encode(selected).decode(), "expected": codex.digest(before), "backup": str(self.backup)}
        with codex.Store(self.home, SID) as store:
            with patch.object(codex.Store, "write_tail", interrupt), self.assertRaisesRegex(OSError, "interrupted prefix"):
                store.stage_prefix(**args)
            partial = revision.read_bytes()
            store.stage_prefix(**args)
        self.assertEqual(revision.read_bytes(), selected)
        self.assertTrue(revision.read_bytes().startswith(partial))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.backup.read_bytes(), before)

    def test_prefix_revision_refuses_an_existing_file_without_its_intent(self):
        self.path.parent.mkdir(parents=True)
        before = codex.encode(rollout())
        self.path.write_bytes(before)
        revision = self.path.with_name(self.path.stem + "_00000001-0001-7000-8000-000000000003.jsonl")
        revision.write_bytes(before)
        with codex.Store(self.home, SID) as store:
            with self.assertRaisesRegex(codex.Refused, "already exists"):
                store.stage_prefix(str(revision), base64.b64encode(before).decode(), codex.digest(before), str(self.backup))
        self.assertEqual(revision.read_bytes(), before)
        self.assertFalse(self.backup.exists())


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
            patch.object(codex, "preflight_runtime", return_value=[]),
            patch.object(codex, "prepare_leaving", return_value={}),
            patch.object(codex, "readonly_store", side_effect=self.readonly),
            patch.object(codex.move, "cmux_place", return_value=None),
            patch.object(codex.move, "cmux_bin", return_value=None),
            patch.object(codex.move, "open_window", return_value="opened test window"),
            patch.object(codex.move, "open_home_window", return_value="opened test window"),
            patch.object(codex.move, "retarget_chats", return_value=None),
            patch.object(codex.move, "home_note", return_value={}),
            patch.object(codex.move, "mark_returned", return_value="marked returned"),
            patch.object(codex.move, "notify", return_value=False),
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

    def readonly(self, sid, host=None, operation="family"):
        return getattr(codex.Store(self.remote_codex if host else self.home, sid), operation)()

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

    def test_return_window_runs_dedicated_codex_with_current_settings(self):
        record = self.out()
        rows = rollout(record["remote_cwd"])
        rows[1]["payload"].update(model="returned-model", effort="low", approvals_reviewer="user")
        with Path(record["remote_transcript"]).open("ab") as stream:
            stream.write(codex.encode([rows[1]]))
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        executable = fake_bin / "codex"
        # The native TUI rejects conflicting explicit features on the shared server.
        executable.write_text("#!" + sys.executable + "\n" + '''
import json, os, sys
if '--no-daemon' not in sys.argv:
    sys.exit('This session requires computer_use to be enabled')
assert '--remote' not in sys.argv
print(json.dumps({'args': sys.argv[1:], 'home': os.environ['HOME']}))
''')
        executable.chmod(0o700)
        prompt = "Continue `literal` $HOME $(false) 'quoted'\nnext line"
        launches = []
        def open_window(record, attach):
            done = subprocess.run(attach, shell=True, capture_output=True, text=True,
                                  env={**os.environ, "HOME": str(self.root / "home"),
                                       "PATH": str(fake_bin) + os.pathsep + os.environ["PATH"]})
            self.assertEqual(done.returncode, 0, done.stderr)
            launches.append(json.loads(done.stdout))
            return "opened test Terminal"
        with patch.object(codex, "app_request") as api, \
                patch.object(codex.move, "open_home_window", side_effect=open_window):
            result = codex.move_back(SID, prompt=prompt)
        api.assert_not_called()
        args = launches[0]["args"]
        self.assertEqual(args[:3], ["--no-daemon", "resume", SID])
        self.assertEqual(args[args.index("--cd") + 1], self.cwd)
        self.assertEqual(args[-1], prompt)
        configs = dict(args[i + 1].split("=", 1) for i, value in enumerate(args) if value == "-c")
        self.assertEqual(json.loads(configs["model"]), "returned-model")
        self.assertEqual(json.loads(configs["model_reasoning_effort"]), "low")
        self.assertEqual(json.loads(configs["sandbox_workspace_write.writable_roots"]), [self.cwd + "/extra"])
        self.assertEqual(json.loads(configs["sandbox_mode"]), "workspace-write")
        self.assertEqual(json.loads(configs["approval_policy"]), "never")
        self.assertEqual(json.loads(configs["approvals_reviewer"]), "user")
        self.assertEqual(json.loads(configs["model_provider"]), "openai")
        self.assertEqual(launches[0]["home"], str(self.root / "home"))
        self.assertEqual(result["started"]["status"], "launchRequested")
        self.assertIn("--no-daemon", result["started"]["attach"])
        self.assertNotIn(prompt, result["started"]["attach"])
        self.assertEqual(codex.load(SID)["window"], "opened test Terminal")

    def test_return_cmux_and_reopen_use_the_dedicated_launch(self):
        self.out()
        with patch.object(codex.move, "cmux_bin", return_value="fixture-cmux"), \
                patch.object(codex.move, "land_in_cmux_here", return_value="cmux test tab") as land, \
                patch.object(codex, "app_request") as api:
            result = codex.move_back(SID)
            self.assertEqual(land.call_args.kwargs, {"attach": result["started"]["launch"], "start": False})
            self.assertEqual(shlex.split(result["started"]["launch"])[3:6], ["codex", "--no-daemon", "resume"])
            # A closed home TUI reopens through the same CLI entrance.
            with patch.object(codex, "running", return_value=None):
                reopened = codex.main(["start", SID])
            self.assertEqual(reopened["status"], "launchRequested")
            self.assertEqual(land.call_args.kwargs["attach"], reopened["launch"])
        api.assert_not_called()
        codex.move.open_home_window.assert_not_called()

    def test_return_no_start_opens_no_window_or_turn(self):
        self.out()
        with patch.object(codex, "app_request") as api:
            result = codex.move_back(SID, start=False)
        api.assert_not_called()
        self.assertNotIn("started", result)
        codex.move.open_home_window.assert_not_called()

    def test_dedicated_return_restores_name_without_loading_a_daemon_writer(self):
        self.out()
        with sqlite3.connect(self.remote_codex / "state_5.sqlite") as db:
            db.execute("create table threads(id text, name text)")
            db.execute("insert into threads values (?, ?)", (SID, "Returned thread"))
        with patch.object(codex, "app_request") as api:
            result = codex.move_back(SID)
        self.assertEqual([call.args[1] for call in api.call_args_list], ["thread/read", "thread/name/set"])
        self.assertEqual(api.call_args.args[2], {"threadId": SID, "name": "Returned thread"})
        self.assertEqual(result["started"]["name"], "Returned thread")

    def test_failed_home_window_retains_returned_history_and_reopen_command(self):
        self.out()
        with patch.object(codex, "app_request") as api, \
                patch.object(codex.move, "open_home_window", return_value="Terminal failed: fixture error"):
            result = codex.move_back(SID)
        api.assert_not_called()
        self.assertEqual(result["state"], "home")
        self.assertEqual(codex.load(SID)["window"], "Terminal failed: fixture error")
        self.assertEqual(result["started"]["status"], "launchRequested")
        self.assertIn("--no-daemon", result["started"]["attach"])
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_start_of_an_open_dedicated_thread_does_not_attach_to_the_shared_server(self):
        self.out()
        codex.move_back(SID, start=False)
        with patch.object(codex, "running", return_value={"status": "unknown"}), \
                patch.object(codex.move, "open_home_window", return_value="opened test window") as window:
            with self.assertRaisesRegex(codex.Refused, "existing Codex window"):
                codex.main(["start", SID])
        window.assert_not_called()

    def test_return_without_window_keeps_observed_headless_continuation(self):
        self.out()
        with patch.object(codex, "app_request", return_value={"threadId": SID, "status": "inProgress"}) as api:
            result = codex.move_back(SID, window=False)
        self.assertEqual(api.call_args.args[1], "thread/resume")
        self.assertIsNotNone(api.call_args.kwargs["background_dir"])
        self.assertEqual(result["started"]["status"], "inProgress")
        codex.move.open_home_window.assert_not_called()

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

    def test_canonical_message_destination_tracks_move_and_return(self):
        from session_registry import moved_destination, RegistryError
        self.out()
        self.assertEqual(moved_destination(SID[:8], "codex"), "test-host")
        codex.move_back(SID, start=False)
        self.assertEqual(moved_destination(SID, "codex"), "")
        record = codex.load(SID)
        record["state"] = "sending"
        codex.move.save_record(record)
        with self.assertRaisesRegex(RegistryError, "unfinished"):
            moved_destination(SID, "codex")

    def test_status_uses_the_shared_tolerant_kind_listing(self):
        import contextlib
        import io
        self.out()
        broken = codex.move.LEDGER / "broken" / "record.json"
        broken.parent.mkdir()
        broken.write_text("{unfinished")
        with contextlib.redirect_stdout(io.StringIO()):
            result = codex.main(["status"])
        self.assertEqual([row["id"] for row in result], [SID])
        self.assertEqual(result[0]["kind"], "codex")

    def child(self):
        sid = "00000001-0001-7000-8000-000000000002"
        rows = rollout(self.cwd)
        rows[0]["payload"].update(id=sid, parent_thread_id=SID)
        path = self.path.with_name("rollout-child-" + sid + ".jsonl")
        path.write_bytes(codex.encode(rows))
        db = sqlite3.connect(self.home / "state_5.sqlite")
        db.execute("create table thread_spawn_edges(parent_thread_id text,child_thread_id text,status text)")
        db.execute("insert into thread_spawn_edges values (?,?,'closed')", (SID, sid))
        db.commit()
        db.close()
        return sid, path

    def test_subagent_history_makes_a_round_trip_with_the_same_id(self):
        sid, path = self.child()
        before = path.read_bytes()
        result = self.out()
        child = result["family"][0]
        self.assertEqual(child["id"], sid)
        with Path(child["remote_transcript"]).open("ab") as stream:
            stream.write(codex.encode([{"type": "event_msg", "ordinal": 4, "payload": {"type": "child-answered"}}]))
        result = codex.move_back(SID, start=False)
        self.assertTrue(path.read_bytes().startswith(before))
        self.assertEqual(codex.records(path.read_bytes())[-1]["payload"]["type"], "child-answered")
        self.assertEqual(result["family_returned"][0]["id"], sid)

    def test_open_child_refuses_before_workspace_transfer(self):
        sid, path = self.child()
        with codex.Store(self.home, sid):
            with self.assertRaisesRegex(codex.Refused, "is open"):
                self.out(workspace=str(self.workspace))
        codex.sync_folder.assert_not_called()

    def test_partial_child_return_is_recovered_before_parent_commit(self):
        sid, path = self.child()
        result = self.out()
        child = result["family"][0]
        with Path(child["remote_transcript"]).open("ab") as stream:
            stream.write(codex.encode([{"type": "event_msg", "ordinal": 4, "payload": {"type": "child-answered"}}]))
        original = codex.Store.write_tail
        def interrupt(store, target, tail):
            if store.sid == sid and tail:
                original(store, target, tail[:9])
                raise OSError("child interrupted")
            original(store, target, tail)
        with patch.object(codex.Store, "write_tail", interrupt):
            with self.assertRaisesRegex(OSError, "child interrupted"):
                codex.move_back(SID, start=False)
        result = codex.move_back(SID, start=False)
        self.assertEqual(result["state"], "home")
        self.assertEqual(sum(row.get("payload", {}).get("type") == "child-answered" for row in codex.records(path.read_bytes())), 1)

    def test_keep_both_appends_host_turns_without_replacing_local_branch(self):
        result = self.out()
        self.remote_turn(result)
        with self.path.open("ab") as stream:
            stream.write(codex.encode([{"type": "response_item", "ordinal": 4, "payload": {"type": "message", "role": "user",
                "content": [{"type": "input_text", "text": "local branch"}]}}]))
        local = self.path.read_bytes()
        result = codex.move_back(SID, start=False, keep_both=True)
        self.assertTrue(self.path.read_bytes().startswith(local))
        self.assertEqual(result["merged"]["mode"], "keep-both")
        ordinals = [row["ordinal"] for row in codex.records(self.path.read_bytes())]
        self.assertEqual(ordinals, sorted(set(ordinals)))

    def test_keep_both_resolves_a_child_that_continued_on_both_machines(self):
        sid, path = self.child()
        result = self.out()
        remote = Path(result["family"][0]["remote_transcript"])
        local_row = {"type": "event_msg", "ordinal": 4, "payload": {"type": "local-child-checkpoint"}}
        remote_row = {"type": "event_msg", "ordinal": 4, "payload": {"type": "remote-child-checkpoint"}}
        with path.open("ab") as stream:
            stream.write(codex.encode([local_row]))
        before = path.read_bytes()
        with remote.open("ab") as stream:
            stream.write(codex.encode([remote_row]))
        result = codex.move_back(SID, start=False, keep_both=True)
        self.assertTrue(path.read_bytes().startswith(before))
        self.assertEqual(codex.records(path.read_bytes())[-1]["payload"]["type"], "remote-child-checkpoint")
        self.assertEqual(result["child_merges"][sid]["merged"]["mode"], "keep-both")

    def test_branch_here_preserves_an_unchanged_local_child_and_forks_the_host_child(self):
        sid, path = self.child()
        before = path.read_bytes()
        result = self.out()
        self.remote_turn(result)
        with Path(result["family"][0]["remote_transcript"]).open("ab") as stream:
            stream.write(codex.encode([{"type": "event_msg", "ordinal": 4, "payload": {"type": "host-only-child"}}]))
        def fork(record, side, trip):
            self.assertEqual(side, "there")
            return {"id": "fork-" + record["id"], "path": "saved-native-fork"}
        with patch.object(codex, "fork_branch", side_effect=fork):
            result = codex.move_back(SID, start=False, branch="here")
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertEqual(result["family_branch"]["children"][sid], "fork-" + sid)
        self.assertFalse(result["family_branch"]["ready"])

    def test_child_only_interrupted_merge_cannot_change_choice_before_replay(self):
        sid, path = self.child()
        result = self.out()
        with path.open("ab") as stream:
            stream.write(codex.encode([{"type": "event_msg", "ordinal": 4, "payload": {"type": "local-child"}}]))
        with Path(result["family"][0]["remote_transcript"]).open("ab") as stream:
            stream.write(codex.encode([{"type": "event_msg", "ordinal": 4, "payload": {"type": "host-child"}}]))
        original = codex.Store.write_tail
        def interrupt(store, target, tail):
            if store.sid == sid and tail:
                original(store, target, tail[:9])
                raise OSError("interrupted child merge")
            original(store, target, tail)
        with patch.object(codex.Store, "write_tail", interrupt):
            with self.assertRaisesRegex(OSError, "interrupted child merge"):
                codex.move_back(SID, start=False, keep_both=True)
        partial = path.read_bytes()
        with self.assertRaisesRegex(codex.Refused, "original choice"):
            codex.move_back(SID, start=False, branch="here")
        self.assertEqual(path.read_bytes(), partial)
        self.assertEqual(codex.move_back(SID, start=False, keep_both=True)["state"], "home")

    def test_unconfirmed_fork_family_survives_the_next_trip_without_starting(self):
        self.out()
        record = codex.move_back(SID, start=False)
        record["family_branch"] = {"ready": False, "parent": {"id": "pending-parent"}, "children": {"old": "new"}}
        codex.move.save_record(record)
        with patch.object(codex, "app_request") as api:
            result = self.out()
        self.assertEqual(result["family_branch"], record["family_branch"])
        api.assert_not_called()

    def test_chat_failure_does_not_skip_the_returned_note_or_its_repair(self):
        with patch.object(codex.move, "retarget_chats", side_effect=codex.Refused("engine offline")):
            record = self.out()
            codex.move.home_note.assert_called()
            record = codex.move_back(SID, start=False)
            codex.move.mark_returned.assert_called()
            result = codex.move.routes(SID)
        self.assertEqual(record["state"], "home")
        self.assertIn("error", result["chats"])
        self.assertEqual(result["note_on_test-host"], "marked returned")

    def test_branch_there_without_a_native_cut_point_refuses_before_forking(self):
        self.remote_turn(self.out())
        with self.path.open("ab") as stream:
            stream.write(codex.encode([{"type": "response_item", "payload": {"type": "message", "role": "user",
                "content": [{"type": "input_text", "text": "unmarked local continuation"}]}}]))
        before = self.path.read_bytes()
        with patch.object(codex, "app_request") as api:
            with self.assertRaisesRegex(codex.Refused, "cut point"):
                codex.move_back(SID, start=False, branch="there")
        api.assert_not_called()
        self.assertEqual(self.path.read_bytes(), before)

    def test_failed_continuation_keeps_committed_routes_and_home_note(self):
        with patch.object(codex, "start_thread", side_effect=codex.Refused("model could not start")):
            with self.assertRaisesRegex(codex.Refused, "model could not start"):
                codex.move_out(SID, "test-host")
        result = codex.load(SID)
        self.assertEqual(result["state"], "away")
        self.assertIn("model could not start", result["start_error"])
        codex.move.retarget_chats.assert_called_with(SID, "test-host", kind="codex")
        codex.move.home_note.assert_called()

    def test_return_address_exists_before_the_first_continuation_turn(self):
        def start(record, **kwargs):
            self.assertIn("home_note", record)
            codex.move.home_note.assert_called()
            codex.move.retarget_chats.assert_called_with(SID, "test-host", kind="codex")
            return {"status": "inProgress"}
        with patch.object(codex, "start_thread", side_effect=start):
            codex.move_out(SID, "test-host")

    def test_return_checks_the_hosts_current_model_before_any_fork_or_pull(self):
        record = self.out()
        remote = Path(record["remote_transcript"])
        with remote.open("ab") as stream:
            stream.write(codex.encode([{"type": "turn_context", "ordinal": 4, "payload": {
                "cwd": record["remote_cwd"], "model": "unavailable-on-home", "approval_policy": "never"}}]))
        def preflight(info, host):
            self.assertEqual(info["resume"]["model"], "unavailable-on-home")
            raise codex.Refused("home does not advertise current model")
        with patch.object(codex, "preflight_runtime", side_effect=preflight), patch.object(codex, "fork_branch") as fork:
            with self.assertRaisesRegex(codex.Refused, "current model"):
                codex.move_back(SID, start=False, branch="there")
        fork.assert_not_called()
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertEqual(codex.load(SID)["state"], "away")

    def test_return_of_a_new_interactive_policy_requires_no_start_before_copying(self):
        record = self.out()
        with Path(record["remote_transcript"]).open("ab") as stream:
            stream.write(codex.encode([{"type": "turn_context", "ordinal": 4, "payload": {
                "cwd": record["remote_cwd"], "model": "gpt-test", "approval_policy": "on-request"}}]))
        with self.assertRaisesRegex(codex.Refused, "use --no-start"):
            codex.move_back(SID)
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertEqual(codex.load(SID)["state"], "away")
        self.assertEqual(codex.move_back(SID, start=False)["state"], "home")

    def test_flattened_native_revision_uses_a_findable_name_on_a_clean_receiver(self):
        revised = self.path.with_name(self.path.stem + "_00000001-0001-7000-8000-000000000003.jsonl")
        header = rollout(self.cwd)[0]
        header.update(ordinal=4)
        header["payload"]["history_base"] = {"thread_id": SID, "end_ordinal_exclusive": 4}
        revised.write_bytes(codex.encode([header]))
        with sqlite3.connect(self.home / "state_5.sqlite") as db:
            db.execute("create table threads(id text,rollout_path text)")
            db.execute("insert into threads values (?,?)", (SID, str(revised)))
        before = revised.read_bytes()
        result = self.out()
        target = codex.Store(self.remote_codex, SID)
        self.assertEqual(str(target.path()), result["remote_transcript"])
        self.assertTrue(target.path().name.endswith("-" + SID + ".jsonl"))
        result = codex.move_back(SID, start=False)
        self.assertEqual(result["state"], "home")
        self.assertEqual(revised.read_bytes(), before)
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_native_cut_that_retains_a_local_only_row_is_refused(self):
        self.remote_turn(self.out())
        local = [
            {"type": "response_item", "ordinal": 4, "payload": {"type": "message", "role": "user",
                "content": [{"type": "input_text", "text": "local before task marker"}]}},
            {"type": "event_msg", "ordinal": 5, "payload": {"type": "task_started", "turn_id": "local-turn"}},
        ]
        with self.path.open("ab") as stream:
            stream.write(codex.encode(local))
        before = self.path.read_bytes()
        revised = self.path.with_name(self.path.stem + "_00000001-0001-7000-8000-000000000003.jsonl")
        def revert(host, operation, params, **kwargs):
            self.assertEqual(operation, "thread/revert")
            header = rollout(self.cwd)[0]
            header["ordinal"] = 5
            header["payload"]["history_base"] = {"thread_id": SID, "end_ordinal_exclusive": 5}
            revised.write_bytes(codex.encode([header]))
            with sqlite3.connect(self.home / "state_5.sqlite") as db:
                db.execute("create table threads(id text,rollout_path text)")
                db.execute("insert into threads values (?,?)", (SID, str(revised)))
            return {"thread": {"path": str(revised)}}
        with patch.object(codex, "fork_branch", return_value={"id": "saved-fork"}), patch.object(codex, "app_request", side_effect=revert):
            with self.assertRaisesRegex(codex.Refused, "exactly the shared history"):
                codex.move_back(SID, start=False, branch="there")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(codex.load(SID)["state"], "away")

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
    def test_mapped_worktree_can_fast_forward_across_a_detached_fallback_without_changing_claude_default(self):
        for follow in [False, True]:
            with self.subTest(follow_worktree=follow), tempfile.TemporaryDirectory() as directory:
                destination = {"head": "old-commit"}
                def git(root, host, *args, **kwargs):
                    if args == ("rev-parse", "--abbrev-ref", "HEAD"):
                        return 0, "HEAD\n" if root == "/src" else "feature\n", ""
                    if args == ("rev-parse", "HEAD"):
                        return 0, ("new-commit" if root == "/src" else destination["head"]) + "\n", ""
                    if args[:2] == ("diff", "HEAD"):
                        return 0, "dirty patch" if "--binary" in args else "", ""
                    if args[0] == "merge":
                        self.assertIn("--ff-only", args)
                        destination["head"] = "new-commit"
                    return 0, "", ""
                with patch.object(codex.move, "git", side_effect=git), patch.object(codex.move, "at", return_value=(0, "", "")), \
                        patch.object(codex.move, "rsync", return_value=[]):
                    result = codex.move.git_sync(("host", "/src"), (None, "/dst"), "host", Path(directory),
                                                 "--backup-dir=" + directory, follow_worktree=follow)
                self.assertEqual(destination["head"], "new-commit" if follow else "old-commit")
                self.assertEqual(result["uncommitted"] == "applied", follow)

    def test_move_control_never_steers_a_newly_active_parent(self):
        with patch.object(codex, "running", return_value={"status": "busy"}), patch.object(codex, "app_request") as api:
            with self.assertRaisesRegex(codex.Refused, "started working again"):
                codex.control_parent(SID, "close children")
        api.assert_not_called()

    def test_cmux_close_retries_with_the_explicit_known_workspace(self):
        with patch.object(codex.move, "cmux", side_effect=[codex.Refused("requires --workspace or --window"), "closed"]) as cmux:
            self.assertEqual(codex.move.cmux_close_surface("surface:4", "workspace:2"), "closed")
        self.assertEqual(cmux.call_args.args, ("close-surface", "--workspace", "workspace:2", "--surface", "surface:4"))

    def test_busy_stop_refuses_before_issuing_child_controls(self):
        with patch.object(codex, "readonly_store", return_value=[]), patch.object(codex, "running", return_value={"status": "busy"}), \
                patch.object(codex.move, "hold_for_subagents") as hold, patch.object(codex, "control_parent") as control:
            with self.assertRaisesRegex(codex.Refused, "between turns"):
                codex.prepare_leaving(SID, stop=True, subagents="stop")
        hold.assert_not_called()
        control.assert_not_called()

    def test_exit_waiter_does_not_steer_the_users_active_parent_turn(self):
        order = []
        with patch.object(codex, "readonly_store", return_value=[]), patch.object(codex, "running", side_effect=[{"status": "busy"}, None]), \
                patch.object(codex, "wait_left", side_effect=lambda *a: order.append("left")), \
                patch.object(codex.move, "hold_for_subagents", side_effect=lambda *a, **kw: order.append("children") or {}):
            codex.prepare_leaving(SID, stop=True, wait=30, subagents="stop")
        self.assertEqual(order, ["left", "children", "left"])

    def test_javascript_wrapped_patch_is_an_actual_outside_write(self):
        rows = rollout()
        patch_text = "*** Begin Patch\n*** Add File: ../extra/proof.txt\n+x\n*** End Patch"
        rows.append({"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec",
            "input": "text(await tools.apply_patch(" + json.dumps(patch_text) + "));"}})
        tools = list(codex.move.tool_uses(codex.native_tools(rows)))
        self.assertEqual(tools[-1], ("Write", {"file_path": "/Users/test/extra/proof.txt"}))

    def test_native_commands_and_patch_paths_use_the_shared_analyzer_schema(self):
        rows = rollout()
        rows += [{"type": "response_item", "payload": {"type": "function_call", "name": "exec_command",
            "arguments": json.dumps({"cmd": "nohup sleep 100 &", "workdir": MAC})}},
            {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "apply_patch",
             "input": "*** Begin Patch\n*** Add File: example.py\n+x\n*** End Patch"}}]
        tools = list(codex.move.tool_uses(codex.native_tools(rows)))
        self.assertEqual(tools[-1], ("Write", {"file_path": MAC + "/example.py"}))
        self.assertEqual(codex.move.service_claims(codex.native_tools(rows))[0]["kind"], "process")

    def test_history_prefix_ignores_native_header_and_ordinal_changes_only(self):
        old = rollout()
        new = json.loads(json.dumps(old))
        new[0]["payload"]["timestamp"] = "native revision"
        for row in new:
            row["ordinal"] += 10
        new.append({"type": "event_msg", "ordinal": 14, "payload": {"type": "new"}})
        tail = codex.continuation(old, new)
        self.assertEqual(tail[0]["ordinal"], 4)
        new[2]["payload"]["content"][0]["text"] = "rewritten conversation"
        with self.assertRaises(codex.Refused):
            codex.continuation(old, new)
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

    def test_different_account_warns_without_refusing(self):
        with patch.object(codex, "app_request", return_value={"userId": "other", "workspaceRouting": {"chatgptAccountId": "other"}}):
            warnings = codex.preflight_runtime({"resume": {}, "owner": {"user": "me", "account": "mine"}}, "host")
        self.assertIn("different ChatGPT account", warnings[0])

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
            # Closing the subscription precedes writing its completion receipt.
            while True:
                try:
                    completed = json.loads(Path(result["completionFile"]).read_text())
                    break
                except (FileNotFoundError, json.JSONDecodeError):
                    if time.monotonic() > deadline:
                        self.fail("observer never wrote its completion receipt")
                    time.sleep(0.02)
            self.assertEqual(completed["status"], "completed")
            self.assertIn('"thread/unsubscribe"', events.read_text())


if __name__ == "__main__":
    unittest.main()

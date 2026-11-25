import importlib.util
import json
import os
import unittest

os.environ["MOVE_SESSION_QUIET"] = "1"  # tests never send WhatsApp notices
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/move_session.py"
SPEC = importlib.util.spec_from_file_location("move_session", SCRIPT)
move = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(move)

MAC = "/Users/me/Projects/untitled folder/app"
LINUX = "/home/me/Projects/untitled folder/app"


def rec(n, cwd=MAC):
    return {"type": "user", "uuid": str(n), "cwd": cwd, "message": {"content": "edit " + MAC + "/x.py"}}


class TranscriptTests(unittest.TestCase):
    def test_remap_rewrites_cwd_prefix_only(self):
        records = [rec(1), rec(2, MAC + "/sub"), rec(3, MAC + "-other"), {"type": "mode"}]
        out = move.remap(records, MAC, LINUX)
        self.assertEqual([r.get("cwd") for r in out], [LINUX, LINUX + "/sub", MAC + "-other", None])
        self.assertIn(MAC, out[0]["message"]["content"])  # history text stays as written
        self.assertEqual(records[0]["cwd"], MAC)  # input untouched

    def test_round_trip_returns_only_added_lines(self):
        local = [rec(1), rec(2)]
        remote = move.remap(local, MAC, LINUX) + [rec(3, LINUX), rec(4, LINUX)]
        tail = move.extension(local, move.remap(remote, LINUX, MAC))
        self.assertEqual([r["uuid"] for r in tail], ["3", "4"])
        self.assertEqual(tail[0]["cwd"], MAC)

    def test_continued_on_both_sides_is_refused(self):
        local = [rec(1), rec(2), rec("local-only")]
        remote = [rec(1), rec(2), rec("remote-only")]
        with self.assertRaisesRegex(move.Refused, "diverge at line 3"):
            move.extension(local, remote)

    def test_shorter_remote_is_refused(self):
        with self.assertRaises(move.Refused):
            move.extension([rec(1), rec(2)], [rec(1)])

    def test_dump_is_one_compact_line_per_record(self):
        text = move.dump([rec(1), {"type": "x", "s": "é"}])
        self.assertEqual(len(text.splitlines()), 2)
        self.assertEqual(json.loads(text.splitlines()[1])["s"], "é")
        self.assertNotIn(", ", text.splitlines()[1])

    def test_permission_mode_follows_last_record(self):
        modes = [{"type": "permission-mode", "permissionMode": "plan"},
                 {"type": "permission-mode", "permissionMode": "bypassPermissions"}]
        self.assertEqual(move.permission_args(modes), ["--dangerously-skip-permissions"])
        self.assertEqual(move.permission_args(modes[:1]), ["--permission-mode", "plan"])
        self.assertEqual(move.permission_args([]), [])


class CommitTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.temp = tempfile.TemporaryDirectory()
        self.local = Path(self.temp.name) / "s.jsonl"

    def tearDown(self):
        self.temp.cleanup()

    def test_commit_keeps_exact_prefix_and_mode(self):
        before = '{"a": 1}\n{"b":2}\n'
        self.local.write_text(before)
        self.local.chmod(0o600)
        move.commit_transcript(self.local, before + move.dump([rec(3)]))
        text = self.local.read_text()
        self.assertTrue(text.startswith(before))
        self.assertEqual(json.loads(text.splitlines()[2])["uuid"], "3")
        self.assertEqual(self.local.stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.local.parent.iterdir()), [self.local])  # no temp file left



class ResolveTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.saved = move.LEDGER, move.CLAUDE_DIR
        move.LEDGER, move.CLAUDE_DIR = root / "ledger", root / ".claude"
        for sid in ("abc11111-0", "abc22222-0"):
            (move.CLAUDE_DIR / "projects/p").mkdir(parents=True, exist_ok=True)
            (move.CLAUDE_DIR / "projects/p" / (sid + ".jsonl")).write_text("")

    def tearDown(self):
        move.LEDGER, move.CLAUDE_DIR = self.saved
        self.temp.cleanup()

    def test_unique_prefix_resolves_and_ambiguous_refuses(self):
        self.assertEqual(move.resolve("abc1"), "abc11111-0")
        with self.assertRaisesRegex(move.Refused, "matches 2 sessions"):
            move.resolve("abc")
        with self.assertRaisesRegex(move.Refused, "matches 0 sessions"):
            move.resolve("zzz")


class TrustTests(unittest.TestCase):
    def test_trust_inherits_from_a_trusted_parent_only(self):
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as home:
            Path(home, ".claude.json").write_text(json.dumps({"projects": {
                "/work/repo": {"hasTrustDialogAccepted": True}, "/other": {}}}))
            with patch.object(move.Path, "home", return_value=Path(home)):
                self.assertTrue(move.trusted_here("/work/repo"))
                self.assertTrue(move.trusted_here("/work/repo/sub dir/x"))
                self.assertFalse(move.trusted_here("/work"))
                self.assertFalse(move.trusted_here("/other/x"))


def msg(uuid, parent, side=None):
    r = {"type": "user", "uuid": uuid, "parentUuid": parent, "cwd": MAC}
    if side:
        r["isSidechain"] = True
    return r


class GraftTests(unittest.TestCase):
    def test_local_turns_follow_remote_turns(self):
        shared = [msg("a", None), {"type": "mode"}, msg("b", "a")]
        remote = shared + [msg("r1", "b"), msg("r2", "r1")]
        local = shared + [msg("l1", "b"), {"type": "last-prompt", "leafUuid": "l2"}, msg("l2", "l1"),
                          msg("s1", "b", side=True)]
        k, remote_tail, local_tail = move.graft(local, remote)
        self.assertEqual(k, 3)
        self.assertEqual([r["uuid"] for r in remote_tail], ["r1", "r2"])
        parents = {r.get("uuid"): r.get("parentUuid") for r in local_tail}
        self.assertEqual(parents["l1"], "r2")   # re-linked onto the last remote message
        self.assertEqual(parents["l2"], "l1")   # inside the local branch: untouched
        self.assertEqual(parents["s1"], "b")    # side chains keep their own parent
        self.assertEqual(local[3]["parentUuid"], "b")  # input untouched

    def test_nothing_new_remotely_leaves_local_as_is(self):
        shared = [msg("a", None)]
        k, remote_tail, local_tail = move.graft(shared + [msg("l1", "a")], shared)
        self.assertEqual((k, remote_tail), (1, []))
        self.assertEqual(local_tail[0]["parentUuid"], "a")


class RsyncTests(unittest.TestCase):
    def test_picks_a_modern_rsync_or_refuses(self):
        move.rsync_binary.cache_clear()
        try:
            path = move.rsync_binary()
        except move.Refused:
            return
        import subprocess
        self.assertNotIn("openrsync", subprocess.run([path, "--version"], capture_output=True, text=True).stdout)


class LeavingTests(unittest.TestCase):
    """Leaving = between turns (idle, or shell: background command running) with no one attached."""

    def run_wait(self, states, attached, limit=3600):
        from unittest.mock import patch
        states, attached, told = iter(states), iter(attached), []
        clock = iter(range(0, 10 ** 6, 3))
        with patch.object(move, "running", side_effect=lambda sid, host=None: next(states)), \
             patch.object(move, "viewers", side_effect=lambda sid, host=None: next(attached)), \
             patch.object(move.time, "sleep"), patch.object(move.time, "monotonic", side_effect=lambda: next(clock)):
            result = move.wait_left("abcdefgh-1111", limit, host="inspiron", tell=told.append)
        return result, told

    def test_waits_while_attached_or_busy_and_tells_the_owner_once(self):
        busy, shell = {"status": "busy", "kind": "bg"}, {"status": "shell", "kind": "bg"}
        result, told = self.run_wait([busy, shell, shell, shell, shell], [0, 1, 1, 0, 0])
        self.assertEqual(result, shell)
        self.assertEqual(len(told), 1)
        self.assertIn("/exit", told[0])
        self.assertIn("on inspiron", told[0])

    def test_one_left_reading_is_not_enough(self):
        idle, busy = {"status": "idle", "kind": "bg"}, {"status": "busy", "kind": "bg"}
        result, _ = self.run_wait([idle, busy, idle, idle], [0, 0, 0, 0])
        self.assertEqual(result, idle)

    def test_a_closed_session_has_been_left(self):
        self.assertEqual(self.run_wait([None], [])[0], None)

    def test_gives_up_with_the_reason(self):
        attached = {"status": "idle", "kind": "bg"}
        with self.assertRaisesRegex(move.Refused, "not left within 5s .*still attached"):
            self.run_wait([attached] * 10, [1] * 10, limit=5)

    def test_a_dropped_connection_is_retried_not_fatal(self):
        from unittest.mock import patch
        idle = {"status": "idle", "kind": "bg"}
        calls = iter([move.Refused("ssh inspiron failed (255): timed out"), idle, idle])
        def flaky(sid, host=None):
            value = next(calls)
            if isinstance(value, Exception):
                raise value
            return value
        clock = iter(range(0, 10 ** 6, 3))
        with patch.object(move, "running", side_effect=flaky), patch.object(move, "viewers", return_value=0), \
             patch.object(move.time, "sleep"), patch.object(move.time, "monotonic", side_effect=lambda: next(clock)):
            self.assertEqual(move.wait_left("abcdefgh-1111", 3600, host="inspiron"), idle)

    def test_stop_here_accepts_a_session_with_background_commands(self):
        from unittest.mock import patch
        states = iter([{"pid": 1, "status": "shell", "kind": "bg"}, None])
        with patch.object(move, "running", side_effect=lambda sid: next(states)), \
             patch.object(move.subprocess, "run") as run:
            run.return_value.returncode = 0
            move.stop_here("abcdefgh-1111")
            self.assertEqual(run.call_args[0][0], ["claude", "stop", "abcdefgh"])

    def test_notice_is_stamped_as_the_moved_session_where_it_runs(self):
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            script = Path(d) / ".devdroid/text/runtime/scripts/text.cjs"; script.parent.mkdir(parents=True); script.write_text("")
            (Path(d) / ".devdroid/text/config.json").write_text(json.dumps({"host": "mac"}))
            env = {k: v for k, v in os.environ.items() if k != "MOVE_SESSION_QUIET"}
            env["TEXT_TARGET"] = '{"kind":"live","id":"the-caller"}'
            with patch.object(move.Path, "home", return_value=Path(d)), patch.dict(os.environ, env, clear=True), \
                 patch.object(move.subprocess, "run") as run:
                run.return_value.returncode = 0
                move.NOTICE_FOR.clear()
                move.notice_for("0f1b4f77-aaaa", host="inspiron", name="devdroid skills marketplace")
                self.assertTrue(move.notify("waiting"))
                argv, kwargs = run.call_args[0][0], run.call_args[1]
                self.assertEqual(argv[-8:], ["--uuid", "0f1b4f77-aaaa", "--agent", "claude", "--target-host", "inspiron",
                                             "--as", "devdroid skills marketplace"])
                self.assertNotIn("TEXT_TARGET", kwargs["env"])   # the caller's identity never leaks in
                move.notice_for("0f1b4f77-aaaa")                 # home again: this machine, same name
                move.notify("home")
                self.assertEqual(run.call_args[0][0][-3:], ["mac", "--as", "devdroid skills marketplace"])
            move.NOTICE_FOR.clear()

    def test_notice_is_skipped_when_quiet(self):
        self.assertFalse(move.notify("anything"))



class NameTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.temp = tempfile.TemporaryDirectory()
        self.saved = move.CLAUDE_DIR
        move.CLAUDE_DIR = Path(self.temp.name)
        (move.CLAUDE_DIR / "sessions").mkdir()

    def tearDown(self):
        move.CLAUDE_DIR = self.saved
        self.temp.cleanup()

    def test_registry_name_wins_and_travels_as_an_agent_name_record(self):
        (move.CLAUDE_DIR / "sessions/1.json").write_text(json.dumps({"sessionId": "s1", "name": "devdroid-56", "updatedAt": 5}))
        (move.CLAUDE_DIR / "sessions/2.json").write_text(json.dumps({"sessionId": "s1", "name": "devdroid-old", "updatedAt": 1}))
        records = [rec(1), {"type": "agent-name", "agentName": "devdroid skills marketplace", "sessionId": "s1"}]
        name, out = move.carry_name(records, "s1")
        self.assertEqual(name, "devdroid-56")
        self.assertEqual(out[-1], {"type": "agent-name", "agentName": "devdroid-56", "sessionId": "s1"})
        self.assertEqual(len(records), 2)  # input untouched

    def test_transcript_name_is_kept_without_a_duplicate_record(self):
        records = [rec(1), {"type": "agent-name", "agentName": "Company context inquiry", "sessionId": "s2"}]
        name, out = move.carry_name(records, "s2")
        self.assertEqual((name, len(out)), ("Company context inquiry", 2))

    def test_no_name_anywhere_adds_nothing(self):
        self.assertEqual(move.carry_name([rec(1)], "s3"), (None, [rec(1)]))


class BackgroundSessionTests(unittest.TestCase):
    def test_job_folder_is_a_sidecar_keyed_by_the_short_id(self):
        kinds = dict(move.move_sidecars(Path("/x/p/abcdefgh-1111.jsonl"), "abcdefgh-1111"))
        self.assertEqual(kinds["jobs"], move.CLAUDE_DIR / "jobs" / "abcdefgh")
        self.assertEqual(move.sidecar_at("/home/r", "jobs", "abcdefgh-1111", None), Path("/home/r/.claude/jobs/abcdefgh"))
        self.assertEqual(move.sidecar_at("/home/r", "tasks", "abcdefgh-1111", None), Path("/home/r/.claude/tasks/abcdefgh-1111"))
        self.assertEqual(move.sidecar_at("/home/r", "projects_subdir", "abcdefgh-1111", "keep"), "keep")

    def test_after_exit_stops_a_background_session_once_it_is_left(self):
        from unittest.mock import patch
        left = {"pid": 1, "status": "shell", "kind": "bg"}
        with patch.object(move, "running", return_value=left), patch.object(move, "viewers", return_value=0), \
             patch.object(move.time, "sleep"), patch.object(move, "stop_here") as stop:
            self.assertEqual(move.wait_closed("abcdefgh-1111", 3600),
                             {"stopped_here": True, "background_commands_stopped": True})
            stop.assert_called_once_with("abcdefgh-1111")

    def test_stop_here_only_stops_an_idle_background_session(self):
        from unittest.mock import patch
        with patch.object(move, "running", return_value={"pid": 1, "status": "idle", "kind": "interactive"}):
            with self.assertRaisesRegex(move.Refused, "in a terminal"):
                move.stop_here("abcdefgh-1111")
        with patch.object(move, "running", return_value={"pid": 1, "status": "busy", "kind": "bg"}):
            with self.assertRaisesRegex(move.Refused, "let it finish"):
                move.stop_here("abcdefgh-1111")
        states = iter([{"pid": 1, "status": "idle", "kind": "bg"}, None])
        with patch.object(move, "running", side_effect=lambda sid: next(states)), \
             patch.object(move.subprocess, "run") as run:
            run.return_value.returncode = 0
            move.stop_here("abcdefgh-1111")
            self.assertEqual(run.call_args[0][0], ["claude", "stop", "abcdefgh"])


class JobStateTests(unittest.TestCase):
    record = {"id": "e0d9abb3-x", "local_transcript": "/Users/me/.claude/projects/-Users-me-p/e0d9abb3-x.jsonl",
              "remote_transcript": "/home/r/.claude/projects/-home-r-moved/e0d9abb3-x.jsonl",
              "local_cwd": "/Users/me/p", "remote_cwd": "/home/r/moved", "remote_home": "/home/r"}

    def test_paths_remap_out_and_back_losslessly(self):
        from unittest.mock import patch
        state = {"cwd": "/Users/me/p", "linkScanPath": self.record["local_transcript"], "name": "robosort",
                 "providerEnv": {"PATH": "/Users/me/.local/bin:/usr/bin"}, "tokens": 3, "respawnFlags": ["--cwd", "/Users/me/p/sub"]}
        with patch.object(move.Path, "home", return_value=Path("/Users/me")):
            out = move.remap_paths(state, move.job_mapping(self.record))
            self.assertEqual(out["cwd"], "/home/r/moved")
            self.assertEqual(out["linkScanPath"], self.record["remote_transcript"])
            self.assertEqual(out["providerEnv"]["PATH"], "/home/r/.local/bin:/usr/bin")
            self.assertEqual(out["respawnFlags"], ["--cwd", "/home/r/moved/sub"])
            self.assertEqual(out["name"], "robosort")
            self.assertEqual(move.remap_paths(out, move.job_mapping(self.record, outbound=False)), state)

    def test_name_comes_from_the_job_state_when_the_registry_is_gone(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            saved, move.CLAUDE_DIR = move.CLAUDE_DIR, Path(d)
            try:
                (Path(d) / "sessions").mkdir(); (Path(d) / "jobs/e0d9abb3").mkdir(parents=True)
                (Path(d) / "jobs/e0d9abb3/state.json").write_text(json.dumps({"name": "robosort", "nameSource": "user"}))
                self.assertEqual(move.session_name("e0d9abb3-x", [{"type": "agent-name", "agentName": "other"}]), "robosort")
            finally:
                move.CLAUDE_DIR = saved

class PinNameTests(unittest.TestCase):
    def test_the_carried_name_is_marked_as_chosen_on_the_host(self):
        import subprocess, sys, tempfile
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home / ".claude/jobs/abcd1234").mkdir(parents=True)
            (home / ".claude/sessions").mkdir(parents=True)
            sid = "abcd1234-0000-4000-8000-000000000000"
            (home / ".claude/jobs/abcd1234/state.json").write_text(json.dumps({"sessionId": sid, "name": "a generated guess", "nameSource": "auto"}))
            (home / ".claude/sessions/42.json").write_text(json.dumps({"sessionId": sid, "name": "a generated guess", "nameSource": "auto"}))
            (home / ".claude/sessions/43.json").write_text(json.dumps({"sessionId": "other", "name": "keep", "nameSource": "auto"}))
            subprocess.run([sys.executable, "-", sid, "Company context"], input=move.PIN_NAME, text=True, check=True, env={"HOME": str(home)})
            for path in ("jobs/abcd1234/state.json", "sessions/42.json"):
                row = json.loads((home / ".claude" / path).read_text())
                self.assertEqual((row["name"], row["nameSource"]), ("Company context", "user"))
            self.assertEqual(json.loads((home / ".claude/sessions/43.json").read_text())["name"], "keep")



class FreshSessionTests(unittest.TestCase):
    """A resumed session must not inherit the markers of the session that started the move."""

    def test_markers_are_dropped_and_user_settings_kept(self):
        from unittest.mock import patch
        env = {"CLAUDE_CODE_CHILD_SESSION": "1", "CLAUDE_CODE_SESSION_ID": "caller", "CLAUDECODE": "1",
               "CLAUDE_EFFORT": "high", "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "64000", "HOME": "/h"}
        with patch.dict(os.environ, env, clear=True):
            clean = move.clean_env(MOVE_SESSION_WAITER="1")
        self.assertEqual(clean, {"CLAUDE_EFFORT": "high", "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "64000",
                                 "HOME": "/h", "MOVE_SESSION_WAITER": "1"})

    def test_resume_command_unsets_markers_before_claude(self):
        line = move.resume_command("0f1b4f77-x", "/Users/me/untitled folder/devdroid", ["--dangerously-skip-permissions"])
        self.assertTrue(line.startswith("unset CLAUDECODE CLAUDE_CODE_CHILD_SESSION "))
        self.assertIn("; cd '/Users/me/untitled folder/devdroid' && claude --resume 0f1b4f77-x --dangerously-skip-permissions", line)
        self.assertNotIn("env -u", line)  # env would bypass the user's claude alias


if __name__ == "__main__":
    unittest.main()

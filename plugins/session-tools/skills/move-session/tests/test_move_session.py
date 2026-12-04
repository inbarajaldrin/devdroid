if __package__:
    from . import environment
else:
    import environment
import importlib.util
import json
import os
import subprocess
import tempfile
import time
import sys
import unittest
from unittest.mock import patch

os.environ["MOVE_SESSION_QUIET"] = "1"  # tests never send WhatsApp notices
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/move_session.py"
SPEC = importlib.util.spec_from_file_location("move_session", SCRIPT)
move = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(move)

MAC = "/Users/me/Projects/untitled folder/app"
LINUX = "/home/me/Projects/untitled folder/app"


class RefusalNoticeTests(unittest.TestCase):
    def test_waiter_failure_does_not_claim_nothing_changed(self):
        with patch.dict(os.environ, {"MOVE_SESSION_WAITER":"1"}, clear=True), patch.object(move, "notify") as notify:
            move.report_refusal(move.Refused("transfer interrupted"))
        notify.assert_called_once_with("move stopped: transfer interrupted")

    def test_foreground_failure_does_not_send_a_waiter_notice(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(move, "notify") as notify:
            move.report_refusal(move.Refused("preflight failed"))
        notify.assert_not_called()

    def test_interrupted_sends_and_pulls_name_possible_copies(self):
        record = {"host":"worker", "state":"sending", "sent":{"workspace":2},
                  "workspace":{"local":MAC, "remote":LINUX},
                  "carried":[{"local":"/local/extra", "remote":"/remote/extra"}],
                  "local_transcript":"/local/session.jsonl", "remote_transcript":"/remote/session.jsonl"}
        for verb, destinations in [("out", ["worker:" + LINUX, "worker:/remote/extra", "worker:/remote/session.jsonl"]),
                                   ("back", [MAC, "/local/extra", "/local/session.jsonl"])]:
            with self.subTest(verb=verb), patch.dict(os.environ, {"MOVE_SESSION_WAITER":"1",
                    "MOVE_SESSION_WAITER_SESSION":"session", "MOVE_SESSION_WAITER_VERB":verb}, clear=True), \
                    patch.object(move, "load_record", return_value=record) as load, patch.object(move, "notify") as notify:
                move.report_refusal(move.Refused("stopped after copying"))
                load.assert_called_once_with("session")
                notice = notify.call_args.args[0]
                self.assertTrue(notice.startswith("move stopped: stopped after copying"))
                self.assertNotIn("nothing moved", notice)
                for destination in destinations:
                    self.assertIn(destination, notice)

    def test_codex_folder_destinations_are_reported(self):
        record = {"host":"worker", "workspace":MAC, "folders":[{"local":MAC, "remote":LINUX}],
                  "remote_transcript":"/remote/rollout.jsonl", "folder_changes":[{"files":1}]}
        with patch.dict(os.environ, {"MOVE_SESSION_WAITER":"1", "MOVE_SESSION_WAITER_SESSION":"thread",
                "MOVE_SESSION_WAITER_VERB":"out"}, clear=True), \
                patch.object(move, "load_record", return_value=record), patch.object(move, "notify") as notify:
            move.report_refusal(OSError("append failed"))
        self.assertIn("worker:" + LINUX, notify.call_args.args[0])

    def test_unreadable_record_preserves_the_original_refusal(self):
        with patch.dict(os.environ, {"MOVE_SESSION_WAITER":"1", "MOVE_SESSION_WAITER_SESSION":"session"}, clear=True), \
                patch.object(move, "load_record", side_effect=ValueError("invalid record")), patch.object(move, "notify") as notify:
            move.report_refusal(OSError("transfer interrupted"))
        notify.assert_called_once_with("move stopped: transfer interrupted")

    def test_detached_waiter_carries_its_session_and_direction(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(move, "LEDGER", Path(directory)), \
                patch.object(move.subprocess, "Popen") as popen:
            move.detach_waiter("session", "back", argv=["--codex", "back", "session"])
        env = popen.call_args.kwargs["env"]
        self.assertEqual(env["MOVE_SESSION_WAITER_SESSION"], "session")
        self.assertEqual(env["MOVE_SESSION_WAITER_VERB"], "back")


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
    def test_without_timestamps_local_turns_follow_remote_turns(self):
        shared = [msg("a", None), {"type": "mode"}, msg("b", "a")]
        remote = shared + [msg("r1", "b"), msg("r2", "r1")]
        local = shared + [msg("l1", "b"), {"type": "last-prompt", "leafUuid": "l2"}, msg("l2", "l1"),
                          msg("s1", "b", side=True)]
        k, remote_tail, local_tail, earlier = move.graft(local, remote)
        self.assertEqual((k, earlier), (3, "remote"))
        self.assertEqual([r["uuid"] for r in remote_tail], ["r1", "r2"])
        parents = {r.get("uuid"): r.get("parentUuid") for r in local_tail}
        self.assertEqual(parents["l1"], "r2")   # re-linked onto the last remote message
        self.assertEqual(parents["l2"], "l1")   # inside the local branch: untouched
        self.assertEqual(parents["s1"], "b")    # side chains keep their own parent
        self.assertEqual(local[3]["parentUuid"], "b")  # input untouched

    def test_nothing_new_remotely_leaves_local_as_is(self):
        shared = [msg("a", None)]
        k, remote_tail, local_tail, _ = move.graft(shared + [msg("l1", "a")], shared)
        self.assertEqual((k, remote_tail), (1, []))
        self.assertEqual(local_tail[0]["parentUuid"], "a")

    def test_the_older_block_goes_first_so_the_session_wakes_on_its_newest_turns(self):
        def at(r, ts):
            return dict(r, timestamp=ts)
        shared = [msg("a", None), msg("b", "a")]
        # the Mac copy kept going on Nov 20; the host carried on from Nov 21 to Nov 24
        local = shared + [at(msg("l1", "b"), "2026-11-20T08:15:00Z"), at(msg("l2", "l1"), "2026-11-20T08:17:00Z")]
        remote = shared + [at(msg("r1", "b"), "2026-11-21T10:00:00Z"), at(msg("r2", "r1"), "2026-11-24T21:00:00Z")]
        k, first, second, earlier = move.graft(local, remote)
        self.assertEqual(earlier, "local")
        self.assertEqual([r["uuid"] for r in first + second], ["l1", "l2", "r1", "r2"])
        self.assertEqual({r["uuid"]: r["parentUuid"] for r in second}["r1"], "l2")  # newest turns come last
        self.assertEqual(remote[2]["parentUuid"], "b")  # input untouched


class WorktreeTests(unittest.TestCase):
    def test_git_worktrees_are_excluded_from_raw_rsync(self):
        args = move.excludes()
        self.assertIn("--exclude=/.claude/worktrees/", args)
        self.assertIn("--exclude=/.git/worktrees/", args)
        self.assertIn("--exclude=node_modules", args)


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
            with patch.object(move, "running_subagents", return_value=[]):
                result = move.wait_left("abcdefgh-1111", limit, host="remote-host", tell=told.append)
        return result, told

    def test_waits_while_attached_or_busy_and_tells_the_owner_once(self):
        busy, shell = {"status": "busy", "kind": "bg"}, {"status": "shell", "kind": "bg"}
        result, told = self.run_wait([busy, shell, shell, shell, shell], [0, 1, 1, 0, 0])
        self.assertEqual(result, shell)
        self.assertEqual(len(told), 1)
        self.assertIn("/exit", told[0])
        self.assertIn("on remote-host", told[0])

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
        calls = iter([move.Refused("ssh remote-host failed (255): timed out"), idle, idle])
        def flaky(sid, host=None):
            value = next(calls)
            if isinstance(value, Exception):
                raise value
            return value
        clock = iter(range(0, 10 ** 6, 3))
        with patch.object(move, "running", side_effect=flaky), patch.object(move, "viewers", return_value=0), \
             patch.object(move.time, "sleep"), patch.object(move.time, "monotonic", side_effect=lambda: next(clock)):
            self.assertEqual(move.wait_left("abcdefgh-1111", 3600, host="remote-host"), idle)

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
            (Path(d) / ".devdroid/text/config.json").write_text(json.dumps({"host": "home-host",
                                                                            "machines": ["home-host", "remote-host"]}))
            env = {k: v for k, v in os.environ.items() if k != "MOVE_SESSION_QUIET"}
            env["TEXT_TARGET"] = '{"kind":"live","id":"the-caller"}'
            with patch.object(move.Path, "home", return_value=Path(d)), patch.dict(os.environ, env, clear=True), \
                 patch.object(move, "TEXT_HOME", Path(d) / ".devdroid/text"), \
                 patch.object(move.subprocess, "run") as run:
                run.return_value.returncode = 0
                move.NOTICE_FOR.clear()
                move.notice_for("22222222-aaaa", host="remote-host", name="Example session")
                self.assertTrue(move.notify("waiting"))
                argv, kwargs = run.call_args[0][0], run.call_args[1]
                self.assertEqual(argv[-8:], ["--uuid", "22222222-aaaa", "--agent", "claude", "--target-host", "remote-host",
                                             "--as", "Example session"])
                self.assertNotIn("TEXT_TARGET", kwargs["env"])   # the caller's identity never leaks in
                move.notice_for("22222222-aaaa")                 # home again: this machine, same name
                move.notify("home")
                self.assertEqual(run.call_args[0][0][-3:], ["home-host", "--as", "Example session"])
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
        (move.CLAUDE_DIR / "sessions/1.json").write_text(json.dumps({"sessionId": "s1", "name": "sample-session-2", "updatedAt": 5}))
        (move.CLAUDE_DIR / "sessions/2.json").write_text(json.dumps({"sessionId": "s1", "name": "sample-session-1", "updatedAt": 1}))
        records = [rec(1), {"type": "agent-name", "agentName": "Example session", "sessionId": "s1"}]
        name, out = move.carry_name(records, "s1")
        self.assertEqual(name, "sample-session-2")
        self.assertEqual(out[-1], {"type": "agent-name", "agentName": "sample-session-2", "sessionId": "s1"})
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
    record = {"id": "11111111-x", "local_transcript": "/Users/me/.claude/projects/-Users-me-p/11111111-x.jsonl",
              "remote_transcript": "/home/r/.claude/projects/-home-r-moved/11111111-x.jsonl",
              "local_cwd": "/Users/me/p", "remote_cwd": "/home/r/moved", "remote_home": "/home/r"}

    def test_paths_remap_out_and_back_losslessly(self):
        from unittest.mock import patch
        state = {"cwd": "/Users/me/p", "linkScanPath": self.record["local_transcript"], "name": "sample-project",
                 "providerEnv": {"PATH": "/Users/me/.local/bin:/usr/bin"}, "tokens": 3, "respawnFlags": ["--cwd", "/Users/me/p/sub"]}
        with patch.object(move.Path, "home", return_value=Path("/Users/me")):
            out = move.remap_paths(state, move.job_mapping(self.record))
            self.assertEqual(out["cwd"], "/home/r/moved")
            self.assertEqual(out["linkScanPath"], self.record["remote_transcript"])
            self.assertEqual(out["providerEnv"]["PATH"], "/home/r/.local/bin:/usr/bin")
            self.assertEqual(out["respawnFlags"], ["--cwd", "/home/r/moved/sub"])
            self.assertEqual(out["name"], "sample-project")
            self.assertEqual(move.remap_paths(out, move.job_mapping(self.record, outbound=False)), state)

    def test_name_comes_from_the_job_state_when_the_registry_is_gone(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            saved, move.CLAUDE_DIR = move.CLAUDE_DIR, Path(d)
            try:
                (Path(d) / "sessions").mkdir(); (Path(d) / "jobs/11111111").mkdir(parents=True)
                (Path(d) / "jobs/11111111/state.json").write_text(json.dumps({"name": "sample-project", "nameSource": "user"}))
                self.assertEqual(move.session_name("11111111-x", [{"type": "agent-name", "agentName": "other"}]), "sample-project")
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



class CmuxTests(unittest.TestCase):
    """cmux on this machine: where a session is shown, and where it lands. A stand-in replaces cmux."""

    LAYOUT = [{"ref": "workspace:2", "title": "sample-workspace", "host": None, "connected": False,
               "tabs": [{"ref": "surface:6", "tty": "ttys004"}, {"ref": "surface:29", "tty": "ttys000"}]},
              {"ref": "workspace:7", "title": "remote-host", "host": "remote-host", "connected": True,
               "tabs": [{"ref": "surface:15", "tty": None}]}]

    def test_place_is_the_tab_whose_terminal_shows_the_session(self):
        from unittest.mock import patch
        with patch.object(move, "cmux_bin", return_value="/x/cmux"), patch.object(move, "cmux_layout", return_value=self.LAYOUT), \
             patch.object(move, "local_ttys", return_value={"ttys000"}):
            self.assertEqual(move.cmux_place("22222222-x"),
                             {"workspace": "sample-workspace", "workspace_ref": "workspace:2", "tab": "surface:29", "tty": "ttys000"})
        with patch.object(move, "cmux_bin", return_value=None):
            self.assertIsNone(move.cmux_place("22222222-x"))

    def test_a_new_tab_is_found_by_comparison_then_typed_into(self):
        from unittest.mock import patch
        tabs = iter([["surface:15"], ["surface:15"], ["surface:15", "surface:31"]])
        calls = []
        with patch.object(move, "cmux_tabs", side_effect=lambda ws: next(tabs)), \
             patch.object(move, "cmux", side_effect=lambda *a, **k: calls.append(a) or "user@host:~$ "), \
             patch.object(move.time, "sleep"):
            self.assertEqual(move.cmux_new_tab("workspace:7", "claude attach 22222222"), "surface:31")
        self.assertEqual(calls[0], ("new-surface", "--workspace", "workspace:7", "--focus", "false"))
        self.assertIn(("send", "--surface", "surface:31", "claude attach 22222222"), calls)
        self.assertEqual(calls[-1], ("send-key", "--surface", "surface:31", "enter"))

    def test_home_lands_in_the_workspace_it_left_else_a_new_one_named_after_it(self):
        from unittest.mock import patch
        record = {"id": "22222222-x", "name": "Example session", "local_cwd": "/Users/me/devdroid",
                  "claude_args": [], "cmux": {"workspace": "sample-workspace"}}
        with patch.object(move, "start_here"), patch.object(move, "cmux_layout", return_value=self.LAYOUT), \
             patch.object(move, "cmux_new_tab", return_value="surface:40") as tab:
            notice=move.land_in_cmux_here(record)
            self.assertIn('surface:40',notice)
            self.assertIn('sample-workspace',notice)
            tab.assert_called_once_with("workspace:2", "claude attach 22222222")
        gone = dict(record, cmux={"workspace": "remote-host"})  # a remote workspace is never a home landing
        with patch.object(move, "start_here"), patch.object(move, "cmux_layout", return_value=self.LAYOUT), \
             patch.object(move, "cmux", return_value="OK workspace:12") as cmux:
            notice=move.land_in_cmux_here(gone)
            self.assertIn('remote-host',notice)
            self.assertIn('workspace:12',notice)
        closed = dict(record, cmux={"workspace": "sample-workspace-closed"})  # the workspace it left is gone: same title
        with patch.object(move, "start_here"), patch.object(move, "cmux_layout", return_value=self.LAYOUT), \
             patch.object(move, "cmux", return_value="OK workspace:13") as cmux:
            notice=move.land_in_cmux_here(closed)
            self.assertIn('sample-workspace-closed',notice)
            self.assertIn('workspace:13',notice)
            self.assertEqual(cmux.call_args[0], ("new-workspace", "--name", "sample-workspace-closed", "--cwd",
                                                 "/Users/me/devdroid", "--command", "claude attach 22222222", "--focus", "false"))
        nowhere = dict(record, cmux=None)  # never shown in cmux: a workspace named after the session
        with patch.object(move, "start_here"), patch.object(move, "cmux_layout", return_value=self.LAYOUT), \
             patch.object(move, "cmux", return_value="OK workspace:14") as cmux:
            notice=move.land_in_cmux_here(nowhere)
            self.assertIn('Example session',notice)
            self.assertIn('workspace:14',notice)
            self.assertEqual(cmux.call_args[0], ('new-workspace','--name','Example session','--cwd',
                                                '/Users/me/devdroid','--command','claude attach 22222222','--focus','false'))

    def test_away_tab_goes_in_the_hosts_ssh_workspace(self):
        from unittest.mock import patch
        record = {"id": "22222222-x", "host": "remote-host"}
        with patch.object(move, "cmux_layout", return_value=self.LAYOUT), \
             patch.object(move, "cmux_new_tab", return_value="surface:41") as tab:
            self.assertEqual(move.land_in_cmux_there(record), "cmux tab surface:41 in workspace remote-host")
            tab.assert_called_once_with("workspace:7", "claude attach 22222222")
        self.assertEqual(record["cmux_remote_tab"], "surface:41")

    def test_a_tab_is_closed_only_when_just_a_shell_is_left(self):
        from unittest.mock import patch
        place = {"tab": "surface:29", "tty": "ttys000", "workspace_ref": "workspace:2"}
        def ps(names):
            result = unittest.mock.MagicMock(); result.stdout = names; return result
        import unittest.mock
        with patch.object(move.subprocess, "run", return_value=ps("/usr/bin/login\n-zsh\n")), \
             patch.object(move, "cmux_tabs", return_value=["surface:6", "surface:29"]), patch.object(move, "cmux") as cmux:
            self.assertTrue(move.cmux_close_if_idle(place))
            cmux.assert_called_once_with("close-surface", "--surface", "surface:29")
        # the workspace's only tab: cmux keeps a last tab, so the workspace is closed instead
        with patch.object(move.subprocess, "run", return_value=ps("-zsh\n")), \
             patch.object(move, "cmux_tabs", return_value=["surface:29"]), patch.object(move, "cmux") as cmux:
            self.assertTrue(move.cmux_close_if_idle(place))
            cmux.assert_called_once_with("close-workspace", "--workspace", "workspace:2")
        clock = iter(range(0, 10 ** 6, 5))
        with patch.object(move.subprocess, "run", return_value=ps("-zsh\n/Users/me/.local/bin/claude\n")), \
             patch.object(move, "cmux") as cmux, patch.object(move.time, "sleep"), \
             patch.object(move.time, "monotonic", side_effect=lambda: next(clock)):
            self.assertFalse(move.cmux_close_if_idle(place))
            cmux.assert_not_called()
        # claude attach lingers after its session stops: the tab is closed once it has gone
        runs = iter([ps("-zsh\nclaude\n"), ps("-zsh\nclaude\n"), ps("/usr/bin/login\n-zsh\n")])
        with patch.object(move.subprocess, "run", side_effect=lambda *a, **k: next(runs)), \
             patch.object(move, "cmux_tabs", return_value=["surface:6", "surface:29"]), \
             patch.object(move, "cmux") as cmux, patch.object(move.time, "sleep"):
            self.assertTrue(move.cmux_close_if_idle(place))



class ModelTests(unittest.TestCase):
    """A restart names the model the session last answered with, instead of Claude's fallback."""

    def answer(self, model):
        return {"type": "assistant", "message": {"model": model}}

    def test_the_last_real_answer_names_the_model(self):
        records = [self.answer("claude-fable-5-1"), self.answer("claude-opus-5-5"), self.answer("<synthetic>"),
                   {"type": "user", "message": {"content": "hi"}}]
        self.assertEqual(move.session_model(records), "claude-opus-5-5")
        self.assertIsNone(move.session_model([{"type": "user"}]))

    def test_a_start_names_permission_model_and_name(self):
        record = {"claude_args": ["--dangerously-skip-permissions"], "model": "claude-opus-5-5",
                  "name": "Example session"}
        self.assertEqual(move.start_flags(record), ["--dangerously-skip-permissions", "--model", "claude-opus-5-5",
                                                    "--name", "Example session"])
        self.assertEqual(move.start_flags({"claude_args": []}, [self.answer("claude-sonnet-5-5")]),
                         ["--model", "claude-sonnet-5-5"])

    def test_start_here_sets_the_saved_job_state_aside_and_starts_with_flags(self):
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            saved_dir, saved_ledger = move.CLAUDE_DIR, move.LEDGER
            move.CLAUDE_DIR, move.LEDGER = Path(d) / ".claude", Path(d) / "ledger"
            try:
                state = move.CLAUDE_DIR / "jobs/22222222/state.json"; state.parent.mkdir(parents=True)
                state.write_text('{"respawnFlags": ["--model", "opus"]}')
                (state.parent / "tmp").mkdir()
                transcript = Path(d) / "t.jsonl"; transcript.write_text('{"type":"user","uuid":"u","cwd":"/w"}\n')
                record = {"id": "22222222-x", "local_cwd": d, "claude_args": ["--dangerously-skip-permissions"],
                          "model": "claude-opus-5-5", "name": "Example session",
                          "local_transcript": str(transcript)}
                opened = iter([None, {"pid": 1, "status": "idle", "kind": "bg"}])
                with patch.object(move, "running", side_effect=lambda sid: next(opened)), \
                     patch.object(move.subprocess, "run") as run:
                    run.return_value.stdout = "backgrounded · 22222222 (idle)"; run.return_value.stderr = ""
                    move.start_here(record)
                self.assertEqual(run.call_args[0][0], ["claude", "--bg", "--resume", "22222222-x",
                                                       "--dangerously-skip-permissions", "--model", "claude-opus-5-5",
                                                       "--name", "Example session"])
                self.assertFalse(state.exists())                      # set aside, so the flags start no copy
                self.assertTrue((state.parent / "tmp").is_dir())      # the job's files stay
                kept = list((move.LEDGER / "22222222-x").glob("job-state-*.json"))
                self.assertEqual(len(kept), 1)                        # never deleted
                self.assertIn("opus", kept[0].read_text())
            finally:
                move.CLAUDE_DIR, move.LEDGER = saved_dir, saved_ledger



class ChatRouteTests(unittest.TestCase):
    """A chat answered by a session names its machine; a move moves that route."""

    def bundle(self):
        return {"version": 1, "rules": [
            {"chat": "a@g.us", "label": "Example group", "target": {"kind": "live", "id": "22222222-x", "host": "remote-host"}},
            {"chat": "b@g.us", "label": "Example project", "target": {"kind": "live", "id": "22222222-x", "host": "home-host"}},
            {"chat": "c@g.us", "label": "example-project", "target": {"kind": "live", "id": "33333333-y", "host": "home-host"}},
            {"chat": "d@g.us", "label": "Personal example", "target": {"kind": "home", "homeKey": "22222222-x", "host": "home-host"}}]}

    def run_retarget(self, answers, accounts=(None,)):
        from unittest.mock import patch
        sent = []
        def request(payload, account=None):
            sent.append((payload, account))
            return answers(payload, account)
        with patch.object(move, "text_config", return_value={"host": "home-host", "homeHost": "relay-host"}), \
             patch.object(move.Path, "is_file", return_value=True), \
             patch.object(move, "text_accounts", return_value=list(accounts)), \
             patch.object(move, "text_request", side_effect=request):
            return move.retarget_chats("22222222-x", "home-host"), sent

    def test_an_ssh_alias_is_written_as_the_name_text_knows_the_machine_by(self):
        from unittest.mock import patch
        sent = []
        def request(payload, account=None):
            sent.append(payload)
            return {"ok": True, "bundle": self.bundle()} if payload["cmd"] == "rules-get" else {"ok": True, "applied": True}
        with patch.object(move, "text_config", return_value={"host": "home-host", "machines": ["home-host", "remote-host", "dual-a4500"]}), \
             patch.object(move.Path, "is_file", return_value=True), \
             patch.object(move, "text_accounts", return_value=[None]), \
             patch.object(move, "text_request", side_effect=request), \
             patch.object(move, "canonical_host", side_effect=lambda h: {"dual": "dual-a4500"}[h]) as lookup:
            move.retarget_chats("22222222-x", "dual")
            written = {r["chat"]: r["target"]["host"] for r in sent[-1]["bundle"]["rules"] if r["target"].get("id") == "22222222-x"}
            self.assertEqual(written["a@g.us"], "dual-a4500")
            move.retarget_chats("22222222-x", "remote-host")     # a name it already knows is not looked up
            self.assertEqual(lookup.call_count, 1)

    def test_only_this_sessions_live_chats_move(self):
        result, sent = self.run_retarget(lambda p, a: {"ok": True, "bundle": self.bundle()} if p["cmd"] == "rules-get"
                                         else {"ok": True, "applied": True})
        self.assertEqual(result, {"main": {"chats": ["Example group"], "to": "home-host", "applied": True, "waiting_for_owner": False}})
        saved = sent[-1][0]["bundle"]["rules"]
        self.assertEqual([r["target"]["host"] for r in saved], ["home-host", "home-host", "home-host", "home-host"])
        self.assertEqual(saved[2]["target"]["id"], "33333333-y")   # another session's chat is untouched

    def test_nothing_is_written_when_the_routes_are_right(self):
        right = self.bundle(); right["rules"][0]["target"]["host"] = "home-host"
        result, sent = self.run_retarget(lambda p, a: {"ok": True, "bundle": right})
        self.assertEqual(result, {})
        self.assertEqual([p["cmd"] for p, _ in sent], ["rules-get"])

    def test_every_account_is_checked_and_one_failure_does_not_stop_the_rest(self):
        def answers(p, account):
            if account == "us":
                raise move.Refused("ssh relay-host failed (255)")
            return {"ok": True, "bundle": self.bundle()} if p["cmd"] == "rules-get" else {"ok": True, "proposalId": "p1"}
        result, _ = self.run_retarget(answers, accounts=(None, "us"))
        self.assertEqual(result["main"]["waiting_for_owner"], True)   # held for the owner's confirmation
        self.assertIn("rules not read", result["us"])

    def test_without_text_nothing_is_tried(self):
        from unittest.mock import patch
        with patch.object(move, "text_config", return_value=None), patch.object(move, "text_request") as request:
            self.assertIn("not installed", move.retarget_chats("22222222-x", "home-host")["skipped"])
            request.assert_not_called()



class ServiceTests(unittest.TestCase):
    """What a session leaves running on the machine it leaves, found in its commands."""

    def bash(self, command):
        return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": command}}]}}

    def test_started_and_used_services_are_told_apart(self):
        records = [self.bash("cp $P ~/Library/LaunchAgents/ && launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.robochain.app.plist"),
                   self.bash("P=~/Library/LaunchAgents/com.x.wa.plist; launchctl bootstrap gui/$(id -u) $P"),
                   self.bash("launchctl kickstart -k gui/$(id -u)/com.codexagents.daemon"),
                   self.bash("launchctl kickstart -k gui/$(id -u)/com.robochain.app"),
                   self.bash("systemctl --user enable --now app.service; systemctl --user restart other.service"),
                   self.bash("docker run -d --rm --name app-chat-realtest --network app-chats img\ndocker run --rm --name once img"),
                   self.bash("tailscale funnel --bg --https=10000 http://127.0.0.1:8788"),
                   self.bash("cd ~/sample-project/app/edge && npx -y wrangler deploy 2>&1 | tail -8"),
                   self.bash("crontab -l; (crontab -l; echo '0 * * * * x') | crontab -"),
                   self.bash("nohup python3 server.py --port 9000 > log 2>&1 &")]
        found = {(c["kind"], c["name"]): c["started"] for c in move.service_claims(records)}
        self.assertEqual(found, {
            ("launchd", "com.robochain.app"): True,      # started, even though it was also kickstarted
            ("launchd", "com.x.wa"): True,               # $P resolved from the same command
            ("launchd", "com.codexagents.daemon"): False,
            ("systemd", "app.service"): True, ("systemd", "other.service"): False,
            ("docker", "app-chat-realtest"): True,       # detached; the foreground one is not a service
            ("tailscale", "funnel :10000"): True,
            ("cloudflare", "worker deployed from ~/sample-project/app/edge"): True,
            ("cron", "crontab"): True,
            ("process", "python3 server.py --port 9000"): True})

    def test_leaving_refuses_while_a_started_service_runs_unless_accepted_down(self):
        from unittest.mock import patch
        live = [{"kind": "tailscale", "name": "funnel :10000", "started": True, "live": True, "evidence": ""},
                {"kind": "cloudflare", "name": "worker deployed from x", "started": True, "live": None, "evidence": ""},
                {"kind": "launchd", "name": "com.codexagents.daemon", "started": False, "live": True, "evidence": ""}]
        with patch.object(move, "host_services", return_value=live):
            self.assertEqual(move.settle_services([], leaving=False), live)          # reported, never refused
            with self.assertRaisesRegex(move.Refused, "funnel :10000 \\(running\\).*worker deployed from x \\(unknown\\)"):
                move.settle_services([], leaving=True)
            with self.assertRaisesRegex(move.Refused, "worker deployed from x"):
                move.settle_services([], leaving=True, accept_down=("funnel :10000",))
            self.assertEqual(move.settle_services([], leaving=True,                   # a used service never blocks
                                                  accept_down=("funnel :10000", "worker deployed from x")), live)



class CronTests(unittest.TestCase):
    """Scheduled jobs live in the session process; a start restores them from the newest carry record."""

    def carry(self, *tasks):
        return {"type": "attachment", "uuid": "c", "attachment": {"type": "session_cron_carry", "tasks": list(tasks)}}

    def call(self, n, name, args, result, ts="2026-11-20T10:00:00Z"):
        return [{"type": "assistant", "uuid": "a%d" % n, "timestamp": ts,
                 "message": {"content": [{"type": "tool_use", "id": "t%d" % n, "name": name, "input": args}]}},
                {"type": "user", "uuid": "u%d" % n, "message": {"content": [
                    {"type": "tool_result", "tool_use_id": "t%d" % n, "content": result}]}}]

    def test_jobs_now_are_the_newest_carry_plus_later_creates_and_deletes(self):
        old = {"id": "fbeb470c", "cron": "47 * * * *", "prompt": "heartbeat", "createdAt": 1, "recurring": True}
        gone = {"id": "deadbeef", "cron": "5 * * * *", "prompt": "old job", "createdAt": 1, "recurring": True}
        records = [self.carry(dict(gone, prompt="stale")), {"type": "user", "uuid": "x"},
                   self.carry(old, gone)] + \
            self.call(1, "CronCreate", {"cron": "13 9 * * *", "prompt": "daily"}, "Scheduled recurring job 1a2b3c4d (Every day). Next run ...") + \
            self.call(2, "CronDelete", {"id": "deadbeef"}, "Cancelled job deadbeef")
        jobs = {j["id"]: j for j in move.session_crons(records)}
        self.assertEqual(sorted(jobs), ["1a2b3c4d", "fbeb470c"])           # the deleted one stays gone
        self.assertEqual(jobs["1a2b3c4d"]["cron"], "13 9 * * *")
        from datetime import datetime, timezone
        made = int(datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc).timestamp() * 1000)
        self.assertEqual(jobs["1a2b3c4d"]["createdAt"], made)              # its creation time is kept
        self.assertEqual(jobs["fbeb470c"], old)

    def test_a_one_time_job_that_fired_is_gone(self):
        records = self.call(1, "CronCreate", {"cron": "30 14 25 11 *", "prompt": "check the deploy", "recurring": False},
                            "Scheduled one-shot job 0badf00d (Nov 25 2:30pm)") + \
            [{"type": "user", "uuid": "f", "message": {"content": "check the deploy"}}]
        self.assertEqual(move.session_crons(records), [])
        self.assertEqual(len(move.session_crons(records[:2])), 1)          # not fired yet: it is kept

    def test_a_session_without_jobs_gets_no_record(self):
        records = [{"type": "user", "uuid": "u", "message": {"content": "hi"}, "cwd": "/w"}]
        self.assertIsNone(move.session_crons(records))
        self.assertIsNone(move.carry_record(records, "s"))

    def test_the_record_is_attached_to_the_newest_message_even_when_empty(self):
        records = self.call(1, "CronCreate", {"cron": "1 * * * *", "prompt": "p"}, "Scheduled recurring job 11112222 (x)") + \
            self.call(2, "CronDelete", {"id": "11112222"}, "Cancelled") + [{"type": "assistant", "uuid": "last", "cwd": "/w"}]
        carry = move.carry_record(records, "sid")
        self.assertEqual(carry["parentUuid"], "last")
        self.assertEqual(carry["attachment"], {"type": "session_cron_carry", "tasks": []})  # an empty list clears a stale one
        self.assertEqual((carry["sessionId"], carry["cwd"]), ("sid", "/w"))



class WhereTheWorkWasTests(unittest.TestCase):
    """plan ranks the folders a session worked in, and sees work done on another machine over ssh."""

    def test_ssh_targets_skip_options_and_read_the_folder_cd_into(self):
        work = move.ssh_work([
            "ssh relay-host 'cd ~/p2p/example-project && git status'",
            "ssh -o ConnectTimeout=5 -t relay-host \"cd ~/p2p/example-project; ls\"",
            "gtimeout 30 ssh user@compute-host nvidia-smi",
            "ls -la && echo sshfs",                     # not an ssh command
            "ssh relay-host ls; ssh relay-host df",     # one command, counted once
        ])
        self.assertEqual(work["relay-host"], {"commands": 3, "folders": {"~/p2p/example-project": 2}})
        self.assertEqual(work["compute-host"]["commands"], 1)
        self.assertNotIn("sshfs", work)

    def test_local_commands_count_where_they_cd_into(self):
        with tempfile.TemporaryDirectory() as d:
            base, other = os.path.join(d, "base"), os.path.join(d, "ios")
            os.makedirs(base); os.makedirs(other)
            in_base, elsewhere = move.local_shell_places([
                "ls", "cd {} && make".format(base), 'cd "{}" && xcodebuild'.format(other),
                "cd {} && swift test".format(other), "cd /private/tmp/claude-501/x && ls"], base)
            self.assertEqual((in_base, elsewhere), (2, {other: 2}))

    def test_writes_outside_cluster_by_folder_most_first_and_scratch_is_left_out(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a"), os.path.join(d, "b")
            os.makedirs(a); os.makedirs(b)
            clusters = move.write_clusters([a + "/1", a + "/2", b + "/1", "/private/tmp/claude-501/s/x",
                                            d + "/base/inside"], d + "/base")
            self.assertEqual([(c["folder"], c["writes"]) for c in clusters], [(a, 2), (b, 1)])


class CarryTests(unittest.TestCase):
    def test_carry_pairs_place_folders_under_the_hosts_home_unless_told(self):
        with tempfile.TemporaryDirectory(dir=str(Path.home())) as d:
            rel = d[len(str(Path.home())):]
            pairs = move.carry_pairs([d, d + ":~/Documents/x", d + ":/srv/y", d + ":rel/z/"], "/home/u")
            self.assertEqual([p["remote"] for p in pairs],
                             ["/home/u" + rel, "/home/u/Documents/x", "/srv/y", "/home/u/rel/z"])
            self.assertEqual({p["local"] for p in pairs}, {str(Path(d).resolve())})

    def test_a_missing_folder_is_refused(self):
        with self.assertRaises(move.Refused):
            move.carry_pairs(["/no/such/folder"], "/home/u")

    def test_fetch_brings_nothing_from_a_folder_gone_there(self):
        real = move.ssh
        move.ssh = lambda host, cmd, check=True: ""
        try:
            files, synced = move.fetch_folder("h", "/gone", "/tmp", Path("/tmp"), "--backup-dir=/tmp/x")
        finally:
            move.ssh = real
        self.assertEqual((files, synced), ("not pulled: h:/gone no longer exists", None))



class SubagentWorktreeTests(unittest.TestCase):
    """A subagent that worked in a git worktree can be resumed only where that worktree exists."""

    def git(self, *args, cwd):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=test@example.com", *args], cwd=cwd, check=True,
                       capture_output=True)

    def test_worktree_subagents_are_found_and_metas_remapped(self):
        with tempfile.TemporaryDirectory() as d:
            sub = Path(d)
            (sub / "agent-a1.meta.json").write_text(json.dumps({"worktreePath": "/mac/repo/.claude/worktrees/agent-a1",
                                                                "description": "x"}))
            (sub / "agent-a2.meta.json").write_text(json.dumps({"description": "plain"}))
            self.assertEqual([(a, w) for _, a, w in move.subagent_worktrees(sub)],
                             [("a1", "/mac/repo/.claude/worktrees/agent-a1")])
            self.assertEqual(move.remap_metas(sub, [("/mac/repo", "/home/u/repo")]), 1)
            self.assertEqual(json.loads((sub / "agent-a1.meta.json").read_text())["worktreePath"],
                             "/home/u/repo/.claude/worktrees/agent-a1")
            self.assertEqual(json.loads((sub / "agent-a2.meta.json").read_text()), {"description": "plain"})

    def test_map_path_takes_the_longest_folder_prefix_only(self):
        pairs = [("/a", "/x"), ("/a/b", "/y")]
        self.assertEqual(move.map_path("/a/b/c", pairs), "/y/c")
        self.assertEqual(move.map_path("/a/bc", pairs), "/x/bc")
        self.assertIsNone(move.map_path("/z", pairs))

    def test_ensure_worktree_makes_one_on_its_branch_or_says_why_not(self):
        with tempfile.TemporaryDirectory() as d:
            repo = os.path.join(d, "repo")
            os.makedirs(repo)
            self.git("init", "-q", "-b", "main", cwd=repo)
            Path(repo, "f").write_text("1")
            self.git("add", ".", cwd=repo)
            self.git("commit", "-qm", "init", cwd=repo)
            head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
            wt = os.path.join(repo, ".claude/worktrees/agent-a1")
            self.assertEqual(move.ensure_worktree(None, repo, wt, "worktree-agent-a1", head), "made")
            self.assertEqual(move.ensure_worktree(None, repo, wt, "worktree-agent-a1", head), "there")
            branch = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=wt, capture_output=True,
                                    text=True).stdout.strip()
            self.assertEqual(branch, "worktree-agent-a1")
            blocked = os.path.join(d, "blocked")
            os.makedirs(blocked)
            Path(blocked, "x").write_text("mine")
            self.assertTrue(move.ensure_worktree(None, repo, blocked, "other", head).startswith("not made"))
            self.assertEqual(Path(blocked, "x").read_text(), "mine")   # nothing there is touched



class WorkingSubagentTests(unittest.TestCase):
    """A move must not cut off a subagent mid-step: one is working while unfinished, written since its
    session's process started, and not resting on a finished reply."""

    def home(self, d, started, agents):
        sessions = Path(d, ".claude/sessions"); sessions.mkdir(parents=True)
        (sessions / "1.json").write_text(json.dumps({"sessionId": "sid", "pid": os.getpid(), "startedAt": started * 1000}))
        sub = Path(d, ".claude/projects/p/sid/subagents"); sub.mkdir(parents=True)
        for agent, meta, last, mtime in agents:
            (sub / ("agent-%s.meta.json" % agent)).write_text(json.dumps(meta))
            f = sub / ("agent-%s.jsonl" % agent)
            f.write_text(json.dumps(last) + "\n")
            os.utime(f, (mtime, mtime))

    def run_check(self, d):
        out = subprocess.run([sys.executable, "-c", move.RUNNING_SUBAGENTS_PY, "sid"], capture_output=True,
                             text=True, env=dict(os.environ, HOME=d)).stdout
        return sorted(a["agent"] for a in json.loads(out))

    def test_only_unfinished_mid_step_subagents_of_this_process_count(self):
        now = time.time()
        calling = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t", "name": "Bash"}]}}
        result = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t"}]}}
        replied = {"type": "assistant", "message": {"content": [{"type": "text", "text": "stopped at 6"}]}}
        with tempfile.TemporaryDirectory() as d:
            self.home(d, now - 600, [
                ("a-long-command", {"name": "x"}, calling, now - 500),   # quiet through one long command
                ("a-mid-step", {}, result, now - 5),
                ("a-answered", {}, replied, now - 5),                     # paused: alive but idle
                ("a-finished", {"finished": True}, calling, now - 5),
                ("a-old", {}, calling, now - 3600),                      # from an earlier process
            ])
            self.assertEqual(self.run_check(d), ["a-long-command", "a-mid-step"])

    def test_nothing_runs_without_the_session_process(self):
        with tempfile.TemporaryDirectory() as d:
            self.home(d, time.time() - 60, [("a", {}, {"type": "user", "message": {"content": []}}, time.time())])
            Path(d, ".claude/sessions/1.json").write_text(json.dumps({"sessionId": "sid", "pid": 999999, "startedAt": 0}))
            self.assertEqual(self.run_check(d), [])

    def test_hold_refuses_by_default_and_lets_stop_through(self):
        real = move.running_subagents
        move.running_subagents = lambda sid, host=None: [{"agent": "a1", "name": "counter", "description": "Count"}]
        try:
            with self.assertRaises(move.Refused) as refused:
                move.hold_for_subagents("sid", "wait")
            self.assertIn("--subagents pause", str(refused.exception))
            self.assertEqual(move.hold_for_subagents("sid", "stop"), {"subagents_cut_off": ["a1"]})
        finally:
            move.running_subagents = real


class BranchTests(unittest.TestCase):
    def test_shared_prefix_counts_identical_leading_records(self):
        a, b = [{"u": 1}, {"u": 2}, {"u": 3}], [{"u": 1}, {"u": 2}, {"u": 9}, {"u": 10}]
        self.assertEqual(move.shared_prefix(a, b), 2)
        self.assertEqual(move.shared_prefix(a, a), 3)



class RepoReportTests(unittest.TestCase):
    def test_repo_state_and_tracked_bytes(self):
        with tempfile.TemporaryDirectory() as d:
            run = lambda *a, cwd=d: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                                   cwd=cwd, check=True, capture_output=True)
            run("init", "-q", "-b", "main")
            Path(d, "code.py").write_text("x" * 100)
            run("add", "."); run("commit", "-qm", "init")
            Path(d, "code.py").write_text("y" * 120)            # modified
            Path(d, "data.bin").write_text("z" * 5000)          # untracked data
            wt = os.path.join(d, "wt")
            run("worktree", "add", "-q", wt)
            Path(wt, "new.txt").write_text("n")
            state = move.repo_state(d)
            self.assertEqual((state["branch"], state["modified"], state["untracked"]), ("main", 1, 2))
            self.assertEqual([(Path(w["path"]).name, w["modified"], w["untracked"]) for w in state["worktrees"]],
                             [("wt", 0, 1)])
            self.assertEqual(move.tracked_bytes(d), 120)



class RelocateTests(unittest.TestCase):
    """The same session, same id, moved to another folder on this machine."""

    def test_relocate_moves_transcript_own_folder_and_memory_and_keeps_the_old_one(self):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            saved = move.CLAUDE_DIR, move.LEDGER, move.running, move.source_path
            claude_dir = Path(d, ".claude")
            move.CLAUDE_DIR, move.LEDGER = claude_dir, Path(d, "ledger")
            move.running = lambda sid, host=None: None
            move.source_path = lambda s: next((claude_dir / "projects").glob("*/" + s + ".jsonl"))
            try:
                old, new = os.path.join(d, "old"), os.path.join(d, "new")
                os.makedirs(old); os.makedirs(new)
                project = claude_dir / "projects" / move.project_key(old)
                (project / "sid" / "subagents").mkdir(parents=True)
                (project / "sid" / "subagents" / "agent-a.jsonl").write_text("{}\n")
                (project / "memory").mkdir()
                (project / "memory" / "MEMORY.md").write_text("- fact")
                rows = [{"type": "user", "uuid": "u", "cwd": old, "sessionId": "sid"},
                        {"type": "assistant", "uuid": "a", "parentUuid": "u", "cwd": old + "/sub", "sessionId": "sid"}]
                (project / "sid.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
                result = move.relocate("sid", new)
                target = claude_dir / "projects" / move.project_key(new)
                moved = move.read_records(target / "sid.jsonl")
                self.assertEqual([r["cwd"] for r in moved], [new, new + "/sub"])
                self.assertFalse((project / "sid.jsonl").exists())                 # one transcript per id
                self.assertEqual(move.read_records(Path(result["old_transcript_kept_at"])), rows)  # kept whole
                self.assertTrue((target / "sid" / "subagents" / "agent-a.jsonl").exists())
                self.assertEqual((target / "memory" / "MEMORY.md").read_text(), "- fact")
                self.assertTrue((project / "memory" / "MEMORY.md").exists())        # the old project keeps its own
                with self.assertRaises(move.Refused):                               # nothing to do twice
                    move.relocate("sid", new)
            finally:
                move.CLAUDE_DIR, move.LEDGER, move.running, move.source_path = saved


if __name__ == "__main__":
    unittest.main()

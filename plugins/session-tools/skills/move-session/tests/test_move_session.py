import importlib.util
import json
import unittest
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


if __name__ == "__main__":
    unittest.main()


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

    def test_after_exit_refuses_a_background_session_at_once(self):
        from unittest.mock import patch
        with patch.object(move, "running", return_value={"pid": 1, "status": "idle", "kind": "bg"}):
            with self.assertRaisesRegex(move.Refused, "background session.*--stop"):
                move.wait_closed("abcdefgh-1111", 3600)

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

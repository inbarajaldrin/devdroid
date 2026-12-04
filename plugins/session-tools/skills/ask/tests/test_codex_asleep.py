"""Saved-thread delivery through the CLI entrance, using a fake app-server only."""
if __package__:
    from . import environment
else:
    import environment
import json
import io
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from test_ask import codex


SID = "00000000-0000-4000-8000-000000000001"


class SavedThreadServer:
    def __init__(self, root, status="notLoaded", resume_status="idle", failure=None):
        self.socket_path = root / "fake.sock"
        self.status = status
        self.resume_status = resume_status
        self.failure = failure
        self.calls = []
        self.closed = False

    def request(self, method, params):
        self.calls.append((method, params))
        if method == "thread/list":
            return {"data": [{"id": SID, "status": {"type": self.status}}]}
        if method == "thread/resume":
            if self.failure:
                raise codex.RequestError(method, {"code": -32600, "message": self.failure})
            return {"thread": {"id": SID, "status": {"type": self.resume_status}}}
        if method == "turn/start":
            return {"turn": {"id": "accepted-turn", "status": "inProgress"}}
        raise AssertionError(f"unexpected app-server request: {method}")

    def close(self):
        self.closed = True


class AsleepThreadTests(unittest.TestCase):
    def test_json_roster_reads_later_pages_containing_old_named_threads(self):
        calls = []
        def request(method, params):
            self.assertEqual(method, "thread/list")
            calls.append(params)
            if "cursor" not in params:
                return {"data": [{"id": SID, "status": {"type": "idle"}}], "nextCursor": "next-page"}
            return {"data": [{"id": "old-named", "name": "saved-agent", "updatedAt": 1,
                              "status": {"type": "notLoaded"}}]}
        with tempfile.TemporaryDirectory() as directory:
            server = SavedThreadServer(Path(directory))
            server.request = request
            output = io.StringIO()
            with patch("sys.argv", ["helper", "--list", "--json"]), \
                 patch.object(codex, "connect_app_server", return_value=server), \
                 patch.object(codex.socket, "socket", side_effect=AssertionError("real socket forbidden")), \
                 redirect_stdout(output):
                codex.main()
            roster = json.loads(output.getvalue())
            self.assertEqual([row["id"] for row in roster], [SID, "old-named"])
            self.assertEqual(roster[1]["status"], "notLoaded")
            self.assertEqual(calls[1]["cursor"], "next-page")

    def run_delivery(self, root, server):
        prompt = root / "prompt.txt"
        prompt.write_text("literal `$HOME`\nhello")
        args = ["helper", "--session", SID, "--exact", "--mid-turn", "--raw", "--no-wait",
                "--prompt-file", str(prompt), "--metadata", str(root / "metadata.json"),
                "--outcome", str(root / "outcome.json")]
        with ExitStack() as stack:
            stack.enter_context(patch("sys.argv", args))
            stack.enter_context(patch.object(codex, "connect_app_server", return_value=server))
            stack.enter_context(patch.object(codex, "daemon_identity", return_value={}))
            stack.enter_context(patch.object(codex.socket, "socket", side_effect=AssertionError("real socket forbidden")))
            stack.enter_context(patch.object(codex.subprocess, "run", side_effect=AssertionError("real Codex forbidden")))
            codex.main()

    def test_asleep_and_idle_use_the_same_resume_and_turn_receipts(self):
        for status in ("notLoaded", "idle"):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                server = SavedThreadServer(root, status=status)
                self.run_delivery(root, server)
                self.assertEqual([m for m, _ in server.calls], ["thread/list", "thread/resume", "turn/start"])
                self.assertEqual(server.calls[1][1], {"threadId": SID, "excludeTurns": True})
                self.assertEqual(server.calls[2][1]["input"], [{"type": "text", "text": "literal `$HOME`\nhello"}])
                receipt = json.loads((root / "outcome.json").read_text())
                self.assertEqual((receipt["kind"], receipt["threadId"], receipt["turnId"]),
                                 ("accepted", SID, "accepted-turn"))
                self.assertEqual(json.loads((root / "metadata.json").read_text())["status"], "accepted")
                self.assertTrue(server.closed)

    def test_unresumable_threads_fail_before_turn_admission_with_a_reason(self):
        for options, reason in [
            ({"failure": "thread was deleted"}, "thread was deleted"),
            ({"status": "systemError"}, "systemError"),
            ({"resume_status": "systemError"}, "systemError"),
            ({"resume_status": "active"}, "active"),
        ]:
            with self.subTest(options=options), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                server = SavedThreadServer(root, **options)
                with self.assertRaisesRegex(codex.ProtocolError, reason):
                    self.run_delivery(root, server)
                receipt = json.loads((root / "outcome.json").read_text())
                self.assertEqual(receipt["kind"], "not-delivered")
                self.assertEqual(receipt["threadId"], SID)
                self.assertNotIn("turn/start", [m for m, _ in server.calls])
                self.assertTrue(server.closed)

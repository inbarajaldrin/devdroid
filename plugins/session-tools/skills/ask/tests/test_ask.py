import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def module(name, file):
    spec = importlib.util.spec_from_file_location(name, file)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


ask = module("ask_under_test", ROOT / "scripts/ask.py")
# Tests never reach the user's other machines: a lookup elsewhere finds none unless a test says so.
real_other_machines = ask.other_machines
ask.other_machines = lambda: []
codex = module("codex_under_test", ROOT / "scripts/codex/send_to_codex_session.py")


def register_machine(host):
    from session_registry import machines
    machines(add=[host])


class AskTests(unittest.TestCase):
    def setUp(self):
        # Run as if outside any agent session, whatever session launched the tests.
        inherited = {k: v for k, v in os.environ.items()
                     if not k.startswith(("CLAUDE_CODE_", "CODEX_THREAD_ID", "CODEX_SESSION_ID", "ASK_"))}
        patcher = patch.dict(os.environ, inherited, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_exact_uuid_follows_parked_job_and_posts_raw_without_reply_header(self):
        old = {'name':'old','sessionId':'old-id','parkedJobId':'job'}
        live = {'name':'moved/name','sessionId':'new-id','jobId':'job','messagingSocketPath':'/new'}
        with patch('sys.argv',['ask.py','--exact','--session','old-id','--raw','--message','literal input']), \
             patch.object(ask,'native_roster',return_value=[old,live]), \
             patch.object(ask,'_local_session_files',return_value=[old,live]), \
             patch.object(ask,'native_self_identity',return_value=None), \
             patch.object(ask,'direct_socket_send',return_value=(True,'sent')) as send:
            ask.main()
            self.assertEqual(send.call_args.args,('/new','literal input'))

    def test_dead_uuid_follows_a_fork_of_its_transcript(self):
        old = {'name':'old','sessionId':'old-id','pid':10}
        live = {'name':'fork','sessionId':'new-id','pid':20,'messagingSocketPath':'/fork'}
        def alive(pid, _signal):
            if pid == 10: raise ProcessLookupError()
        with patch.object(ask,'_local_session_files',return_value=[old,live]), \
             patch.object(ask.os,'kill',side_effect=alive), \
             patch.object(ask.subprocess,'run',return_value=SimpleNamespace(stdout='20 claude --fork-session --resume /project/old-id.jsonl')):
            self.assertEqual(ask.session_continuation('old-id',[live])['sessionId'],'new-id')

    def test_rename_writes_live_restart_and_transcript_records_of_the_followed_session_only(self):
        sid, other = '22222222-2222-4222-8222-222222222222', '33333333-3333-4333-8333-333333333333'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)/'.claude'
            for folder in ('sessions', 'jobs/22222222', 'jobs/33333333', 'projects/p'):
                (root/folder).mkdir(parents=True)
            (root/'sessions/10.json').write_text(json.dumps({'pid':10,'sessionId':sid,'name':'old','nameSource':'auto'}))
            (root/'sessions/11.json').write_text(json.dumps({'pid':11,'sessionId':other,'name':'keep'}))
            (root/'jobs/22222222/state.json').write_text(json.dumps({'sessionId':sid,'name':'old','nameSource':'auto','state':'idle'}))
            (root/'jobs/33333333/state.json').write_text(json.dumps({'sessionId':other,'name':'keep'}))
            (root/'projects/p'/(sid+'.jsonl')).write_text('{"type":"user"}\n')
            parked = {'name':'old','sessionId':'parked-id','parkedJobId':'job'}
            live = {'name':'old','sessionId':sid,'jobId':'job'}
            from contextlib import redirect_stdout
            import io
            output = io.StringIO()
            with patch.dict(os.environ, {'HOME':directory}), \
                 patch('sys.argv', ['ask.py','--rename','  new name ','--session','parked-id','--exact']), \
                 patch.object(ask, 'native_roster', return_value=[parked, live]), \
                 patch.object(ask, '_local_session_files', return_value=[parked, live]), \
                 patch.object(ask, 'direct_socket_send') as send, redirect_stdout(output):
                ask.main()
            send.assert_not_called()
            result = json.loads(output.getvalue())
            self.assertEqual((result['sessionId'], result['name'], result['previous']), (sid, 'new name', 'old'))
            for record in (root/'sessions/10.json', root/'jobs/22222222/state.json'):
                saved = json.loads(record.read_text())
                self.assertEqual((saved['name'], saved['nameSource'], saved['sessionId']), ('new name', 'user', sid))
            self.assertEqual(json.loads((root/'jobs/22222222/state.json').read_text())['state'], 'idle')
            lines = [json.loads(l) for l in (root/'projects/p'/(sid+'.jsonl')).read_text().splitlines()]
            self.assertEqual(lines[1:], [{'type':'custom-title','customTitle':'new name','sessionId':sid},
                                         {'type':'agent-name','agentName':'new name','sessionId':sid}])
            self.assertEqual(json.loads((root/'sessions/11.json').read_text())['name'], 'keep')
            self.assertEqual(json.loads((root/'jobs/33333333/state.json').read_text())['name'], 'keep')

    def test_rename_refuses_bad_names_and_unknown_sessions(self):
        for argv in (['--rename','two\nlines','--session','x'], ['--rename',' ','--session','x'], ['--rename','x'*101,'--session','x']):
            with patch('sys.argv', ['ask.py', *argv]), patch.object(ask, 'native_roster', return_value=[]):
                with self.assertRaises(SystemExit) as stop:
                    ask.main()
                self.assertIn('one line', str(stop.exception.code))
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'HOME':directory}), \
             patch('sys.argv', ['ask.py','--rename','x','--session','44444444-4444-4444-8444-444444444444','--exact']), \
             patch.object(ask, 'native_roster', return_value=[]), patch.object(ask, '_local_session_files', return_value=[]), \
             patch.object(ask.subprocess, 'run', return_value=SimpleNamespace(stdout='')):
            with self.assertRaises(SystemExit) as stop:
                ask.main()
            self.assertIn('no session record', str(stop.exception.code))

    def test_inspect_reports_continuation_and_compaction_without_delivering(self):
        with tempfile.TemporaryDirectory() as directory:
            transcript = Path(directory)/'.claude/projects/project/new-id.jsonl'
            transcript.parent.mkdir(parents=True)
            transcript.write_text('{"type":"system","subtype":"compact_boundary","uuid":"boundary","parentUuid":null,"timestamp":"2026-01-01T00:00:00Z"}\n')
            probe=Path(directory)/'probe.json';probe.write_text(json.dumps({'text':'a fixture quote'}))
            old={'name':'old','sessionId':'old-id','parkedJobId':'job'}
            new={'name':'new','sessionId':'new-id','jobId':'job'}
            from contextlib import redirect_stdout
            import io
            output=io.StringIO()
            with patch.dict(os.environ,{'HOME':directory}), \
                 patch('sys.argv',['ask.py','--exact','--inspect','--session','old-id','--context-file',str(probe)]), \
                 patch.object(ask,'native_roster',return_value=[old,new]), \
                 patch.object(ask,'_local_session_files',return_value=[]), \
                 patch.object(ask,'direct_socket_send') as send, redirect_stdout(output):
                ask.main()
            result=json.loads(output.getvalue());self.assertEqual(result['sessionId'],'new-id');self.assertGreater(result['compactedAt'],0);send.assert_not_called()

    def test_exact_uuid_does_not_collapse_to_duplicate_name(self):
        sid = "11111111-1111-4111-8111-111111111111"
        rows = [{"name": "plan/47", "sessionId": sid, "messagingSocketPath": "/first"},
                {"name": "plan/47", "sessionId": "22222222-2222-4222-8222-222222222222", "messagingSocketPath": "/second"}]
        with patch("sys.argv", ["ask.py", "--session", sid, "--exact", "--raw", "--message", "hello"]), \
                patch.object(ask, "native_roster", return_value=rows), \
                patch.object(ask, "native_self_identity", return_value=None), \
                patch.object(ask, "direct_socket_send", return_value=(True, "sent")) as send:
            ask.main()
        self.assertEqual(send.call_args.args[0], "/first")

    def test_exact_missing_and_broken_socket_refuse_without_relay(self):
        sid = "11111111-1111-4111-8111-111111111111"
        for rows in [[], [{"name": "x", "sessionId": sid, "messagingSocketPath": "/broken"}]]:
            with patch("sys.argv", ["ask.py", "--session", sid, "--exact", "--raw", "--message", "hello"]), \
                    patch.object(ask, "native_roster", return_value=rows), \
                    patch.object(ask, "native_self_identity", return_value=None), \
                    patch.object(ask, "direct_socket_send", return_value=(False, "broken")), \
                    patch.object(ask, "native_relay_send") as relay:
                with self.assertRaises(SystemExit):
                    ask.main()
                relay.assert_not_called()

    def test_standing_name_never_matches_a_substring(self):
        with patch("sys.argv", ["ask.py", "--session", "jobs", "--ensure", "--raw", "--message", "hi"]), \
                patch.object(ask, "native_roster", return_value=[{"name": "jobs-backup", "sessionId": "other"}]), \
                patch.object(ask, "persistent_claude_worker") as worker, \
                patch.object(ask, "direct_socket_send") as send:
            ask.main()
            self.assertEqual(worker.call_args.args[0].session, "jobs")
            send.assert_not_called()

    def test_standing_name_uses_live_roster_uuid_not_stale_duplicate_file(self):
        with patch("sys.argv", ["ask.py", "--session", "jobs", "--ensure", "--raw", "--message", "hi"]), \
                patch.object(ask, "native_roster", return_value=[{"name": "jobs", "sessionId": "current"}]), \
                patch.object(ask, "native_self_identity", return_value=None), \
                patch.object(ask, "_local_session_files", return_value=[{"name": "jobs", "sessionId": "stale", "messagingSocketPath": "/wrong"}, {"name": "jobs", "sessionId": "current", "messagingSocketPath": "/right"}]), \
                patch.object(ask, "direct_socket_send", return_value=(True, "sent")) as send:
            ask.main()
            self.assertEqual(send.call_args.args[0], "/right")

    def test_remote_codex_reenters_ask_before_any_local_daemon_work(self):
        args = ["ask.py", "--codex", "--host", "box", "--session", "thread", "--auto", "--message", "`$X`\n$(x)"]
        reply = SimpleNamespace(returncode=0, stdout=json.dumps({"stdout": "", "stderr": "accepted", "metadata": None}), stderr="")
        with patch("sys.argv", args), patch.object(ask.subprocess, "run", return_value=reply) as run, \
                patch.object(ask, "ensure_codex_daemon") as daemon:
            with self.assertRaises(SystemExit) as done:
                ask.main()
            self.assertEqual(done.exception.code, 0)
            daemon.assert_not_called()
        invocation = run.call_args
        self.assertEqual(invocation.args[0][:1], ["ssh"])
        packet = json.loads(invocation.kwargs["input"])
        self.assertEqual(packet["body"], "`$X`\n$(x)")
        self.assertIn("--auto", packet["argv"])
        self.assertNotIn("--host", packet["argv"])
        self.assertNotIn("$(x)", invocation.args[0][-1])

    def test_remote_metadata_is_returned_to_local_path(self):
        with tempfile.TemporaryDirectory() as directory:
            metadata = Path(directory) / "meta.json"
            reply = SimpleNamespace(returncode=0, stdout=json.dumps({"stdout": "", "stderr": "", "metadata": {"threadId": "new"}}), stderr="")
            with patch("sys.argv", ["ask.py", "--codex", "--host", "box", "--start", "--message", "hi", "--metadata", str(metadata)]), \
                    patch.object(ask.subprocess, "run", return_value=reply):
                with self.assertRaises(SystemExit):
                    ask.main()
            self.assertEqual(json.loads(metadata.read_text()), {"threadId": "new"})

    def test_claude_home_and_standing_use_stock_cli_through_ask(self):
        with tempfile.TemporaryDirectory() as directory:
            for start in [False, True]:
                args = SimpleNamespace(session=None if start else "plan/47", start=start, cwd=directory,
                                       no_wait=True, output=str(Path(directory) / "out"), metadata=str(Path(directory) / "meta"))
                with patch.object(ask.subprocess, "Popen", return_value=SimpleNamespace(pid=1234)) as popen:
                    ask.claude_worker(args, "hello")
                command = popen.call_args.args[0]
                self.assertIn("--session-id" if start else "--resume", command)
                self.assertEqual(json.loads(Path(args.metadata).read_text())["status"], "spawned")

    def test_codex_auto_steers_active_or_resumes_idle_once(self):
        for status in ["active", "idle", "notLoaded"]:
            client = SimpleNamespace(close=lambda: None)
            with patch("sys.argv", ["helper.py", "--session", "exact", "--message", "hi", "--auto", "--no-wait"]), \
                    patch.object(codex, "connect_app_server", return_value=client), \
                    patch.object(codex, "list_threads", return_value=[]), \
                    patch.object(codex, "resolve_thread_live", return_value={"id": "exact", "status": {"type": status}}), \
                    patch.object(codex, "steer_thread", return_value=("exact", "turn")) as steer, \
                    patch.object(codex, "send_message", return_value=("exact", "turn", None)) as send:
                codex.main()
                self.assertEqual(steer.call_count, int(status == "active"))
                self.assertEqual(send.call_count, int(status != "active"))

    def test_codex_timeout_default_and_explicit_override_are_preserved(self):
        for flags, timeout in [([], "0"), (["--timeout", "7"], "7")]:
            with patch("sys.argv", ["ask.py", "--codex", "--list", *flags]), \
                    patch.object(ask, "ensure_codex_daemon"), \
                    patch.object(ask.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run:
                with self.assertRaises(SystemExit) as done:
                    ask.main()
                self.assertEqual(done.exception.code, 0)
                command = run.call_args.args[0]
                self.assertEqual(command[command.index("--timeout") + 1], timeout)

    def test_claude_relay_default_is_180_and_failed_dispatch_never_retries(self):
        for flags, timeout in [([], 180), (["--timeout", "7"], 7)]:
            rows = [{"name": "peer", "sessionId": "peer-uuid"}]
            with patch("sys.argv", ["ask.py", "--session", "peer", "--message", "hi", *flags]), \
                    patch.object(ask, "native_roster", return_value=rows), \
                    patch.object(ask, "native_self_identity", return_value=None), \
                    patch.object(ask, "_local_session_files", return_value=[]), \
                    patch.object(ask, "native_relay_send", return_value=(False, "quota")) as relay:
                with self.assertRaisesRegex(SystemExit, "quota"):
                    ask.main()
                self.assertEqual(relay.call_count, 1)
                self.assertEqual(relay.call_args.kwargs["timeout"], timeout)

    def _closed_session(self, _=None):
        sid = "3a0d2fa4-6898-42a9-86b3-9b9c49838ed9"
        row = {"name": "paper", "sessionId": sid, "cwd": "/tmp", "kind": "background", "state": "blocked"}
        launched = SimpleNamespace(returncode=0, stdout="backgrounded", stderr="")
        return sid, row, launched

    def test_closed_session_reopens_in_its_folder_with_its_last_access(self):
        sid, row, launched = self._closed_session()
        opened = {"name": "paper", "sessionId": sid, "messagingSocketPath": "/sock", "pid": os.getpid()}
        with patch("sys.argv", ["ask.py", "--session", sid, "--exact", "--ensure", "--raw", "--message", "hi"]), \
                patch.object(ask.Path, "home", return_value=Path("/nonexistent")), \
                patch.object(ask, "native_roster", return_value=[row]), \
                patch.object(ask, "native_self_identity", return_value=None), \
                patch.object(ask, "session_continuation", return_value=row), \
                patch.object(ask, "session_last_settings", return_value=("/tmp", "bypassPermissions", "claude-opus-5-5")), \
                patch.object(ask, "session_process_running", return_value=False), \
                patch.object(ask, "_local_session_files", side_effect=[[], [], [opened], [opened], [opened]]), \
                patch.object(ask.subprocess, "run", return_value=launched) as run, \
                patch.object(ask, "direct_socket_send", return_value=(True, "sent")) as send, \
                patch.dict(os.environ, {"CLAUDE_CODE_CHILD_SESSION": "1", "CLAUDECODE": "1", "CLAUDE_EFFORT": "high"}):
            ask.main()
        self.assertEqual(run.call_args.args[0], ["claude", "--bg", "--resume", sid, "--permission-mode", "bypassPermissions",
                                                 "--model", "claude-opus-5-5", "--name", "paper"])
        self.assertEqual(run.call_args.kwargs["cwd"], "/tmp")
        env = run.call_args.kwargs["env"]
        self.assertNotIn("CLAUDE_CODE_CHILD_SESSION", env)   # it saves its own transcript
        self.assertNotIn("CLAUDECODE", env)
        self.assertEqual(env.get("CLAUDE_EFFORT"), "high")   # the user's settings pass through
        self.assertEqual(send.call_args.args[0], "/sock")

    def test_closed_session_missing_from_the_list_still_reopens(self):
        sid, _, launched = self._closed_session()
        opened = {"name": "paper", "sessionId": sid, "messagingSocketPath": "/sock", "pid": os.getpid()}
        with patch("sys.argv", ["ask.py", "--session", sid, "--exact", "--ensure", "--raw", "--message", "hi"]), \
                patch.object(ask.Path, "home", return_value=Path("/nonexistent")), \
                patch.object(ask, "native_roster", return_value=[]), \
                patch.object(ask, "native_self_identity", return_value=None), \
                patch.object(ask, "session_continuation", return_value=None), \
                patch.object(ask, "session_last_settings", return_value=("/tmp", None, None)), \
                patch.object(ask, "session_process_running", return_value=False), \
                patch.object(ask, "_local_session_files", side_effect=[[], [], [opened], [opened], [opened]]), \
                patch.object(ask.subprocess, "run", return_value=launched) as run, \
                patch.object(ask, "direct_socket_send", return_value=(True, "sent")) as send:
            ask.main()
        self.assertEqual(run.call_args.args[0], ["claude", "--bg", "--resume", sid])
        send.assert_called_once()

    def test_a_session_someone_else_holds_is_never_opened_twice(self):
        sid, row, _ = self._closed_session()
        with patch("sys.argv", ["ask.py", "--session", sid, "--exact", "--ensure", "--raw", "--message", "hi"]), \
                patch.object(ask, "REOPEN_SECONDS", 0), \
                patch.object(ask.Path, "home", return_value=Path("/nonexistent")), \
                patch.object(ask, "native_roster", return_value=[row]), \
                patch.object(ask, "session_continuation", return_value=row), \
                patch.object(ask, "session_last_settings", return_value=("/tmp", None, None)), \
                patch.object(ask, "session_process_running", return_value=True), \
                patch.object(ask, "_local_session_files", return_value=[]), \
                patch.object(ask.subprocess, "run") as run, \
                patch.object(ask, "direct_socket_send") as send:
            with self.assertRaisesRegex(SystemExit, "did not open"):
                ask.main()
        run.assert_not_called()
        send.assert_not_called()

    def _reopen(self, sid, row, launched, home):
        opened = {"name": "paper", "sessionId": sid, "messagingSocketPath": "/sock", "pid": os.getpid()}
        with patch("sys.argv", ["ask.py", "--session", sid, "--exact", "--ensure", "--raw", "--permission-mode", "default", "--message", "hi"]), \
                patch.object(ask.Path, "home", return_value=Path(home)), \
                patch.object(ask, "native_roster", return_value=[row]), \
                patch.object(ask, "native_self_identity", return_value=None), \
                patch.object(ask, "session_continuation", return_value=row), \
                patch.object(ask, "session_last_settings", return_value=("/tmp", "bypassPermissions", "claude-opus-5-5")), \
                patch.object(ask, "session_process_running", return_value=False), \
                patch.object(ask, "_local_session_files", side_effect=[[], [], [opened], [opened], [opened]]), \
                patch.object(ask.subprocess, "run", return_value=launched) as run, \
                patch.object(ask, "direct_socket_send", return_value=(True, "sent")) as send:
            ask.main()
        return run, send

    def test_a_background_session_is_reopened_with_its_model_and_name_and_no_copy(self):
        sid, row, launched = self._closed_session()
        with tempfile.TemporaryDirectory() as home:
            job = Path(home) / ".claude/jobs" / sid[:8]
            (job / "tmp").mkdir(parents=True)
            (job / "state.json").write_text(json.dumps({"name": "paper1 main", "respawnFlags": ["--model", "opus"]}))
            run, _ = self._reopen(sid, row, launched, home)
            self.assertFalse((job / "state.json").exists())   # any flag with a saved state starts a copy
            self.assertTrue((job / "tmp").is_dir())           # the job's files stay
            kept = list((Path(home) / ".devdroid/ask/job-states" / sid).glob("state-*.json"))
            self.assertEqual(len(kept), 1)                    # kept, never deleted
        self.assertEqual(run.call_args.args[0], ["claude", "--bg", "--resume", sid, "--permission-mode", "default",
                                                 "--model", "claude-opus-5-5", "--name", "paper1 main"])

    def test_a_copy_is_stopped_and_never_receives_the_message(self):
        sid, row, _ = self._closed_session()
        copy = SimpleNamespace(returncode=0, stdout="backgrounded \u00b7 54ff0a27 (idle)", stderr="")
        with tempfile.TemporaryDirectory() as home, self.assertRaisesRegex(SystemExit, "started a copy"):
            self._reopen(sid, row, copy, home)

    def test_a_listed_session_that_is_not_running_is_reopened_without_ensure(self):
        sid, row, _ = self._closed_session()
        opened = {"name": "paper", "sessionId": sid, "messagingSocketPath": "/sock", "pid": os.getpid()}
        with patch("sys.argv", ["ask.py", "--session", "paper", "--raw", "--message", "hi"]), \
                patch.object(ask, "native_roster", return_value=[row]), \
                patch.object(ask, "native_self_identity", return_value=None), \
                patch.object(ask, "session_inbox", return_value=None), \
                patch.object(ask, "reopen_session", return_value=opened) as reopen, \
                patch.object(ask, "direct_socket_send", return_value=(True, "direct socket /sock")) as send:
            ask.main()
        reopen.assert_called_once()
        send.assert_called_once()

    def test_exact_without_ensure_never_reopens(self):
        sid, row, _ = self._closed_session()
        with patch("sys.argv", ["ask.py", "--session", sid, "--exact", "--raw", "--message", "hi"]), \
                patch.object(ask, "native_roster", return_value=[row]), \
                patch.object(ask, "native_self_identity", return_value=None), \
                patch.object(ask, "session_continuation", return_value=row), \
                patch.object(ask, "_local_session_files", return_value=[]), \
                patch.object(ask, "reopen_session") as reopen:
            with self.assertRaisesRegex(SystemExit, "no registered inbox socket"):
                ask.main()
        reopen.assert_not_called()

    def test_last_settings_read_the_newest_folder_and_mode(self):
        sid = "3a0d2fa4-6898-42a9-86b3-9b9c49838ed9"
        with tempfile.TemporaryDirectory() as home:
            folder = Path(home) / ".claude/projects/p"
            folder.mkdir(parents=True)
            answer = lambda m: json.dumps({"type": "assistant", "message": {"model": m}}, separators=(",", ":"))
            (folder / (sid + ".jsonl")).write_text(
                json.dumps({"cwd": "/old", "permissionMode": "default"}) + "\n" + answer("claude-fable-5-1") + "\n" +
                json.dumps({"cwd": '/new "quoted"', "permissionMode": "bypassPermissions"}) + "\n" +
                answer("claude-opus-5-5") + "\n" + answer("<synthetic>") + "\n")
            with patch.object(ask.Path, "home", return_value=Path(home)):
                self.assertEqual(ask.session_last_settings(sid), ('/new "quoted"', "bypassPermissions", "claude-opus-5-5"))

    def test_roster_failure_does_not_spawn_a_replacement(self):
        with patch("sys.argv", ["ask.py", "--session", "jobs", "--ensure", "--message", "hi"]), \
                patch.object(ask, "native_roster", return_value=None), \
                patch.object(ask, "persistent_claude_worker") as worker:
            with self.assertRaisesRegex(SystemExit, "could not read"):
                ask.main()
            worker.assert_not_called()

    def test_remote_failure_and_equals_options_do_not_retry_or_leak_local_paths(self):
        args = ["ask.py", "--codex", "--host=box", "--session=thread", "--raw", "--message=hi",
                "--metadata=/local/metadata.json", "--output=/local/output.txt"]
        reply = SimpleNamespace(returncode=1, stdout=json.dumps({"stdout": "", "stderr": "ERROR: quota", "metadata": None, "output": None}), stderr="")
        with patch("sys.argv", args), patch.object(ask.subprocess, "run", return_value=reply) as run:
            with self.assertRaises(SystemExit) as done:
                ask.main()
            self.assertEqual(done.exception.code, 1)
            self.assertEqual(run.call_count, 1)
        packet = json.loads(run.call_args.kwargs["input"])
        self.assertEqual(packet["argv"], ["--codex", "--session=thread", "--raw"])
        self.assertEqual(packet["body"], "hi")
        self.assertTrue(packet["metadata"] and packet["output"])

    def test_remote_bootstrap_discovers_independent_ask_and_transfers_files(self):
        # Run the real bootstrap against a fake ask executable, never SSH or an agent.
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            fake = home / "independent ask.py"
            fake.write_text('''import json,sys
from pathlib import Path
a=sys.argv[1:]
value=Path(a[a.index("--prompt-file")+1]).read_text()
Path(a[a.index("--metadata")+1]).write_text(json.dumps({"threadId":"exact-thread","status":"accepted"}))
Path(a[a.index("--output")+1]).write_text("answer:"+value)
print(json.dumps({"prompt":value,"argv":a}))
''')
            env = {**os.environ, "HOME": directory, "TMPDIR": directory}
            env.pop("ASK_SCRIPT", None); env.pop("CLAUDE_PLUGIN_ROOT", None)
            packet = {"argv": ["--codex", "--session", "exact-thread", "--raw"], "body": "`$HOME` $(literal)\nnext", "metadata": True, "output": True}
            for location in ["override", "plugin", "user"]:
                current = dict(env)
                if location == "override":
                    current["ASK_SCRIPT"] = str(fake)
                else:
                    root = home / location
                    dependency = root / ("skills/ask/scripts/ask.py" if location == "plugin" else ".claude/skills/ask/scripts/ask.py")
                    dependency.parent.mkdir(parents=True, exist_ok=True)
                    dependency.write_text(fake.read_text())
                    if location == "plugin": current["CLAUDE_PLUGIN_ROOT"] = str(root)
                    else: current["HOME"] = str(root)
                result = subprocess.run([sys.executable, "-c", ask.REMOTE_BOOTSTRAP], input=json.dumps(packet), capture_output=True, text=True, env=current)
                self.assertEqual(result.returncode, 0, result.stderr)
                receipt = json.loads(result.stdout)
                self.assertEqual(receipt["metadata"]["threadId"], "exact-thread")
                self.assertEqual(receipt["output"], "answer:" + packet["body"])
                self.assertEqual(json.loads(receipt["stdout"])["prompt"], packet["body"])
                self.assertFalse(any(home.glob("ask-worker-*")))
            env["ASK_SCRIPT"] = str(home / "missing.py")
            result = subprocess.run([sys.executable, "-c", ask.REMOTE_BOOTSTRAP], input=json.dumps(packet), capture_output=True, text=True, env=env)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("ERROR: remote /ask missing", result.stderr)

    def test_remote_bootstrap_finds_the_installed_session_tools_plugin_without_override(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            provider=root/'provider/skills/ask/scripts/ask.py'
            provider.parent.mkdir(parents=True)
            provider.write_text('print("registry dependency")\n')
            registry=root/'.claude/plugins/installed_plugins.json'
            registry.parent.mkdir(parents=True)
            registry.write_text(json.dumps({'plugins':{'session-tools@devdroid':[{'installPath':str(root/'provider')}]}}))
            env={**os.environ,'HOME':directory};env.pop('CLAUDE_PLUGIN_ROOT',None);env.pop('ASK_SCRIPT',None)
            request={'argv':['--list'],'body':None,'metadata':False,'output':False}
            result=subprocess.run([sys.executable,'-c',ask.REMOTE_BOOTSTRAP],input=json.dumps(request),text=True,capture_output=True,env=env)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads(result.stdout)['stdout'],'registry dependency\n')


if __name__ == "__main__":
    unittest.main()


class CodexMatchingTests(unittest.TestCase):
    def test_a_partial_name_never_matches_another_thread_by_its_preview(self):
        threads = [{"id": "a" * 36, "name": "w_policy", "preview": "coordinate with w_eval on the guard"},
                   {"id": "b" * 36, "name": "w_eval-native", "preview": "evaluate"}]
        self.assertEqual(codex.resolve_thread(threads, "w_eval")["id"], "b" * 36)
        with self.assertRaises(codex.ProtocolError):
            codex.resolve_thread(threads[:1], "w_eval")

    def test_name_at_host_reaches_the_other_machine(self):
        with patch("sys.argv", ["ask.py", "--session", "example-planner@relay-host", "--raw", "--message", "hi"]), \
                patch.object(ask, "remote_ask", side_effect=SystemExit(0)) as remote:
            with self.assertRaises(SystemExit):
                ask.main()
        args = remote.call_args.args[0]
        self.assertEqual((args.session, args.host), ("example-planner", "relay-host"))

    def test_a_recent_login_refresh_is_named_as_the_likely_cause(self):
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / ".codex").mkdir()
            (Path(home) / ".codex" / "auth.json").write_text("{}")
            with patch.object(codex.Path, "home", return_value=Path(home)):
                self.assertIn("refreshed its login", codex.login_refresh_note())


def test_an_old_name_reaches_the_session_it_became(monkeypatch):
    live = {"sessionId": "new-uuid", "name": "competitions", "pid": 1}
    monkeypatch.setattr(ask, "_local_session_files", lambda: [
        {"sessionId": "old-uuid", "name": "ros2-de", "parkedJobId": "new"}, live])
    monkeypatch.setattr(ask, "session_continuation", lambda sid, roster: live if sid == "old-uuid" else None)
    assert ask.renamed_session("ros2-de", [live]) == live
    renamed = {"sessionId": "x", "name": "lead", "formerNames": [{"name": "planner"}]}
    assert ask.renamed_session("planner", [renamed]) == renamed
    assert ask.renamed_session("nobody", [live]) is None


def test_the_relay_counts_as_delivered_only_when_its_send_succeeded():
    use = json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "SendMessage"}]}})
    ok = json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1"}]}})
    bad = json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": True}]}})
    asked = json.dumps({"type": "result", "result": "I did not pick one. Which one should receive it?"})
    assert ask.relay_outcome(0, "\n".join([use, ok]), "")[0] is True
    assert ask.relay_outcome(0, "\n".join([use, bad]), "")[0] is False
    refused = ask.relay_outcome(0, asked, "")
    assert refused[0] is False and refused[1].startswith("RELAY_NOT_SENT") and "Which one" in refused[1]


def test_a_session_moved_to_another_machine_is_never_reopened_here(tmp_path, monkeypatch):
    monkeypatch.setattr(ask.Path, "home", lambda: tmp_path)
    register_machine('remote-host')
    folder = tmp_path / ".devdroid/move-session/abc-uuid"; folder.mkdir(parents=True)
    (folder / "record.json").write_text(json.dumps({"state": "away", "host": "remote-host"}))
    (folder / "record.json").chmod(0o600)
    assert ask.moved_away("abc-uuid") == "remote-host"
    try:
        ask.reopen_session(SimpleNamespace(), "abc-uuid", None)
        raise AssertionError("reopened an away session")
    except SystemExit as error:
        assert "SESSION_AWAY" in str(error) and "--host remote-host" in str(error)
    (folder / "record.json").write_text(json.dumps({"state": "home", "host": "remote-host"}))
    assert ask.moved_away("abc-uuid") is None


def test_a_message_to_an_away_session_follows_it_to_its_host(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ask.Path, "home", lambda: tmp_path)
    register_machine('remote-host')
    folder = tmp_path / ".devdroid/move-session/abc-uuid"; folder.mkdir(parents=True)
    (folder / "record.json").write_text(json.dumps({"state": "away", "host": "remote-host"}))
    (folder / "record.json").chmod(0o600)
    monkeypatch.setattr(ask, "native_roster", lambda host=None: [])
    monkeypatch.setattr(ask, "session_inbox", lambda sid: None)
    monkeypatch.setattr(ask, "session_compaction", lambda sid: None)
    relayed = {}
    def fake_remote(args, body):
        relayed.update(host=args.host, session=args.session, body=body); raise SystemExit(0)
    monkeypatch.setattr(ask, "remote_ask", fake_remote)
    monkeypatch.setattr(ask, "reopen_session", lambda *a: (_ for _ in ()).throw(AssertionError("reopened here")))
    monkeypatch.setattr(sys, "argv", ["ask.py", "--session", "abc-uuid", "--exact", "--ensure", "--message", "hi"])
    try:
        ask.main()
    except SystemExit as error:
        assert error.code == 0
    assert relayed == {"host": "remote-host", "session": "abc-uuid", "body": "hi"}
    assert "moved to remote-host" in capsys.readouterr().err
    # --inspect answers from the ledger without crossing the network
    monkeypatch.setattr(sys, "argv", ["ask.py", "--session", "abc-uuid", "--exact", "--inspect"])
    relayed.clear()
    ask.main()
    assert json.loads(capsys.readouterr().out) == {"sessionId": "abc-uuid", "name": None, "host": "remote-host", "compactedAt": None}
    assert relayed == {}


def test_a_rename_of_an_away_session_follows_it_to_its_host_and_writes_nothing_here(tmp_path, monkeypatch):
    sid = "55555555-5555-4555-8555-555555555555"
    monkeypatch.setattr(ask.Path, "home", lambda: tmp_path)
    register_machine('box')
    folder = tmp_path / ".devdroid/move-session" / sid; folder.mkdir(parents=True)
    (folder / "record.json").write_text(json.dumps({"state": "away", "host": "box"}))
    (folder / "record.json").chmod(0o600)
    transcript = tmp_path / ".claude/projects/p" / (sid + ".jsonl"); transcript.parent.mkdir(parents=True)
    transcript.write_text('{"type":"user"}\n')
    monkeypatch.setattr(ask, "native_roster", lambda host=None: [])
    monkeypatch.setattr(ask, "session_inbox", lambda sid: None)
    relayed = {}
    def fake_remote(args, body):
        relayed.update(host=args.host, rename=args.rename, argv=list(sys.argv), body=body); raise SystemExit(0)
    monkeypatch.setattr(ask, "remote_ask", fake_remote)
    monkeypatch.setattr(ask, "reopen_session", lambda *a: (_ for _ in ()).throw(AssertionError("reopened here")))
    monkeypatch.setattr(sys, "argv", ["ask.py", "--rename", "new name", "--session", sid, "--exact"])
    try:
        ask.main()
    except SystemExit as error:
        assert error.code == 0
    assert relayed["host"] == "box" and relayed["rename"] == "new name" and relayed["body"] is None
    assert "--exact" in relayed["argv"] and "--rename" in relayed["argv"]
    assert transcript.read_text() == '{"type":"user"}\n'


def test_a_session_that_went_home_is_forwarded_home_from_the_machine_it_left(tmp_path, monkeypatch):
    monkeypatch.setattr(ask.Path, "home", lambda: tmp_path)
    register_machine('home-host')
    folder = tmp_path / ".devdroid/move-session/abc-uuid"; folder.mkdir(parents=True)
    note = {"id": "abc-uuid", "home": "user@home-host", "back": "ssh ..."}
    (folder / "home.json").write_text(json.dumps(note))
    (folder / "home.json").chmod(0o600)
    assert ask.moved_away("abc-uuid") is None              # still here: it was moved here and runs here
    (folder / "home.json").write_text(json.dumps(dict(note, returned=True)))
    assert ask.moved_away("abc-uuid") == "home-host"   # it went home: messages follow it there


def test_a_short_id_finds_a_session_that_moved_away(tmp_path, monkeypatch):
    monkeypatch.setattr(ask.Path, "home", lambda: tmp_path)
    full = "11111111-1111-4111-8111-111111111111"
    folder = tmp_path / ".devdroid/move-session" / full; folder.mkdir(parents=True)
    (folder / "home.json").write_text(json.dumps({"id": full, "home": "user@home-host", "returned": True}))
    assert ask.moved_by_prefix("11111111") == full
    assert ask.moved_by_prefix("1111") is None              # too short to be an id
    assert ask.moved_by_prefix("devdroid") is None          # a name, not an id
    (tmp_path / ".devdroid/move-session" / "11111111-other").mkdir()
    (tmp_path / ".devdroid/move-session" / "11111111-other" / "record.json").write_text("{}")
    assert ask.moved_by_prefix("11111111") is None          # two matches: no guess


def test_one_session_listed_twice_is_one_session_its_newest_process():
    rows = [{"name": "a", "sessionId": "s1", "pid": 1, "startedAt": 100},
            {"name": "a", "sessionId": "s1", "pid": 2, "startedAt": 200},
            {"name": "b", "sessionId": "s2", "pid": 3, "startedAt": 50}, {"name": "no-id"}]
    assert ask.one_per_session(rows) == [rows[1], rows[2], rows[3]]


def test_a_name_found_on_one_other_machine_is_sent_there(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(ask.Path, "home", lambda: tmp_path)   # no real move records or sessions
    rosters = {"remote-host": [{"name": "example-worker", "sessionId": "44444444-x"}], "relay-host": [{"name": "example-planner", "sessionId": "d4"}]}
    monkeypatch.setattr(ask, "other_machines", lambda: ["relay-host", "remote-host"])
    monkeypatch.setattr(ask, "native_roster", lambda host=None: rosters.get(host, []) if host else [])
    monkeypatch.setattr(ask, "native_self_identity", lambda: None)
    sent = {}
    def remote(args, body):
        sent.update(host=args.host, body=body); raise SystemExit(0)
    monkeypatch.setattr(ask, "remote_ask", remote)
    monkeypatch.setattr(sys, "argv", ["ask.py", "--session", "example-worker", "--raw", "--message", "hi"])
    try:
        ask.main()
    except SystemExit as error:
        assert error.code == 0
    assert sent == {"host": "remote-host", "body": "hi"}
    assert "runs on remote-host" in capsys.readouterr().err
    # an id prefix finds it too, and --inspect only reports where it runs
    monkeypatch.setattr(sys, "argv", ["ask.py", "--session", "44444444", "--inspect"])
    ask.main()
    assert json.loads(capsys.readouterr().out) == {"sessionId": "44444444-x", "name": "example-worker", "host": "remote-host"}


def test_a_name_on_two_other_machines_is_refused_with_both_addresses(monkeypatch, tmp_path):
    monkeypatch.setattr(ask.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(ask, "other_machines", lambda: ["compute-host", "remote-host"])
    monkeypatch.setattr(ask, "native_roster", lambda host=None: [{"name": "worker", "sessionId": host + "-id"}] if host else [])
    monkeypatch.setattr(ask, "native_self_identity", lambda: None)
    monkeypatch.setattr(sys, "argv", ["ask.py", "--session", "worker", "--raw", "--message", "hi"])
    try:
        ask.main()
        raise AssertionError("delivered to one of two")
    except SystemExit as error:
        assert "more than one machine" in str(error) and "worker@compute-host" in str(error) and "worker@remote-host" in str(error)


def test_other_machines_read_the_inventory_migrated_by_setup(tmp_path, monkeypatch):
    monkeypatch.setattr(ask.Path, "home", lambda: tmp_path)
    (tmp_path / ".devdroid/text").mkdir(parents=True)
    (tmp_path / ".devdroid/text/config.json").write_text(json.dumps({"host": "home-host", "machines": ["home-host", "relay-host", "bad host"]}))
    (tmp_path / ".devdroid/move-session/s").mkdir(parents=True)
    (tmp_path / ".devdroid/move-session/s/record.json").write_text(json.dumps({"host": "remote-host"}))
    (tmp_path / ".devdroid/text/config.json").chmod(0o600)
    (tmp_path / ".devdroid/move-session/s/record.json").chmod(0o600)
    from session_registry import machines
    machines()
    assert real_other_machines() == ["relay-host", "remote-host"]


class CodexHostTests(unittest.TestCase):
    """How the Codex service was started decides whether its agents can show questions on screen."""

    def fake_run(self, spawn):
        def run(cmd, **kw):
            out = "4242\n" if cmd[0] == "lsof" else (f"\tspawn type = {spawn} (3)\n" if cmd[0] == "launchctl" else "")
            return SimpleNamespace(stdout=out, returncode=0)
        return run

    def test_desktop_start_is_interactive(self):
        if sys.platform != "darwin":
            self.skipTest("macOS only")
        host = ask.codex_host("/nonexistent.sock", run=self.fake_run("daemon"), env_of=lambda pid: {"__CFBundleIdentifier": "com.example.terminal", "XPC_SERVICE_NAME": "0"})
        self.assertTrue(host["interactive"])

    def test_ssh_start_is_flagged_with_the_fix(self):
        if sys.platform != "darwin":
            self.skipTest("macOS only")
        host = ask.codex_host("/nonexistent.sock", run=self.fake_run("daemon"), env_of=lambda pid: {"SSH_CONNECTION": "1 2 3 4", "XPC_SERVICE_NAME": "0"})
        self.assertFalse(host["interactive"]); self.assertEqual(host["startedBy"], "ssh"); self.assertIn("restart", host["fix"])

    def test_background_launchd_job_is_flagged_and_interactive_job_is_not(self):
        if sys.platform != "darwin":
            self.skipTest("macOS only")
        env = lambda pid: {"XPC_SERVICE_NAME": "com.example.agents"}
        self.assertFalse(ask.codex_host("/x.sock", run=self.fake_run("daemon"), env_of=env)["interactive"])
        self.assertTrue(ask.codex_host("/x.sock", run=self.fake_run("interactive"), env_of=env)["interactive"])

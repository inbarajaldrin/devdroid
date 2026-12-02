from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import cq

REAL_RUN = subprocess.run


class RemoteInstallRecordTests(unittest.TestCase):
    """Run the SSH payloads locally against disposable remote homes."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.codex_home = self.home / '.codex'
        (self.home / ".claude" / "plugins").mkdir(parents=True)

    def install(self, version, scope="user", updated="2026-01-01T00:00:00Z", marketplace="mkt", project=None):
        root = self.home / ".claude" / "plugins" / "cache" / marketplace / "session-tools" / version
        script = root / cq.REMOTE_PATH
        script.parent.mkdir(parents=True)
        script.write_text(f"import sys\nprint({version!r}, *sys.argv[1:])\n")
        entry = {"scope": scope, "installPath": str(root), "version": version, "lastUpdated": updated}
        if project:
            entry["projectPath"] = project
        return f"session-tools@{marketplace}", entry

    def write_record(self, *installs):
        plugins = {}
        for plugin_id, entry in installs:
            plugins.setdefault(plugin_id, []).append(entry)
        (self.home / ".claude" / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"version": 2, "plugins": plugins}))

    def fake_ssh(self, cmd, **kw):
        # Run the command ssh would hand the host, with the host's home as HOME.
        env = dict(os.environ, HOME=str(self.home), CODEX_HOME=str(self.codex_home))
        return REAL_RUN(["bash", "-c", ' '.join(cmd[6:])], env=env, **kw)

    def run_remote(self, argv, **kw):
        with patch.object(cq.subprocess, "run", side_effect=self.fake_ssh):
            return cq._run_remote_cq("box", argv, capture=True, **kw)

    def test_runs_the_recorded_user_install(self):
        self.install("stray", updated="2026-09-01T00:00:00Z")  # in the cache, not in the record
        self.write_record(
            self.install("old", updated="2026-01-01T00:00:00Z", marketplace="other"),
            self.install("current", updated="2026-02-01T00:00:00Z"),
            self.install("proj", scope="project", updated="2026-03-01T00:00:00Z",
                         marketplace="third", project="/some/repo"),
        )
        rc, out = self.run_remote(["search", "a b", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "current search a b --json")

    def test_user_scope_wins_over_managed(self):
        self.write_record(
            self.install("managed", scope="managed", updated="2026-05-01T00:00:00Z", marketplace="org"),
            self.install("mine", updated="2026-01-01T00:00:00Z"),
        )
        self.assertEqual(self.run_remote(["x"])[1].strip(), "mine x")

    def test_no_record_stops_naming_the_host(self):
        self.install("unrecorded")  # a cache copy alone is not an install
        with self.assertRaises(SystemExit) as stop:
            self.run_remote(["search", "q"])
        self.assertIn("box", str(stop.exception))
        self.assertIn("installed_plugins.json", str(stop.exception))

    def test_project_only_install_is_no_record(self):
        self.write_record(self.install("proj", scope="project", project="/some/repo"))
        with self.assertRaises(SystemExit) as stop:
            self.run_remote(["search", "q"])
        self.assertIn("box", str(stop.exception))

    def test_recorded_install_without_cq_stops(self):
        plugin_id, entry = self.install("gone")
        entry["installPath"] = str(self.home / "missing")
        self.write_record((plugin_id, entry))
        with self.assertRaises(SystemExit) as stop:
            self.run_remote(["search", "q"])
        self.assertIn("box", str(stop.exception))
        self.assertIn(cq.REMOTE_PATH, str(stop.exception))

    def test_search_and_provenance_stop_without_a_record_too(self):
        for argv in (["search", "q"], ["provenance", "x.py", "--json"]):
            with self.assertRaises(SystemExit) as stop:
                self.run_remote(argv)
            self.assertIn("box", str(stop.exception))

    def test_codex_registry_without_a_claude_install(self):
        self.codex_home = self.home / 'custom-codex'
        _, entry = self.install('codex')
        entry.pop('scope')
        registry = self.codex_home / 'plugins/installed_plugins.json'
        registry.parent.mkdir(parents=True)
        registry.write_text(json.dumps({'plugins': {'session-tools@fixture': entry}}))
        self.assertEqual(self.run_remote(['search', 'q'])[1].strip(), 'codex search q')

    def test_newest_user_install_wins_across_harnesses(self):
        self.write_record(self.install('claude'))
        name, entry = self.install('codex', updated='2026-12-01T00:00:00Z')
        registry = self.codex_home / 'plugins/installed_plugins.json'
        registry.parent.mkdir(parents=True)
        registry.write_text(json.dumps({'plugins': {name: [entry]}}))
        self.assertEqual(self.run_remote(['grep', 'q'])[1].strip(), 'codex grep q')

    def test_remote_fetch_preserves_provider_and_resume_interface(self):
        cases = [
            ('.claude/projects/repo/claude-id.jsonl', 'claude-id', 'Claude Code', 'claude --resume',
             {'type': 'user', 'cwd': '/repo', 'message': {'content': 'hello'}}),
            ('.codex/sessions/2026/12/02/rollout-2026-12-02-codex-id.jsonl', 'codex-id',
             'Codex CLI', 'codex resume', {'type': 'session_meta', 'payload': {'cwd': '/repo'}}),
            ('.cursor/projects/repo/agent-transcripts/cursor-id/transcript.jsonl', 'cursor-id',
             'Cursor', 'cursor-agent --resume', {'role': 'user', 'message': {'content': 'hello'}}),
        ]
        with patch.object(cq.subprocess, 'run', side_effect=self.fake_ssh), \
             patch.object(cq, '_REMOTE_CACHE', self.home / 'cache'):
            for name, sid, group, command, row in cases:
                with self.subTest(provider=group):
                    path = self.home / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    row['audit_file'] = 'widget.py'
                    path.write_text(json.dumps(row) + '\n')
                    session = cq._fetch_remote_session('box', sid)
                    self.assertEqual(session['group'], group)
                    self.assertEqual(session['path'].read_text(), path.read_text())
                    info = cq.get_session_info(session)
                    self.assertIn(command, cq.build_resume_command(info['session_id'], info['cwd'], info['group']))
            candidates = cq._provenance_remote_candidates('box', '/repo/widget.py')
            self.assertEqual({runtime for _, _, runtime in candidates}, {'claude-code', 'codex', 'cursor'})

    def test_ambiguous_remote_id_does_not_fetch_an_arbitrary_session(self):
        for folder in ('.claude/projects/repo', '.codex/sessions/2026/12/02'):
            path = self.home / folder / 'shared-id.jsonl'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('{}\n')
        with patch.object(cq.subprocess, 'run', side_effect=self.fake_ssh):
            self.assertIsNone(cq._remote_locate_session('box', 'shared-id'))


if __name__ == "__main__":
    unittest.main()

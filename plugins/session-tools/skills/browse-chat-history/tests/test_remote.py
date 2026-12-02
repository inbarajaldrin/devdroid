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
    """--host finds cq only through the other machine's installed_plugins.json."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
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
        env = dict(os.environ, HOME=str(self.home))
        return REAL_RUN(["bash", "-c", cmd[-1]], env=env, **kw)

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


if __name__ == "__main__":
    unittest.main()

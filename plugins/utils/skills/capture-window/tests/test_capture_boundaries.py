"""Capture policies and failure boundaries using fake tools and settings."""
if __package__:
    from . import environment
else:
    import environment
import contextlib
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from test_unit import c, temporary_directory


class CaptureBoundaries(unittest.TestCase):
    def stage_fixture(self, folder):
        value = {"current": True, "writes": []}
        def command(args, **kwargs):
            if args[1] == "export":
                import plistlib
                return plistlib.dumps({"GloballyEnabled": value["current"]}).decode()
            if args[1] == "write":
                # Restoration evidence must already be durable at the first write.
                if args[-1] == "false":
                    self.assertTrue((Path(folder) / "stage-manager-restore.json").exists())
                value["current"] = args[-1] == "true"
                value["writes"].append(value["current"])
                return ""
            raise AssertionError(args)
        return value, command

    def stage_backend(self, value, fail=False, visible=False):
        class Backend(c.Mac):
            def front(self): return {"app": "Editor", "id": "11"}
            def windows(self):
                return [dict(id="42", title="Fixture", app="Fixture", width=900, height=600)]
            def bring_forward(self, pid): raise AssertionError("Must never focus an app")
            def shot(self, window, output):
                if value["current"] and not visible:
                    raise c.Failure(c.BLANK, "Window is shrunk by Stage Manager", {"stage_manager_spoiled": True})
                if fail:
                    raise c.Failure(c.CAPTURE, "Capture failed")
                output.write_bytes(b"fixture pixels")
                return dict(pixel_size=[1800, 1200])
        return Backend()

    def test_strip_window_ranks_above_larger_unavailable_utility(self):
        utility = dict(id="1", title="", app="Fixture", width=500, height=500, capturable=False)
        strip = dict(id="2", title="Wanted", app="Fixture", width=172, height=167, capturable=False, stage_manager_shrunk=True)
        self.assertEqual(c.select([utility, strip], "Fixture")[0]["id"], "2")

    def test_shrunk_window_switches_and_restores_without_focus(self):
        with temporary_directory() as folder:
            value, command = self.stage_fixture(folder)
            args = c.parser().parse_args(["shot", "Fixture"])
            result = c.receipt("shot")
            with patch.object(c, "cache_dir", return_value=Path(folder)), patch.object(c, "run", side_effect=command), patch.object(c, "load_settings", return_value={}):
                c.capture_one(self.stage_backend(value), args, result, Path(folder) / "shot.png")
            self.assertEqual(value["writes"], [False, True])
            self.assertEqual(result["pixel_size"], [1800, 1200])
            self.assertEqual(result["front_app_before"], result["front_app_after"])
            self.assertTrue(result["stage_manager_restored"])

    def test_failed_capture_restores_stage_manager(self):
        with temporary_directory() as folder:
            value, command = self.stage_fixture(folder)
            args = c.parser().parse_args(["shot", "Fixture"])
            with patch.object(c, "cache_dir", return_value=Path(folder)), patch.object(c, "run", side_effect=command), patch.object(c, "load_settings", return_value={}):
                with self.assertRaises(c.Failure):
                    c.capture_one(self.stage_backend(value, fail=True), args, c.receipt("shot"), Path(folder) / "shot.png")
            self.assertEqual(value["writes"], [False, True])
            self.assertTrue(value["current"])
            self.assertFalse((Path(folder) / "stage-manager-restore.json").exists())

    def test_crashed_run_is_restored_before_next_capture(self):
        with temporary_directory() as folder:
            value, command = self.stage_fixture(folder)
            value["current"] = False
            journal = Path(folder) / "stage-manager-restore.json"
            journal.write_text(json.dumps(dict(value=True, started=0)))
            args = c.parser().parse_args(["shot", "Fixture"])
            with patch.object(c, "cache_dir", return_value=Path(folder)), patch.object(c, "run", side_effect=command), patch.object(c, "load_settings", return_value={}):
                c.capture_one(self.stage_backend(value), args, c.receipt("shot"), Path(folder) / "shot.png")
            self.assertEqual(value["writes"], [True, False, True])
            self.assertTrue(value["current"])
            self.assertFalse(journal.exists())

    def test_healthy_setup_never_prompts_and_migrates_bring_forward(self):
        with temporary_directory() as folder:
            path = Path(folder) / "settings.json"
            path.write_text(json.dumps(dict(stage_manager="bring-forward")))
            with patch.dict(os.environ, CAPTURE_WINDOW_SETTINGS=str(path)), patch.object(c.platform, "system", return_value="Darwin"), patch.object(c.Mac, "check", return_value={"shot_available": True}), patch("builtins.input", side_effect=AssertionError("Must not ask")):
                result = c.setup(c.parser().parse_args(["setup", "--show"]))
            self.assertEqual(result["unanswered"], [])
            self.assertEqual(result["settings"]["stage_manager"], "switch")

    def test_visible_capture_never_writes_stage_manager(self):
        with temporary_directory() as folder:
            value, command = self.stage_fixture(folder)
            with patch.object(c, "cache_dir", return_value=Path(folder)), patch.object(c, "run", side_effect=command):
                c.capture_one(self.stage_backend(value, visible=True), c.parser().parse_args(["shot", "Fixture"]), c.receipt("shot"), Path(folder) / "shot.png")
            self.assertEqual(value["writes"], [])

    def test_geometry_ratio_rejects_thumbnail_not_small_window(self):
        self.assertTrue(c.geometry_spoiled([400, 300], [100, 75]))
        self.assertFalse(c.geometry_spoiled([40, 30], [40, 30]))

    def test_measured_thumbnail_signals(self):
        self.assertTrue(c.thumbnail_signal(error_code=-3811))
        self.assertTrue(c.thumbnail_signal(content_scale=0.1378))
        self.assertTrue(c.thumbnail_signal(content_scale=0.99))
        self.assertFalse(c.thumbnail_signal(content_scale=1.0))
        self.assertFalse(c.thumbnail_signal(error_code=-1, content_scale=1.0))

    def test_wayland_check_and_missing_window(self):
        with patch.dict(os.environ, WAYLAND_DISPLAY="wayland-test", XDG_SESSION_TYPE="wayland"):
            backend = c.Linux(":123")
            with patch.object(backend, "ready"):
                result = backend.check()
        self.assertTrue(result["wayland_session"])
        self.assertFalse(result["native_wayland_capture"])

    def test_every_desktop_recording_warns_about_transients(self):
        data = c.receipt("record")
        c.desktop_recording_warning(data)
        self.assertTrue(any("private display" in w and "between" in w for w in data["warnings"]))
        self.assertEqual(data["occlusion_guarantee"], "polled only")

    def test_real_shot_no_display(self):
        cli = Path(c.__file__).with_name("capture")
        env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        with patch.object(c.platform, "system", return_value="Linux"), patch.dict(os.environ, env, clear=True), patch.object(c.sys, "argv", [str(cli), "shot", "fixture"]), contextlib.redirect_stdout(io.StringIO()) as output:
            with self.assertRaises(SystemExit) as caught:
                c.main()
        self.assertEqual(caught.exception.code, c.DISPLAY, output.getvalue())

    def test_late_recording_fails(self):
        self.assertTrue(c.recording_late(4, 2, 60))
        self.assertFalse(c.recording_late(2.01, 2, 30))

    def test_mixed_checkpoint_identity_warns(self):
        result = c.receipt("encode")
        c.checkpoint_identity([dict(app="App", id="1", window_title="first"), dict(app="App", id="1", window_title="second")], result)
        self.assertTrue(result["warnings"])
        self.assertIsNone(result["window_title"])
        self.assertFalse(result["identity_verified"])

    def test_default_paths_do_not_collide(self):
        args = [c.parser().parse_args(["shot", "fixture"]) for _ in range(2)]
        self.assertNotEqual(args[0].output, args[1].output)

    def test_title_cannot_override_map_state(self):
        self.assertFalse(c.mapped_window('Window id: 0x21 "IsViewable"\n Map State: IsUnMapped'))

    def test_receipt_identity_types(self):
        self.assertEqual(c.normalize_id(42), "42")
        self.assertEqual(c.normalize_front("Fixture"), dict(app="Fixture", id=None))

if __name__ == "__main__":
    unittest.main()

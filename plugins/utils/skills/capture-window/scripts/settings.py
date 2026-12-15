"""Optional capture policies, saved atomically outside the skill."""
import fcntl
import json
import os
from pathlib import Path
import tempfile

FEATURES = {
    "private_display": ("Private Linux display: recommend an owned Xvfb/Xephyr display to keep capture away from your desktop.", ("prefer", "require", "shared")),
    "stage_manager": ("Stage Manager shrinks a background window: temporarily switch it off, capture in the background, and restore its original value.", ("switch", "report")),
}


def cache_dir():
    return Path(os.environ.get("CAPTURE_WINDOW_HOME", Path.home() / ".devdroid" / "capture-window"))


def settings_path():
    return Path(os.environ.get("CAPTURE_WINDOW_SETTINGS", cache_dir() / "settings.json"))


def load_settings():
    path = settings_path()
    data = json.loads(path.read_text()) if path.exists() else {}
    if isinstance(data, dict):
        data.pop("mac_permission", None)
        data.pop("linux_packages", None)
        if data.get("private_display") == "ask":
            data["private_display"] = "prefer"
    if isinstance(data, dict) and data.get("stage_manager") in ("bring-forward", "wait", "ask"):
        data["stage_manager"] = "switch"
    if not isinstance(data, dict) or any(k not in FEATURES or v not in FEATURES[k][1] for k, v in data.items()):
        raise ValueError("Invalid saved setup answers; correct them with setup --set feature=choice.")
    return data


def save_answers(answers):
    for key, value in answers.items():
        if key not in FEATURES or value not in FEATURES[key][1]:
            raise ValueError("Unknown setup answer; use stage_manager=switch/report or private_display=prefer/require/shared.")
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = dict(load_settings(), **answers)
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temp:
            staged = Path(temp.name)
            try:
                json.dump(data, temp)
                temp.flush()
                os.fsync(temp.fileno())
                os.replace(staged, path)
            finally:
                staged.unlink(missing_ok=True)
    return data

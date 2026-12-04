"""Read workspace records in place, without locks, migrations or delivery marks."""
import json
from pathlib import Path

from runtime import Refused, harness_root, read_json


class Workspace:
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        if not self.root.is_dir():
            raise Refused("WORKSPACE_MISSING", "The selected workspace does not exist.")
        harness = harness_root(self.root)
        if harness and self.root not in (harness, harness / "harness"):
            raise Refused("WORKSPACE_ROOT", "Choose the Career folder or its harness folder.")
        self.root = harness or self.root
        self.layout = "harness" if harness else "career"
        self.data = self.root / "harness/data" if harness else self.root / "data"
        self.applications = self.root / "applications" if harness else self.data / "applications"
        self.material = self.root / "harness" if harness else self.root

    def _safe(self, path):
        if not path.resolve().is_relative_to(self.root):
            raise Refused("WORKSPACE_PATH", "Workspace records must stay inside the selected folder.")
        return path

    def records(self, kind):
        rows = []
        for path in sorted((self.data / kind).glob("*.json")):
            value = read_json(self._safe(path))
            if not isinstance(value, dict) or not value.get("id"):
                raise Refused("WORKSPACE_RECORD", f"Invalid record: {path.relative_to(self.root)}")
            rows.append(value)
        return rows

    def listing(self, kind, *, open_only=False):
        if kind in ("postings", "questions"):
            rows = self.records(kind)
            return [row for row in rows if row.get("status") == "open"] if open_only else rows
        if kind == "applications":
            postings = self.records("postings")
            rows = []
            pattern = "*/*" if self.layout == "harness" else "*"
            for folder in sorted(self.applications.glob(pattern)):
                self._safe(folder)
                if not folder.is_dir():
                    continue
                relative = str(folder.relative_to(self.root))
                # Material paths are the harness's own link between records and folders.
                ids = [rec["id"] for rec in postings if any(
                    isinstance(value, str) and (value == relative or value.startswith(relative + "/"))
                    for value in (rec.get("materials") or {}).values()) or
                    (self.layout == "career" and rec["id"] == folder.name)]
                rows.append({"path": relative, "company": folder.parent.name if self.layout == "harness" else None,
                             "posting_ids": ids})
            return rows
        if kind == "chat":
            if self.layout == "career":
                return read_json(self._safe(self.data / "chat.json"), [])
            folder = self.data / "chat" if self.layout == "harness" else self.root / ".chat"
            path = self._safe(folder / "thread.jsonl")
            if not path.exists():
                return []
            raw = path.read_text()
            # An in-flight append is not a completed message. Never mark messages read.
            lines = raw.splitlines() if raw.endswith("\n") else raw.splitlines()[:-1]
            return [json.loads(line) for line in lines if line.strip()]
        if kind in ("profile", "rulings", "writing"):
            name = {"profile": "profile.yml", "rulings": "STATE.md", "writing": "WRITING.md"}[kind]
            path = self._safe(self.material / name)
            if self.layout == "career" and kind == "writing" and not path.exists():
                path = self._safe(self.root / "writing.md")
            return {"path": str(path), "text": path.read_text()}
        raise Refused("WORKSPACE_KIND", "Unknown workspace collection.")

    def inspect(self):
        counts = {kind: len(self.listing(kind)) for kind in ("postings", "applications", "questions", "chat")}
        counts["open_questions"] = len(self.listing("questions", open_only=True))
        for kind in ("profile", "rulings", "writing"):
            self.listing(kind)
        return {"ok": True, "workspace": str(self.root), "layout": self.layout,
                "read_only": self.layout == "harness", "counts": counts, "live_verified": False,
                "unverified": ["sign-in", "feeds"], "writer_decision_required": self.layout == "harness"}

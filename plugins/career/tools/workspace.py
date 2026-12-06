"""Read workspace records in place, without locks, migrations or delivery marks."""
import json
import hashlib
from pathlib import Path
import yaml

from runtime import Refused, harness_root, read_json, writer_enabled


def company(root, rec, *, reader=None):
    """Read the exact named company configuration used by the workflow."""
    path = Path(root)/'companies.yml'
    exists = reader.is_file(path) if reader is not None else path.is_file()
    rows = (yaml.safe_load(reader.text(path) if reader is not None else path.read_text()) or {}).get('companies', []) if exists else []
    return next((row for row in rows if row.get('name') == rec.get('company')), {})


def company_identity(rec, configured):
    return configured.get('id') or configured.get('key') or rec.get('company')


def company_gate(root, key):
    """Serialize new company work, personal transitions and request issuance."""
    from integrations import Agents
    from runtime import locked
    if not isinstance(key,str) or not key.strip():
        raise Refused('COMPANY_SCOPE','Use the owned explicit company identity.')
    directory=Agents._private_path(Path(root).resolve(),'.private/company-management/'+hashlib.sha256(key.encode()).hexdigest())
    return locked(directory,blocking=False)


def proof_site(root, rec):
    configured = company(root, rec)
    return configured.get('login') if configured else rec.get('login') or rec.get('site')


def submission_record(root, rec):
    """Retain harness submit evidence in the workflow's no-replay guard."""
    if harness_root(root):
        submission = rec.get('submission') or {}
        attempted = submission.get('attempted_at') or submission.get('clicked_at') or submission.get('submitted_at') or submission.get('confirmed_at')
        terminal = ('applied', 'under_review', 'interview', 'offer', 'rejected', 'closed')
        if attempted:
            rec['submission'] = dict(submission, attempted_at=attempted)
            if rec.get('status') not in terminal:
                rec['status'] = 'submission_unconfirmed'
        elif rec.get('status') in ('applied', 'under_review', 'interview', 'offer', 'rejected'):
            # A historical outcome also forbids another attempt when a timestamp is absent.
            rec['submission'] = dict(submission, attempted_at='historical outcome; timestamp unknown')
    return rec


def application_dir(root, rec, *, applications=None):
    """Resolve the workspace's recorded artifact path, or its native folder convention."""
    root = Path(root).resolve()
    harness = harness_root(root)
    base = Path(applications).resolve() if applications is not None else (harness / 'applications' if harness else root / 'data/applications')
    if harness and not base.resolve().is_relative_to(harness):
        raise Refused('WORKSPACE_PATH', 'Application artifacts must stay in their workspace.')
    materials = rec.get('materials') or {}
    material = materials.get('application_dir')
    if not material:
        recorded = materials.get('form_fill_json') or materials.get('review_json') or materials.get('form_answers_md')
        if recorded:
            material = str(Path(recorded).parent)
    if material:
        path = Path(material)
        if path.is_absolute():
            target = path.resolve()
        else:
            parts = path.parts
            if not parts or parts[0] != 'applications':
                raise Refused('WORKSPACE_PATH', 'Application artifacts must use an applications/ path.')
            target = (base / Path(*parts[1:])).resolve()
        if target == base.resolve() or not target.is_relative_to(base.resolve()):
            raise Refused('WORKSPACE_PATH', 'Application artifacts must stay in their workspace.')
        return target
    if harness:
        import re
        from datetime import date
        title = re.sub(r'[^a-z0-9]+', '-', (rec.get('title') or '').lower()).strip('-')[:40].rstrip('-')
        month = (rec.get('first_seen') or date.today().isoformat())[:7]
        company = rec['id'].split('--')[0]
        from runtime import slug
        slug(company)
        if not re.fullmatch(r'\d{4}-\d{2}', month) or not title:
            raise Refused('WORKSPACE_PATH', 'Application folder needs a month and title.')
        target = (base / company / f'{month}_{title}').resolve()
        if not target.is_relative_to(base.resolve()):
            raise Refused('WORKSPACE_PATH', 'Application artifacts must stay in their workspace.')
        return target
    from runtime import slug
    return base / slug(rec['id'])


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
        folder = self._safe(self.data / kind)
        if not folder.is_dir():
            raise Refused("WORKSPACE_MISSING", f"Missing {kind} directory: {folder}")
        for path in sorted(folder.glob("*.json")):
            try:
                value = read_json(self._safe(path))
            except (OSError, ValueError) as error:
                raise Refused("WORKSPACE_RECORD", f"Unreadable record: {path.relative_to(self.root)}") from error
            if not isinstance(value, dict) or not value.get("id"):
                raise Refused("WORKSPACE_RECORD", f"Invalid record: {path.relative_to(self.root)}")
            rows.append(value)
        return rows

    def listing(self, kind, *, open_only=False):
        if open_only and kind != "questions":
            raise Refused("WORKSPACE_QUERY", "Use --open with questions.")
        if kind in ("postings", "questions"):
            rows = self.records(kind)
            return [row for row in rows if row.get("status") == "open" and not row.get("merged_into")] if open_only else rows
        if kind == "applications":
            postings = self.records("postings")
            if not self._safe(self.applications).is_dir():
                raise Refused("WORKSPACE_MISSING", "The applications directory is missing.")
            rows = []
            imported = read_json(self.root / ".private/import.json", {}).get("layout") == "harness"
            pattern = "*/*" if self.layout == "harness" or imported else "*"
            for folder in sorted(self.applications.glob(pattern)):
                self._safe(folder)
                if not folder.is_dir():
                    continue
                relative = str(folder.relative_to(self.root))
                # Material paths are the harness's own link between records and folders.
                ids = [rec["id"] for rec in postings if any(
                    isinstance(value, str) and (value == relative or value.startswith(relative + "/") or
                    (imported and (value == relative.removeprefix("data/") or
                                   value.startswith(relative.removeprefix("data/") + "/"))))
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
            if not self._safe(folder).is_dir():
                raise Refused("WORKSPACE_MISSING", "The chat directory is missing.")
            if not path.exists():
                return []
            raw = path.read_text()
            # An in-flight append is not a completed message. Never mark messages read.
            lines = raw.splitlines() if raw.endswith("\n") else raw.splitlines()[:-1]
            try:
                return [json.loads(line) for line in lines if line.strip()]
            except ValueError as error:
                raise Refused("WORKSPACE_RECORD", "Unreadable completed chat message.") from error
        if kind in ("profile", "rulings", "writing"):
            name = {"profile": "profile.yml", "rulings": "STATE.md" if self.layout == "harness" else "rulings.md", "writing": "WRITING.md" if self.layout == "harness" else "writing.md"}[kind]
            path = self._safe(self.material / name)
            if self.layout == "career" and kind == "rulings" and not path.exists():
                path = self._safe(self.root / "STATE.md")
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
                "read_only": self.layout == "harness" and not writer_enabled(self.root), "counts": counts, "live_verified": False,
                "unverified": ["sign-in", "feeds"], "writer_decision_required": self.layout == "harness" and not writer_enabled(self.root)}

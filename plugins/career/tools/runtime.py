"""Private workspace paths and atomic local persistence."""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

CODE = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("CAREER_HOME", Path.home() / ".devdroid/career")).expanduser().resolve()
PERSON_BY = ("phone", "web", "terminal-person")

# Setup choices are kept with their explanations so every client sees the same interview.
SETUP_CHOICES = (
    ("resume_mode", "Resume strategy", "One resume reuses your PDF; tailored uses a separate PDF per job. We recommend one resume to start.", ["one resume", "tailored per application"]),
    ("account", "Application account", "Name the account enrolled through /sign-in. We recommend a dedicated job-search account; the person handles each employer sign-in.", None),
    ("bridge_site", "General bridge identity", "Public application forms such as Greenhouse, Lever and Ashby have no login. Name the general account site enrolled in /sign-in to prove your chosen bridge before opening them. We recommend the primary identity already enrolled for that account.", None),
    ("review_min_words", "Custom reply review", "Long custom replies and flagged boxes require your review. We recommend 25 words; every box remains visible and stored answers are reused.", ["25", "1", "50"]),
    ("scheduled_scans", "Scheduled company scans", "Scan public company feeds daily and catch up after sleep. We recommend Enabled; installation never activates a service.", ["Enabled", "Disabled"]),
    ("competitions", "Competition discovery", "Also scan chosen public competitions weekly. We recommend Disabled until you choose real competition feeds.", ["Enabled", "Disabled"]),
    ("client", "Website and iPhone app", "The website works on Mac and Linux. The iPhone app needs a Mac. We recommend Website first; no device is installed automatically.", ["Website", "Website and iPhone app"]),
    ("remote_access", "Remote access", "Local only stays on this machine; Private mesh uses your private network; Public HTTPS exposes the API to the internet behind its token. We recommend Local only first.", ["Local only", "Private mesh", "Public HTTPS"]),
    ("notifications", "Notifications through /text", "Send job questions and application updates to your configured own destination. We recommend Enabled after /text is ready; Disabled saves them locally.", ["Enabled", "Disabled"]),
    ("agent", "Capable agent CLI", "Choose an installed capable CLI for drafting and review; no model is prescribed. We recommend your already configured CLI.", ["codex", "claude"]),
    ("coordinator", "Coordinating agent and chat", 'App chat and decisions queue through /ask to this agent. Supply JSON with agent and session, optionally host. We recommend the session coordinating this search.', None),
    ("resume_pdf", "Resume upload PDF", "Supply the local path of the PDF you choose to upload. We recommend the same resume used for this setup; tailored mode also needs each job's chosen PDF.", None),
    ("recipes", "Learn hiring-system recipes", "Save learned field structure in your own folder as an OpenCLI adapter. We recommend Enabled; recipes contain no personal answers or permissions.", ["Enabled", "Disabled"]),
    ("live_browser_writes", "Live browser writes", "Career can fill company forms and submit only after your application approval. /sign-in confirms your chosen account; career drives stock OpenCLI. We recommend Disabled until you deliberately turn this on.", ["Enabled", "Disabled"]),
    ("application_assistance", "Application assistance", "After you pick a job, the agent fills and reviews it; only your approval permits submission. We recommend Enabled with per-application approval.", ["Enabled", "Disabled"]),
)


class Refused(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def now():
    return datetime.now(timezone.utc).isoformat()


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return default


def write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".career-")
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def write_json(path, data):
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def slug(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,200}", value):
        raise Refused("BAD_ID", "Use a posting or question id from the inbox.")
    return value


@contextlib.contextmanager
def locked(root, *, blocking=True):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (root / ".workflow.lock").open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError as error:
            raise Refused("BUSY", "An application operation is running; retry after it finishes.") from error
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def company_url(url):
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    forbidden = ("linkedin.com", "lnkd.in", "indeed.com", "joinhandshake.com", "handshake.com")
    if parsed.scheme != "https" or not host or parsed.username or parsed.password or set(host.split(".")) & {"indeed", "linkedin", "handshake", "joinhandshake"} or any(
            host == domain or host.endswith("." + domain) for domain in forbidden):
        raise Refused("COMPANY_SITE_REQUIRED", "Choose an HTTPS application on a company career site.")
    return host

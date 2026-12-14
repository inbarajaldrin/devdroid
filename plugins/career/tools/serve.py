#!/usr/bin/env python3
"""Local career API: python tools/serve.py --bind 127.0.0.1 --link-bind off.

CAREER_HOME selects the private workspace. Static app code ships with the plugin.
The API, CLI and clients share workflow.py; all API routes require the bearer token.
"""
from __future__ import annotations

import argparse
import json
import hashlib
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
import urllib.parse
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import questions as ask
from runtime import HOME, CODE, Refused, assert_writable, harness_root, material_root, read_json, write_json
from workflow import Workflow

WORKSPACE_ROOT = material_root(HOME)
DEFAULT_POSTINGS = WORKSPACE_ROOT / "data" / "postings"
CAREER_ROOT = harness_root(WORKSPACE_ROOT) or WORKSPACE_ROOT
DEFAULT_APPLICATIONS = CAREER_ROOT / "applications" if harness_root(WORKSPACE_ROOT) else WORKSPACE_ROOT / "data/applications"
import api_token
TOKEN_PATH = api_token.path(WORKSPACE_ROOT, server=True)
from screens import WEB as WEB_ROOT, SHELL
LINK_PAGE = SHELL / "link/index.html"
WEB_ASSET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,80}\.(html|css|js|svg|png|ico|webmanifest)$")
WEB_API_PREFIX = "/web/api"
API_PREFIX = "/api"                              # the iOS app's API mount (Funnel :8443/api -> loopback /api)
# Public base for the phone, no VPN needed: Tailscale Funnel on :8443 proxies /app, /web and /api to the loopback
# listener. Turn it off with `tailscale funnel --https=8443 off` (see serve.md).
FUNNEL_BASE = os.environ.get("CAREER_FUNNEL_BASE", "")
AUTH_FAIL_LIMIT, AUTH_FAIL_WINDOW = 20, 600      # 401s per client IP per 10 minutes, then 429
# The web page may talk only to its own origin; blob: covers file previews fetched with the token.
WEB_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; "
           "media-src 'self' blob:; frame-src 'self' blob:; object-src blob:; connect-src 'self'; "
           "manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
MOD_WORKER_CSP = ("default-src 'none'; script-src 'unsafe-eval'; connect-src 'none'; "
                  "worker-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
DEFAULT_PORT = 7490
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,200}$")
TAILSCALE_BINS = ["tailscale", "/Applications/Tailscale.app/Contents/MacOS/Tailscale"]

# Inbox order: things the phone still has to rule on come first.
STATUS_ORDER = {
    "new": 0, "enriched": 0,
    "approved": 1, "tailored": 1, "ready": 1,
    "skipped": 2,
    "applied": 3, "interview": 3, "offer": 3, "rejected": 3, "closed": 3,
}

_write_lock = threading.RLock()


# ---------- helpers ----------

def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def tailscale_ipv4() -> str | None:
    for b in TAILSCALE_BINS:
        exe = shutil.which(b) if not b.startswith("/") else (b if os.path.exists(b) else None)
        if not exe:
            continue
        try:
            out = subprocess.run([exe, "ip", "-4"], capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            continue
        ip = out.stdout.strip().splitlines()[0].strip() if out.stdout.strip() else ""
        if ip:
            return ip
    return None


def load_or_create_token() -> str:
    assert_writable(TOKEN_PATH)
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if TOKEN_PATH.exists():
        tok = TOKEN_PATH.read_text().strip()
        if tok:
            return tok
    tok = secrets.token_urlsafe(32)
    fd = os.open(TOKEN_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(tok + "\n")
    os.chmod(TOKEN_PATH, 0o600)
    return tok


# Opening the web app on this machine: a one-time code in the link's fragment is traded for the token, so the
# person never pastes it and the token never sits in a URL or browser history.
OPEN_CODE_PATH = TOKEN_PATH.parent / "web_open_code.json"
SERVER_PATH = TOKEN_PATH.parent / "server.json"
OPEN_CODE_TTL = 60
PHONE_CODE_PATH = TOKEN_PATH.parent / "phone_pair_code.json"


def _write_private(path: Path, data: dict) -> None:
    assert_writable(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)


def take_open_code(given: str) -> bool:
    """True once for the current unexpired code; any attempt consumes it."""
    try:
        saved = json.loads(OPEN_CODE_PATH.read_text())
        OPEN_CODE_PATH.unlink()
    except (OSError, ValueError):
        return False
    return (bool(given) and time.time() < saved.get("expires", 0)
            and secrets.compare_digest(str(saved.get("code", "")).encode(), given.encode()))


def open_web() -> str:
    """Open the running server's web app in the default browser, already paired. Returns the page without the code."""
    try:
        server = json.loads(SERVER_PATH.read_text())
    except (OSError, ValueError):
        raise Refused("SERVER_NOT_RUNNING", "Start the server first: python tools/serve.py")
    code = secrets.token_urlsafe(18)
    _write_private(OPEN_CODE_PATH, {"code": code, "expires": time.time() + OPEN_CODE_TTL})
    page = f"http://{server['host']}:{server['port']}/web/"
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.run([opener, f"{page}#/open/{code}"], check=True, timeout=15)
    return page


def pairing_url(host: str, port: int | None, code: str) -> str:
    """`host` is "100.x:7490"-style (tailnet) or a full base URL such as FUNNEL_BASE + API_PREFIX."""
    q = urllib.parse.urlencode({"host": f"{host}:{port}" if port else host, "code": code})
    return f"careerapp://pair?{q}"


def print_pairing(host: str, port: int | None, token: str) -> None:
    code = secrets.token_urlsafe(24)
    _write_private(PHONE_CODE_PATH, {"code":code,"expires":time.time()+300})
    url = pairing_url(host, port, code)
    print("One-time phone pairing URL (expires in five minutes):")
    print("  " + url)
    try:
        import qrcode  # For pairing: `uv run --with qrcode python3 serve.py --pair`
    except ImportError:
        print("(install-free QR: run `uv run --with qrcode python3 serve.py --pair`)")
        return
    qr = qrcode.QRCode(border=1)
    qr.add_data(url)
    qr.make(fit=True)
    qr.print_ascii(invert=True)


class Store:
    """All reads and writes of workspace/data/postings/*.json go through here."""

    def __init__(self, postings_dir: Path, applications_dir: Path | None = None):
        self.dir = Path(postings_dir).resolve()
        harness = harness_root(self.dir)
        self.applications = Path(applications_dir).resolve() if applications_dir is not None else (
            harness / 'applications' if harness else self.dir.parent / 'applications')

    def path_for(self, pid: str) -> Path:
        if not SLUG_RE.match(pid):
            raise KeyError(pid)
        p = self.dir / f"{pid}.json"
        if not p.is_file():
            raise KeyError(pid)
        return p

    def read(self, pid: str) -> dict:
        with open(self.path_for(pid), encoding="utf-8") as f:
            return self.with_delivery(json.load(f))

    def with_delivery(self, rec):
        pending = [event for event in self.workflow().deliveries()["events"]
                   if event.get("posting_id") == rec["id"] and not (event.get("receipt") or {}).get("ok")]
        rec["coordination_pending"] = len(pending)
        from presentation import posting
        return posting(self.workflow(), rec)

    def list(self, status: str | None = None) -> list[dict]:
        out = []
        for p in sorted(self.dir.glob("*.json")):
            try:
                with open(p, encoding="utf-8") as f:
                    rec = json.load(f)
            except (OSError, json.JSONDecodeError) as e:
                print(f"[serve] skipping {p.name}: {e}", file=sys.stderr)
                continue
            if not isinstance(rec, dict) or "id" not in rec:
                continue
            # Reject malformed records before decoding the client array.
            missing = [k for k in ("id", "company", "title", "status") if not isinstance(rec.get(k), str)]
            if missing:
                print(f"[serve] skipping {p.name}: missing {', '.join(missing)}", file=sys.stderr)
                continue
            if status and rec.get("status") != status:
                continue
            out.append(self.with_delivery(rec))
        out.sort(key=lambda r: (STATUS_ORDER.get(r.get("status"), 9),
                                -(_date_key(r.get("first_seen"))),
                                r.get("company", ""), r.get("title", "")))
        return out

    def write(self, pid: str, rec: dict) -> None:
        p = self.path_for(pid)
        write_json(p, rec)

    # -- mutations (read-modify-write; only ruling/status/history change) --

    def workflow(self):
        return getattr(self, "_workflow", None) or Workflow(self.dir.parent.parent)

    def rule(self, pid, decision, reason, by):
        self.workflow().dispatch("pick", pid, decision=decision, reason=reason, by=by)
        return self.read(pid)

    # -- the Apply stage's form_fill.json and the submit gate --

    def career_path(self, rel) -> Path | None:
        """A materials.* path (relative to the workspace/) → a file under workspace/data/applications/, else None."""
        if not rel or not isinstance(rel, str):
            return None
        parts = rel.strip().split("/")
        if parts[0] != "applications" or ".." in parts or "\\" in rel or "\0" in rel:
            return None
        target = (self.applications / "/".join(parts[1:])).resolve()
        try:
            target.relative_to(self.applications.resolve())
        except ValueError:
            return None
        return target

    def fill_path(self, rec: dict) -> Path | None:
        m = rec.get("materials") or {}
        if m.get("form_fill_json"):
            return self.career_path(m["form_fill_json"])
        if m.get("application_dir"):
            d = self.career_path(str(m["application_dir"]).rstrip("/"))
            return d / "form_fill.json" if d else None
        return None

    def fill(self, rec: dict) -> dict | None:
        p = self.fill_path(rec)
        if not p or not p.is_file():
            return None
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None

    def gate(self, pid):
        return self.workflow().gate(pid)

    def approve_submit(self, pid, by, note, fill_digest):
        self.workflow().dispatch("approve-submit", pid, by=by, note=note, fill_digest=fill_digest)
        return self.read(pid)


def _date_key(s) -> int:
    try:
        return int(str(s).replace("-", "")[:8])
    except ValueError:
        return 0


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    server_version = "Career/1"
    store: Store
    token: str
    files_root: Path
    qpaths: ask.Paths
    deliver = True         # deliver stored answers/comments through /ask; tests may turn it off
    action_dispatcher = None  # explicit alternate coordinator; otherwise orchestration.Orchestrator.event
    review_only = False

    # Failed-auth timestamps per client IP (sliding window); shared by every listener in the process.
    _auth_fails: dict = {}
    _auth_lock = threading.Lock()

    def log_message(self, fmt, *args):   # one line per request, no token leakage
        line = re.sub(r"/app/install/[^/\s?]+", "/app/install/[redacted]", fmt % args)
        line = re.sub(r"\?[^\s]*", "?[redacted]", line)
        sys.stderr.write("%s - %s\n" % (self.client_ip(), line))

    def client_ip(self) -> str:
        """The caller's address. Behind Tailscale serve/Funnel every request reaches the loopback listener from
        127.0.0.1, so there (and only there) the proxy's X-Forwarded-For names the real client."""
        peer = self.client_address[0] if self.client_address else "?"
        if peer in ("127.0.0.1", "::1"):
            fwd = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            if fwd:
                return fwd[:64]
        return peer

    # -- plumbing --
    def _json(self, status: int, payload) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _error(self, status: int, msg: str) -> None:
        self._json(status, {"error": msg})

    def _auth_blocked(self, ip: str) -> int:
        """Seconds until this IP may try again (0 = not blocked); prunes the window as a side effect."""
        now = time.monotonic()
        with self._auth_lock:
            q = self._auth_fails.get(ip)
            if not q:
                return 0
            while q and now - q[0] > AUTH_FAIL_WINDOW:
                q.popleft()
            if not q:
                self._auth_fails.pop(ip, None)
                return 0
            return int(AUTH_FAIL_WINDOW - (now - q[0])) + 1 if len(q) >= AUTH_FAIL_LIMIT else 0

    def _note_auth_fail(self, ip: str) -> None:
        with self._auth_lock:
            self._auth_fails.setdefault(ip, deque()).append(time.monotonic())

    def _authed(self) -> bool:
        ip = self.client_ip()
        wait = self._auth_blocked(ip)
        if wait:
            # Checked BEFORE the token, so a blocked caller learns nothing, not even whether a guess was right.
            sys.stderr.write(f"[auth] 429 {ip} {self.command} {urllib.parse.urlsplit(self.path).path}\n")
            body = b'{"error": "too many failed attempts"}'
            self.send_response(429)
            self.send_header("Retry-After", str(wait))
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return False
        hdr = self.headers.get("Authorization", "")
        given = hdr[7:].strip() if hdr.startswith("Bearer ") else ""
        # Constant-time, on bytes: compare_digest on str raises for non-ASCII input.
        ok = bool(given) and secrets.compare_digest(given.encode("utf-8"), self.token.encode("utf-8"))
        if not ok:
            self._note_auth_fail(ip)
            sys.stderr.write(f"[auth] 401 {ip} {self.command} {urllib.parse.urlsplit(self.path).path}\n")
            self.send_response(HTTPStatus.UNAUTHORIZED)
            self.send_header("WWW-Authenticate", 'Bearer realm="career"')
            body = b'{"error": "unauthorized"}'
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        return ok

    def _read_body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            raise ValueError("body too large")
        raw = self.rfile.read(n) if n else b""
        if not raw:
            return {}
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("body must be a JSON object")
        return data

    # The app-opener page (workspace/app/link/index.html) is the ONE unauthenticated route: GET/HEAD only, these
    # exact paths. Tailscale serves it tailnet-only at https://<mac>.ts.net/app/ (`tailscale serve --set-path /app`
    # proxies here and keeps the /app prefix). It is static, carries no data, and never sees a token.
    PUBLIC_PAGE_PATHS = ("/app", "/app/", "/app/index.html")

    def _serve_link_page(self) -> None:
        try:
            body = LINK_PAGE.read_bytes()
        except OSError as e:
            return self._error(500, f"link page: {e}")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    # -- the web app (workspace/web/): static files without a token, its API under /web/api/ with one --

    def _serve_web_asset(self, path: str) -> None:
        """GET /web/ or /web/<asset>: one flat directory, names checked against WEB_ASSET_RE, nothing else."""
        if path == "/web":
            self.send_response(301)
            self.send_header("Location", "/web/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        name = path[len("/web/"):] or "index.html"
        if not WEB_ASSET_RE.match(name):
            return self._error(404, "not found")
        root = WEB_ROOT.resolve()
        target = (root / name).resolve()
        if target.parent != root or not target.is_file():
            return self._error(404, "not found")
        body = target.read_bytes()
        ctype = {"html": "text/html; charset=utf-8", "css": "text/css; charset=utf-8",
                 "js": "text/javascript; charset=utf-8", "webmanifest": "application/manifest+json"}.get(
            name.rsplit(".", 1)[1]) or mimetypes.guess_type(name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Security-Policy", MOD_WORKER_CSP if name == 'mods-worker.js' else WEB_CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    @staticmethod
    def _web_route(raw_path: str) -> str | None:
        """'api' for /web/api[/...], 'asset' for any other /web path, None outside /web."""
        path = urllib.parse.urlsplit(raw_path).path
        if path == WEB_API_PREFIX or path.startswith(WEB_API_PREFIX + "/"):
            return "api"
        if path == "/web" or path.startswith("/web/"):
            return "asset"
        return None

    @staticmethod
    def _is_api_prefixed(raw_path: str) -> bool:
        path = urllib.parse.urlsplit(raw_path).path
        return path == API_PREFIX or path.startswith(API_PREFIX + "/")

    def _strip_api(self) -> None:
        """/api/postings?x=1 -> /postings?x=1 (the iOS app's mount; same token check as everywhere)."""
        self.path = self.path[len(API_PREFIX):] or "/"
        if not self.path.startswith("/"):
            self.path = "/" + self.path

    def _strip_web_api(self) -> None:
        """/web/api/postings?x=1 -> /postings?x=1, so the API router below sees the bare path."""
        self.path = self.path[len(WEB_API_PREFIX):] or "/"
        if not self.path.startswith("/"):
            self.path = "/" + self.path

    # -- routing --
    def _serve_ota(self, path):
        """An install token opens exactly three build resources, never the API."""
        import ota
        from runtime import read_json
        if self._auth_blocked(self.client_ip()):
            return self._error(429, "too many failed attempts")
        root = self.files_root
        token_path = root / ".private/ota_token"
        expected = token_path.read_text().strip() if token_path.is_file() else ""
        parts = path[len(ota.PREFIX) + 1:].split("/")
        supplied = parts[0] if parts else ""
        resource = parts[1] if len(parts) == 2 else None
        if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()) or resource not in ("", "manifest.plist", ota.IPA_NAME):
            self._note_auth_fail(self.client_ip())
            return self._error(404, "not found")
        directory = root / "data/ota"
        inf = ota.info(directory)
        base = read_json(root / "settings.json", {}).get("ota_base") or ota.FUNNEL_BASE
        try:
            if resource == "":
                body, mime = ota.page(inf, expected, base), "text/html; charset=utf-8"
            elif resource == "manifest.plist" and inf:
                body, mime = ota.manifest(inf, expected, base), "application/xml"
            elif resource == ota.IPA_NAME and inf:
                body, mime = (directory / ota.IPA_NAME).read_bytes(), "application/octet-stream"
            else:
                return self._error(404, "not found")
        except Refused as error:
            return self._error(503, str(error))
        self.send_response(200)
        for key, value in (("Content-Type", mime), ("Content-Length", str(len(body))),
                           ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
                           ("X-Robots-Tag", "noindex, nofollow")):
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith("/app/install/"):
            return self._serve_ota(path)
        if urllib.parse.urlsplit(self.path).path in self.PUBLIC_PAGE_PATHS:
            return self._serve_link_page()
        web = self._web_route(self.path)
        if web == "asset":
            return self._serve_web_asset(urllib.parse.urlsplit(self.path).path)
        self._followup_origin = 'web' if web == 'api' else 'phone'
        if web == "api":
            self._strip_web_api()
        elif self._is_api_prefixed(self.path):
            self._strip_api()
        return self._api_get()

    def _api_get(self):
        if not self._authed():
            return
        u = urllib.parse.urlsplit(self.path)
        parts = [p for p in u.path.split("/") if p]
        qs = urllib.parse.parse_qs(u.query)
        try:
            if len(parts)==2 and parts[0]=='cv-setup':
                import cv_setup
                return self._json(200,cv_setup.verify(self.files_root,parts[1]))
            if parts == ['phone', 'push', 'config']:
                from phone_push import PhonePush
                return self._json(200, PhonePush(self.store.workflow().root).configuration())
            if len(parts) == 3 and parts[0] == 'followups':
                from followups import Followups
                method = {'plans': 'plan', 'requests': 'status', 'assessments': 'assessment_request'}.get(parts[1])
                if method is not None:
                    return self._json(200, getattr(Followups(self.files_root), method)(parts[2]))
            if len(parts) in (2,3) and parts[0] == 'assessments':
                from assessment_native import NativeAssessments
                method='read' if len(parts)==2 else parts[2]
                if method in ('read','fill','snapshot'):
                    return self._json(200,getattr(NativeAssessments(self.files_root),method)(parts[1]))
            if parts == ['onboarding']:
                import onboarding
                return self._json(200,onboarding.plan(self.files_root))
            if parts == ['onboarding','proposal']:
                import onboarding_apply
                return self._json(200,onboarding_apply.proposal(self.files_root,
                    expected_revision=int(qs.get('revision',['-1'])[0]),steps=qs.get('step'),by=self._followup_origin))
            if parts == ['roles']:
                from roles import RoleCatalog
                return self._json(200,RoleCatalog(self.files_root).catalog())
            if len(parts)==2 and parts[0]=='requests':
                from current_requests import CurrentRequests
                return self._json(200,CurrentRequests(self.files_root).read(parts[1]))
            if parts == ["screens"]:
                import screens
                return self._json(200, screens.manifest(self.store.workflow().root, qs.get('client', ['web'])[0]))
            if parts == ["mods"]:
                import mods
                return self._json(200, mods.load(self.store.workflow().root, qs.get('client', ['web'])[0]))
            if parts == ["screens", "readiness"]:
                import screens
                from notifications import phone_build_status
                root = self.store.workflow().root
                value = screens.readiness(root)
                value['build_configuration'] = phone_build_status(root)
                if value['build_configuration']['requires_build'] is True:
                    value.update(ready=False, requires_shell_install=True)
                return self._json(200, value)
            if parts == ["health"]:
                from notifications import phone_build_status
                return self._json(200, {"ok": True, "postings": len(self.store.list()), "version": "1",
                                        "build_configuration":phone_build_status(self.store.workflow().root),
                                        "questions_open": len(ask.list_q(self.qpaths, "open"))})
            if parts == ["stamp"]:
                root = self.store.dir.parent
                workspace = root.parent
                chat = root / 'chat/thread.jsonl' if harness_root(self.store.dir) else root / 'chat.json'
                files = [*self.store.dir.glob('*.json'), *self.qpaths.questions.glob('*.json'),
                         *self.store.applications.rglob('*.json'), chat, root / 'answers.json',
                         root / 'batch.json', root / 'notifications.json', root / 'ota/notification.json',
                         root / 'ota/info.json', root / 'ota/Career.ipa', workspace / '.private/ota_token',
                         workspace / 'profile.yml', workspace / 'settings.json', workspace / 'writing.md', workspace / 'rulings.md', *list((workspace / 'answers').rglob('*'))]
                files.extend([workspace / '.private/chat-read.json', workspace / '.private/mail.json',
                              root / 'mail.json', root / 'daily-summary.json', workspace / '.private/phone/deploy-state.json'])
                def fingerprint(paths):
                    values = []
                    for path in sorted(paths):
                        if path.is_file():
                            st = path.stat()
                            values.append(f'{path.name}:{st.st_mtime_ns}:{st.st_size}')
                    return hashlib.sha256('|'.join(values).encode()).hexdigest()
                import mods
                mod_stamp = json.dumps(mods.load(workspace, 'phone'), sort_keys=True)
                out = {'stamp':hashlib.sha256((fingerprint(files) + mod_stamp).encode()).hexdigest(),
                       'web':fingerprint(WEB_ROOT.glob('*'))}
                import ota
                inf = ota.info(root / 'ota')
                token_path = workspace / '.private/ota_token'
                base = read_json(workspace / 'settings.json', {}).get('ota_base') or ota.FUNNEL_BASE
                if inf and token_path.is_file():
                    install_token = token_path.read_text().strip()
                    if install_token and str(inf.get('build', '')).isdigit():
                        try:
                            out.update(build=str(inf['build']), install=ota.install_link(install_token, base))
                        except Refused:
                            pass  # No install link until a reachable HTTPS origin is configured.
                return self._json(200, out)
            if parts == ["daily"]:
                import daily
                ids = qs.get('ids', [None])[0]
                return self._json(200, daily.preview(self.store.workflow(), ids.split(',') if ids else None))
            if parts == ["today"]:
                import tap_actions
                ids = qs.get('ids', [None])[0]
                return self._json(200, tap_actions.preview(self.store.workflow(), ids.split(',') if ids else None))
            if parts == ["app-state"]:
                import app_state
                return self._json(200, app_state.snapshot(self.store.workflow().root))
            if parts == ["signins"]:
                import app_state
                return self._json(200, app_state.signins(self.store.workflow().root))
            if parts == ["intake"]:
                import intake
                return self._json(200, intake.status(self.store.workflow()))
            if parts == ["mail"]:
                import mail
                return self._json(200, mail.status(self.store.workflow().root))
            if parts == ["batch"]:
                return self._json(200, self.store.workflow().batch())
            if parts == ["notifications"]:
                from notifications import status
                return self._json(200, status(self.files_root))
            if parts == ["settings"]:
                from roles import RoleCatalog
                catalog=RoleCatalog(self.files_root)
                return self._json(200,{key:{'agent':row.get('app'),'model':row.get('model'),
                    'reasoning_effort':row.get('reasoning_effort')}for key in ('drafter','reviewer')
                    for row in [catalog.get(key)]})
            if parts == ["models"]:
                from models import catalog
                return self._json(200,catalog(read_json(self.files_root / "settings.json",{})))
            if parts == ["answers"]:
                return self._json(200, self.store.workflow().answers())
            if parts == ["questions"]:
                return self._json(200, ask.list_q(self.qpaths, (qs.get("status") or [None])[0]))
            if len(parts) == 2 and parts[0] == "questions":
                return self._json(200, ask.read_q(self.qpaths, parts[1]))
            if parts == ["events"]:
                return self._json(200, self.store.workflow().deliveries())
            if parts in (["chat"], ["chat", "page"]):
                try:
                    since = int((qs.get('since') or ['0'])[0])
                except ValueError:
                    return self._error(400, 'since must be a message number')
                if len(parts) == 2:
                    return self._json(200, self.store.workflow().chat_page(since=since, known=(qs.get('known') or [None])[0]))
                messages = self.store.workflow().messages()
                rows = [message for message in messages if message['n'] > since]
                return self._json(200, rows)
            if len(parts) == 3 and parts[0] == "postings" and parts[2] == "review":
                self.store.read(parts[1])
                from presentation import review
                return self._json(200, review(self.store.workflow(), parts[1]))
            if len(parts) == 3 and parts[0] == "postings" and parts[2] == "preview":
                return self._json(200, self.store.workflow().preview(parts[1]))
            if parts == ["postings"]:
                return self._json(200, self.store.list(status=(qs.get("status") or [None])[0]))
            if len(parts) == 2 and parts[0] == "postings":
                return self._json(200, self.store.read(parts[1]))
            if len(parts) == 3 and parts[0] == "postings" and parts[2] == "fill":
                fill = self.store.fill(self.store.read(parts[1]))
                if fill is None:
                    return self._error(404, "no form_fill.json for this posting (apply has not run)")
                return self._json(200, fill)
            if len(parts) == 3 and parts[0] == "postings" and parts[2] == "approve-submit":
                missing = self.store.gate(parts[1])
                return self._json(200, {"allowed": not missing, "missing": missing})
            if parts and parts[0] == "files" and len(parts) > 1:
                return self._serve_file(u.path[len("/files/"):])
        except ask.AskError as e:
            return self._error(e.status, str(e))
        except Refused as e:
            return self._json(409, {"error": str(e), "code": e.code})
        except KeyError:
            return self._error(404, "no such posting")
        except (OSError, json.JSONDecodeError) as e:
            return self._error(500, f"unreadable form_fill.json: {e}")
        return self._error(404, "not found")

    def do_HEAD(self):
        self.do_GET()

    def _web_open(self) -> None:
        """POST /web/open {code}: only a browser on this machine, never through a proxy, may trade the code."""
        ip = self.client_ip()
        peer = self.client_address[0] if self.client_address else ""
        if self.headers.get("X-Forwarded-For") or peer not in ("127.0.0.1", "::1", self.server.server_address[0]):
            return self._error(404, "not found")
        if self._auth_blocked(ip):
            return self._error(429, "too many failed attempts")
        try:
            code = str(self._read_body().get("code") or "")
        except (ValueError, UnicodeDecodeError) as error:
            return self._error(400, str(error))
        if not take_open_code(code):
            self._note_auth_fail(ip)
            return self._error(401, "this link has expired; open the app again")
        return self._json(200, {"token": self.token})

    def do_POST(self):
        if urllib.parse.urlsplit(self.path).path == "/web/open":
            return self._web_open()
        # Preserve the authenticated client mount before normalizing the API path.
        # A payload cannot promote an agent/terminal label into a person origin.
        self._followup_origin = 'web' if self._web_route(self.path) == 'api' else 'phone'
        if self._web_route(self.path) == "api":
            self._strip_web_api()
        elif self._is_api_prefixed(self.path):
            self._strip_api()
        return self._api_post()

    def _api_post(self):
        parts = [p for p in urllib.parse.urlsplit(self.path).path.split("/") if p]
        if parts == ["pair"]:
            if self._auth_blocked(self.client_ip()):
                return self._error(429,"too many failed attempts")
            try:
                given = self._read_body().get('code')
                path = self.files_root / '.private/phone_pair_code.json'
                saved = json.loads(path.read_text())
                path.unlink()
                valid = isinstance(given,str) and bool(given) and time.time()<saved.get('expires',0) and secrets.compare_digest(str(saved.get('code','')).encode(),given.encode())
            except (OSError, ValueError):
                valid = False
            if not valid:
                self._note_auth_fail(self.client_ip())
                return self._error(401,'Pairing link expired; ask your agent for another code.')
            return self._json(200,{'token':self.token})
        if not self._authed():
            return
        parts = [p for p in urllib.parse.urlsplit(self.path).path.split("/") if p]
        if self.review_only and (parts in (["mail", "poll"], ["signins", "open"], ["daily", "submit"]) or
                parts and (parts[0] in ('phone', 'phone-pair') or parts[-1] in ('submit', 'confirm', 'resolve-uncertain', 'execute', 'create-calendar'))):
            return self._json(409, dict(code='REVIEW_COPY', error='Websites, phone changes and sending are paused in this review copy.'))
        if len(parts)==2 and parts[0]=='company-agents':
            try:
                from company_admin import CompanyAdmin
                body=self._read_body()
                if not isinstance(body,dict):return self._error(400,'Supply documented company actor arguments.')
                by=self._followup_origin
                if body.pop('by',by)!=by:raise Refused('PERSON_APPROVAL','The actor choice must match the authenticated personal surface.')
                admin=CompanyAdmin(self.files_root)
                if parts[1]=='transition-preview' and set(body)=={'company_key','choice'}:
                    result=admin.transition_preview(body['company_key'],choice=body['choice'])
                elif parts[1]=='transition' and set(body)=={'plan'}:
                    result=admin.transition_apply(body['plan'],by=by)
                elif parts[1]=='recovery-preview' and set(body)=={'dispatch_id'}:
                    result=admin.recovery_preview(body['dispatch_id'])
                elif parts[1]=='recover' and set(body)=={'plan'}:
                    result=admin.recovery_apply(body['plan'],by=by)
                else:return self._error(400,'Supply exactly company_key/choice for preview or plan for transition.')
                return self._json(200,result)
            except Refused as error:return self._json(409,dict(code=error.code,error=str(error)))
            except (OSError,ValueError,TypeError,KeyError):return self._error(400,'Supply documented company actor arguments.')
        if parts==['cv-setup','upload']:
            try:
                import cv_setup
                size=int(self.headers.get('Content-Length') or 0)
                if not 0<size<=32*1024*1024:return self._error(400,'Choose a nonempty CV of at most 32 MB.')
                name=urllib.parse.unquote(self.headers.get('X-File-Name') or '')
                return self._json(200,cv_setup.upload(self.files_root,name=name,data=self.rfile.read(size)))
            except Refused as error:return self._json(409,dict(code=error.code,error=str(error)))
            except (OSError,ValueError,TypeError):return self._error(400,'Send the CV file bytes with its name.')
        if len(parts)==2 and parts[0]=='cv-setup':
            try:
                import cv_setup
                body=self._read_body()
                if not isinstance(body,dict):return self._error(400,'Supply documented CV setup arguments.')
                operation=parts[1]
                if operation=='select':
                    import onboarding
                    by=self._followup_origin
                    if body.pop('by',by)!=by:raise Refused('PERSON_APPROVAL','The CV selection must match the authenticated personal surface.')
                    if set(body)!={'selection','revision'}:return self._error(400,'Select the displayed CV receipts and current revision.')
                    result=onboarding.select_cv(self.files_root,body['selection'],expected_revision=body['revision'],by=by)
                elif operation=='suggest':result=cv_setup.suggest(self.store.workflow(),**body)
                elif operation in ('tools','extract','guidance','read','convert','candidates','status'):
                    result=getattr(cv_setup,operation)(self.files_root,**body)
                else:return self._error(404,'Unknown CV setup action')
                return self._json(200,result)
            except Refused as error:return self._json(409,dict(code=error.code,error=str(error)))
            except (OSError,ValueError,TypeError,KeyError):return self._error(400,'Supply documented CV setup arguments.')
        if parts in (['phone', 'push', 'enroll'], ['phone', 'push', 'disable']):
            try:
                from phone_push import PhonePush
                body = self._read_body()
                expected = ({'version','installation_id','generation','device_token','topic','environment','authorization'}
                            if parts[-1] == 'enroll' else {'version','installation_id','generation'})
                if set(body) != expected or type(body.get('version')) is not int or body['version'] != 1:
                    return self._error(400, 'Supply exactly the documented phone push fields.')
                root = self.store.workflow().root
                principal = hashlib.sha256(self.token.encode()).hexdigest()
                phone = PhonePush(root)
                result = (phone.enroll(body, principal=principal) if parts[-1] == 'enroll' else
                          phone.disable(body['installation_id'], generation=body['generation'], principal=principal))
                api_token.bind(root, TOKEN_PATH, expected_token=self.token)
                return self._json(200, result)
            except Refused as error:
                return self._json(409, dict(code=error.code, error=str(error)))
            except (OSError, ValueError, TypeError):
                return self._error(400, 'Supply the documented phone push JSON object.')
        if len(parts)==3 and parts[0]=='assessments' and parts[2] in ('bind','preview-fill','preview-submit'):
            try:
                from assessment_native import NativeAssessments
                body=self._read_body()
                if not isinstance(body,dict):return self._error(400,'Supply the documented assessment JSON object.')
                by=self._followup_origin
                if body.get('by',by)!=by:
                    raise Refused('CURRENT_REQUEST_REQUIRED','The assessment caller must match the authenticated web or phone mount.')
                body={key:value for key,value in body.items() if key!='by'}
                owner=NativeAssessments(self.files_root)
                if parts[2]=='bind':
                    if set(body)!={'binding'}:return self._error(400,'Supply only the explicit assessment binding.')
                    result=owner.bind(parts[1],body['binding'],by=by)
                else:
                    if body:return self._error(400,'This preview accepts only the named assessment ID.')
                    result=getattr(owner,parts[2].replace('-','_'))(parts[1])
                return self._json(200,result)
            except Refused as error:
                return self._json(409,dict(code=error.code,error=str(error)))
            except (OSError,ValueError,TypeError):
                return self._error(400,'Supply the documented assessment arguments.')
        if parts and parts[0] == 'followups':
            try:
                from followups import Followups
                body = self._read_body()
                by = self._followup_origin
                if body.pop('by', by) != by:
                    raise Refused('CURRENT_REQUEST_REQUIRED', 'The followup caller must match the authenticated web or phone mount.')
                followup = Followups(self.files_root)
                if len(parts) == 4 and parts[1] == 'requests' and parts[3] in ('execute', 'cancel'):
                    if body:
                        return self._error(400, 'This action accepts only the named request ID.')
                    if parts[3]=='execute':
                        from work_requests import execute_followup
                        result=execute_followup(self.files_root,parts[2])
                    else:
                        result=followup.cancel(parts[2], by=by)
                elif len(parts) == 2:
                    method = {'read': 'read_message', 'record': 'record_message', 'draft': 'draft_reply',
                              'preview-reply': 'preview_reply', 'preview-calendar': 'preview_calendar',
                              'request': 'request', 'create-calendar': 'create_calendar', 'assessment': 'assessment',
                              'record-assessment':'record_assessment'}.get(parts[1])
                    if method is None:
                        return self._error(404, 'Unknown followup action')
                    if parts[1] in ('request', 'assessment', 'record-assessment'):
                        body['by'] = by
                    result = getattr(followup, method)(**body)
                else:
                    return self._error(404, 'Unknown followup action')
                return self._json(200, result)
            except Refused as error:
                return self._json(409, dict(code=error.code, error=str(error)))
            except (OSError, ValueError, TypeError):
                return self._error(400, 'Supply the documented followup arguments as a JSON object.')
        if len(parts)==2 and parts[0]=='onboarding':
            try:
                body=self._read_body()
                if not isinstance(body,dict): return self._error(400,'Supply a JSON object')
                import onboarding
                operation=parts[1]
                revision=body.get('revision')
                if type(revision) is not int: raise Refused('ONBOARDING_STALE','Supply the displayed setup revision.')
                if operation in ('configure', 'review-mode', 'learning-window'):
                    by = self._followup_origin
                    if body.get('by', by) != by:
                        raise Refused('PERSON_APPROVAL', 'The configuration caller must match the authenticated web or phone mount.')
                if operation=='answer':
                    by=self._followup_origin
                    if body.get('cv_documents') is not None and body.get('by',by)!=by:
                        raise Refused('PERSON_APPROVAL','The CV confirmation must match its authenticated personal surface.')
                    result=onboarding.answer(self.files_root,body.get('step_id'),body.get('values'),expected_revision=revision,
                        cv_documents=body.get('cv_documents'),by=by)
                elif operation in ('review-mode','learning-window'):
                    function=onboarding.set_review_mode if operation=='review-mode' else onboarding.set_learning_window
                    result=function(self.files_root,body.get('mode') if operation=='review-mode' else body.get('window'),
                                    requested_by_user=True,expected_revision=revision)
                    import onboarding_apply
                    result['configuration']=onboarding_apply.configure(self.files_root,expected_revision=result['revision'],
                        by=by,steps=['review_mode' if operation=='review-mode' else 'learning_window'])
                elif operation=='configure':
                    import onboarding_apply
                    if not body.get('digest'): raise Refused('ONBOARDING_STALE','Preview configuration changes before applying them.')
                    result=onboarding_apply.configure(self.files_root,expected_revision=revision,by=by,
                                                       expected_digest=body['digest'],steps=body.get('steps'))
                else: return self._error(404,'Unknown setup action')
                return self._json(200,result)
            except Refused as error:
                return self._json(409,dict(code=error.code,error=str(error)))
            except (ValueError,TypeError) as error:
                return self._error(400,str(error))
        if parts in (["today", "apply"], ["daily", "submit"]):
            try:
                body = self._read_body()
                if not isinstance(body, dict):
                    return self._error(400, 'Supply a JSON object')
                import tap_actions
                workflow = self.store.workflow()
                dispatch = type(self).action_dispatcher
                result = (tap_actions.today(workflow, body.get('ids'), by=body.get('by', 'web'),
                                           seen=body.get('seen'), dispatcher=dispatch)
                          if parts[0] == 'today' else
                          tap_actions.submit(workflow, body.get('items'), body.get('batch_digest'),
                                             by=body.get('by', 'web'), dispatcher=dispatch))
                return self._json(202, result)
            except Refused as error:
                return self._json(409, dict(error=str(error), code=error.code))
            except KeyError:
                return self._error(404, 'No such application')
            except (ValueError, UnicodeDecodeError) as error:
                return self._error(400, str(error))
        if parts in (['intake','detail'],['intake','associate']):
            try:
                import intake
                body=self._read_body()
                if not isinstance(body,dict):return self._error(400,'Supply documented intake detail or association arguments.')
                if parts[1]=='detail':
                    if set(body)-{'pid','adapter','arguments','adapter_company'} or not {'pid','adapter','arguments'}<=set(body):
                        return self._error(400,'Supply pid, adapter, arguments and optional adapter_company.')
                    result=intake.detail(self.store.workflow(),**body)
                else:
                    by=self._followup_origin
                    if body.pop('by',by)!=by:raise Refused('PERSON_APPROVAL','The association must match the authenticated personal surface.')
                    if set(body)!={'pid','detail_id','seen','company_key','site','application_url_field'}:
                        return self._error(400,'Select the exact captured detail, company, login and observed URL field.')
                    result=intake.associate(self.store.workflow(),**body,by=by)
                return self._json(200,result)
            except Refused as error:return self._json(409,dict(code=error.code,error=str(error)))
            except (OSError,ValueError,TypeError,KeyError):return self._error(400,'Supply documented intake arguments and readable source data.')
        if parts in (["daily", "preview"], ["daily", "approve"], ["intake"], ["intake", "channels"], ["mail", "poll"]):
            try:
                body = self._read_body()
                if not isinstance(body, dict):
                    return self._error(400, 'Supply a JSON object')
                workflow = self.store.workflow()
                if parts[0] == 'daily':
                    import daily
                    result = (daily.preview(workflow, body.get('ids')) if parts[1] == 'preview' else
                              daily.approve(workflow, body.get('items'), body.get('batch_digest'), by=body.get('by', 'web')))
                elif parts[0] == 'intake':
                    import intake
                    result = (intake.configure(workflow, body.get('channel'), enabled=body.get('enabled'), quota=body.get('quota'))
                              if len(parts) == 2 else intake.add(workflow, body.get('url'), channel=body.get('channel', 'forwarded'),
                                                                 # A review copy never reaches the web; it records the link unchecked.
                                                                 fetcher=(lambda url: dict(url=url, status=200)) if self.review_only else None))
                else:
                    import mail
                    result = mail.poll(workflow.root)
                return self._json(200, result)
            except Refused as error:
                return self._json(409, dict(code=error.code, error=str(error)))
            except (ValueError, UnicodeDecodeError) as error:
                return self._error(400, str(error))
        if len(parts) == 5 and parts[0] == 'postings' and parts[2] == 'review' and parts[4] in ('approve','edit','comment'):
            try:
                from presentation import box_key, box_seen, review
                body = self._read_body()
                workflow = self.store.workflow()
                box = next((b for b in workflow.review(parts[1]).get('boxes', []) if box_key(b) == parts[3]), None)
                if box is None:return self._error(404, 'No such review field')
                by = body.get('by', 'phone')
                if parts[4] == 'comment':
                    workflow.dispatch('chat', text=body.get('text'), by=by, posting_id=parts[1], field_name=box['name'])
                else:
                    if parts[4] == 'approve' and body.get('seen') != box_seen(box):
                        raise Refused('FIELD_CHANGED', 'This answer changed. Read it again before approving.')
                    workflow.dispatch('box', parts[1], name=box['name'], decision='approve' if parts[4] == 'approve' else 'edit',
                                      value=body.get('text'), by=by, seen=body.get('seen') if parts[4] == 'approve' else None)
                return self._json(200, review(workflow, parts[1]))
            except Refused as error:
                return self._json(409, dict(error=str(error), code=error.code))
            except KeyError:
                return self._error(404, 'No such posting')
            except (ValueError, UnicodeDecodeError) as error:
                return self._error(400, str(error))
        if len(parts) == 3 and parts[0] == 'postings' and parts[2] == 'applied':
            try:
                body = self._read_body()
                from runtime import PERSON_BY
                if body.get('by','phone') not in PERSON_BY:
                    raise Refused('PERSON_APPROVAL','Confirm this outcome in the app.')
                self.store.workflow().dispatch('confirm', parts[1], by=body.get('by','phone'))
                return self._json(200, self.store.read(parts[1]))
            except Refused as error:
                return self._json(409, dict(error=str(error), code=error.code))
            except KeyError:
                return self._error(404, 'No such posting')
            except (ValueError, UnicodeDecodeError) as error:
                return self._error(400, str(error))
        if parts == ['roles', 'defaults', 'acknowledge']:
            try:
                body = self._read_body()
                if not isinstance(body, dict) or not isinstance(body.get('seen'), str):
                    return self._error(400, 'Supply the displayed role-default token.')
                from roles import RoleCatalog
                catalog = RoleCatalog(self.files_root)
                notices = catalog.acknowledge_defaults(seen=body['seen'])
                return self._json(200, dict(acknowledged=notices, **catalog.catalog()))
            except Refused as error:
                return self._json(409, dict(code=error.code, error=str(error)))
            except (ValueError, UnicodeDecodeError) as error:
                return self._error(400, str(error))
        if len(parts)==2 and parts[0]=='roles':
            try:
                body=self._read_body()
                if not isinstance(body,dict): return self._error(400,'Supply a JSON object')
                from roles import RoleCatalog
                result=RoleCatalog(self.files_root).configure(parts[1],body.get('settings'),
                    confirmed=body.get('confirmed'),prompt=body.get('prompt'))
                return self._json(200,result)
            except Refused as error:
                return self._json(409,dict(code=error.code,error=str(error)))
            except (ValueError,UnicodeDecodeError) as error:
                return self._error(400,str(error))
        if parts in (["app-state"], ["signins", "open"]):
            try:
                import app_state
                operation = app_state.save if parts == ["app-state"] else app_state.open_signin
                return self._json(200, operation(self.store.workflow().root, self._read_body()))
            except Refused as error:
                return self._json(409, dict(code=error.code, error=str(error)))
            except (ValueError, TypeError, UnicodeDecodeError) as error:
                return self._error(400, str(error))
        if parts == ["settings"]:
            try:
                body = self._read_body()
                role = body.get('role')
                if role not in ('drafter','reviewer'):
                    return self._error(400,'Choose drafter or reviewer')
                from roles import RoleCatalog
                choice=body.get('choice')
                if not isinstance(choice,dict): return self._error(400,'Supply role settings')
                result=RoleCatalog(self.files_root).configure(role,choice,confirmed=body.get('confirmed'))
                return self._json(200,{'saved':role,'role':result})
            except ask.AskError as error:
                return self._error(error.status,str(error))
            except Refused as error:
                return self._json(409,{'code':error.code,'error':str(error)})
            except (ValueError,UnicodeDecodeError) as error:
                return self._error(400,str(error))
        if parts == ["notifications"]:
            try:
                body = self._read_body()
                if not isinstance(body.get('enabled'),bool):
                    return self._error(400, 'enabled must be true or false')
                self.store.workflow().dispatch('save',target={'setting':'notifications'},
                                               value='Enabled' if body['enabled'] else 'Disabled')
                from notifications import status
                return self._json(200,status(self.files_root))
            except Refused as error:
                return self._json(409,{'code':error.code,'error':str(error)})
            except (ValueError,UnicodeDecodeError) as error:
                return self._error(400,str(error))
        if len(parts) == 2 and parts[0] == "answers":
            try:
                body = self._read_body()
                result = self.store.workflow().change_answer(parts[1], body.get("value"), by=body.get("by", "web"), scope=body.get("scope"), meaning=body.get("meaning"))
                return self._json(200, result)
            except Refused as error:
                return self._json(409, {"code":error.code, "error":str(error)})
            except (ValueError, UnicodeDecodeError) as error:
                return self._error(400, str(error))
        if parts == ['chat', 'read']:
            try:
                body = self._read_body()
                if not isinstance(body, dict):
                    return self._error(400, 'Supply a displayed chat read target.')
                return self._json(200, self.store.workflow().dispatch('chat-read',
                    through=body.get('through'), seen=body.get('seen'), by=body.get('by', 'web')))
            except Refused as error:
                return self._json(409, dict(code=error.code, error=str(error)))
            except (ValueError, UnicodeDecodeError) as error:
                return self._error(400, str(error))
        if parts == ['chat', 'retry']:
            try:
                body = self._read_body()
                if not isinstance(body, dict):
                    return self._error(400, 'Supply the number of the message to send again.')
                return self._json(200, self.store.workflow().dispatch('chat-retry', n=body.get('n'), by=body.get('by', 'web')))
            except Refused as error:
                return self._json(409, dict(code=error.code, error=str(error)))
            except (ValueError, UnicodeDecodeError) as error:
                return self._error(400, str(error))
        if parts == ["chat"] or (len(parts) == 3 and parts[0] == "postings" and parts[2] == "review"):
            try:
                body = self._read_body()
                if parts == ["chat"]:
                    # App callers write user messages. Agent replies use the CLI.
                    result = self.store.workflow().dispatch("chat", text=body.get("text"), by=body.get("by", "web"),
                                                            posting_id=body.get("posting_id"), field_name=body.get("field_name"))
                else:
                    result = self.store.workflow().dispatch("box", parts[1], name=body.get("name"),
                        decision=body.get("decision"), value=body.get("value"), by=body.get("by", "web"))
                return self._json(200, result)
            except Refused as error:
                return self._json(409, {"error": str(error), "code": error.code})
            except (ValueError, UnicodeDecodeError) as error:
                return self._error(400, str(error))
        if len(parts) == 3 and parts[0] == "questions" and parts[2] in ("answer", "dismiss"):
            return self._question_post(parts[1], parts[2])
        if len(parts) == 3 and parts[0] == "questions" and parts[2] == "media":
            return self._question_media(parts[1])
        if len(parts) != 3 or parts[0] != "postings" or parts[2] not in ("ruling", "approve-submit", "resolve-uncertain", "confirm", "propose", "prepare-materials", "dismiss"):
            return self._error(404, "not found")
        pid, action = parts[1], parts[2]
        try:
            body = self._read_body()
        except (ValueError, UnicodeDecodeError) as e:
            return self._error(400, f"bad body: {e}")
        by = str(body.get("by") or "phone")[:40]
        try:
            if action=='prepare-materials':
                if set(body)-{'roles'}:return self._error(400,'Choose material roles; preparation uses the saved file and renderer choices.')
                return self._json(200,self.store.workflow().dispatch('prepare-materials',pid,roles=body.get('roles')))
            if action == 'dismiss':
                if set(body)-{'action_id'}:
                    return self._error(400,'Choose an observed action_id; the server reads its own action contract.')
                return self._json(200,self.store.workflow().dispatch('dismiss',pid,action_id=body.get('action_id')))
            if action == 'propose':
                return self._json(200,self.store.workflow().dispatch('propose',pid,template_id=body.get('template_id')))
            if action == "ruling":
                decision = body.get("decision")
                if decision not in ("approved", "skipped"):
                    return self._error(400, "decision must be 'approved' or 'skipped'")
                reason = body.get("reason")
                reason = str(reason).strip()[:500] if reason not in (None, "") else None
                if decision == "skipped" and not reason:
                    return self._error(400, "skipping needs a reason")
                rec = self.store.rule(pid, decision, reason, by)
            elif action == "approve-submit":
                import tap_actions
                return self._json(202, tap_actions.single(self.store.workflow(), pid, body.get('fill_digest'),
                    seen=body.get('seen'), by=by, dispatcher=type(self).action_dispatcher))
            elif action == "confirm":
                from runtime import PERSON_BY
                if by not in PERSON_BY:
                    raise Refused('PERSON_APPROVAL','Confirm this outcome in the app.')
                rec = self.store.workflow().dispatch('confirm',pid,by=by)
            else:
                rec = self.store.workflow().dispatch("resolve-uncertain", pid, by=by, reason=str(body.get("reason") or ""))
        except Refused as e:
            return self._json(409, {"error": str(e), "code": e.code})
        except KeyError:
            return self._error(404, "no such posting")
        except (OSError, json.JSONDecodeError) as e:
            return self._error(500, f"unreadable form_fill.json: {e}")
        return self._json(200, rec)

    QUESTION_MEDIA_MAX = 20 * 1024 * 1024

    def _question_media(self, qid: str):
        """An image dropped or pasted into a question's note: the raw bytes are the body (the canvas plugin's upload).
        Saved under data/questions/media/<qid>/; the absolute path goes back for the note the
        agent reads, and the workspace-relative path for the app's /files/ preview."""
        try:
            ask.q_path(self.qpaths, qid)
        except ask.AskError as e:
            return self._error(e.status, str(e))
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if not ctype.startswith("image/"):
            return self._error(415, "only images can be attached to a note")
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= self.QUESTION_MEDIA_MAX:
            return self._error(413, "an image must be between 1 byte and 20 MB")
        name = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("filename", [""])[0]
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)[:120].lstrip(".") or "image"
        folder = self.files_root / "data/questions/media" / qid
        folder.mkdir(parents=True, exist_ok=True)
        out, counter = folder / safe, 1
        while out.exists():
            out = folder / f"{Path(safe).stem}-{counter}{Path(safe).suffix}"
            counter += 1
        out.write_bytes(self.rfile.read(n))
        return self._json(200, {"path": str(out.resolve()), "rel": out.relative_to(self.files_root).as_posix(),
                                "name": out.name})

    def _question_post(self, qid: str, action: str):
        try:
            body = self._read_body()
        except (ValueError, UnicodeDecodeError) as e:
            return self._error(400, f"bad body: {e}")
        by = str(body.get("by") or "phone")[:40]
        try:
            with _write_lock:      # ask.py also takes its own file lock, shared with the CLI
                offer = action == "answer" and bool((ask.read_q(self.qpaths, qid).get("applies_to") or {}).get("followup"))
                if offer:
                    # Approving a reply, calendar entry or assessment is a current request: its origin is the
                    # authenticated mount, never a label in the body.
                    by = self._followup_origin
                note = ask.clean_note(body.get("note")) if action == "answer" else None
                has_answer = str(body.get("answer") if body.get("answer") is not None else "").strip() != ""
                note_only = body.get('note_only', False)
                if type(note_only) is not bool or note_only and (has_answer or note is None):
                    return self._error(400, 'Send a note-only question without an answer.')
                if action == "answer" and not has_answer and note is None:
                    return self._error(400, "empty body: send an answer, a note, or both")
                if action == "answer" and has_answer:
                    q = ask.answer(self.qpaths, qid, body.get("answer"), by=by, note=note)
                elif action == "answer":
                    q = ask.comment(self.qpaths, qid, note, by=by, as_question=note_only)
                else:
                    q = ask.dismiss(self.qpaths, qid, by=by)
        except ask.AskError as e:
            return self._error(e.status, str(e))
        except (OSError, json.JSONDecodeError) as e:
            return self._error(500, f"question store: {e}")
        if offer and (q.get("followup") or {}).get("state") in ("pending", "requested") and "delivery" not in q["followup"]:
            from followups import deliver_approval
            delivery = deliver_approval(self.files_root, q, type(self).action_dispatcher)
            with _write_lock, ask.locked(self.qpaths):
                q = ask.read_q(self.qpaths, qid)
                q.setdefault("followup", {})["delivery"] = delivery
                ask.write_q(self.qpaths, q)
        if action == "answer" and self.deliver:
            # The event is already on the record; delivery to the asking session is best-effort and off the request
            # thread. Anything it cannot deliver stays listed by `ask.py pending`. Never WhatsApp.
            threading.Thread(target=self._deliver, args=(qid,), daemon=True).start()
        return self._json(200, q)

    def _deliver(self, qid: str) -> None:
        try:
            ask.deliver_new(self.qpaths, qid)      # takes ask's file lock only around the record writes
        except (ask.AskError, OSError, ValueError) as e:
            sys.stderr.write(f"[serve] delivery for {qid} failed: {e}\n")

    def _serve_file(self, rel: str):
        rel = urllib.parse.unquote(rel)
        if not rel or rel.startswith("/") or ".." in rel.split("/") or "\\" in rel or "\0" in rel:
            return self._error(400, "bad path")
        # Two roots: `applications/...` (materials.* paths, relative to the workspace/) → workspace/data/applications/;
        # anything else → workspace/ (logos, images).
        if rel.split("/")[0] == "applications":
            root, sub = self.store.applications.resolve(), rel.split("/", 1)[1] if "/" in rel else ""
        else:
            root, sub = self.files_root.resolve(), rel
        if not sub:
            return self._error(400, "bad path")
        # resume/latex/ holds the CV's LaTeX version and its PDF, shown in setup.
        if root == self.files_root.resolve() and not sub.startswith(("data/postings/media/", "data/questions/media/",
                                                                     "resume/latex/")):
            return self._error(403, "only posting media, question images, application artifacts and the LaTeX CV may be served")
        target = (root / sub).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            return self._error(400, "bad path")
        if not target.is_file():
            return self._error(404, "no such file")
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        size = target.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(target, "rb") as f:
            shutil.copyfileobj(f, self.wfile)


class LinkPageHandler(Handler):
    """The loopback listener behind `tailscale serve --set-path /app` and `--set-path /web`: Tailscale on macOS cannot
    proxy to the Mac's own tailnet IP, only to 127.0.0.1. This handler serves the app-opener page, the web app's
    static files, and the API under /web/api/ and /api/ only (Funnel :8443 publishes these), with the same
    bearer-token check, 401 rate limit and logging as the tailnet listener. Every bare API path (/health,
    /postings, /files/...) is 404 here."""

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith("/app/install/"):
            return self._serve_ota(path)
        if urllib.parse.urlsplit(self.path).path in self.PUBLIC_PAGE_PATHS:
            return self._serve_link_page()
        web = self._web_route(self.path)
        if web == "asset":
            return self._serve_web_asset(urllib.parse.urlsplit(self.path).path)
        self._followup_origin = 'web' if web == 'api' else 'phone'
        if web == "api":
            self._strip_web_api()
            return self._api_get()
        if self._is_api_prefixed(self.path):
            self._strip_api()
            return self._api_get()
        return self._error(404, "not found")

    def do_POST(self):
        self._followup_origin = 'web' if self._web_route(self.path) == 'api' else 'phone'
        if self._web_route(self.path) == "api":
            self._strip_web_api()
            return self._api_post()
        if self._is_api_prefixed(self.path):
            self._strip_api()
            return self._api_post()
        return self._error(404, "not found")


# ---------- main ----------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--postings", type=Path, default=DEFAULT_POSTINGS, help="directory of <id>.json (default: workspace/data/postings)")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--bind", help="override bind address (default: loopback)")
    ap.add_argument("--files-root", type=Path, default=WORKSPACE_ROOT, help="root for GET /files/<path> (default: workspace/)")
    ap.add_argument("--applications", type=Path, default=DEFAULT_APPLICATIONS,
                    help="what `applications/` in materials.* paths means: GET /files/applications/<path> and "
                         "form_fill.json lookups (default: data/applications)")
    ap.add_argument("--questions", type=Path, default=ask.QUESTIONS,
                    help="directory of question <id>.json (default: workspace/data/questions)")
    ap.add_argument("--profile", type=Path, default=ask.PROFILE,
                    help="profile.yml that answered profile questions write to (default: workspace/profile.yml)")
    ap.add_argument("--link-bind", default="127.0.0.1",
                    help="also serve the /app/ opener page, /web/ and /web/api/ here, same port, for `tailscale serve` "
                         "(default 127.0.0.1; 'off' to disable; skipped when --bind is already this address)")
    ap.add_argument("--pair", action="store_true",
                    help="print the careerapp://pair URL for the Funnel base (works without the VPN) and exit")
    ap.add_argument("--pair-tailnet", action="store_true",
                    help="print the tailnet-only pairing URL (<tailscale ip>:<port>) and exit")
    ap.add_argument('--review-copy', action='store_true', help='Serve only a marked imported review copy, with external effects blocked')
    ap.add_argument("--funnel-base", default=FUNNEL_BASE, help=f"public base for --pair (default {FUNNEL_BASE})")
    args = ap.parse_args(argv)
    if args.review_copy:
        import review_workspace
        if args.files_root.resolve() != WORKSPACE_ROOT.resolve():
            raise Refused('REVIEW_COPY', 'CAREER_HOME and files-root must name the same imported review copy.')
        review_workspace.contain(args.files_root)
        Handler.review_only = LinkPageHandler.review_only = True
        Handler.deliver = LinkPageHandler.deliver = False
        def paused(*args, **kwargs):
            return dict(ok=False, state='paused', error=dict(code='REVIEW_COPY',
                message='Your request is saved in the review copy. Websites, agents and sending are paused.'))
        Handler.action_dispatcher = LinkPageHandler.action_dispatcher = staticmethod(paused)
    for path in (WORKSPACE_ROOT, args.postings, args.questions, args.profile, args.applications, TOKEN_PATH):
        assert_writable(path)
    sys.stdout.reconfigure(line_buffering=True)   # banner shows up even when stdout is a file

    host = args.bind or (tailscale_ipv4() if args.pair_tailnet else "127.0.0.1")
    if not host:
        print("No Tailscale IPv4 found (is Tailscale running?). Pass --bind <ip> to override.", file=sys.stderr)
        return 2
    token = load_or_create_token()

    if args.pair_tailnet:
        print_pairing(host, args.port, token)
        return 0
    if args.pair:
        if not args.funnel_base:
            print("Choose CAREER_FUNNEL_BASE or --funnel-base for phone pairing, or use --pair-tailnet for local pairing.", file=sys.stderr)
            return 2
        print_pairing(args.funnel_base.rstrip("/") + API_PREFIX, None, token)
        return 0

    postings = args.postings.resolve()
    if not postings.is_dir():
        print(f"postings dir not found: {postings}", file=sys.stderr)
        return 2

    Handler.store = Store(postings, args.applications.resolve())
    Handler.token = token
    Handler.files_root = args.files_root.resolve()
    args.questions.mkdir(parents=True, exist_ok=True)
    Handler.qpaths = ask.Paths(questions=args.questions.resolve(), postings=postings,
                               profile=args.profile.resolve(), applications=args.applications.resolve())

    srv = ThreadingHTTPServer((host, args.port), Handler)
    srv.daemon_threads = True
    link_srv = None
    if args.link_bind not in ("off", "", host):
        try:
            link_srv = ThreadingHTTPServer((args.link_bind, args.port), LinkPageHandler)
            link_srv.daemon_threads = True
            threading.Thread(target=link_srv.serve_forever, daemon=True).start()
        except OSError as e:
            print(f"  link page listener on {args.link_bind}:{args.port} not started: {e}", file=sys.stderr)
    print(f"Career API on http://{host}:{args.port}  (pid {os.getpid()})")
    print(f"  postings:  {postings}  ({len(Handler.store.list())} records)")
    print(f"  files:     {Handler.files_root}  +  applications/ → {Handler.store.applications}")
    print(f"  questions: {Handler.qpaths.questions}  ({len(ask.list_q(Handler.qpaths, 'open'))} open)"
          f"  · profile: {Handler.qpaths.profile}")
    print(f"  token:     {TOKEN_PATH}  — use --pair locally to pair your own device")
    if link_srv:
        print(f"  link page: http://{args.link_bind}:{args.port}/app/  + web app /web/ (API at /web/api/, token)"
              "  for `tailscale serve`")
    print("  open:      python tools/career.py open  (opens the web app here, already paired)")
    print("  stop:      Ctrl-C")
    _write_private(SERVER_PATH, {"host": host, "port": args.port, "pid": os.getpid()})
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        SERVER_PATH.unlink(missing_ok=True)
        srv.server_close()
        if link_srv:
            link_srv.shutdown()
            link_srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

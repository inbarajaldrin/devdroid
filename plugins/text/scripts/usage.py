#!/usr/bin/env python3
"""How much of each signed-in Claude and Codex subscription is used, and when each limit resets.

Prints the path of a PNG on its first line, then the same numbers as text, so a chat command with
"image": "first-line" sends the picture with a caption that reads without opening it.

Accounts are declared in the person's own workspace, ~/.devdroid/usage/accounts.json (or --accounts):

  {"version": 1, "timezone": "America/New_York", "accounts": [
    {"provider": "claude", "label": "main", "email": "you@example.com", "login": "~/.devdroid/usage/claude-main"},
    {"provider": "codex", "label": "personal", "email": "you@example.com", "home": "~/.devdroid/usage/codex-personal"}]}

Without that file, the Claude Code login and the Codex login of this user account are read.

Every reading is free: none spends tokens. No credential is printed, logged or copied anywhere,
and a reading never signs in or out. An account that cannot be read says "sign in for /usage".

`--sign-in HOST` signs every declared account in on HOST, the machine /usage runs on, with each
step shown as a pop-up on the screen of the machine it is run from (usage_signin.py says how).
Each account then also names its "email", which every new login is checked against.

  claude login  A Claude Code config folder holding one normal Claude Code sign-in, made by
                --sign-in (or by running `claude` with CLAUDE_CONFIG_DIR set to that folder) on the
                machine that reads it, and never copied anywhere else. One GET of the usage
                endpoint Claude Code's own /usage screen reads; that endpoint is NOT in
                Anthropic's documentation. Only /usage uses a declared folder, so when its sign-in
                has expired this script renews it the way Claude Code does (its stored refresh
                token sent to Claude Code's OAuth token endpoint, also undocumented) and writes
                the renewed sign-in back into that folder's .credentials.json. The default
                ~/.claude, which Claude Code itself uses, is read but never renewed here, and
                neither is a sign-in kept in the macOS keychain: those say "expired — run claude
                in that folder once" until Claude Code renews them.
  codex home    A CODEX_HOME holding a Codex sign-in. `codex app-server` is asked account/read
                (refreshToken false) and account/rateLimits/read, the documented app-server
                methods. Codex manages that login itself and may renew it in place as any Codex
                use would, so declare only a home that is this machine's own sign-in, never a
                copy of another machine's auth.json.
"""
from __future__ import annotations

import datetime as dt
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

HOME = Path.home()
DEFAULT_ACCOUNTS = HOME / ".devdroid/usage/accounts.json"
DEFAULT_OUT = HOME / ".devdroid/usage/images"
KEEP_IMAGES = 20
TIMEOUT_S = 20.0
# Tests point this at a local server; nothing else should set it.
API_BASE = os.environ.get("DEVDROID_USAGE_CLAUDE_BASE", "https://api.anthropic.com").rstrip("/")
# Claude Code's own OAuth client and token endpoint, as its build carries them.
TOKEN_URL = os.environ.get("DEVDROID_USAGE_CLAUDE_TOKEN_URL", "https://platform.claude.com/v1/oauth/token")
CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
OAUTH_BETA = "oauth-2025-04-20"
KEYCHAIN_SERVICE = "Claude Code-credentials"
RENEW_MARGIN_S = 300
SIGN_IN = "sign in for /usage"
EXPIRED = "expired — run claude in that folder once"
GROUP_NAMES = {"session": "5-hour", "five_hour": "5-hour", "weekly": "weekly", "seven_day": "weekly"}
LEGACY_KEYS = {"five_hour": "5-hour", "seven_day": "weekly", "seven_day_opus": "weekly Opus",
               "seven_day_sonnet": "weekly Sonnet"}


class Unreadable(Exception):
    """An account that could not be read; the message is said in the image and the caption."""


# ------------------------------------------------------------------ small helpers

def expand(value):
    return Path(os.path.expandvars(os.path.expanduser(str(value))))


def mask_email(email):
    if not isinstance(email, str) or "@" not in email:
        return None
    local, _, domain = email.strip().partition("@")
    return f"{local[:3]}…{local[-3:]}@{domain}" if len(local) > 6 else f"{local[:1]}…@{domain}"


def epoch(value):
    """Seconds since the epoch from a number (seconds or milliseconds) or an ISO 8601 string."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) / 1000.0 if value > 1e11 else float(value)
    if isinstance(value, str):
        text = value.strip().replace("Z", "+00:00")
        try:
            return float(text)
        except ValueError:
            pass
        try:
            parsed = dt.datetime.fromisoformat(text)
        except ValueError:
            # Python before 3.11 accepts at most six fractional digits.
            head, dot, rest = text.partition(".")
            if not dot:
                return None
            digits = "".join(c for c in rest if c.isdigit())
            try:
                parsed = dt.datetime.fromisoformat(head + "." + digits[:6] + rest[len(digits):])
            except ValueError:
                return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.timestamp()
    return None


def number(value):
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def window(name, percent, resets_at=None, note=None):
    return {"name": name, "percent": None if percent is None else round(float(percent), 1),
            "resets_at": epoch(resets_at), "note": note}


def http(method, url, headers, body=None, timeout=TIMEOUT_S):
    request = urllib.request.Request(url, data=body, headers=dict(headers), method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https base
            return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read(1 << 20)
    except urllib.error.HTTPError as error:
        return error.code, {k.lower(): v for k, v in error.headers.items()}, error.read(1 << 16)
    except (urllib.error.URLError, OSError) as error:
        reason = getattr(error, "reason", error)
        raise Unreadable(f"no answer from {url.split('/')[2]} ({type(reason).__name__})") from None


# ------------------------------------------------------------------ Claude

def parse_claude_usage(body):
    """The usage endpoint's answer as windows. Its `limits` list names each limit (including
    model-scoped weekly ones); older answers carry only five_hour / seven_day / seven_day_<model>."""
    if not isinstance(body, dict):
        raise Unreadable("the usage answer is not an object")
    found = []
    for limit in body.get("limits") or []:
        if not isinstance(limit, dict) or number(limit.get("percent")) is None:
            continue
        group = str(limit.get("group") or limit.get("kind") or "limit")
        name = GROUP_NAMES.get(group, group.replace("_", " "))
        scope = limit.get("scope") if isinstance(limit.get("scope"), dict) else {}
        model = scope.get("model") if isinstance(scope.get("model"), dict) else {}
        scoped = model.get("display_name") or model.get("id")
        surface = scope.get("surface")
        if scoped:
            name += f" {scoped}"
        if isinstance(surface, str) and surface:
            name += f" ({surface})"
        found.append(window(name, number(limit.get("percent")), limit.get("resets_at")))
    names = {w["name"] for w in found}
    for key, name in LEGACY_KEYS.items():
        if name in names or key not in body:
            continue
        block = body.get(key)
        if isinstance(block, dict) and number(block.get("utilization")) is not None:
            found.append(window(name, number(block.get("utilization")), block.get("resets_at")))
        elif block is None and key == "five_hour":
            found.append(window(name, None, note="not started"))
    order = {"5-hour": 0, "weekly": 1}
    found.sort(key=lambda w: (order.get(w["name"], 2), w["name"]))
    if not found:
        raise Unreadable("the usage answer names no limit")
    return found


def keychain_service(directory):
    """The keychain item Claude Code keeps a sign-in under on macOS: a config folder other than the
    default is told apart by the start of the SHA-256 of its path."""
    if directory == HOME / ".claude":
        return KEYCHAIN_SERVICE
    digest = hashlib.sha256(unicodedata.normalize("NFC", str(directory)).encode()).hexdigest()[:8]
    return f"{KEYCHAIN_SERVICE}-{digest}"


def login_credentials(directory):
    """(Claude Code's stored sign-in for a config folder, where it is kept: "file" or
    "keychain"), held only in memory."""
    file = directory / ".credentials.json"
    if file.is_file():
        try:
            return json.loads(file.read_text()).get("claudeAiOauth") or {}, "file"
        except (OSError, ValueError, AttributeError):
            raise Unreadable("Claude Code's sign-in file is unreadable") from None
    if sys.platform == "darwin" and shutil.which("security"):
        result = subprocess.run(["security", "find-generic-password", "-s", keychain_service(directory), "-w"],
                                capture_output=True, text=True, timeout=30)
        if result.returncode == 0:
            try:
                return json.loads(result.stdout).get("claudeAiOauth") or {}, "keychain"
            except (ValueError, AttributeError):
                raise Unreadable("Claude Code's keychain sign-in is unreadable") from None
    raise Unreadable(SIGN_IN)


def write_credentials(directory, oauth):
    """Put a renewed sign-in back into the folder's .credentials.json, keeping everything else in
    it, privately and all at once."""
    file = directory / ".credentials.json"
    stored = json.loads(file.read_text())
    stored["claudeAiOauth"] = oauth
    handle, temporary = tempfile.mkstemp(prefix=".credentials.", dir=directory)
    try:
        os.fchmod(handle, 0o600)
        with os.fdopen(handle, "w") as stream:
            json.dump(stored, stream)
        os.replace(temporary, file)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)
        stored.clear()


def renew(directory, oauth):
    """Renew an expired sign-in as Claude Code does: its refresh token, OAuth client and scopes sent
    to Claude Code's token endpoint. Returns the renewed sign-in, already saved in the folder."""
    if not oauth.get("refreshToken"):
        raise Unreadable(SIGN_IN)
    scopes = oauth.get("scopes") if isinstance(oauth.get("scopes"), list) else []
    body = json.dumps({"grant_type": "refresh_token", "refresh_token": oauth["refreshToken"],
                       "client_id": oauth.get("clientId") or CLIENT_ID, "scope": " ".join(scopes)}).encode()
    try:
        status, _headers, answer = http("POST", TOKEN_URL, {"Content-Type": "application/json",
                                                            "Accept": "application/json",
                                                            "User-Agent": "devdroid-usage"}, body)
    finally:
        del body
    if status in (400, 401):
        raise Unreadable(SIGN_IN)  # the refresh token is spent or revoked: only a new sign-in helps
    if status != 200:
        raise Unreadable(f"could not renew the sign-in (HTTP {status})")
    try:
        granted = json.loads(answer.decode("utf-8"))
    except ValueError:
        granted = None
    if not isinstance(granted, dict) or not granted.get("access_token") or number(granted.get("expires_in")) is None:
        raise Unreadable("could not renew the sign-in (unexpected answer)")
    now_ms = time.time() * 1000
    renewed = dict(oauth, accessToken=granted["access_token"],
                   refreshToken=granted.get("refresh_token") or oauth["refreshToken"],
                   expiresAt=int(now_ms + number(granted["expires_in"]) * 1000))
    if number(granted.get("refresh_token_expires_in")) is not None:
        renewed["refreshTokenExpiresAt"] = int(now_ms + number(granted["refresh_token_expires_in"]) * 1000)
    if isinstance(granted.get("scope"), str) and granted["scope"].strip():
        renewed["scopes"] = granted["scope"].split()
    granted.clear()
    try:
        write_credentials(directory, renewed)
    except (OSError, ValueError):
        raise Unreadable("renewed the sign-in but could not save it; run claude in that folder once") from None
    return renewed


def fresh_login(directory, renewable):
    """The folder's sign-in, renewed first when it is about to expire and this script may renew it.
    One renewal at a time per folder: a refresh token is spent when it is used."""
    oauth, kept_in = login_credentials(directory)
    if not oauth.get("accessToken"):
        raise Unreadable(SIGN_IN)
    expires = epoch(oauth.get("expiresAt"))
    if expires is None or expires > time.time() + RENEW_MARGIN_S:
        return oauth
    if not renewable or kept_in != "file":
        if expires > time.time():
            return oauth
        raise Unreadable(EXPIRED)
    with open(directory / ".usage-renew.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        oauth, _ = login_credentials(directory)  # another reading may have renewed it meanwhile
        expires = epoch(oauth.get("expiresAt"))
        if oauth.get("accessToken") and expires is not None and expires > time.time() + RENEW_MARGIN_S:
            return oauth
        return renew(directory, oauth)


def login_profile(directory, claude):
    """Email and plan from `claude auth status --json`, which prints no credential."""
    if not claude:
        return {}
    env = dict(os.environ)
    if directory != HOME / ".claude":
        env["CLAUDE_CONFIG_DIR"] = str(directory)
    try:
        result = subprocess.run([claude, "auth", "status", "--json"], capture_output=True, text=True,
                                timeout=30, env=env, stdin=subprocess.DEVNULL)
        status = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    if not isinstance(status, dict) or not status.get("loggedIn"):
        return {}
    plan = status.get("planTier") or status.get("subscriptionType")
    return {"email": status.get("email"), "plan": plan}


def usage_endpoint(token):
    headers = {"Authorization": f"Bearer {token}", "anthropic-beta": OAUTH_BETA,
               "Accept": "application/json", "User-Agent": "devdroid-usage"}
    try:
        return http("GET", f"{API_BASE}/api/oauth/usage", headers)
    finally:
        headers.clear()


def read_claude(account, claude_cli):
    folder = account.get("login")
    directory = expand(folder or os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")
    oauth = fresh_login(directory, renewable=bool(folder) and directory != HOME / ".claude")
    token = oauth["accessToken"]
    row = {"plan": oauth.get("rateLimitTier") or oauth.get("subscriptionType")}
    oauth.clear()
    row.update({k: v for k, v in login_profile(directory, claude_cli).items() if v})
    status, _headers, body = usage_endpoint(token)
    del token
    if status == 401:
        raise Unreadable(SIGN_IN)
    if status != 200:
        raise Unreadable(f"the usage endpoint answered HTTP {status}")
    row["windows"] = parse_claude_usage(json.loads(body.decode("utf-8")))
    row["source"] = "usage endpoint"
    return row


# ------------------------------------------------------------------ Codex

class AppServer:
    """`codex app-server` over stdio: newline-delimited JSON-RPC."""

    def __init__(self, binary, home):
        env = dict(os.environ, CODEX_HOME=str(home))
        self.process = subprocess.Popen([binary, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, env=env, text=True, bufsize=1)
        self.next_id = 0
        self.lines = []
        self.ready = threading.Condition()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.process.stdout:
            with self.ready:
                self.lines.append(line)
                self.ready.notify_all()
        with self.ready:
            self.lines.append(None)
            self.ready.notify_all()

    def send(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def request(self, method, params, timeout=TIMEOUT_S):
        self.next_id += 1
        ident = self.next_id
        self.send({"id": ident, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        with self.ready:
            while True:
                while self.lines:
                    line = self.lines.pop(0)
                    if line is None:
                        raise Unreadable(f"codex app-server closed during {method}")
                    try:
                        message = json.loads(line)
                    except ValueError:
                        continue
                    if message.get("id") == ident and "method" not in message:
                        if "error" in message:
                            error = message["error"] or {}
                            raise Unreadable(f"{method} refused: {str(error.get('message') or error)[:120]}")
                        return message.get("result") or {}
                left = deadline - time.monotonic()
                if left <= 0:
                    raise Unreadable(f"codex app-server did not answer {method}")
                self.ready.wait(left)

    def close(self):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()


def window_name(minutes):
    minutes = number(minutes)
    if minutes is None:
        return "limit"
    if minutes == 300:
        return "5-hour"
    if minutes == 10080:
        return "weekly"
    if minutes == 43200 or minutes == 44640:
        return "monthly"
    if minutes % 1440 == 0:
        return f"{int(minutes // 1440)}-day"
    if minutes % 60 == 0:
        return f"{int(minutes // 60)}-hour"
    return f"{int(minutes)}-minute"


def parse_codex_limits(result):
    """account/rateLimits/read as windows: the main snapshot, then any other named limit."""
    if not isinstance(result, dict):
        raise Unreadable("account/rateLimits/read answered no object")
    snapshots = []
    main = result.get("rateLimits")
    if isinstance(main, dict):
        snapshots.append((main, None))
    by_id = result.get("rateLimitsByLimitId") if isinstance(result.get("rateLimitsByLimitId"), dict) else {}
    main_id = (main or {}).get("limitId")
    for limit_id, snapshot in sorted(by_id.items()):
        if isinstance(snapshot, dict) and limit_id != main_id and snapshot is not main:
            snapshots.append((snapshot, snapshot.get("limitName") or limit_id))
    found, plan = [], None
    for snapshot, label in snapshots:
        plan = plan or snapshot.get("planType")
        for key in ("primary", "secondary"):
            block = snapshot.get(key)
            if not isinstance(block, dict) or number(block.get("usedPercent")) is None:
                continue
            name = window_name(block.get("windowDurationMins"))
            found.append(window(f"{name} {label}" if label else name, number(block.get("usedPercent")), block.get("resetsAt")))
    if not found:
        raise Unreadable("Codex reported no usage window for this sign-in")
    return found, plan


def codex_binary(account):
    if account.get("codex"):
        return str(expand(account["codex"]))
    found = shutil.which("codex")
    if found:
        return found
    for candidate in (HOME / ".local/bin/codex", Path("/opt/homebrew/bin/codex"), Path("/usr/local/bin/codex")):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def stamp(file):
    """The sign-in file's time and size, never its contents: whether Codex renewed it while reading."""
    try:
        info = file.stat()
        return (info.st_mtime_ns, info.st_size)
    except OSError:
        return None


def read_codex(account):
    home = expand(account.get("home") or os.environ.get("CODEX_HOME") or HOME / ".codex")
    auth = home / "auth.json"
    if not auth.is_file():
        raise Unreadable(SIGN_IN)
    binary = codex_binary(account)
    if not binary:
        raise Unreadable("Codex is not installed on this machine")
    before = stamp(auth)
    try:
        server = AppServer(binary, home)
    except OSError as error:
        raise Unreadable(f"could not start codex app-server ({type(error).__name__})") from None
    try:
        server.request("initialize", {"clientInfo": {"name": "devdroid_usage", "title": "devdroid usage", "version": "1"}})
        server.send({"method": "initialized", "params": {}})
        profile = server.request("account/read", {"refreshToken": False})
        account_info = profile.get("account") if isinstance(profile.get("account"), dict) else None
        if not account_info:
            raise Unreadable(SIGN_IN)
        if account_info.get("type") not in (None, "chatgpt"):
            raise Unreadable(f"Codex in {home} is signed in with {account_info.get('type')}, not a ChatGPT plan")
        windows, plan = parse_codex_limits(server.request("account/rateLimits/read", {}))
    finally:
        server.close()
    row = {"windows": windows, "email": account_info.get("email"),
           "plan": account_info.get("planType") or plan, "source": "codex app-server"}
    if stamp(auth) != before:
        row["notice"] = "Codex renewed this sign-in in place while reading"
    return row


# ------------------------------------------------------------------ the accounts

def declared(path):
    """(accounts, timezone). An absent declaration means this user's own Claude and Codex logins."""
    if not path.is_file():
        return ([{"provider": "claude", "label": "this machine", "login": None},
                 {"provider": "codex", "label": "this machine"}], None)
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        raise SystemExit(f"ERROR: {path} is not readable JSON ({type(error).__name__})")
    accounts = data.get("accounts") if isinstance(data, dict) else None
    if not isinstance(accounts, list) or not all(isinstance(a, dict) for a in accounts):
        raise SystemExit(f"ERROR: {path} needs an \"accounts\" list of objects")
    for account in accounts:
        if account.get("provider") not in ("claude", "codex"):
            raise SystemExit(f"ERROR: {path}: provider must be claude or codex, not {account.get('provider')!r}")
        if not isinstance(account.get("label"), str) or not account["label"].strip():
            raise SystemExit(f"ERROR: {path}: every account needs a label")
        if account["provider"] == "claude" and not (isinstance(account.get("login"), str) and account["login"].strip()):
            raise SystemExit(f"ERROR: {path}: Claude account {account['label']!r} needs \"login\", "
                             "the Claude Code config folder it is signed in to")
    return accounts, data.get("timezone")


def read_account(account, claude_cli):
    row = {"provider": account["provider"], "label": account["label"], "windows": []}
    try:
        row.update(read_claude(account, claude_cli) if account["provider"] == "claude" else read_codex(account))
        row["state"] = "read"
    except Unreadable as error:
        row.update(state="unreadable", reason=str(error))
    except Exception as error:  # noqa: BLE001 - one account's fault is that account's line
        row.update(state="unreadable", reason=f"reading failed ({type(error).__name__})")
    row["account"] = mask_email(row.pop("email", None))
    return row


def read_all(accounts):
    claude_cli = shutil.which("claude") or next((str(p) for p in (HOME / ".local/bin/claude", Path("/opt/homebrew/bin/claude"))
                                                  if p.is_file()), None)
    rows = [None] * len(accounts)

    def work(index):
        rows[index] = read_account(accounts[index], claude_cli)

    threads = [threading.Thread(target=work, args=(i,), daemon=True) for i in range(len(accounts))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(TIMEOUT_S * 3 + 10)
    for index, row in enumerate(rows):
        if row is None:
            rows[index] = {"provider": accounts[index]["provider"], "label": accounts[index]["label"], "windows": [],
                           "state": "unreadable", "reason": "reading took too long", "account": None}
    return rows


# ------------------------------------------------------------------ words

def zone(name):
    if not name:
        return None
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - an unknown zone falls back to the machine's
        return None


def local(seconds, tz):
    return dt.datetime.fromtimestamp(seconds, tz) if tz else dt.datetime.fromtimestamp(seconds).astimezone()


def clock(moment):
    return moment.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def resets(seconds, now, tz):
    if seconds is None:
        return None
    seconds = round(seconds / 60.0) * 60.0  # a reset stated a fraction before the minute reads as that minute
    left = seconds - now
    if left <= 0:
        return "reset due now"
    moment = local(seconds, tz)
    if left < 24 * 3600:
        hours, minutes = int(left // 3600), int(left % 3600 // 60)
        span = f"{hours}h {minutes}m" if hours else f"{minutes}m"
        return f"resets in {span}, at {clock(moment)}"
    return f"resets {moment.strftime('%a')} {clock(moment)}"


def provider_name(row):
    return "Claude" if row["provider"] == "claude" else "Codex"


def title(row):
    return f"{provider_name(row)} · {row['label']}"


def subtitle(row):
    plan = row.get("plan")
    if isinstance(plan, str) and plan:
        words = [w for w in plan.replace("_", " ").split() if w.lower() not in ("default", "claude")]
        plan = " ".join(w.capitalize() if w.isalpha() else w for w in words)
    bits = [b for b in (row.get("account"), plan) if b]
    return " · ".join(str(b) for b in bits)


def window_words(w, now, tz):
    if w["percent"] is None:
        return f"{w['name']} {w.get('note') or 'not stated'}"
    text = f"{w['name']} {w['percent']:g}%"
    when = resets(w["resets_at"], now, tz)
    return f"{text} ({when})" if when else text


def caption(rows, now, tz):
    lines = [f"Usage · {clock(local(now, tz))}, {local(now, tz).strftime('%b %d').replace(' 0', ' ')}"]
    for row in rows:
        head = title(row) + (f" ({subtitle(row)})" if subtitle(row) else "")
        if row["state"] != "read":
            lines.append(f"{head}: {row['reason']}")
            continue
        body = ", ".join(window_words(w, now, tz) for w in row["windows"])
        lines.append(f"{head}: {body}" + (f" [{row['notice']}]" if row.get("notice") else ""))
    return "\n".join(lines)


# ------------------------------------------------------------------ the picture

FONT_FILES = {
    False: ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/Library/Fonts/Arial.ttf", "/System/Library/Fonts/Helvetica.ttc"],
    True: ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
           "/Library/Fonts/Arial Bold.ttf", "/System/Library/Fonts/Helvetica.ttc"],
}
INK, MUTED, FAINT, TRACK, PAPER = "#1b1f24", "#5b6470", "#9aa3ad", "#e7ebef", "#ffffff"


def colour(percent):
    return "#2e7d32" if percent < 60 else "#ef6c00" if percent < 85 else "#c62828"


def render(rows, now, tz, out_dir):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        raise SystemExit("ERROR: the usage picture needs Pillow: python3 -m pip install --user pillow")

    cache = {}

    def font(size, bold=False):
        if (size, bold) not in cache:
            chosen = None
            for file in FONT_FILES[bold]:
                if os.path.exists(file):
                    try:
                        chosen = ImageFont.truetype(file, size)
                        break
                    except OSError:
                        continue
            if chosen is None:
                try:
                    chosen = ImageFont.load_default(size=size)
                except TypeError:
                    chosen = ImageFont.load_default()
            cache[(size, bold)] = chosen
        return cache[(size, bold)]

    width, pad = 960, 36
    heights = []
    for row in rows:
        if row["state"] != "read":
            heights.append((92 if subtitle(row) else 64) + 44)
            continue
        heights.append(90 + 62 * len(row["windows"]) + (28 if row.get("notice") else 0))
    height = 110 + sum(heights) + 18 * len(rows) + 50
    image = Image.new("RGB", (width, height), PAPER)
    draw = ImageDraw.Draw(image)

    def fit(text, size, limit, bold=False):
        while draw.textlength(text, font=font(size, bold)) > limit and len(text) > 4:
            text = text[:-2].rstrip() + "…" if not text.endswith("…") else text[:-2] + "…"
        return text

    moment = local(now, tz)
    draw.text((pad, 30), "Usage", font=font(40, True), fill=INK)
    draw.text((pad + draw.textlength("Usage", font=font(40, True)) + 16, 46),
              f"{clock(moment)}, {moment.strftime('%a %b %d').replace(' 0', ' ')}", font=font(24), fill=MUTED)
    y = 110
    for row, block in zip(rows, heights):
        draw.rounded_rectangle((pad - 12, y, width - pad + 12, y + block), radius=18, fill="#f6f8fa", outline=TRACK, width=2)
        draw.text((pad + 8, y + 16), fit(title(row), 30, width - 2 * pad - 20, True), font=font(30, True), fill=INK)
        sub = subtitle(row)
        if sub:
            draw.text((pad + 8, y + 54), fit(sub, 20, width - 2 * pad - 20), font=font(20), fill=MUTED)
        ty = y + (86 if sub else 60)
        if row["state"] != "read":
            draw.text((pad + 8, ty + 4), fit(row["reason"], 22, width - 2 * pad - 20), font=font(22), fill=FAINT)
        else:
            for w in row["windows"]:
                draw.text((pad + 8, ty), fit(w["name"], 22, 300, True), font=font(22, True), fill=INK)
                bar_left, bar_right = pad + 330, width - pad - 130
                draw.rounded_rectangle((bar_left, ty + 6, bar_right, ty + 26), radius=10, fill=TRACK)
                if w["percent"] is None:
                    draw.text((bar_right + 18, ty), "—", font=font(24, True), fill=FAINT)
                    draw.text((pad + 8, ty + 30), w.get("note") or "not stated", font=font(18), fill=FAINT)
                else:
                    share = max(0.0, min(1.0, w["percent"] / 100.0))
                    if share > 0:
                        draw.rounded_rectangle((bar_left, ty + 6, max(bar_left + 24, bar_left + (bar_right - bar_left) * share), ty + 26),
                                               radius=10, fill=colour(w["percent"]))
                    draw.text((bar_right + 18, ty - 2), f"{w['percent']:g}%", font=font(26, True), fill=colour(w["percent"]))
                    when = resets(w["resets_at"], now, tz)
                    if when:
                        draw.text((pad + 8, ty + 30), when, font=font(18), fill=MUTED)
                ty += 62
            if row.get("notice"):
                draw.text((pad + 8, ty), fit(row["notice"], 18, width - 2 * pad - 20), font=font(18), fill=MUTED)
        y += block + 18
    draw.text((pad, height - 40), "green under 60% · orange under 85% · red 85% and over", font=font(16), fill=FAINT)
    out_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    file = out_dir / f"usage-{time.strftime('%Y%m%dT%H%M%S', time.gmtime(now))}-{os.getpid()}.png"
    image.save(file)
    for old in sorted(out_dir.glob("usage-*.png"))[:-KEEP_IMAGES]:
        try:
            old.unlink()
        except OSError:
            pass
    return file


def main(argv=None):
    import argparse

    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description="Usage and resets of each signed-in Claude and Codex account.")
    parser.add_argument("--accounts", default=str(DEFAULT_ACCOUNTS), help="the declaration (default %(default)s)")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="where the picture is written (default %(default)s)")
    parser.add_argument("--json", action="store_true", help="print the readings as JSON instead of a picture")
    parser.add_argument("--sign-in", metavar="HOST", help="sign the accounts in on HOST (local for this machine)")
    parser.add_argument("--again", action="store_true", help="with --sign-in: sign in accounts already signed in too")
    parser.add_argument("--add", action="append", default=[], metavar="PROVIDER:LABEL:EMAIL",
                        help="with --sign-in: declare an account first (repeatable)")
    parser.add_argument("extra", nargs="*", help=argparse.SUPPRESS)  # a chat command appends its words
    args = parser.parse_args(argv)
    if args.sign_in:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import usage_signin
        given = args.accounts if args.accounts != str(DEFAULT_ACCOUNTS) else None
        return usage_signin.run(args.sign_in, again=args.again, adds=args.add, accounts=given)
    accounts, timezone = declared(expand(args.accounts))
    tz = zone(timezone or os.environ.get("DEVDROID_USAGE_TZ"))
    now = time.time()
    rows = read_all(accounts)
    if args.json:
        print(json.dumps({"measured_at": now, "accounts": rows}, indent=1))
        return 0
    print(render(rows, now, tz, expand(args.out)))
    print(caption(rows, now, tz))
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Free per-account Claude and Codex usage. No model requests or normal CLI logins.

--json returns versioned data without loading Pillow. Each renderer implements
render(data, output_path). See the /text operations reference for the JSON contract.
Claude uses its CLI's undocumented OAuth usage/renewal endpoints; Codex uses
app-server account/read and account/rateLimits/read.
"""
from __future__ import annotations

import datetime as dt
import base64
import fcntl
import hashlib
import importlib.util
import json
import math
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
EXPIRED = "login expired; sign in for /usage"
GROUP_NAMES = {"session": "5-hour", "five_hour": "5-hour", "weekly": "weekly", "seven_day": "weekly"}
LEGACY_KEYS = {"five_hour": "5-hour", "seven_day": "weekly"}
AUTH_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN",
            "CLAUDE_CONFIG_DIR", "CODEX_HOME", "OPENAI_API_KEY", "CODEX_API_KEY")


class Unreadable(Exception):
    """An account that could not be read; the message is said in the image and the caption."""


# ------------------------------------------------------------------ small helpers

def expand(value):
    return Path(os.path.expandvars(os.path.expanduser(str(value))))


def account_environment(**values):
    """Ambient CLI credentials cannot select or replace a declared account's login."""
    env = {k: v for k, v in os.environ.items() if k not in AUTH_ENV}
    env.update(values)
    return env


def epoch(value):
    """Seconds since the epoch from a number (seconds or milliseconds) or an ISO 8601 string."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return number(value / 1000.0 if value > 1e11 else value)
    if isinstance(value, str):
        text = value.strip().replace("Z", "+00:00")
        numeric = number(text)
        if numeric is not None:
            return numeric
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
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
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
        if not isinstance(limit, dict) or "percent" not in limit:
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
    legacy = dict(LEGACY_KEYS)
    legacy.update({k: "weekly " + k[len("seven_day_"):].replace("_", " ").title()
                   for k in body if k.startswith("seven_day_")})
    for key, name in legacy.items():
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
    """Only identity/organization/plan leave auth status; local metadata supports older CLIs."""
    if claude:
        try:
            result = subprocess.run([claude, "auth", "status", "--json"], capture_output=True, text=True,
                                    timeout=30, env=account_environment(CLAUDE_CONFIG_DIR=str(directory)), stdin=subprocess.DEVNULL)
            status = json.loads(result.stdout)
            if result.returncode == 0 and isinstance(status, dict) and status.get("loggedIn"):
                return {"email": identity_text(status.get("email")), "orgId": identity_text(status.get("orgId")),
                        "orgName": identity_text(status.get("orgName")), "planTier": identity_text(status.get("planTier")),
                        "plan": identity_text(status.get("subscriptionType"))}
        except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
            pass
    try:
        account = json.loads((directory / ".claude.json").read_text()).get("oauthAccount") or {}
        return {"email": identity_text(account.get("emailAddress")), "orgId": identity_text(account.get("organizationUuid")),
                "orgName": identity_text(account.get("organizationName"))}
    except (OSError, ValueError, AttributeError):
        return {}


def identity_text(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def check_organization(account, profile):
    if account.get("orgId") and account["orgId"] != profile.get("orgId"):
        raise Unreadable("login organization changed or is unknown; sign in for /usage")


def usage_endpoint(token):
    headers = {"Authorization": f"Bearer {token}", "anthropic-beta": OAUTH_BETA,
               "Accept": "application/json", "User-Agent": "devdroid-usage"}
    try:
        return http("GET", f"{API_BASE}/api/oauth/usage", headers)
    finally:
        headers.clear()


def read_claude(account, claude_cli):
    directory = expand(account["login"])
    profile = login_profile(directory, claude_cli)
    check_organization(account, profile)
    oauth = fresh_login(directory, renewable=True)
    token = oauth["accessToken"]
    row = {"plan": profile.get("planTier") or oauth.get("rateLimitTier") or profile.get("plan") or oauth.get("subscriptionType")}
    oauth.clear()
    row.update(email=profile.get("email"), orgName=profile.get("orgName"))
    if not same_email(row.get("email"), account.get("email")):
        raise Unreadable("login email differs or is unknown; sign in for /usage")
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
        env = account_environment(CODEX_HOME=str(home))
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
            if not isinstance(block, dict) or "usedPercent" not in block:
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
    home = expand(account["home"])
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
        if not same_email(account_info.get("email"), account.get("email")):
            raise Unreadable("login email differs or is unknown; sign in for /usage")
        identity = codex_profile(home)
        check_organization(account, identity)
        windows, plan = parse_codex_limits(server.request("account/rateLimits/read", {}))
    finally:
        server.close()
    row = {"windows": windows, "email": account_info.get("email"),
           "plan": account_info.get("planType") or plan, "orgName": identity.get("orgName"), "source": "codex app-server"}
    if stamp(auth) != before:
        row["notice"] = "Codex renewed this sign-in in place while reading"
    return row


def codex_profile(home):
    """Only email and workspace identity leave the locally stored login; no network request."""
    try:
        tokens = json.loads((Path(home) / "auth.json").read_text()).get("tokens") or {}
        org_id = identity_text(tokens.get("account_id"))
        try:
            part = str(tokens.get("id_token") or "").split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        except (ValueError, IndexError, TypeError):
            claims = {}
        if not isinstance(claims, dict):
            claims = {}
        profile = claims.get("https://api.openai.com/profile") or {}
        auth = claims.get("https://api.openai.com/auth") or {}
        return {"email": identity_text(claims.get("email")) or identity_text(profile.get("email") if isinstance(profile, dict) else None),
                "orgId": org_id or identity_text(auth.get("chatgpt_account_id") if isinstance(auth, dict) else None), "orgName": None}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


# ------------------------------------------------------------------ the accounts

def declared(path):
    data = load_accounts(path)
    accounts = data["accounts"]
    return accounts, data.get("timezone")


def same_email(a, b):
    return isinstance(a, str) and isinstance(b, str) and bool(a.strip()) and a.strip().casefold() == b.strip().casefold()


def parse_account(value):
    provider, _, email = value.partition(":")
    provider, email = provider.strip().lower(), email.strip().casefold()
    if provider not in ("claude", "codex"):
        raise ValueError("provider must be claude or codex")
    slot = 1
    if email.rfind("#") > email.rfind("@"):
        email, _, suffix = email.rpartition("#")
        if not suffix.isascii() or not suffix.isdigit():
            raise ValueError("an account slot must be a positive integer: PROVIDER:EMAIL#2")
        slot = int(suffix)
    slot = account_slot({"slot": slot})
    if email.count("@") != 1 or not all(email.split("@")) or any(c.isspace() or ord(c) < 32 for c in email) or ":" in email:
        raise ValueError("an account needs PROVIDER:EMAIL")
    return {"provider": provider, "email": email, "slot": slot}


def account_slot(account):
    slot = account.get("slot", 1)
    if type(slot) is not int or slot < 1:
        raise ValueError("an account slot must be a positive integer")
    return slot


def account_key(account):
    return account["provider"], account["email"].strip().casefold(), account_slot(account)


def account_selector(account):
    provider, email, slot = account_key(account)
    return f"{provider}:{email}" + (f"#{slot}" if slot != 1 else "")


def select_accounts(accounts, selector=None):
    if selector is None:
        return accounts
    key = account_key(parse_account(selector))
    selected = [a for a in accounts if account_key(a) == key]
    if not selected:
        raise ValueError(f"no declared account matches {selector}")
    return selected


def load_accounts(path):
    if not path.exists():
        return {"version": 1, "accounts": []}
    try:
        data = json.loads(path.read_text())
        accounts = data["accounts"]
        if not isinstance(accounts, list):
            raise ValueError('needs an "accounts" list')
        seen, folders = set(), set()
        for account in accounts:
            key = parse_account(f"{account['provider']}:{account.get('email', '')}")
            if key["email"] != str(account.get("email", "")).strip().casefold():
                raise ValueError("store slot separately from email")
            key["slot"] = account_slot(account)
            identity = account_key(key)
            if identity in seen:
                raise ValueError("duplicate provider/email/slot; remove duplicate declarations")
            seen.add(identity)
            value = account.get("login" if key["provider"] == "claude" else "home")
            if not isinstance(value, str) or not value.strip():
                raise ValueError("every account needs its own login folder; remove and add it again")
            folder = expand(value).resolve()
            if folder in (HOME.resolve(), (HOME / ".claude").resolve(), (HOME / ".codex").resolve()) or expand(value).is_symlink():
                raise ValueError("every account needs a dedicated /usage login folder")
            if str(folder) in folders:
                raise ValueError("accounts must not share login folders")
            folders.add(str(folder))
            account.update(key)
            for field in ("orgId", "orgName"):
                if account.get(field) is not None and (not isinstance(account[field], str) or not account[field].strip()):
                    raise ValueError(f"{field} must be a nonempty string or null")
            account.pop("label", None)
        return data
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"{path}: invalid accounts.json ({error})") from None


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle, temporary = tempfile.mkstemp(prefix=".usage-", dir=path.parent)
    try:
        os.fchmod(handle, 0o600)
        with os.fdopen(handle, "w") as stream:
            json.dump(data, stream, indent=2, allow_nan=False)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)


def update_accounts(data, base, adds=(), removes=()):
    """Provider, email and slot identify an account; existing slot 1 folders stay in place."""
    parsed_adds = [parse_account(value) for value in adds]
    parsed_removes = [parse_account(value) for value in removes]
    accounts = list(data["accounts"])
    for account in parsed_adds:
        if any(account_key(a) == account_key(account) for a in accounts):
            continue
        digest = hashlib.sha256(account["email"].encode()).hexdigest()[:24]
        suffix = f"-{account['slot']}" if account["slot"] != 1 else ""
        account["login" if account["provider"] == "claude" else "home"] = f"{base}/logins/{account['provider']}-{digest}{suffix}"
        folder = expand(account.get("login") or account["home"]).resolve()
        if any(folder == expand(a.get("login") or a["home"]).resolve() for a in accounts):
            raise ValueError("generated login folder is already assigned to another slot")
        accounts.append(account)
    for account in parsed_removes:
        accounts = [a for a in accounts if account_key(a) != account_key(account)]
    data["accounts"] = accounts
    return data


def edit_accounts(path, adds=(), removes=()):
    """Removing forgets a declaration without deleting a login. Edits serialize with sign-in."""
    if not (adds or removes):
        return load_accounts(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(path.parent / ".sign-in.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError("another account edit or sign-in is running on this host") from None
        data = update_accounts(load_accounts(path), path.parent, adds, removes)
        save_json(path, data)
        return data


def read_account(account, claude_cli):
    row = {"provider": account["provider"], "email": account["email"], "slot": account_slot(account),
           "organization": account.get("orgName"), "plan": None, "reason": None, "limits": []}
    try:
        result = read_claude(account, claude_cli) if account["provider"] == "claude" else read_codex(account)
        row.update(plan=result.get("plan"), organization=result.get("orgName") or account.get("orgName"), limits=result["windows"])
        row["state"] = "read"
    except Unreadable as error:
        row.update(state="unreadable", reason=str(error))
    except Exception as error:  # noqa: BLE001 - one account's fault is that account's line
        row.update(state="unreadable", reason=f"reading failed ({type(error).__name__})")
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
            rows[index] = {"provider": accounts[index]["provider"], "email": accounts[index]["email"], "limits": [],
                           "slot": account_slot(accounts[index]), "organization": accounts[index].get("orgName"),
                           "state": "unreadable", "reason": "reading took too long; try again", "plan": None}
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
    return f"{provider_name(row)} · {row['email']}"


def subtitle(row):
    plan = row.get("plan")
    if isinstance(plan, str) and plan:
        words = [w for w in plan.replace("_", " ").split() if w.lower() not in ("default", "claude")]
        plan = " ".join(w.capitalize() if w.isalpha() else w for w in words)
    bits = [b for b in (plan, row.get("organization")) if b]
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
        body = ", ".join(window_words(w, now, tz) for w in row["limits"])
        lines.append(f"{head}: {body}" + (f" [{row['notice']}]" if row.get("notice") else ""))
    return "\n".join(lines)


# ------------------------------------------------------------------ renderer settings and dispatch


def settings(path, chat=None):
    data = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(data, dict):
        raise ValueError("settings.json must be an object")
    chosen = dict(data)
    chats = data.get("chats", {})
    if not isinstance(chats, dict) or any(not isinstance(value, dict) for value in chats.values()):
        raise ValueError("settings chats must map chat keys to objects")
    if chat:
        chosen.update(chats.get(chat, {}))
    if not isinstance(chosen.get("caption", False), bool):
        raise ValueError("caption setting must be true or false")
    if not isinstance(chosen.get("renderer", "grouped"), str) or not isinstance(chosen.get("host", "local"), str):
        raise ValueError("renderer and host settings must be strings")
    return chosen


def render(data, name, out_dir, renderer_dir=None):
    """Unknown names and renderer failures never silently fall back."""
    import re
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("renderer names use letters, digits, underscores and hyphens")
    plugin = (renderer_dir or HOME / ".devdroid/usage/renderers") / f"{name}.py"
    if name == "grouped":
        plugin = Path(__file__).resolve().parent / "usage_renderers/grouped.py"
    if not plugin.is_file():
        raise ValueError(f"renderer {name!r} is missing: {plugin}")
    spec = importlib.util.spec_from_file_location("usage_renderer", plugin)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as error:
        raise ValueError(f"renderer {name!r} could not load ({type(error).__name__})") from None
    if not callable(getattr(module, "render", None)):
        raise ValueError("a renderer must export render(data, output_path)")
    out_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle, temporary = tempfile.mkstemp(prefix="usage-", suffix=".png", dir=out_dir)
    os.close(handle)
    file = Path(temporary)
    try:
        module.render(data, file)
        with file.open("rb") as stream:
            if stream.read(8) != b"\x89PNG\r\n\x1a\n":
                raise ValueError("renderer must write a PNG image")
    except Exception as error:
        file.unlink(missing_ok=True)
        raise ValueError(f"renderer {name!r} failed ({type(error).__name__}): must write a PNG image") from None
    except BaseException:
        file.unlink(missing_ok=True)
        raise
    for old in sorted(out_dir.glob("usage-*.png"), key=lambda p: p.stat().st_mtime)[:-KEEP_IMAGES]:
        if old != file:
            old.unlink(missing_ok=True)
    return file


def reading(accounts, timezone=None):
    return {"version": 1, "measured_at": time.time(), "timezone": timezone,
            "accounts": read_all(accounts)}


def sign_in_host(chosen):
    """Default to the configured WhatsApp home; standalone use defaults to this host."""
    if chosen.get("host"):
        return chosen["host"]
    text_home = expand(os.environ.get("TEXT_HOME") or HOME / ".devdroid/text")
    account = os.environ.get("TEXT_ACCOUNT", "main")
    config_path = text_home / "config.json"
    config = json.loads(config_path.read_text()) if config_path.exists() else {}
    if account != "main" and (not isinstance(config, dict) or config.get("account", "main") != account):
        config_path = text_home / "accounts" / account / "config.json"
    if not config_path.exists():
        return "local"
    config = json.loads(config_path.read_text())
    home = config.get("homeHost") if isinstance(config, dict) else None
    if not isinstance(home, str) or not home.strip():
        raise ValueError("text config needs homeHost, or set the /usage host with --set-host HOST")
    return "local" if home == config.get("host") else home


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="Free per-account Claude and Codex usage.")
    parser.add_argument("--accounts", default=str(DEFAULT_ACCOUNTS))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--settings", default=str(HOME / ".devdroid/usage/settings.json"))
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--sign-in", nargs="?", const="", metavar="HOST")
    parser.add_argument("--again", action="store_true")
    parser.add_argument("--add", action="append", default=[], metavar="PROVIDER:EMAIL[#SLOT]")
    parser.add_argument("--remove", action="append", default=[], metavar="PROVIDER:EMAIL[#SLOT]")
    parser.add_argument("--account", metavar="PROVIDER:EMAIL[#SLOT]", help="select one declared slot for sign-in, listing or reading")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--renderer", help="renderer name for this invocation")
    parser.add_argument("--set-renderer", metavar="NAME", help="save the renderer choice")
    parser.add_argument("--caption", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--set-caption", choices=("on", "off"))
    parser.add_argument("--chat", help="chat key for renderer/caption settings")
    parser.add_argument("--set-host", metavar="HOST", help="save the /usage sign-in host")
    parser.add_argument("extra", nargs="*", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        path, config = expand(args.accounts), expand(args.settings)
        if args.set_renderer or args.set_caption or args.set_host:
            data = settings(config)
            target = data.setdefault("chats", {}).setdefault(args.chat, {}) if args.chat else data
            if args.set_renderer:
                import re
                if not re.fullmatch(r"[A-Za-z0-9_-]+", args.set_renderer):
                    raise ValueError("invalid renderer name")
                target["renderer"] = args.set_renderer
            if args.set_caption:
                target["caption"] = args.set_caption == "on"
            if args.set_host:
                data["host"] = args.set_host
            save_json(config, data)
            return 0
        chosen = settings(config, args.chat)
        if args.sign_in is not None:
            import usage_signin
            given = args.accounts if args.accounts != str(DEFAULT_ACCOUNTS) else None
            return usage_signin.run(args.sign_in or sign_in_host(chosen), again=args.again,
                                    adds=args.add, accounts=given, selector=args.account)
        if args.add or args.remove or args.list:
            data = edit_accounts(path, args.add, args.remove)
            data["accounts"] = select_accounts(data["accounts"], args.account)
            print(json.dumps(data, indent=2))
            return 0
        accounts, timezone = declared(path)
        accounts = select_accounts(accounts, args.account)
        if not accounts:
            raise ValueError("no accounts declared; ask the owner in chat for each provider's emails, then use --add PROVIDER:EMAIL on the /usage host")
        data = reading(accounts, timezone or os.environ.get("DEVDROID_USAGE_TZ"))
        if args.json:
            print(json.dumps(data, indent=2, allow_nan=False))
            return 0
        print(render(data, args.renderer or chosen.get("renderer", "grouped"), expand(args.out)))
        show_caption = args.caption if args.caption is not None else chosen.get("caption", False)
        if show_caption:
            print(caption(data["accounts"], data["measured_at"], zone(data["timezone"])))
        return 0
    except (ValueError, OSError, ImportError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

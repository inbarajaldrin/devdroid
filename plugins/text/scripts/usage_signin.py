#!/usr/bin/env python3
"""Sign in every account /usage reads, one after another, from whichever machine the owner is at.

    python3 usage.py --sign-in HOST [--again] [--add claude:LABEL:EMAIL ...]

HOST is the machine /usage runs on (`local` for this one). The logins are made and kept there; the
owner never switches terminals. Two halves talk in JSON lines over one ssh connection:

  here   `--sign-in HOST`: sends this file and usage.py to HOST's python3 (so both halves are the
         same version), shows each account's sign-in step as a pop-up on this screen (zenity on
         Linux, a dialog on macOS) and sends a Claude code back over the connection.
  there  `serve`: starts each login in a pty, reads the link (and Codex's device code) from its
         output, types a Claude code into the waiting login, checks whose login it made, and only
         then puts it in place.

Codex: `codex login --device-auth`; the pop-up shows the link and the code and closes when the login
finishes. Claude: `claude auth login`; the pop-up shows the link and takes the code the browser
gives. Each login is made in a fresh folder beside the account's own and kept only when its email is
the declared one (a device code approved in a browser signed in as someone else yields THAT account);
otherwise it is discarded and the account's previous login stays. A Claude login replaces the
account's folder in one rename; a Codex login replaces the home's auth.json in one rename. Each
account's folder holds one login used only by /usage on that machine, and none is ever copied.

No token, code or link is printed, logged or put in a command line here; the pop-ups show the link
and the Codex device code, and a Claude code travels only through the pop-up's output, the ssh
connection and the login's terminal.
"""
from __future__ import annotations

import base64
import fcntl
import json
import os
import queue
import re
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
from pathlib import Path

import usage

LINK_WAIT_S = 90
LOGIN_WAIT_S = 15 * 60
POPUP_WAIT_S = LOGIN_WAIT_S
# Environment that would sign the login in some other way, open a browser on the login's machine, or
# point it at another folder; the login gets none of it.
DROPPED_ENV = ("DISPLAY", "WAYLAND_DISPLAY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN",
               "CLAUDE_CONFIG_DIR", "CODEX_HOME", "OPENAI_API_KEY", "CODEX_API_KEY")


# ------------------------------------------------------------------ reading a login's terminal

ESCAPES = (re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"),      # OSC, including hyperlinks and titles
           re.compile(r"\x1b\[[0-9;?<>=]*[ -/]*[@-~]"),            # CSI
           re.compile(r"\x1b[()][A-Za-z0-9]"),                      # charset selects
           re.compile(r"\x1b[=>78NOMDEHc]"))
URL = re.compile(r"https://[^\s\"'<>\x00-\x1f\x7f]+")
DEVICE_CODE = re.compile(r"\b([A-Z0-9]{4,}-[A-Z0-9]{4,})\b")


def plain(raw):
    """A terminal transcript as the words on screen: a cursor step right reads as a space, every
    other escape is dropped, and carriage returns end lines."""
    text = re.sub(r"\x1b\[(\d*)C", lambda m: " " * max(1, int(m.group(1) or 1)), raw)
    for pattern in ESCAPES:
        text = pattern.sub("", text)
    return text.replace("\r\n", "\n").replace("\r", "\n")


def links(text):
    return [m.group(0).rstrip(".,;:)]}") for m in URL.finditer(text)]


def claude_link(text):
    """The authorize link `claude auth login` prints when no browser opens."""
    return next((link for link in links(text) if "/oauth/authorize" in link), None)


def codex_device(text):
    """(link, code) from `codex login --device-auth`: its link, and the one-time code after it."""
    match = URL.search(text)
    if not match:
        return None
    code = DEVICE_CODE.search(text, match.end())
    return (links(text)[0], code.group(1)) if code else None


# ------------------------------------------------------------------ whose login it is

def same_email(a, b):
    return isinstance(a, str) and isinstance(b, str) and a.strip().lower() == b.strip().lower() != ""


def claude_email(folder):
    """The account a Claude Code config folder is signed in to, as its .claude.json states it."""
    try:
        account = json.loads((Path(folder) / ".claude.json").read_text()).get("oauthAccount") or {}
        return account.get("emailAddress") if isinstance(account, dict) else None
    except (OSError, ValueError, AttributeError):
        return None


def claude_org(folder):
    """The organization a Claude Code login belongs to (id, name): one email can hold several, like a
    personal and a team plan under the same address."""
    try:
        account = json.loads((Path(folder) / ".claude.json").read_text()).get("oauthAccount") or {}
        return (account.get("organizationUuid"), account.get("organizationName")) if isinstance(account, dict) else (None, None)
    except (OSError, ValueError, AttributeError):
        return (None, None)


def codex_org(home):
    """The ChatGPT account (workspace) a Codex login belongs to, from its saved account id."""
    try:
        tokens = json.loads((Path(home) / "auth.json").read_text()).get("tokens") or {}
        org = tokens.get("account_id")
        tokens.clear()
        return (org, None) if isinstance(org, str) and org else (None, None)
    except (OSError, ValueError, AttributeError):
        return (None, None)


def same_organization(provider, new, siblings):
    """(the new login's organization name, the label of a sibling account already in that organization)."""
    org_of = claude_org if provider == "claude" else codex_org
    org, name = org_of(new)
    for other in siblings:
        if org and org_of(folder_of(other))[0] == org:
            return name, other["label"]
    return name, None


def codex_email(home):
    """The account a Codex auth.json is signed in to: its id_token's email claim, decoded here and
    nowhere else. Nothing but the email leaves this function."""
    try:
        tokens = json.loads((Path(home) / "auth.json").read_text()).get("tokens") or {}
        part = str(tokens.get("id_token") or "").split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (OSError, ValueError, AttributeError, IndexError, TypeError):
        return None
    profile = claims.get("https://api.openai.com/profile") if isinstance(claims, dict) else None
    email = claims.get("email") or (profile.get("email") if isinstance(profile, dict) else None)
    claims.clear()
    return email if isinstance(email, str) else None


def folder_of(account):
    value = account.get("login") if account["provider"] == "claude" else account.get("home")
    return usage.expand(value) if isinstance(value, str) and value.strip() else None


def refusal(account):
    """Why this run may not sign an account in, or None."""
    folder = folder_of(account)
    if folder is None:
        return "has no folder of its own in accounts.json"
    if folder in (usage.HOME / ".claude", usage.HOME / ".codex", usage.HOME):
        return f"{folder} is this machine's own login, not one only /usage uses; sign in there yourself"
    if folder.is_symlink():
        return f"{folder} is a link; /usage keeps each login in a real folder"
    if not account.get("email"):
        return "has no email in accounts.json"
    return None


# ------------------------------------------------------------------ the declaration

def load(path):
    if not path.exists():
        return {"version": 1, "accounts": []}
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or not isinstance(data.get("accounts"), list):
        raise SystemExit(f"ERROR: {path} needs an \"accounts\" list")
    return data


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle, temporary = tempfile.mkstemp(prefix=".accounts.", dir=path.parent)
    try:
        os.fchmod(handle, 0o600)
        with os.fdopen(handle, "w") as stream:
            json.dump(data, stream, indent=1)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)


def upsert(data, entries, base):
    """Add accounts, or set the email of ones already declared. A new account gets its own folder
    under `base`, named after its provider and label."""
    taken = {str(folder_of(a)) for a in data["accounts"] if folder_of(a)}
    for entry in entries:
        provider = str(entry.get("provider") or "").strip().lower()
        label = " ".join(str(entry.get("label") or "").split())[:60]
        email = str(entry.get("email") or "").strip()
        if provider not in ("claude", "codex") or not label or "@" not in email or any(c.isspace() for c in email):
            raise ValueError(f"an account needs claude or codex, a label and an email (got {provider or '?'} · {label or '?'})")
        found = next((a for a in data["accounts"] if a.get("provider") == provider
                      and str(a.get("label", "")).lower() == label.lower()), None)
        if found:
            found["email"] = email
            continue
        slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-") or "account"
        name, n = f"{provider}-{slug}", 1
        while str(usage.expand(f"{base}/{name}")) in taken:
            n += 1
            name = f"{provider}-{slug}-{n}"
        taken.add(str(usage.expand(f"{base}/{name}")))
        data["accounts"].append({"provider": provider, "label": label, "email": email,
                                 ("login" if provider == "claude" else "home"): f"{base}/{name}"})


# ------------------------------------------------------------------ putting a login in place

def exchange(a, b):
    """Swap two paths in one step (Linux renameat2 RENAME_EXCHANGE); False where that is unavailable."""
    if not sys.platform.startswith("linux"):
        return False
    try:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        renameat2 = libc.renameat2
    except (OSError, AttributeError):
        return False
    return renameat2(-100, os.fsencode(str(a)), -100, os.fsencode(str(b)), 2) == 0


def swap_folder(new, folder, use_exchange=True):
    """Put the login made in `new` at `folder`. The previous login stays until the new one is in
    place and is removed only then. A reading renewing the old login finishes first."""
    if not folder.exists():
        os.rename(new, folder)
        return
    with open(folder / ".usage-renew.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if use_exchange and exchange(new, folder):
            shutil.rmtree(new, ignore_errors=True)  # now the previous login
            return
        aside = folder.with_name(f".{folder.name}.previous-{os.getpid()}")
        os.rename(folder, aside)
        try:
            os.rename(new, folder)
        except OSError:
            os.rename(aside, folder)
            raise
    shutil.rmtree(aside, ignore_errors=True)


def swap_codex(new_home, home):
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.replace(new_home / "auth.json", home / "auth.json")


# ------------------------------------------------------------------ a login in a terminal

class Terminal:
    """One login command in its own pty, wide enough that a link is never wrapped. Its output is
    kept only in memory and only while it runs."""

    def __init__(self, argv, env, cwd):
        master, slave = os.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 1000, 0, 0))
        try:
            self.process = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, env=env, cwd=cwd,
                                            start_new_session=True, close_fds=True)
        finally:
            os.close(slave)
        self.master = master
        self.raw = bytearray()
        self.changed = threading.Condition()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        while True:
            try:
                data = os.read(self.master, 4096)
            except OSError:
                data = b""
            with self.changed:
                if not data:
                    self.process.poll()
                    self.changed.notify_all()
                    return
                self.raw += data
                self.changed.notify_all()

    def text(self):
        with self.changed:
            return plain(self.raw.decode("utf-8", "replace"))

    def wait_for(self, find, timeout):
        deadline = time.monotonic() + timeout
        with self.changed:
            while True:
                found = find(plain(self.raw.decode("utf-8", "replace")))
                if found or self.process.poll() is not None:
                    return found
                left = deadline - time.monotonic()
                if left <= 0:
                    return None
                self.changed.wait(min(left, 0.5))

    def type(self, text):
        os.write(self.master, text.encode())

    def stop(self):
        if self.process.poll() is None:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(self.process.pid, sig)
                except OSError:
                    pass
                try:
                    self.process.wait(timeout=3)
                    break
                except subprocess.TimeoutExpired:
                    continue

    def close(self):
        self.stop()
        try:
            os.close(self.master)
        except OSError:
            pass
        with self.changed:
            self.raw[:] = b"\0" * len(self.raw)
            self.raw.clear()


def claude_binary():
    return shutil.which("claude") or next((str(p) for p in (usage.HOME / ".local/bin/claude", Path("/opt/homebrew/bin/claude"),
                                                             Path("/usr/local/bin/claude")) if p.is_file()), None)


def login_env(provider, folder):
    env = {k: v for k, v in os.environ.items() if k not in DROPPED_ENV}
    env["BROWSER"] = "false"  # no browser on the login's machine: the link goes to the owner's screen
    env["CLAUDE_CONFIG_DIR" if provider == "claude" else "CODEX_HOME"] = str(folder)
    return env


def sign_in(account, inbox, emit, siblings=()):
    """One account's login, start to finish. Returns the `done` event (ok, account or reason)."""
    provider, label, email = account["provider"], account["label"], account["email"]
    folder = folder_of(account)
    binary = claude_binary() if provider == "claude" else usage.codex_binary(account)
    if not binary:
        return {"ok": False, "reason": f"{'Claude Code' if provider == 'claude' else 'Codex'} is not installed on this machine"}
    folder.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    new = Path(tempfile.mkdtemp(prefix=f".{folder.name}.signin-", dir=folder.parent))
    terminal = None
    try:
        if provider == "claude":
            argv = [binary, "auth", "login", "--claudeai", "--email", email]
        else:
            argv = [binary, "login", "--device-auth", "-c", 'cli_auth_credentials_store="file"']
        terminal = Terminal(argv, login_env(provider, new), str(new))
        if provider == "claude":
            link = terminal.wait_for(claude_link, LINK_WAIT_S)
            if not link:
                return {"ok": False, "reason": "Claude Code printed no sign-in link"}
            terminal.wait_for(lambda t: "paste code" in t.lower(), 3)
            emit({"event": "prompt", "provider": provider, "label": label, "link": link,
                  "account": usage.mask_email(email)})
        else:
            device = terminal.wait_for(codex_device, LINK_WAIT_S)
            if not device:
                return {"ok": False, "reason": "Codex printed no sign-in link and code"}
            emit({"event": "prompt", "provider": provider, "label": label, "link": device[0], "code": device[1],
                  "account": usage.mask_email(email)})
        typed, deadline = False, time.monotonic() + LOGIN_WAIT_S
        while terminal.process.poll() is None:
            if time.monotonic() > deadline:
                terminal.stop()
                return {"ok": False, "reason": "the sign-in was not finished in time; the previous login is kept"}
            try:
                message = inbox.get(timeout=0.2)
            except queue.Empty:
                continue
            if message is None or message.get("op") == "cancel":
                terminal.stop()
                return {"ok": False, "cancelled": True, "reason": "cancelled; the previous login is kept"}
            if message.get("op") == "code" and provider == "claude":
                code = str(message.get("code") or "").strip()
                message.clear()
                if not code or len(code) > 1024 or any(ord(c) < 32 or c.isspace() for c in code):
                    emit({"event": "retry", "reason": "that is not a sign-in code"})
                    continue
                terminal.type(code)
                time.sleep(0.3)
                terminal.type("\r")
                typed = True
                del code
        terminal.process.wait()
        if terminal.process.returncode != 0:
            why = "Claude Code did not accept the code" if typed else "the sign-in did not finish"
            return {"ok": False, "reason": f"{why}; the previous login is kept"}
        if provider == "claude":
            if not (new / ".credentials.json").is_file():
                return {"ok": False, "reason": "Claude Code kept this sign-in outside its folder; nothing changed"}
            got = claude_email(new)
        else:
            if not (new / "auth.json").is_file():
                return {"ok": False, "reason": "Codex wrote no auth.json; nothing changed"}
            got = codex_email(new)
        if not got:
            return {"ok": False, "reason": "the new login names no account, so it was discarded; the previous login is kept"}
        if not same_email(got, email):
            return {"ok": False, "reason": f"that signed in {usage.mask_email(got)}, not {usage.mask_email(email)}, "
                                           "so it was discarded; the previous login is kept"}
        # Two accounts may share an email (a personal and a team plan); a login landing in the same
        # organization as its sibling means the wrong one was picked in the browser.
        org_name, twin = same_organization(provider, new, siblings)
        if twin:
            return {"ok": False, "reason": f"that signed in to the same organization as '{twin}', so it was discarded; "
                                           "sign in again and choose the other organization"}
        if provider == "claude":
            swap_folder(new, folder)
        else:
            swap_codex(new, folder)
        return {"ok": True, "account": usage.mask_email(got) + (f" · {org_name}" if org_name else "")}
    finally:
        if terminal:
            terminal.close()
        if new.exists():
            shutil.rmtree(new, ignore_errors=True)


# ------------------------------------------------------------------ there: the machine /usage runs on

def describe(data):
    """Each declared account and whether it needs a sign-in. Signed in means the folder's login is
    the declared account's and a free /usage reading of it works."""
    accounts = data["accounts"]
    try:
        usage_shaped = [dict(a) for a in accounts]
        rows = usage.read_all(usage_shaped) if accounts else []
    except Exception:  # noqa: BLE001 - a failed reading only means "sign in"
        rows = [{"state": "unreadable"}] * len(accounts)
    out = []
    for index, (account, row) in enumerate(zip(accounts, rows)):
        why = refusal(account)
        item = {"index": index, "provider": account.get("provider"), "label": account.get("label"),
                "account": usage.mask_email(account.get("email")), "has_email": bool(account.get("email"))}
        if why and account.get("email"):
            item.update(state="refused", reason=why)
        else:
            folder = folder_of(account)
            got = (claude_email(folder) if account.get("provider") == "claude" else codex_email(folder)) if folder else None
            ready = row.get("state") == "read" and same_email(got, account.get("email"))
            item.update(state="ready" if ready else "sign-in")
        out.append(item)
    return out


def serve(argv=None):
    import argparse

    parser = argparse.ArgumentParser(prog="usage_signin serve")
    parser.add_argument("--accounts", default=str(usage.DEFAULT_ACCOUNTS))
    args = parser.parse_args([a for a in (argv or []) if a != "serve"])
    path = usage.expand(args.accounts)
    base = "~/.devdroid/usage" if path == usage.DEFAULT_ACCOUNTS else str(path.parent)
    lock_path = path.parent / ".sign-in.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = open(lock_path, "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print(json.dumps({"event": "error", "reason": "another sign-in for /usage is running on this machine"}), flush=True)
        return 1
    write = threading.Lock()

    def emit(event):
        with write:
            sys.stdout.write(json.dumps(event) + "\n")
            sys.stdout.flush()

    inbox = queue.Queue()

    def pump():
        for line in sys.stdin:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict):
                inbox.put(message)
        inbox.put(None)

    threading.Thread(target=pump, daemon=True).start()
    data = load(path)
    emit({"event": "accounts", "file": str(path), "accounts": describe(data)})
    while True:
        message = inbox.get()
        if message is None or message.get("op") == "bye":
            return 0
        op = message.get("op")
        if op == "declare":
            try:
                upsert(data, message.get("accounts") or [], base)
                save(path, data)
            except (ValueError, OSError) as error:
                emit({"event": "error", "reason": str(error)})
            emit({"event": "accounts", "file": str(path), "accounts": describe(data)})
        elif op == "login":
            index = message.get("index")
            account = data["accounts"][index] if isinstance(index, int) and 0 <= index < len(data["accounts"]) else None
            if account is None or refusal(account):
                emit({"event": "done", "index": index, "ok": False, "reason": refusal(account) if account else "no such account"})
                continue
            try:
                siblings = [a for i, a in enumerate(data["accounts"]) if i != index and a.get("provider") == account.get("provider")
                            and same_email(a.get("email"), account.get("email"))]
                result = sign_in(account, inbox, emit, siblings)
            except Exception as error:  # noqa: BLE001 - one account's fault is that account's line
                result = {"ok": False, "reason": f"the sign-in failed ({type(error).__name__}); the previous login is kept"}
            emit(dict(result, event="done", index=index))
        elif op == "read":
            rows = usage.read_all(data["accounts"] or usage.declared(path)[0])
            emit({"event": "reading", "caption": usage.caption(rows, time.time(), usage.zone(data.get("timezone")))})


# ------------------------------------------------------------------ here: the owner's screen

MAC_ENTRY = """on run argv
  set answer to display dialog (item 2 of argv) with title (item 1 of argv) default answer (item 3 of argv) buttons {(item 4 of argv), (item 5 of argv)} giving up after (item 6 of argv as integer)
  if gave up of answer then return "timeout"
  return (button returned of answer) & linefeed & (text returned of answer)
end run"""
MAC_BUTTONS = """on run argv
  set answer to display dialog (item 2 of argv) with title (item 1 of argv) buttons (items 3 thru -1 of argv) giving up after 600
  if gave up of answer then return "timeout"
  return button returned of answer
end run"""


class Screen:
    """Pop-ups on the screen the owner is at. Each pop-up is its own process; the link and the Codex
    code are shown in it, and a Claude code comes back only on its output."""

    def __init__(self, platform=sys.platform, env=None):
        self.platform = platform
        self.env = dict(os.environ if env is None else env)
        if platform == "darwin":
            if not shutil.which("osascript", path=self.env.get("PATH")):
                raise SystemExit("ERROR: osascript is missing, so no pop-up can be shown here")
            return
        if not (self.env.get("DISPLAY") or self.env.get("WAYLAND_DISPLAY")):
            if Path("/tmp/.X11-unix/X0").exists():
                self.env["DISPLAY"] = ":0"
            else:
                raise SystemExit("ERROR: this machine has no screen for the sign-in pop-ups; run this from the machine you are at")
        if not shutil.which("zenity", path=self.env.get("PATH")):
            raise SystemExit("ERROR: the sign-in pop-ups need zenity on this machine (sudo apt install zenity)")

    def _start(self, argv):
        return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                env=self.env, text=True, start_new_session=True)

    def _entry(self, title, text, value, cancel, ok):
        if self.platform == "darwin":
            popup = self._start(["osascript", "-e", MAC_ENTRY, title, text, value, cancel, ok, str(POPUP_WAIT_S)])
            popup.ok_label = ok  # the button that means "use what's typed"; any other button cancels
            return popup
        return self._start(["zenity", "--entry", "--title", title, "--text", text, "--entry-text", value,
                            "--ok-label", ok, "--cancel-label", cancel, "--width", "640",
                            "--timeout", str(POPUP_WAIT_S)])

    def device(self, title, account, link, code):
        text = (f"{title}: open the link below and enter the code {code}\n"
                f"Sign in there as {account}. This window closes by itself when the sign-in is done.")
        return self._entry(title, text, link, "Cancel", "Hide")

    def code(self, title, account, link):
        text = (f"{title}: open the link below (it is selected, to copy), sign in as {account} and approve,\n"
                "then paste the code it shows here, in place of the link.")
        return self._entry(title, text, link, "Cancel", "Sign in")

    def outcome(self, popup):
        """What the owner did: ("cancel",), ("hide",) or ("text", words)."""
        out = popup.stdout.read() if popup.stdout else ""
        popup.wait()
        if self.platform == "darwin":
            button, _, words = out.partition("\n")
            button = button.strip()
            if button == "Hide":
                return ("hide",)
            if button and button == getattr(popup, "ok_label", None):
                return ("text", words.strip())
            return ("cancel",)
        if popup.returncode == 0:
            return ("text", out.strip())
        return ("cancel",)

    @staticmethod
    def close(popup):
        if popup and popup.poll() is None:
            try:
                os.killpg(popup.pid, signal.SIGTERM)
            except OSError:
                pass
            try:
                popup.wait(timeout=3)
            except subprocess.TimeoutExpired:
                popup.kill()

    def ask(self, title, text, value=""):
        popup = self._entry(title, text, value, "Back", "Next")
        kind = self.outcome(popup)
        return kind[1] if kind[0] == "text" and kind[1] else None

    def account(self, count=0):
        """One more account to add; None when the owner is done. Back on a later question returns to the
        first one instead of ending, so no single button throws the run away."""
        title = "Accounts for /usage"
        if self.platform == "darwin":
            while True:
                popup = self._start(["osascript", "-e", MAC_BUTTONS, title,
                                     f"Add an account for /usage to read ({count} added so far), or Done when all are added.", "Done", "Codex", "Claude"])
                provider = (popup.communicate()[0] or "").strip().lower()
                if provider == "timeout":
                    self.info(title, "This box waited 10 minutes with no answer, so adding accounts stopped. Ask again whenever you're ready.")
                    return None
                if provider not in ("claude", "codex"):
                    return None
                label = self.ask(title, f"A short name for this {provider.capitalize()} account. Two accounts on one email need different names.",
                                 f"{provider}-{count + 1}")
                if not label:
                    continue
                email = self.ask(title, f"The email {provider.capitalize()} · {label} signs in with")
                if email:
                    return {"provider": provider, "label": label, "email": email}
        popup = self._start(["zenity", "--forms", "--title", title,
                             "--text", "Add an account for /usage to read: its service, a short label and its email.\nDone when all are added.",
                             "--add-combo", "Service", "--combo-values", "Claude|Codex", "--add-entry", "Label",
                             "--add-entry", "Email", "--separator", "\t", "--ok-label", "Add", "--cancel-label", "Done"])
        out = popup.communicate()[0] or ""
        if popup.returncode != 0:
            return None
        fields = out.rstrip("\n").split("\t")
        if len(fields) != 3:
            return None
        return {"provider": fields[0].strip().lower(), "label": fields[1].strip(), "email": fields[2].strip()}

    def info(self, title, text):
        if self.platform == "darwin":
            self._start(["osascript", "-e", MAC_BUTTONS, title, text, "OK"])
        else:
            self._start(["zenity", "--info", "--title", title, "--text", text, "--no-wrap", "--no-markup"])


BOOT = ("import sys,json,types\n"
        "b=json.loads(sys.stdin.readline())\n"
        "for n in ('usage','usage_signin'):\n"
        " m=types.ModuleType(n);m.__file__=n+'.py';sys.modules[n]=m;exec(compile(b[n],n+'.py','exec'),m.__dict__)\n"
        "sys.exit(sys.modules['usage_signin'].serve(sys.argv[1:]))\n")


def remote_command(host, accounts=None):
    extra = ["--accounts", accounts] if accounts else []
    if host in (None, "", "local"):
        return [sys.executable, "-c", BOOT, "serve", *extra]
    words = " ".join(shlex.quote(w) for w in ["python3", "-c", BOOT, "serve", *extra])
    return ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=30", host, words]


def parse_add(value):
    provider, _, rest = value.partition(":")
    label, _, email = rest.rpartition(":")
    return {"provider": provider.strip().lower(), "label": label.strip(), "email": email.strip()}


def run(host, again=False, adds=(), accounts=None, screen=None, say=lambda line: print(line, flush=True)):
    """The owner's half. Returns the process exit status."""
    screen = screen or Screen()
    here = Path(__file__).resolve().parent
    bundle = {"usage": (here / "usage.py").read_text(), "usage_signin": (here / "usage_signin.py").read_text()}
    remote = subprocess.Popen(remote_command(host, accounts), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True, bufsize=1)
    inbox = queue.Queue()

    def pump():
        for line in remote.stdout:
            try:
                inbox.put(("remote", json.loads(line)))
            except ValueError:
                continue
        inbox.put(("remote", None))

    threading.Thread(target=pump, daemon=True).start()

    def send(message):
        remote.stdin.write(json.dumps(message) + "\n")
        remote.stdin.flush()

    def expect(*names):
        while True:
            source, event = inbox.get()
            if source != "remote":
                continue
            if event is None:
                raise SystemExit(f"ERROR: the connection to {host or 'this machine'} closed")
            if event.get("event") == "error":
                say(f"{host or 'here'}: {event.get('reason')}")
                if "running" in str(event.get("reason")):
                    raise SystemExit(1)
                continue
            if event.get("event") in names:
                return event

    def name(item):
        return f"{'Claude' if item['provider'] == 'claude' else 'Codex'} · {item['label']}"

    try:
        send(bundle)
        listed = expect("accounts")
        if adds:
            send({"op": "declare", "accounts": [parse_add(a) for a in adds]})
            listed = expect("accounts")
        if not listed["accounts"]:
            say(f"No accounts are declared in {listed['file']}; asking for them on your screen.")
            added = []
            while True:
                entry = screen.account(len(added))
                if not entry:
                    break
                added.append(entry)
            if not added:
                say("No account was added; nothing to sign in.")
                screen.info("Accounts for /usage", "No account was added, so nothing was signed in. Ask again whenever you're ready.")
                return 1
            send({"op": "declare", "accounts": added})
            listed = expect("accounts")
        missing = [a for a in listed["accounts"] if not a["has_email"]]
        if missing:
            found = []
            for item in missing:
                email = screen.ask(f"{name(item)}", f"The email {name(item)} signs in with (its login is checked against it)")
                if email:
                    found.append({"provider": item["provider"], "label": item["label"], "email": email})
            if found:
                send({"op": "declare", "accounts": found})
                listed = expect("accounts")
        results = []
        for item in listed["accounts"]:
            if item["state"] == "refused" or not item["has_email"]:
                results.append((item, False, item.get("reason") or "has no email in accounts.json"))
                say(f"{name(item)}: skipped — {results[-1][2]}")
                continue
            if item["state"] == "ready" and not again:
                results.append((item, True, f"already signed in ({item['account']})"))
                say(f"{name(item)}: already signed in")
                continue
            say(f"{name(item)}: starting its sign-in")
            send({"op": "login", "index": item["index"]})
            popup, done, prompt, retries = None, None, None, 0

            def watch(p):
                inbox.put(("popup", (p, screen.outcome(p))))

            try:
                while done is None:
                    source, event = inbox.get()
                    if source == "popup":
                        shown, what = event
                        if shown is not popup:
                            continue
                        popup = None
                        if what[0] == "cancel":
                            send({"op": "cancel"})
                        elif what[0] == "text" and item["provider"] == "claude":
                            if not what[1] or what[1].startswith("http"):
                                popup = screen.code(name(item), item["account"], prompt["link"])
                                threading.Thread(target=watch, args=(popup,), daemon=True).start()
                            else:
                                send({"op": "code", "code": what[1]})
                                say(f"{name(item)}: code sent, finishing the sign-in")
                        continue
                    if event is None:
                        raise SystemExit(f"ERROR: the connection to {host or 'this machine'} closed")
                    kind = event.get("event")
                    if kind == "prompt":
                        prompt = event
                        say(f"{name(item)}: waiting for you on the pop-up")
                        popup = (screen.code(name(item), item["account"], event["link"]) if item["provider"] == "claude"
                                 else screen.device(name(item), item["account"], event["link"], event["code"]))
                        threading.Thread(target=watch, args=(popup,), daemon=True).start()
                    elif kind == "retry":
                        retries += 1
                        say(f"{name(item)}: {event.get('reason')}")
                        if retries >= 3:
                            send({"op": "cancel"})
                            continue
                        popup = screen.code(name(item), item["account"], prompt["link"])
                        threading.Thread(target=watch, args=(popup,), daemon=True).start()
                    elif kind == "done":
                        done = event
            finally:
                Screen.close(popup)
            if done.get("ok"):
                results.append((item, True, f"signed in ({done.get('account')})"))
            else:
                results.append((item, False, done.get("reason") or "not signed in"))
            say(f"{name(item)}: {results[-1][2]}")
        send({"op": "read"})
        reading = expect("reading")["caption"]
        ready = [name(i) for i, ok, _ in results if ok]
        lines = [f"{len(ready)} of {len(results)} accounts are ready for /usage."]
        lines += [f"{'ready' if ok else 'not ready'} — {name(i)}: {why}" for i, ok, why in results]
        summary = "\n".join(lines)
        say(summary)
        say(reading)
        screen.info("/usage accounts", summary + "\n\n" + reading)
        send({"op": "bye"})
        return 0 if len(ready) == len(results) else 2
    finally:
        try:
            remote.stdin.close()
        except OSError:
            pass
        try:
            remote.wait(timeout=10)
        except subprocess.TimeoutExpired:
            remote.kill()

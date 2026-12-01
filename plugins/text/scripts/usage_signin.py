#!/usr/bin/env python3
"""Sign in every account /usage reads, one after another, from whichever machine the owner is at.

    python3 usage.py --sign-in HOST [--again] [--add claude:EMAIL ...]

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
account's folder holds one login used only by /usage on that machine, never carried between machines.

Tokens and returned codes are never printed or logged. Native macOS alert data travels on
stdin; zenity receives its display text as arguments. A returned Claude code travels only
through the pop-up's output, the ssh connection and the login's terminal.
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
DROPPED_ENV = ("DISPLAY", "WAYLAND_DISPLAY")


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
    return usage.same_email(a, b)


def claude_email(folder):
    """The account a Claude Code config folder is signed in to, as its .claude.json states it."""
    try:
        account = json.loads((Path(folder) / ".claude.json").read_text()).get("oauthAccount") or {}
        return account.get("emailAddress") if isinstance(account, dict) else None
    except (OSError, ValueError, AttributeError):
        return None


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
    return usage.load_accounts(path)


def save(path, data):
    usage.save_json(path, data)


def upsert(data, entries, base):
    usage.update_accounts(data, base, adds=[f"{e.get('provider', '')}:{e.get('email', '')}" for e in entries])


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
    env = {k: v for k, v in usage.account_environment().items() if k not in DROPPED_ENV}
    env["BROWSER"] = "false"  # no browser on the login's machine: the link goes to the owner's screen
    env["CLAUDE_CONFIG_DIR" if provider == "claude" else "CODEX_HOME"] = str(folder)
    return env


def discard_claude_keychain(folder):
    """Delete only the temporary config folder's keychain entry, never a normal CLI login."""
    if sys.platform == "darwin" and shutil.which("security"):
        result = subprocess.run(["security", "delete-generic-password", "-s", usage.keychain_service(folder)],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        if result.returncode not in (0, 44):
            raise usage.Unreadable("could not remove the temporary keychain sign-in")


def login_refusal(output):
    """Claude Code's own one-line reason for a refused login, without links or anything typed."""
    plain = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", output or "")
    found = re.findall(r"Couldn't log in:\s*([^\r\n]{1,300})", plain)
    if not found:
        return None
    return re.sub(r"https?://\S+", "the link", found[-1]).strip() or None


def sign_in(account, inbox, emit):
    """One account's login, start to finish. Returns the `done` event (ok, account or reason)."""
    provider, email = account["provider"], account["email"]
    folder = folder_of(account)
    binary = claude_binary() if provider == "claude" else usage.codex_binary(account)
    if not binary:
        return {"ok": False, "reason": f"{'Claude Code' if provider == 'claude' else 'Codex'} is not installed on this machine"}
    folder.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    new = Path(tempfile.mkdtemp(prefix=f".{folder.name}.signin-", dir=folder.parent))
    terminal = None
    keychain_login = None
    keychain_discarded = False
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
            emit({"event": "prompt", "provider": provider, "link": link,
                  "account": email})
        else:
            device = terminal.wait_for(codex_device, LINK_WAIT_S)
            if not device:
                return {"ok": False, "reason": "Codex printed no sign-in link and code"}
            emit({"event": "prompt", "provider": provider, "link": device[0], "code": device[1],
                  "account": email})
        typed, deadline = False, time.monotonic() + LOGIN_WAIT_S
        while terminal.process.poll() is None:
            if time.monotonic() > deadline:
                terminal.stop()
                return {"ok": False, "reason": "the sign-in was not finished in time; the previous login is kept"}
            try:
                message = inbox.get(timeout=0.2)
            except queue.Empty:
                continue
            if message is None or message.get("op") in ("cancel", "timeout", "error"):
                terminal.stop()
                why = {"timeout": "pop-up timed out", "error": "pop-up failed"}.get((message or {}).get("op"), "cancelled")
                return {"ok": False, "reason": why + "; the previous login is kept"}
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
            said = login_refusal(terminal.text()) if provider == "claude" else None
            return {"ok": False, "reason": f"{why}{f' ({said})' if said else ''}; the previous login is kept"}
        if provider == "claude":
            if not (new / ".credentials.json").is_file():
                try:
                    keychain_login, kept_in = usage.login_credentials(new)
                except usage.Unreadable:
                    return {"ok": False, "reason": "Claude Code kept no readable sign-in; nothing changed"}
                if kept_in != "keychain" or not keychain_login.get("accessToken"):
                    return {"ok": False, "reason": "Claude Code kept no readable sign-in; nothing changed"}
            got = claude_email(new)
        else:
            if not (new / "auth.json").is_file():
                return {"ok": False, "reason": "Codex wrote no auth.json; nothing changed"}
            got = codex_email(new)
        if not got:
            return {"ok": False, "reason": "the new login names no account, so it was discarded; the previous login is kept"}
        if not same_email(got, email):
            return {"ok": False, "reason": f"that signed in {got}, not {email}, "
                                           "so it was discarded; the previous login is kept"}
        if provider == "claude":
            if keychain_login:
                # A staging folder's keychain name cannot follow a rename. Keep the verified
                # login in its dedicated file on this host and remove that staging item below.
                usage.save_json(new / ".credentials.json", {"claudeAiOauth": keychain_login})
            discard_claude_keychain(new)
            keychain_discarded = True
            swap_folder(new, folder)
        else:
            swap_codex(new, folder)
        return {"ok": True, "account": got}
    finally:
        if terminal:
            terminal.close()
        try:
            if provider == "claude" and not keychain_discarded:
                discard_claude_keychain(new)
        finally:
            if keychain_login:
                keychain_login.clear()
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
        item = {"index": index, "provider": account.get("provider"), "email": account.get("email"),
                "account": account.get("email"), "has_email": bool(account.get("email"))}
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
    try:
        data = load(path)
    except ValueError as error:
        emit({"event": "error", "reason": str(error)})
        return 1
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
                result = sign_in(account, inbox, emit)
            except Exception as error:  # noqa: BLE001 - one account's fault is that account's line
                result = {"ok": False, "reason": f"the sign-in failed ({type(error).__name__}); the previous login is kept"}
            emit(dict(result, event="done", index=index))
        elif op == "read":
            rows = usage.read_all(data["accounts"] or usage.declared(path)[0])
            emit({"event": "reading", "caption": usage.caption(rows, time.time(), usage.zone(data.get("timezone")))})


# ------------------------------------------------------------------ here: the owner's screen

class Screen:
    """Native sign-in windows on the owner's screen; account declarations stay in chat."""

    def __init__(self, platform=sys.platform, env=None):
        self.platform = platform
        self.env = dict(os.environ if env is None else env)
        tool = "osascript" if platform == "darwin" else "zenity"
        if not shutil.which(tool, path=self.env.get("PATH")):
            raise SystemExit(f"ERROR: sign-in pop-ups need {tool} on this machine")
        if platform != "darwin" and not (self.env.get("DISPLAY") or self.env.get("WAYLAND_DISPLAY")):
            raise SystemExit("ERROR: run sign-in from the machine with the owner's screen")

    def _start(self, argv, content=None):
        popup = subprocess.Popen(argv, stdin=subprocess.PIPE if content is not None else subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 env=self.env, text=True, start_new_session=True)
        if content is not None:
            popup.stdin.write(content)
            popup.stdin.close()
        return popup

    def _alert(self, title, question, body, fields=(), watching=False):
        buttons = ([{"id": "done", "label": "Done"}] if not watching else []) + [{"id": "cancel", "label": "Cancel"}]
        spec = {"title": title, "question": question, "body": body, "links": [], "fields": list(fields),
                "buttons": buttons, "seconds": POPUP_WAIT_S, "deliberate": False}
        return self._start(["osascript", str(Path(__file__).with_name("usage-alert.applescript"))], json.dumps(spec))

    def device(self, title, account, link, code):
        question = f"Sign in as {account}"
        body = f"{link}\n\nDevice code: {code}\n\nThis window closes when sign-in finishes."
        if self.platform == "darwin":
            return self._alert(title, question, body, watching=True)
        import html
        text = f'{html.escape(question)}\n<a href="{html.escape(link, quote=True)}">Open sign-in</a>\nDevice code: {html.escape(code)}\nThis window closes when sign-in finishes.'
        popup = self._start(["zenity", "--info", "--title", title, "--text", text, "--ok-label", "Cancel",
                             "--timeout", str(POPUP_WAIT_S), "--width", "640"])
        popup.watching = True
        return popup

    def code(self, title, account, link):
        question = f"Sign in as {account}"
        body = f"{link}\n\nOpen the link, approve, then paste the returned code below."
        if self.platform == "darwin":
            return self._alert(title, question, body, fields=[{"label": "Sign-in code", "value": ""}])
        import html
        text = f'{html.escape(question)}\n<a href="{html.escape(link, quote=True)}">Open sign-in</a>\nSign-in code (paste below):'
        return self._start(["zenity", "--entry", "--title", title, "--text", text, "--entry-text", "",
                            "--ok-label", "Done", "--cancel-label", "Cancel", "--width", "640", "--timeout", str(POPUP_WAIT_S)])

    def outcome(self, popup):
        out = popup.stdout.read() if popup.stdout else ""
        popup.wait()
        if self.platform == "darwin":
            if popup.returncode != 0:
                return ("error",)
            try:
                reply = json.loads(out)
                if reply.get("status") == "timeout":
                    return ("timeout",)
                if (reply.get("status") == "accepted" and reply.get("choice") == "done"
                        and isinstance(reply.get("values"), list) and len(reply["values"]) == 1
                        and isinstance(reply["values"][0], str)):
                    return ("text", reply["values"][0].strip())
                return ("cancel",) if reply.get("status") == "cancel" else ("error",)
            except (ValueError, AttributeError):
                return ("error",)
        if popup.returncode == 5:
            return ("timeout",)
        if popup.returncode == 0 and getattr(popup, "watching", False):
            return ("cancel",)
        if popup.returncode == 0:
            return ("text", out.strip())
        return ("cancel",) if popup.returncode == 1 else ("error",)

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
                popup.wait()

    def info(self, title, text):
        if self.platform == "darwin":
            self._alert(title, text, "")
        else:
            self._start(["zenity", "--info", "--title", title, "--text", text, "--no-markup", "--timeout", str(POPUP_WAIT_S)])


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
        return f"{'Claude' if item['provider'] == 'claude' else 'Codex'} · {item['email']}"

    try:
        send(bundle)
        listed = expect("accounts")
        if adds:
            send({"op": "declare", "accounts": [usage.parse_account(a) for a in adds]})
            listed = expect("accounts")
        if not listed["accounts"]:
            say(f"No accounts declared in {listed['file']}. Ask the owner in chat for each provider's emails, then use --add PROVIDER:EMAIL.")
            send({"op": "bye"})
            return 1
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
                        if what[0] in ("cancel", "timeout", "error"):
                            say(f"{name(item)}: pop-up {what[0]}")
                            send({"op": what[0]})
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

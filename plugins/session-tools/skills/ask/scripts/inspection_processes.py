"""Own, terminate and reap the subprocesses created by a read-only inspection."""
import os
import signal
import subprocess
import sys
import threading
import time


class InspectionProcesses:
    def __init__(self, deadline):
        self.deadline = deadline
        self.original = subprocess.Popen
        self.pid = os.getpid()
        self.group = os.getpgrp()
        self.own_group = os.environ.get('ASK_INSPECTION_OWN_GROUP') == '1' and self.group == self.pid
        self.children, self.known, self.groups, self.baseline = [], set(), set(), set()
        self.started = False
        self.subreaper = None

    def table(self):
        remaining = self.deadline - time.time()
        if remaining <= 0:
            raise TimeoutError('inspection cleanup deadline')
        child = self.original(['ps','-axo','pid=,ppid=,pgid='], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            output, _ = child.communicate(timeout=remaining)
        except BaseException:
            child.kill()
            child.wait()
            raise
        if child.returncode:
            raise OSError('cannot inspect owned process tree')
        return {int(pid):(int(parent),int(group)) for line in output.splitlines()
                if len(parts := line.split()) == 3 for pid,parent,group in [parts] if int(pid) != child.pid}

    def start(self):
        if threading.active_count() != 1:
            raise OSError('inspection cannot own subprocesses alongside unrelated threads')
        rows = self.table()
        self.baseline = {pid for pid,(parent,_) in rows.items() if parent == self.pid}
        if sys.platform.startswith('linux'):
            import ctypes
            libc = ctypes.CDLL(None, use_errno=True)
            previous = ctypes.c_int()
            if libc.prctl(37, ctypes.byref(previous), 0, 0, 0) != 0 or libc.prctl(36, 1, 0, 0, 0) != 0:
                raise OSError('cannot own orphaned inspection descendants')
            self.subreaper = (libc, previous.value)
        def launch(*args, **kwargs):
            # Embedded callers share their group with unrelated work. Own each new child group instead.
            if not self.own_group:
                kwargs['start_new_session'] = True
            child = self.original(*args, **kwargs)
            self.children.append(child)
            self.known.add(child.pid)
            self.groups.add(self.group if self.own_group else child.pid)
            return child
        subprocess.Popen = launch
        self.started = True

    def close(self):
        subprocess.Popen = self.original
        try:
            if not self.started or (not self.children and not self.own_group):
                return True
            while time.time() < self.deadline:
                rows = self.capture()
                # Cancellation is read-only: kill owned descendants before the inspector exits, then reap them.
                for pid in self.known & rows.keys():
                    try: os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError: pass
                for child in self.children:
                    child.poll()  # Reap direct children through their Popen handles.
                direct = {child.pid for child in self.children}
                for pid in self.known - direct:
                    try: os.waitpid(pid, os.WNOHANG)
                    except ChildProcessError: pass
                if not self.known & rows.keys() and all(child.poll() is not None for child in self.children):
                    return True
                time.sleep(min(0.003, max(0, self.deadline-time.time())))
            return False
        except (OSError, TimeoutError, subprocess.SubprocessError, ValueError):
            for pid in self.known:
                try: os.kill(pid,signal.SIGKILL)
                except ProcessLookupError: pass
            for child in self.children:
                child.poll()
            return False
        finally:
            if self.subreaper is not None:
                libc, previous = self.subreaper
                libc.prctl(36, previous, 0, 0, 0)

    def capture(self):
        rows = self.table()
        if not self.started:
            return rows
        self.known.update(pid for pid,(parent,_) in rows.items() if parent == self.pid and pid not in self.baseline)
        changed = True
        while changed:
            added = {pid for pid,(parent,group) in rows.items() if pid != self.pid and
                     (parent in self.known or group in self.groups or (self.own_group and group == self.group))}
            changed = not added <= self.known
            self.known.update(added)
        return rows

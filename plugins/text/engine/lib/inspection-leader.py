"""Hold the dedicated process group until Node finishes TERM/KILL cleanup."""
import os
import signal
import subprocess
import sys

# A caught handler resets on exec, so only this leader survives group TERM.
signal.signal(signal.SIGTERM, lambda *_: None)
code = subprocess.call([sys.executable, *sys.argv[1:]], close_fds=True)
os.write(3, str(code).encode("ascii"))
for fd in (1, 2, 3):
    os.close(fd)
# Completion is reported separately from exit: the leader must keep its group ID.
sys.stdin.buffer.read()

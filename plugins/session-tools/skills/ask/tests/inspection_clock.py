"""A signal deadline driven by work advancing a logical clock."""
import signal
from types import SimpleNamespace


class InspectionClock:
    def __init__(self, ask, monkeypatch):
        self.now = 0.0
        self.deadline = None
        self.handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGALRM, signal.SIGTERM)}
        self.armed = []
        monkeypatch.delenv('ASK_INSPECTION_DEADLINE_MS', raising=False)
        monkeypatch.delenv('ASK_INSPECTION_OWN_GROUP', raising=False)
        monkeypatch.setattr(ask, 'time', SimpleNamespace(time=lambda: self.now))
        monkeypatch.setattr(ask, 'signal', SimpleNamespace(
            SIGALRM=signal.SIGALRM, SIGTERM=signal.SIGTERM, ITIMER_REAL=signal.ITIMER_REAL,
            getsignal=self.handlers.__getitem__, signal=self.install,
            getitimer=self.remaining, setitimer=self.arm))

    def install(self, sig, handler):
        previous = self.handlers[sig]
        self.handlers[sig] = handler
        return previous

    def remaining(self, which):
        return (max(0, self.deadline - self.now) if self.deadline is not None else 0, 0)

    def arm(self, which, seconds):
        self.armed.append(seconds)
        self.deadline = self.now + seconds if seconds else None

    def advance(self, seconds):
        end = self.now + seconds
        if self.deadline is not None and end >= self.deadline:
            self.now, self.deadline = self.deadline, None
            self.handlers[signal.SIGALRM](signal.SIGALRM, None)
        self.now = end

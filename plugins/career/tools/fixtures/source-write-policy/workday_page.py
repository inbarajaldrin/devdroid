from __future__ import annotations
raise RuntimeError("Original choice source must never execute")
class DriverError(RuntimeError):
    pass

class Refused(RuntimeError):
    """A click the harness never makes."""

def guarded(fn):
    import functools

    @functools.wraps(fn)
    def wrap(*a, **kw):
        try:
            return fn(*a, **kw)
        except DriverError as e:
            return (False, f'OpenCLI error: {str(e)[:160]}')
    return wrap

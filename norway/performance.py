"""Opt-in, per-rerun timings. Enable with NORWAY_PROFILE=1; no dashboard output."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from time import perf_counter

_events = ContextVar('norway_timings', default=None)


@contextmanager
def capture(enabled=True):
    events = [] if enabled else None
    token = _events.set(events)
    try:
        yield events
    finally:
        _events.reset(token)


@contextmanager
def measure(name):
    events = _events.get()
    if events is None:
        yield
        return
    start = perf_counter()
    try:
        yield
    finally:
        events.append({'operation':name, 'seconds':perf_counter()-start})


def timed(name):
    def decorate(function):
        @wraps(function)
        def run(*args, **kwargs):
            with measure(name):
                return function(*args, **kwargs)
        return run
    return decorate

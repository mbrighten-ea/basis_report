"""Measure server-side dashboard loading without starting a browser or live reads.

Usage (mandated workspace interpreter, from the repository root):
    python -m norway.analysis.profile_dashboard [--cpu] [--callers PATTERN] [--sources-only]

``--cpu`` prints the 30 most expensive cumulative calls of the cold run.
``--callers PATTERN`` (implies --cpu) additionally lists callers of functions
matching the pstats regular expression, e.g. ``"copy.py:.*\(deepcopy\)"``.
"""
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from time import perf_counter

from streamlit.testing.v1 import AppTest

from norway.workbooks import ROOT


def recent_notice_captures():
    folder = ROOT / 'outputs/norway_review/.state/source_cache/operational'
    captures = []
    for path in folder.glob('*/*.json'):
        cached = json.loads(path.read_text(encoding='utf-8'))
        identity = cached.get('identity', {})
        if 'include_dismissed' not in identity:
            continue
        events = (cached.get('data') or {}).get('events', {})
        attempts = [source['source_attempt'] for source in (cached.get('data') or {}).get('production', [])
            if source.get('source_attempt')]
        # Batched requests share one started/completed pair; count each request once.
        spans = {(attempt['started_at'], attempt['completed_at']) for attempt in attempts}
        request_seconds = sum((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()
            for start, end in spans)
        captures.append({'identity': identity, 'retrieved_at': cached.get('retrieved_at'),
            'records': len(events.get('records', [])), 'forecast_month': events.get('forecast_month'),
            'error': events.get('refresh_error_type'), 'query': events.get('requested_query'),
            'fallback': events.get('fallback'), 'production_requests': len(spans),
            'recorded_production_request_seconds': request_seconds})
    return sorted(captures, key=lambda capture: capture.get('retrieved_at') or '')[-6:]


SCRIPT = """
import cProfile
import runpy
import sys
sys.path.insert(0, ROOT_PATH)
from norway import sources
from norway.workbooks import ROOT
with sources.read_policy(False):
    profiler = cProfile.Profile()
    if PROFILE_PATH:
        profiler.enable()
    runpy.run_path(str(ROOT / 'norway/dashboard.py'), run_name='__main__')
    if PROFILE_PATH:
        profiler.disable()
        profiler.dump_stats(PROFILE_PATH)
"""


def main():
    os.environ['NORWAY_PROFILE'] = '1'
    print('Recent notice captures:', json.dumps(recent_notice_captures()))
    if '--sources-only' in sys.argv:
        return
    callers = sys.argv[sys.argv.index('--callers') + 1] if '--callers' in sys.argv else None
    profile_path = None
    if '--cpu' in sys.argv or callers:
        handle, profile_path = tempfile.mkstemp(suffix='.prof')
        os.close(handle)
    script = SCRIPT.replace('ROOT_PATH', repr(str(ROOT))).replace('PROFILE_PATH', repr(profile_path))
    app = AppTest.from_string(script)
    try:
        for label in ('Cold offline', 'Warm offline'):
            started = perf_counter()
            app.run(timeout=400)
            print(label, round(perf_counter()-started, 3), 'seconds')
            print('Timings:', json.dumps(app.session_state['_performance_timings']))
            print('Exceptions:', [str(item.value) for item in app.exception])
            print('Warnings:', [item.value for item in app.warning])
            if profile_path and label == 'Cold offline':
                import pstats
                stats = pstats.Stats(profile_path).strip_dirs().sort_stats('cumulative')
                stats.print_stats(30)
                if callers:
                    stats.print_callers(callers)
    finally:
        if profile_path:
            Path(profile_path).unlink(missing_ok=True)


if __name__ == '__main__':
    main()

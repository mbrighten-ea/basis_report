"""Failed operational reads must not displace verified notice evidence."""
from copy import deepcopy
import hashlib
import json
from unittest.mock import patch

import pytest

from report_outputs import temporary_directory
from norway import maintenance_loading, maintenance_workflow, sources
from norway.workbooks import state_path, write_json


@pytest.fixture
def review_context():
    with temporary_directory('norway') as folder:
        state = state_path(folder)
        bundle = {'registration_id': 'book', 'run_id': 'run', 'reporting_month': '2026-11',
            'requested_as_of': '2026-11-20', 'reporting_context': {'manual_override': True},
            'sources': {}, 'actuals_snapshot': {'snapshot_id': 'observations'},
            'production': {'diagnostics': {'data_as_of': '2026-11-19'},
                'daily_comparison': [{'date': '2026-11-19'}]}}
        snapshot = {'month': '2026-11', 'as_of': '2026-11-20T10:00:00+00:00',
            'events': {'forecast_month': '2026-11', 'records': [{'sid': 'notice'}],
                'retrieved_at': '2026-11-20T10:00:01+00:00',
                'source_asof_query': '2026-11-20T10:00:00+00:00', 'fallback': False}}
        identity = {'reader': maintenance_workflow.VERSION, 'month': '2026-11',
            'as_of_day': '2026-11-20', 'include_dismissed': True}
        yield state, bundle, snapshot, identity


def cache_capture(state, identity, snapshot, stamp):
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    write_json(state / 'source_cache/operational' / key / (stamp.replace(':', '-')+'.json'),
        {'identity': identity, 'available': True, 'data': snapshot, 'retrieved_at': stamp})


def test_restart_ignores_empty_latest_capture_and_preserves_original_vintage(review_context):
    state, bundle, snapshot, identity = review_context
    cache_capture(state, identity, snapshot, '2026-11-20T10:00:01+00:00')
    empty = {**snapshot, 'events': {**snapshot['events'], 'forecast_month': None, 'records': []}}
    cache_capture(state, identity, empty, '2026-11-20T11:00:01+00:00')
    with sources.read_policy(False), patch('norway.sources.connection', side_effect=AssertionError('Offline')), \
            patch('norway.maintenance_workflow.calculate', return_value={}) as calculate:
        result = maintenance_loading.workflow_context(state, bundle, {}, set())
    assert calculate.call_args.args[0]['events'] == snapshot['events']
    context = result['maintenance_workflow']['source_context']
    assert context['maintenance_retrieved_at'] == snapshot['events']['retrieved_at']
    assert context['maintenance_fallback']
    assert 'maintenance_snapshot' not in bundle
    result['production']['other'] = 'derived'
    assert 'other' not in bundle['production']


def test_failed_refresh_receives_verified_fallback_and_retries_once(review_context):
    state, bundle, snapshot, identity = review_context
    cache_capture(state, identity, snapshot, '2026-11-20T10:00:01+00:00')
    attempts = set()
    with patch('norway.analysis.maintenance_shadow_inputs.refresh_snapshot', side_effect=ConnectionError) as fetch, \
            patch('norway.maintenance_workflow.calculate', return_value={}):
        result = maintenance_loading.workflow_context(state, bundle, {}, attempts, retry=True)
        assert fetch.call_args.kwargs['fallback'] == snapshot
        assert result['maintenance_workflow']['source_context']['maintenance_fallback']
        assert maintenance_loading.workflow_context(state, result, {}, attempts) is result
        fetch.assert_called_once()


def test_empty_refresh_is_not_cached_as_success(review_context):
    state, bundle, snapshot, identity = review_context
    empty = {**snapshot, 'events': {**snapshot['events'], 'forecast_month': None, 'records': []}}
    with patch('norway.analysis.maintenance_shadow_inputs.read_json', return_value=empty), \
            patch('norway.analysis.maintenance_shadow_inputs.refresh_snapshot', return_value=empty), \
            patch('norway.maintenance_workflow.calculate', return_value={}):
        result = maintenance_loading.workflow_context(state, bundle, {}, set(), retry=True)
    assert not list((state / 'source_cache/operational').glob('*/*.json'))
    assert result['maintenance_workflow']['source_context']['maintenance_retrieved_at'] is None
    assert not result['maintenance_workflow']['refresh_outcome']['available']


def test_invalid_latest_cache_forces_a_real_capture_attempt(review_context):
    state, bundle, snapshot, identity = review_context
    cache_capture(state, identity, snapshot, '2026-11-20T10:00:01+00:00')
    empty = {**snapshot, 'events': {**snapshot['events'], 'forecast_month': None, 'records': []}}
    cache_capture(state, identity, empty, '2026-11-20T11:00:01+00:00')
    fresh = deepcopy(snapshot)
    fresh['events']['retrieved_at'] = '2026-11-20T12:00:01+00:00'
    fresh['events']['source_asof_query'] = '2026-11-20T12:00:00+00:00'
    with patch('norway.analysis.maintenance_shadow_inputs.refresh_snapshot', return_value=fresh) as fetch, \
            patch('norway.sources.cached_read', wraps=sources.cached_read) as cache, \
            patch('norway.maintenance_workflow.calculate', return_value={}):
        result = maintenance_loading.workflow_context(state, bundle, {}, set())
    fetch.assert_called_once()
    assert cache.call_args.args[4] is True
    assert result['maintenance_snapshot'] == fresh
    assert not result['maintenance_workflow']['source_context']['maintenance_fallback']


@pytest.mark.parametrize('change', ['month', 'future', 'timestamp', 'records'])
def test_incompatible_notice_evidence_is_never_restored(review_context, change):
    _, _, snapshot, _ = review_context
    invalid = deepcopy(snapshot)
    if change == 'month':
        invalid['events']['forecast_month'] = '2026-10'
    elif change == 'future':
        invalid['events']['source_asof_query'] = '2026-11-21T00:00:00+00:00'
    elif change == 'timestamp':
        invalid['events']['retrieved_at'] = None
    else:
        invalid['events']['records'] = []
    assert not maintenance_loading.verified_notice_snapshot(invalid, '2026-11', '2026-11-20T23:59:59+00:00')


def missing_notices_script():
    from unittest.mock import patch
    from norway import production_page
    bundle = {'maintenance_workflow': {'accounting': {
        'complete_known_adjustment': False, 'selected_nodes': []}, 'source_context': {}}}
    with patch('norway.ui.production_outlook', return_value={}), \
            patch('norway.ui.workflow_maintenance_chart'), patch('norway.ui.plot'):
        production_page.maintenance(bundle, {})


def test_missing_notice_message_is_single_and_actionable():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_function(missing_notices_script).run()
    assert not app.exception, list(app.exception)
    assert len(app.warning) == 1
    assert 'Retry maintenance forecast' in app.warning[0].value
    assert 'Field ranges and selected changes remain available' in app.warning[0].value
    assert not app.caption


def genuine_result(snapshot, book, observed_dates):
    return {'schema_version': maintenance_workflow.VERSION, 'observed': list(observed_dates),
            'records': len(snapshot['events']['records'])}


def test_identical_workflow_inputs_reuse_saved_calculation_across_sessions(review_context):
    state, _, snapshot, _ = review_context
    calls = []
    def counted(*args):
        calls.append(args)
        return genuine_result(*args)
    with patch.object(maintenance_loading, 'GENUINE_CALCULATE', counted), \
            patch('norway.maintenance_workflow.calculate', counted):
        first = maintenance_loading.calculate_workflow(state, snapshot, {}, 'book', ['2026-11-19'])
        again = maintenance_loading.calculate_workflow(state, snapshot, {}, 'book', ['2026-11-19'])
        assert again == first and len(calls) == 1
        # A new actuals window, notice capture or workbook recalculates.
        maintenance_loading.calculate_workflow(state, snapshot, {}, 'book', ['2026-11-19', '2026-11-20'])
        newer = deepcopy(snapshot)
        newer['events']['records'].append({'sid': 'another notice'})
        maintenance_loading.calculate_workflow(state, newer, {}, 'book', ['2026-11-19'])
        maintenance_loading.calculate_workflow(state, snapshot, {}, 'other-book', ['2026-11-19'])
        assert len(calls) == 4
        with patch.object(maintenance_loading, 'calculation_code_identity', return_value='edited code'):
            maintenance_loading.calculate_workflow(state, snapshot, {}, 'book', ['2026-11-19'])
        assert len(calls) == 5
    assert len(list((state / 'workflow_cache').glob('*.json'))) == 5


def test_unreadable_saved_calculation_is_recalculated_not_trusted(review_context):
    state, _, snapshot, _ = review_context
    calls = []
    def counted(*args):
        calls.append(args)
        return genuine_result(*args)
    with patch.object(maintenance_loading, 'GENUINE_CALCULATE', counted), \
            patch('norway.maintenance_workflow.calculate', counted):
        first = maintenance_loading.calculate_workflow(state, snapshot, {}, 'book', ['2026-11-19'])
        [saved] = (state / 'workflow_cache').glob('*.json')
        saved.write_text('{"schema_version": ', encoding='utf-8')  # e.g. a truncated legacy write
        again = maintenance_loading.calculate_workflow(state, snapshot, {}, 'book', ['2026-11-19'])
    assert again == first and len(calls) == 2
    # Append-only: the existing entry is not overwritten and no partial files remain.
    assert [p.name for p in (state / 'workflow_cache').iterdir()] == [saved.name]


def test_cache_write_failure_still_returns_the_calculation(review_context):
    state, _, snapshot, _ = review_context
    with patch.object(maintenance_loading, 'GENUINE_CALCULATE', genuine_result), \
            patch('norway.maintenance_workflow.calculate', genuine_result), \
            patch('norway.workbooks.write_json', side_effect=OSError('disk full')):
        result = maintenance_loading.calculate_workflow(state, snapshot, {}, 'book', ['2026-11-19'])
    assert result == genuine_result(snapshot, {}, ['2026-11-19'])
    assert not list(state.glob('workflow_cache/*'))


def test_stubbed_or_incomplete_calculation_is_never_persisted(review_context):
    state, _, snapshot, _ = review_context
    # A test stub replacing the calculator, even with a valid-looking result.
    with patch('norway.maintenance_workflow.calculate', side_effect=genuine_result):
        maintenance_loading.calculate_workflow(state, snapshot, {}, 'book', ['2026-11-19'])
    # The genuine calculator returning a result without the workflow schema.
    incomplete = lambda *args: {}
    with patch.object(maintenance_loading, 'GENUINE_CALCULATE', incomplete), \
            patch('norway.maintenance_workflow.calculate', incomplete):
        maintenance_loading.calculate_workflow(state, snapshot, {}, 'book', ['2026-11-19'])
    assert not list(state.glob('workflow_cache/*.json'))


def test_startup_lifecycle_fetches_once_reuses_and_falls_back_with_original_vintage(review_context):
    """Opening loads notices automatically; reruns and later sessions do no repeat work."""
    state, bundle, snapshot, identity = review_context
    fresh = deepcopy(snapshot)
    fresh['events']['retrieved_at'] = '2026-11-20T12:00:01+00:00'
    with patch('norway.analysis.maintenance_shadow_inputs.refresh_snapshot', return_value=fresh) as fetch, \
            patch('norway.maintenance_workflow.calculate', return_value={}):
        # First session opens: one automatic live capture.
        first = maintenance_loading.workflow_context(state, bundle, {}, set())
        assert fetch.call_count == 1
        assert first['maintenance_workflow']['source_context']['maintenance_retrieved_at'] == fresh['events']['retrieved_at']
        assert not first['maintenance_workflow']['source_context']['maintenance_fallback']
        # Unrelated rerun in the same session: the existing forecast is returned as is.
        assert maintenance_loading.workflow_context(state, first, {}, set()) is first
        # A second session within the 30-minute TTL reuses the saved capture.
        second = maintenance_loading.workflow_context(state, bundle, {}, set())
        assert fetch.call_count == 1
        assert second['maintenance_snapshot'] == fresh
        # Manual refresh always attempts a real capture.
        maintenance_loading.workflow_context(state, second, {}, set(), retry=True)
        assert fetch.call_count == 2


def test_expired_capture_with_source_down_keeps_last_verified_forecast_flagged(review_context):
    state, bundle, snapshot, identity = review_context
    cache_capture(state, identity, snapshot, '2026-11-20T10:00:01+00:00')  # older than the TTL
    with patch('norway.analysis.maintenance_shadow_inputs.refresh_snapshot', side_effect=ConnectionError) as fetch, \
            patch('norway.maintenance_workflow.calculate', return_value={}):
        result = maintenance_loading.workflow_context(state, bundle, {}, set())
    fetch.assert_called_once()
    context = result['maintenance_workflow']['source_context']
    assert result['maintenance_snapshot'] == snapshot
    assert context['maintenance_fallback']
    assert context['maintenance_retrieved_at'] == '2026-11-20T10:00:01+00:00'
    assert not result['maintenance_workflow']['refresh_outcome']['available']


@pytest.mark.parametrize('source, expected', [
    ({'maintenance_retrieved_at': '2026-11-20T10:00:01+00:00', 'maintenance_fallback': False},
     ' · Maintenance notices 20 Nov 10:00 UTC'),
    ({'maintenance_retrieved_at': '2026-11-20T10:00:01+00:00', 'maintenance_fallback': True},
     ' · Maintenance notices 20 Nov 10:00 UTC (retained; refresh failed)'),
    ({'maintenance_retrieved_at': None}, ' · Maintenance notices unavailable'),
])
def test_header_shows_maintenance_vintage_and_stale_state(source, expected):
    from norway import ui
    assert ui.maintenance_vintage({'maintenance_workflow': {'source_context': source}}) == expected
    assert ui.maintenance_vintage({}) == ''


def test_offline_replay_reuses_but_never_adds_saved_calculations(review_context):
    state, _, snapshot, _ = review_context
    calls = []
    def counted(*args):
        calls.append(args)
        return genuine_result(*args)
    with patch.object(maintenance_loading, 'GENUINE_CALCULATE', counted),             patch('norway.maintenance_workflow.calculate', counted):
        with sources.read_policy(False):
            maintenance_loading.calculate_workflow(state, snapshot, {}, 'book', ['2026-11-19'])
        assert not list(state.glob('workflow_cache/*.json'))
        # A live-capable session saves it; a later offline replay then reuses it.
        saved = maintenance_loading.calculate_workflow(state, snapshot, {}, 'book', ['2026-11-19'])
        with sources.read_policy(False):
            assert maintenance_loading.calculate_workflow(state, snapshot, {}, 'book', ['2026-11-19']) == saved
    assert len(calls) == 2
    assert len(list(state.glob('workflow_cache/*.json'))) == 1

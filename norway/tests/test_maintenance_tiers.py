"""Tier policy and consumer accounting around captured v6 calculations."""
from copy import deepcopy
import socket

import pytest

from norway.analysis.maintenance_shadow import calculate_snapshot
from norway.analysis.maintenance_shadow_inputs import ROOT, read_json
from norway.analysis.maintenance_shadow import capacity_events
from norway.analysis.maintenance_tiers import build_contract, validate_contract, select_method, notice_benchmarks, capacity_benchmark
from norway.tests.test_maintenance_shadow import raw_notice, with_events


LATEST = ROOT / 'outputs/norway_review/maintenance-shadow_20261117-v6-refresh-fresh'
REPLAY = ROOT / 'outputs/norway_review/maintenance-shadow_20261117-v6-refresh-offline'


@pytest.fixture(scope='module')
def snapshot():
    return read_json(LATEST / 'raw-snapshot.json')


@pytest.fixture(scope='module')
def result():
    return read_json(LATEST / 'results.json')


@pytest.fixture(scope='module')
def contract(result, snapshot):
    return validate_contract(build_contract(result, snapshot))


def node(contract, name):
    return next(row for row in contract['nodes'] if row['node'] == name)


@pytest.mark.parametrize('folder', [LATEST, REPLAY])
def test_original_calculation_reproduces_exactly_offline(folder, monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError('No retrieval is permitted in tier replay')
    monkeypatch.setattr(socket.socket, 'connect', blocked)
    monkeypatch.setattr(socket, 'create_connection', blocked)
    actual = calculate_snapshot(read_json(folder / 'raw-snapshot.json'))
    expected = read_json(folder / 'results.json')
    expected.pop('reproduction')
    assert actual == expected


def test_earlier_pinned_replay_physical_results_remain_unchanged():
    folder = ROOT / 'outputs/norway_review/maintenance-shadow_20261117-v6-replay'
    current = calculate_snapshot(read_json(folder / 'raw-snapshot.json'))
    previous = read_json(folder / 'results.json')
    # The bounded v6 retrieval fix added source outcome and Dornum metadata.
    # Those additions do not change daily, node or network calculations.
    for key in ('nodes', 'daily_effects', 'operating_references', 'network', 'interval_examples'):
        assert current[key] == previous[key]


def test_supported_conditional_inactive_and_unknown_tiers(contract):
    assert contract['coverage']['selected_methods'] == {'inactive': 12, 'physical': 1, 'conditional_physical': 5, 'unknown': 4}
    dvalin = node(contract, 'Dvalin')
    assert dvalin['method'] == 'physical'
    assert dvalin['fallback']['scope_eligible']
    assert not dvalin['fallback']['available']
    assert dvalin['monthly']['fallback_estimate_mcm_d'] is None
    oseberg = node(contract, 'Oseberg')
    assert oseberg['method'] == 'conditional_physical'
    assert len(oseberg['connected_fields']) == 4
    reference = oseberg['normal_throughput_reference']
    assert reference['strict_normal_throughput_mcm_d'] is None
    assert reference['method'] == 'p90_12m_min10_oseberg_only'
    assert reference['valid_month_count'] == 11
    assert reference['excluded_reference_months'] == ['2026-05']
    for name in ('Åsgard', 'Kristin', 'Njord', 'St Fergus'):
        row = node(contract, name)
        assert row['method'] == 'unknown'
        assert not row['fallback']['scope_eligible']
        assert row['monthly']['estimated_loss_mcm_d'] is None
        assert row['monthly']['fixed80_benchmark_mcm_d'] > 0
    inactive = node(contract, 'Aasta Hansteen')
    assert inactive['method'] == 'inactive'
    assert inactive['monthly']['estimated_loss_mcm_d'] is None
    assert inactive['monthly']['fixed80_benchmark_mcm_d'] == 0


def test_missing_throughput_can_use_dvalin_reserve(snapshot):
    current = deepcopy(snapshot)
    source = next(row for row in current['production'] if row['records'][0]['fields']['source_obj']['discovery_field_name'] == 'DVALIN')
    source['records'][0]['points'] = {}
    result = calculate_snapshot(current)
    selected = node(validate_contract(build_contract(result, current)), 'Dvalin')
    assert selected['method'] == 'fixed80_fallback'
    assert selected['monthly']['physical_loss_mcm_d'] is None
    assert selected['monthly']['estimated_loss_mcm_d'] == pytest.approx(.224)
    assert selected['monthly']['fallback_estimate_mcm_d'] == selected['monthly']['fixed80_benchmark_mcm_d']
    assert all(row['binding_status'] == 'unknown' for row in selected['daily'])
    assert selected['excel_comparison']['embedded_minus_physical_mcm_d'] is None
    assert selected['excel_comparison']['embedded_minus_estimated_mcm_d'] == pytest.approx(.056)


@pytest.mark.parametrize('failure', ['unresolved', 'wrong_month', 'invalid_capacity', 'incompatible_basis', 'calculation_failure'])
def test_fallback_does_not_bypass_quality_failures(result, snapshot, failure):
    source = deepcopy(next(row for row in result['nodes'] if row['asset'] == 'Dvalin'))
    mapping = next(row for row in snapshot['node_mappings'] if row['asset'] == 'Dvalin')
    daily = deepcopy([row for row in result['daily_effects'] if row['asset'] == 'Dvalin'])
    source.update(physical_loss_mcm_d=None, normal_throughput_mcm_d=None)
    if failure == 'invalid_capacity':
        daily[0]['available_capacity_mcm_d'] = -1
    if failure == 'calculation_failure':
        source['normal_throughput_mcm_d'] = 5
    method, fallback, _ = select_method(source, mapping, daily, unresolved=failure == 'unresolved',
                                        month_covered=failure != 'wrong_month', production_basis_valid=failure != 'incompatible_basis')
    assert method == 'unknown' and not fallback['available']


def test_overlap_and_release_use_existing_capacity_engine(snapshot):
    current = with_events(snapshot, raw_notice('parent', 8.4, 0, asset='Dvalin') +
                          raw_notice('overlap', 8.4, 3, asset='Dvalin') +
                          raw_notice('release', 0, 8.4, asset='Dvalin', hours=12))
    result = calculate_snapshot(current)
    selected = node(validate_contract(build_contract(result, current)), 'Dvalin')
    # First half-day release is still limited by the overlapping A=3 notice;
    # the remaining half-day is shut. There is no additive 80% outage sum.
    assert selected['monthly']['fixed80_benchmark_mcm_d'] == pytest.approx(.8 * (5.4 + 8.4) / 2 / 30)
    assert selected['monthly']['physical_loss_mcm_d'] == pytest.approx((5.298013870967742 - 3 + 5.298013870967742) / 2 / 30)
    benchmarks, _ = notice_benchmarks(current)
    release = next(row for row in benchmarks if row['notice_id'] == 'release')
    assert release['isolated_fixed80_benchmark_mcm_d'] is None
    assert release['reference_notice_id'] == 'parent'
    isolated_sum = sum(row['isolated_fixed80_benchmark_mcm_d'] or 0 for row in benchmarks)
    assert isolated_sum > selected['monthly']['fixed80_benchmark_mcm_d']


def test_sources_benchmarks_network_and_excel_keep_their_meaning(contract, result):
    status = contract['source_status']
    assert status['production_summary']['successful_retrievals'] == 21
    assert status['production_summary']['failed_with_fallback'] == 0
    assert status['production_summary']['successful_identical_returned_points'] == 21
    assert {row['latest_observation_month'] for row in status['production']} == {'2026-08'}
    assert all(row['missing_completed_months'] == ['2026-09', '2026-10'] for row in status['production'])
    assert 'no new source retrieval' in contract['execution']
    assert node(contract, 'Nyhamna')['freshness_warnings'][0].startswith('Missing 2')
    assert contract['national_additive_loss_mcm_d'] is None
    assert contract['network']['joint_subset_loss_mcm_d'] == result['network']['joint_subset_loss_mcm_d']
    assert not contract['network']['aggregation_allowed']
    assert node(contract, 'Nyhamna')['monthly']['incremental_network_loss_mcm_d'] == 0
    compatible = {row['node'] for row in contract['nodes'] if row['excel_comparison']['compatible']}
    assert compatible == {'Dvalin', 'Visund', 'Ormen Lange'}
    assert {row['notice_id'] for row in contract['notice_benchmarks']} == {row['event_id'] for row in result['notice_ledger']}
    route = contract['route_exit_items'][0]
    assert route['node'] == 'Dornum' and route['notice_id'] == '2026-136'
    assert route['physical_loss_mcm_d'] is None and route['fallback_estimate_mcm_d'] is None
    assert route['fixed80_benchmark_mcm_d'] == 0


def test_incompatible_production_basis_cannot_invoke_reserve(snapshot):
    current = deepcopy(snapshot)
    source = next(row for row in current['production'] if row['records'][0]['fields']['source_obj']['discovery_field_name'] == 'DVALIN')
    source['records'][0]['fields']['unit'] = 'GWh'
    result = calculate_snapshot(current)
    selected = node(validate_contract(build_contract(result, current)), 'Dvalin')
    assert selected['method'] == 'unknown'
    assert selected['monthly']['estimated_loss_mcm_d'] is None
    assert not selected['fallback']['available']


@pytest.mark.parametrize('hours', [1, 25])
def test_partial_and_dst_benchmark_uses_oslo_day_denominator(snapshot, hours):
    current = with_events(snapshot, raw_notice('dst', 8.4, 0, asset='Dvalin', start='2026-10-25', hours=hours))
    current['month'] = current['events']['forecast_month'] = '2026-10'
    events, _, _, _ = capacity_events(current)
    benchmark = capacity_benchmark(events, current['month'], 'Dvalin', 8.4)
    assert benchmark['monthly_loss_mcm_d'] == pytest.approx(.8 * 8.4 * hours / 25 / 31)
    assert benchmark['daily']['2026-10-25'] == pytest.approx(.8 * 8.4 * hours / 25)


def test_unmatched_signed_capacity_state_has_no_estimate_or_benchmark(snapshot):
    current = with_events(snapshot, raw_notice('orphan-release', 0, 8.4, asset='Dvalin'))
    result = calculate_snapshot(current)
    contract = validate_contract(build_contract(result, current))
    selected = node(contract, 'Dvalin')
    assert selected['method'] == 'unknown' and not selected['fallback']['available']
    assert selected['monthly']['fixed80_benchmark_mcm_d'] is None
    assert selected['monthly']['physical_loss_mcm_d'] is None
    assert contract['notice_benchmarks'][0]['isolated_fixed80_benchmark_mcm_d'] is None


def test_real_notice_crossing_month_boundary_keeps_partial_hour(snapshot, contract):
    from norway.analysis.verify_maintenance_tiers import verify_notice_benchmarks
    notice = next(row for row in contract['notice_benchmarks'] if row['notice_id'] == '2026-358')
    # The :36 schedule crosses Oslo November midnight: 30.6 hours remain in
    # November, including 36 minutes from the final October-starting interval.
    assert notice['isolated_fixed80_benchmark_mcm_d'] == pytest.approx(.8 * (27.7 - 18.9) * 30.6 / 24 / 30)
    verify_notice_benchmarks(contract, snapshot)


@pytest.mark.parametrize('corruption', ['unknown_zero', 'missing_day', 'bad_monthly', 'national_total', 'fallback_materialised', 'wrong_unit', 'availability_flag'])
def test_contract_rejects_ambiguous_or_inconsistent_values(contract, corruption):
    current = deepcopy(contract)
    dvalin = node(current, 'Dvalin')
    if corruption == 'unknown_zero':
        node(current, 'Kristin')['monthly']['estimated_loss_mcm_d'] = 0
    elif corruption == 'missing_day':
        dvalin['daily'].pop()
    elif corruption == 'bad_monthly':
        dvalin['monthly']['physical_loss_mcm_d'] += 1
    elif corruption == 'national_total':
        current['national_additive_loss_mcm_d'] = 0
    elif corruption == 'wrong_unit':
        current['unit'] = 'GWh'
    elif corruption == 'availability_flag':
        dvalin['physical_method_available'] = False
    else:
        dvalin['monthly']['fallback_estimate_mcm_d'] = .224
    with pytest.raises(ValueError):
        validate_contract(current)

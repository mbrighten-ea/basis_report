"""Scope expansion must not manufacture production coverage or repair sources."""
from copy import deepcopy
import statistics

import pandas as pd
import pytest

from norway.analysis.maintenance_shadow_inputs import read_json
from norway.analysis.maintenance_universe_inputs import OUTPUT, BASELINE
from norway.analysis.maintenance_universe import (
    historical_notices, descriptive_field_rates, group_capability, restriction_envelope,
    route_reference, rich_basis_diagnostics, validate_universe_contract,
)
from norway.analysis.maintenance_universe_research import point_inventory, expanded_contract
from norway.analysis.maintenance_shadow import capacity_events
from norway.analysis.maintenance_universe_scopes import canonical_point


@pytest.fixture(scope='module')
def snapshot():
    return read_json(OUTPUT / 'raw-snapshot.json')


@pytest.fixture(scope='module')
def result():
    return read_json(OUTPUT / 'results.json')


def test_catalogue_merges_kinds_and_latest_revision_without_merging_nodes():
    record = read_json(OUTPUT / 'historical-point-catalogue.json')['records'][0]
    rows = [deepcopy(record) for _ in range(4)]
    for index, row in enumerate(rows):
        row['sid'] = 'captured-' + str(index)
    rows[1]['fields']['source_obj']['revision'] = '999'
    rows[2]['fields']['source_obj']['revision'] = '999'
    rows[3]['fields']['source_obj']['affected_asset_or_unit'] = 'Other physical node'
    inventory = historical_notices(rows)
    assert len(inventory) == 2
    latest = next(row for row in inventory if row['point'] != 'Other physical node')
    assert latest['revision'] == 999
    assert latest['source_ids'] == ['captured-1', 'captured-2']


def test_route_alias_normalisation_preserves_distinct_transfer():
    assert canonical_point('St.Fergus') == canonical_point('St_Fergus') == 'St Fergus'
    assert canonical_point('Fields Delivering into SEGAL') != 'St Fergus'
    assert canonical_point('Troll to Area G') != 'Troll'


def test_all_discovered_current_and_workbook_points_are_visible(snapshot, result):
    historical = historical_notices(read_json(OUTPUT / 'historical-point-catalogue.json')['records'] +
                                    read_json(OUTPUT / 'current-year-point-catalogue.json')['records'])
    base = read_json(BASELINE / 'results.json')['contract']
    _, ledger, _, _ = capacity_events(snapshot)
    inventory = point_inventory(snapshot, base, historical, ledger)
    assert inventory == result['point_inventory']
    assert len(inventory) == 33
    assert {row['asset'] for row in ledger} <= {row['node'] for row in inventory}
    assert {row['asset'] for row in snapshot['node_mappings']} <= {row['node'] for row in inventory}
    assert sum(len(row['current_notice_ids']) for row in inventory) == 26
    assert sum(len(row['positive_notice_ids']) for row in inventory) == 25


def test_cancelled_transfer_is_not_production_or_current_notice(result):
    row = next(row for row in result['point_inventory'] if row['node'] == 'Troll to Area G')
    assert row['catalogue_dismissed_notice_count'] == 1
    assert row['catalogue_non_dismissed_notice_count'] == 0
    assert row['current_notice_ids'] == []
    assert row['physical_loss_mcm_d'] is None


def test_existing_forecast_assumption_never_becomes_physical_or_fallback(result):
    for name in ('Åsgard', 'Kristin'):
        row = next(row for row in result['contract']['nodes'] if row['node'] == name)
        assert row['forecast_treatment'] == 'retain_existing_forecast_assumption'
        assert row['monthly']['physical_loss_mcm_d'] is None
        assert row['monthly']['estimated_loss_mcm_d'] is None
        assert row['monthly']['fallback_estimate_mcm_d'] is None
        assert row['scope_review_v8']['retained_workbook_assumptions']
    for name in ('Njord', 'St Fergus'):
        row = next(row for row in result['contract']['nodes'] if row['node'] == name)
        assert row['forecast_treatment'] == 'unknown'


def test_dornum_zero_benchmark_does_not_establish_production_zero(result):
    row = next(row for row in result['contract']['nodes'] if row['node'] == 'Dornum')
    assert row['monthly']['fixed80_benchmark_mcm_d'] == 0
    assert row['monthly']['estimated_loss_mcm_d'] is None
    assert row['scope_review_v8']['activity'] == 'zero_only_notice'
    assert row['notice_ids'] == ['2026-136']


def test_physical_replay_contract_values_are_unchanged(result):
    base = read_json(BASELINE / 'results.json')
    assert result['calculation'] == base['calculation']
    for node in base['contract']['nodes']:
        current = next(row for row in result['contract']['nodes'] if row['node'] == node['node'])
        for key in ('daily', 'monthly', 'method', 'normal_throughput_reference', 'fallback', 'excel_comparison'):
            assert current[key] == node[key]


def test_dry_groups_are_only_basis_diagnostics(snapshot):
    events, _, _, _ = capacity_events(snapshot)
    diagnostic = rich_basis_diagnostics(snapshot, events)
    assert [len(row['reference']['fields']) for row in diagnostic['groups']] == [5, 3, 4]
    for group in diagnostic['groups']:
        assert group['physical_loss_mcm_d'] is None
        assert len(group['reference']['reference']['reference_months']) == 12
        normal = group['reference']['normal_throughput_mcm_d']
        for state in group['states']:
            assert state['rich_to_dry_binding_threshold'] == pytest.approx(state['available_capacity_mcm_d'] / normal)


def test_missing_constituent_is_not_zero_filled(snapshot):
    rates, sources, _ = descriptive_field_rates(snapshot)
    reference = group_capability(rates, sources, ['NJORD', 'MISSING SATELLITE'])
    assert reference['normal_throughput_mcm_d'] is None
    assert reference['reason']


def test_invalid_marketed_observation_is_excluded_not_sign_reversed(snapshot):
    current = deepcopy(snapshot)
    record = current['production'][0]['records'][0]
    name = record['fields']['source_obj']['discovery_field_name']
    record['points']['2026-01-01 00:00:00'] = -1
    rates, _, exclusions = descriptive_field_rates(current)
    assert '2026-01' not in rates[name]
    assert any(row['field'] == name and row['value_bcm'] == -1 for row in exclusions)


def test_production_units_are_validated(snapshot):
    current = deepcopy(snapshot)
    current['production'][0]['records'][0]['fields']['unit'] = 'GWh'
    with pytest.raises(ValueError, match='metadata'):
        descriptive_field_rates(current)


def test_envelope_merges_overlapping_notices_and_uses_calendar_denominator():
    stamp = pd.Timestamp('2026-11-10T12:30:00Z')
    event = {'asset': 'Test', 'event_id': 'original', 'technical': {stamp: 10.},
             'available': {stamp: 4.}, 'unavailable': {stamp: 6.}}
    duplicate = {**event, 'event_id': 'same-stream-overlap'}
    single = restriction_envelope([event], '2026-11', 'Test')
    joint = restriction_envelope([event, duplicate], '2026-11', 'Test')
    assert single['monthly_upper_node_throughput_loss_mcm_d'] == pytest.approx(6 / 24 / 30)
    assert joint['monthly_upper_node_throughput_loss_mcm_d'] == single['monthly_upper_node_throughput_loss_mcm_d']
    assert sum(joint['notice_allocation_monthly_mcm_d'].values()) == pytest.approx(single['monthly_upper_node_throughput_loss_mcm_d'])
    assert joint['physical_production_loss_mcm_d'] is None


def test_route_units_and_alias_ambiguity_fail_closed():
    capture = deepcopy(read_json(OUTPUT / 'st-fergus-route-observations.json'))
    primary = next(row for row in capture['records'] if row['points'])
    duplicate = deepcopy(primary)
    duplicate['sid'] = 'different-alias'
    assert route_reference({**capture, 'records': [primary, duplicate]}, '2026-11')['normal_throughput_mcm_d'] is None
    primary['fields']['unit'] = 'GWh'
    with pytest.raises(ValueError, match='unit'):
        route_reference({**capture, 'records': [primary]}, '2026-11')


def test_partial_route_month_is_unavailable_not_filled():
    capture = deepcopy(read_json(OUTPUT / 'st-fergus-route-observations.json'))
    primary = next(row for row in capture['records'] if row['points'])
    primary['points'].pop('2026-01-01 00:00:00')
    reference = route_reference(capture, '2026-11')
    assert reference['normal_throughput_mcm_d'] is None
    assert '2026-01' in reference['incomplete_months']


def test_route_nonbinding_and_binding_endpoints_remain_separate_from_production(result):
    route = result['route_diagnostics']
    assert route['scenarios'][0]['monthly_displaced_route_throughput_mcm_d'] == 0
    assert route['scenarios'][1]['monthly_displaced_route_throughput_mcm_d'] == pytest.approx(.3766666666666666)
    assert route['physical_loss_mcm_d'] is None
    assert route['reference']['zero_days'] == 138
    for row in route['scenarios']:
        assert row['physical_production_loss_mcm_d'] is None
        assert row['monthly_displaced_route_throughput_mcm_d'] == pytest.approx(statistics.mean(day['loss_mcm_d'] for day in row['daily']))


def test_historical_extension_has_identical_cohort_and_no_holdout(result):
    evaluation = result['aasta_evaluation']
    assert len(evaluation['exclusions']) == 23
    assert {row['method'] for row in evaluation['comparisons']} == {'persistence', 'fixed80', 'p90_12m'}
    assert {row['target'] for row in evaluation['comparisons']} == {'2024-01'}
    for row in evaluation['comparisons']:
        assert row['target'] < '2026'
        assert all(month < row['target'] for month in row['normal_reference']['reference_months'])
    assert all(row['cases'] == 0 and row['MAE'] is None for row in evaluation['leave_one_pair_out'])


def test_expanded_contract_validates_without_mutating_v1(result):
    original = read_json(BASELINE / 'results.json')['contract']
    rebuilt = expanded_contract(original, result['point_inventory'])
    assert validate_universe_contract(rebuilt) == result['contract']
    assert len(original['nodes']) == 22
    assert original['schema_version'].endswith('-v1')


@pytest.mark.parametrize('corruption', ['unknown_zero', 'wrong_denominator', 'missing_date', 'duplicate_node', 'national_sum'])
def test_consumer_contract_rejects_unknown_and_accounting_errors(result, corruption):
    current = deepcopy(result['contract'])
    node = next(row for row in current['nodes'] if row['node'] == 'Njord')
    if corruption == 'unknown_zero':
        for row in node['daily'] + [node['monthly']]:
            row['estimated_loss_mcm_d'] = 0
    elif corruption == 'wrong_denominator':
        node['monthly']['denominator_calendar_days'] = 29
    elif corruption == 'missing_date':
        node['daily'].pop()
    elif corruption == 'duplicate_node':
        current['nodes'].append(deepcopy(node))
    else:
        current['national_additive_loss_mcm_d'] = 0
    with pytest.raises(ValueError):
        validate_universe_contract(current)

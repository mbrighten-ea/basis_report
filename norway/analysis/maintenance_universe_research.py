"""Reproducible v8 coverage study; source capture is an explicit separate step.

Replay the preserved shadow, inventory discovered identities, and run bounded
scope diagnostics. All losses use the established core and interval merger.
"""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import socket
from unittest.mock import patch

from norway.analysis.maintenance_universe_inputs import OUTPUT, BASELINE
from norway.analysis.maintenance_shadow_inputs import ROOT, read_json, save_json, file_hash
from norway.analysis.maintenance_shadow import calculate_snapshot, capacity_events
from norway.analysis.maintenance_tiers import build_contract, validate_contract
from norway.analysis.maintenance_tiers_research import write_csv, csv_tables, blocked_connection, protected_state
from norway.analysis.maintenance_universe import (
    historical_notices, rich_basis_diagnostics, route_scenarios, compatible_scope, validate_universe_contract,
)
from norway.analysis.maintenance_universe_scopes import (
    EXTRA_POINTS, INFRASTRUCTURE, RICH_GROUPS, evidence_rows,
)
from norway.analysis.maintenance_throughput import normal_throughput, preceding_months, field_month_effects, error_statistics
from norway.analysis.maintenance_throughput_research import load_monthly_rates, load_events
from norway.analysis.maintenance_impact_reconciliation import frames, month_touched, anomaly_audit, calendar_days
from norway.site_impacts import triplets


V5 = ROOT / 'outputs/norway_review/maintenance-states_20261117-v5'


def point_inventory(snapshot, contract, historical, ledger):
    mappings = {row['asset']: row for row in snapshot['node_mappings']}
    nodes = {row['node']: row for row in contract['nodes']}
    notices = contract['notice_benchmarks']
    points = sorted(set(mappings) | {row['point'] for row in historical} | {row['node'] for row in notices})
    rows = []
    for point in points:
        mapping = mappings.get(point, {})
        node = nodes.get(point)
        old = [row for row in historical if row['point'] == point]
        current = [row for row in notices if row['node'] == point]
        # Use the already validated notice flag, never a status-text heuristic.
        positive = [row['event_id'] for row in ledger if row['asset'] == point and row['positive_restriction']]
        extra = EXTRA_POINTS.get(point)
        fields = RICH_GROUPS.get(point, mapping.get('connected_fields', extra[1] if extra else []))
        dependencies = mapping.get('dependencies', extra[2] if extra else [])
        kind = extra[0] if extra else ('processing' if point in ('Kårstø', 'Kollsnes', 'Nyhamna') else
                                      'exit' if point == 'St Fergus' else 'rich_entry' if point in RICH_GROUPS else 'production_entry')
        reason = extra[3] if extra else mapping.get('reason')
        evidence = extra[4] if extra else ['publication', 'transport']
        if point in RICH_GROUPS:
            evidence += [{'Åsgard': 'asgard', 'Kristin': 'kristin', 'Njord': 'njord'}[point], 'rich_factor', 'karsto']
            reason = 'Connected marketed-production group is available, but field-specific rich/dry reconciliation or same-basis inlet flow is missing. Partial restrictions cannot be converted from dry gas by identity.'
        if point == 'St Fergus':
            dependencies = ['Vesterled', 'OGT', 'Statpipe alternative', 'FUKA receiving boundary (UK)', 'FLAGS/SEGAL is separate']
            evidence = ['publication', 'stfergus', 'ogt', 'vesterled']
            reason = 'Vesterled nominations support a conditional route sensitivity. Dated alternative-route spare capacity, sustainable counterfactual and Norwegian upstream attribution remain unresolved.'
        if point == 'Aasta Hansteen':
            evidence = ['aasta', 'publication']
            reason = 'Conditional single-field gas proxy, already used as a Nyhamna feed. New pre-2026 evaluation adds a downstream gate; current capability reflects decline after 2024. No current notice is inferred.'
        retained = [{'field': row['field'], 'deduction_cell': row['deduction_cell'],
                     'workbook_source_cell': row['source_cell'], 'effective_deduction_mcm_d': row['effective_deduction_mcm_d'],
                     'quantity_role': 'Existing workbook forecast assumption; not independently validated physical loss'}
                    for row in mapping.get('workbook_field_paths', [])]
        method = node['method'] if node else 'unknown' if positive else 'inactive'
        treatment = method
        if method == 'unknown' and positive and retained:
            treatment = 'retain_existing_forecast_assumption'
        assessment = ('Physical estimate' if method == 'physical' else 'Conditional physical estimate' if method == 'conditional_physical'
                      else 'Not assessed' if positive else 'Inactive / no positive captured restriction')
        rows.append({'node': point, 'node_type': kind, 'in_v7_mapping': point in mappings,
                     'connected_fields': fields, 'mapping_completeness': 'Reviewed group; volume basis unresolved' if point in RICH_GROUPS else
                     'Retained research scope' if node and node['physical_method_available'] else 'Known associations only; inactive host feeds not exhaustively audited',
                     'dependencies': dependencies, 'catalogue_notice_count': len(old),
                     'catalogue_non_dismissed_notice_count': sum(row['status'] != 'Dismissed' for row in old),
                     'catalogue_dismissed_notice_count': sum(row['status'] == 'Dismissed' for row in old),
                     'current_notice_ids': [row['notice_id'] for row in current], 'positive_notice_ids': positive,
                     'activity': 'positive_restriction' if positive else 'zero_only_notice' if current else 'no_current_notice',
                     'assessment': assessment, 'method': method, 'forecast_treatment': treatment,
                     'physical_loss_mcm_d': node['monthly']['physical_loss_mcm_d'] if node else None,
                     'fixed80_benchmark_mcm_d': node['monthly']['fixed80_benchmark_mcm_d'] if node else
                     sum(row['isolated_fixed80_benchmark_mcm_d'] or 0 for row in current) if len(current) <= 1 else None,
                     'fallback_scope_eligible': node['fallback']['scope_eligible'] if node else False,
                     'fallback_selected': method == 'fixed80_fallback', 'retained_workbook_assumptions': retained,
                     'workbook_maintenance_cells': mapping.get('workbook_inputs', []),
                     'excel_comparison_compatible': node['excel_comparison']['compatible'] if node else False,
                     'reason': reason, 'evidence_ids': evidence,
                     'required_next_input': ('Dated rich-gas factor or matched inlet throughput plus group allocation' if point in RICH_GROUPS else
                                             'Dated route spare capacity and upstream allocation' if kind == 'exit' else
                                             'Existing conditional assumptions and dated observations remain visible' if node and node['physical_method_available'] else
                                             'Validate node boundary and connected group before the next positive notice'),
                     'aggregation_allowed': False, 'operational_adjustment_eligible': False})
    return rows


def expanded_contract(base, inventory):
    """V2 adds discovered nodes; existing v1 calculations remain unchanged.

    Forecast retention is a separate policy field. It never populates a physical
    estimate or a fallback value with an Excel amount.
    """
    contract = deepcopy(base)
    contract['schema_version'] = 'norway-maintenance-shadow-contract-v2-research'
    nodes = {node['node']: node for node in contract['nodes']}
    for point in inventory:
        name = point['node']
        if name not in nodes:
            monthly = {key: None for key in ('technical_capacity_mcm_d', 'available_capacity_mcm_d', 'physical_loss_mcm_d',
                                           'fallback_estimate_mcm_d', 'estimated_loss_mcm_d', 'incremental_network_loss_mcm_d',
                                           'K_elapsed_mcm_d', 'K_remaining_mcm_d', 'delta_known_mcm_d')}
            monthly.update({'denominator_calendar_days': len(calendar_days(base['month'])),
                            'fixed80_benchmark_mcm_d': point['fixed80_benchmark_mcm_d']})
            daily = [{'date': day, **{key: None for key in ('technical_capacity_mcm_d', 'available_capacity_mcm_d',
                       'normal_throughput_mcm_d', 'physical_loss_mcm_d', 'fallback_estimate_mcm_d', 'estimated_loss_mcm_d',
                       'production_without_maintenance_mcm_d', 'production_with_maintenance_mcm_d', 'binding_fraction')},
                      'fixed80_benchmark_mcm_d': point['fixed80_benchmark_mcm_d'], 'binding_status': 'unknown'}
                     for day in calendar_days(base['month'])]
            nodes[name] = {'node': name, 'active': bool(point['positive_notice_ids']), 'method': point['method'],
                           'assessment_status': point['assessment'], 'scope_classification': 'Not assessed',
                           'capacity_definition': point['node_type'] + '; no reviewed production-capacity equivalence',
                           'volume_basis': 'Unreconciled production basis; raw notice units remain in the notice ledger',
                           'physical_method_available': False, 'normal_throughput_mcm_d': None,
                           'normal_throughput_reference': {}, 'production_source_ids': [],
                           'notice_ids': point['current_notice_ids'], 'feed_references': {},
                           'material_assumptions': [point['reason']], 'required_inputs': [point['required_next_input']],
                           'freshness_warnings': ['No matched production reference established'],
                           'fallback': {'scope_eligible': False, 'available': False, 'monthly_loss_mcm_d': None,
                                        'reason': point['reason']}, 'monthly': monthly, 'daily': daily,
                           'excel_comparison': {'compatible': False, 'embedded_deduction_mcm_d': None, 'reason': 'No compatible registered comparison'},
                           'aggregation_allowed': False, 'operational_adjustment_eligible': False,
                           'accounting_basis': 'standalone_route_or_node_unassessed', 'reason': point['reason']}
        nodes[name].update({'connected_fields': point['connected_fields'], 'dependencies': point['dependencies'],
                            'scope_review_v8': point, 'forecast_treatment': point['forecast_treatment']})
    contract['nodes'] = [nodes[name] for name in sorted(nodes)]
    contract['coverage_v7_preserved'] = contract.pop('coverage')
    contract['coverage'] = coverage(inventory, base)
    contract['execution'] = 'Offline v7 physical replay plus separately dated v8 discovery/diagnostics; no automatic refresh or production adoption'
    return contract


def coverage(inventory, base):
    positive = [row for row in inventory if row['positive_notice_ids']]
    return {'total_relevant_points_inventoried': len(inventory), 'v7_mapped_nodes': 22,
            'additional_points': [row['node'] for row in inventory if not row['in_v7_mapping']],
            'points_with_current_notices': sum(bool(row['current_notice_ids']) for row in inventory),
            'positive_active_points': len(positive), 'current_notices': len(base['notice_benchmarks']),
            'positive_notices': base['coverage']['physical_notice_coverage']['positive_notices'],
            'covered_positive_notices': base['coverage']['physical_notice_coverage']['covered_positive_notices'],
            'supported_physical_active_points': sum(row['method'] == 'physical' for row in positive),
            'conditional_physical_active_points': sum(row['method'] == 'conditional_physical' for row in positive),
            'eligible_reserve_fallback_points': [row['node'] for row in inventory if row['fallback_scope_eligible']],
            'selected_fallback_points': [row['node'] for row in inventory if row['fallback_selected']],
            'retained_forecast_only_active_points': [row['node'] for row in positive if row['forecast_treatment'] == 'retain_existing_forecast_assumption'],
            'unknown_without_forecast_active_points': [row['node'] for row in positive if row['forecast_treatment'] == 'unknown'],
            'unassessed_physical_active_points': [row['node'] for row in positive if row['physical_loss_mcm_d'] is None],
            'no_current_notice_points': sum(row['activity'] == 'no_current_notice' for row in inventory),
            'zero_only_notice_points': [row['node'] for row in inventory if row['activity'] == 'zero_only_notice'],
            'catalogue_non_dismissed_points': sum(row['catalogue_non_dismissed_notice_count'] > 0 for row in inventory),
            'denominator_limit': 'All points discovered in bounded 2023-2026 event metadata, pinned November notices and workbook mappings; not an exhaustive list of all producing fields or sub-threshold/unpublished maintenance.'}


def evaluate_aasta(folder):
    """One predeclared mapping extension; frozen gates before computing errors."""
    capture = read_json(folder / 'aasta-capacity-pre2026.json')
    events, warnings = triplets(capture['records'], capture['retrieved_at'])
    anomalies = anomaly_audit(capture)
    old_events, old_anomalies, _ = load_events()
    historical = read_json(V5 / 'production-historical-pre2026.json')
    rates, provenance, invalid = load_monthly_rates(historical['records'])
    observed = rates['AASTA HANSTEEN']
    asset = 'Aasta Hansteen'
    scope = compatible_scope('Conditional Aasta Hansteen named-field marketed-gas proxy; Polarled/Nyhamna downstream excluded when restricted')
    comparisons, exclusions, effects = [], [], []
    cached = {}

    def month_frames(month, ceiling=None):
        key = (month, ceiling)
        if key not in cached:
            cached[key] = frames(events, month, {asset: ceiling} if ceiling else None)
        return cached[key]

    for target in [f'{year}-{month:02}' for year in (2024, 2025) for month in range(1, 13)]:
        prior = preceding_months(target, 1)[0]
        reasons = []
        try:
            six_max = normal_throughput(observed, target, 'rolling_max')['normal_throughput_mcm_d']
            reference = normal_throughput(observed, target, 'p90', window_months=12)
            if target not in observed or prior not in observed:
                raise ValueError('Missing reference or target production')
        except ValueError as error:
            exclusions.append({'asset': asset, 'target': target, 'reasons': [str(error)]})
            continue
        touched = [row['event_id'] for row in anomalies if any(month_touched(row, month) for month in (prior, target))]
        if touched:
            reasons.append('Signed recovery or invalid absolute capacity: ' + ', '.join(touched))
        ceilings = [month_frames(month)[1].get(asset) for month in (prior, target)]
        present = [ceiling for ceiling in ceilings if ceiling is not None]
        if not present:
            reasons.append('No notified absolute ceiling within pair')
        elif len(present) == 2 and min(present) / max(present) < .95:
            reasons.append('Monthly notified ceilings differ by over 5%')
        if present and six_max > max(present) + 1e-9:
            reasons.append('Prior six-month maximum exceeds pair ceiling; v3 gate retained')
        if present and reference['normal_throughput_mcm_d'] > max(present) + 1e-9:
            reasons.append('Prior strict annual P90 exceeds pair ceiling')
        downstream = any(event['asset'] == 'Nyhamna' and any(
            stamp.tz_convert('Europe/Oslo').strftime('%Y-%m') in (prior, target) and value > 0
            for stamp, value in event['unavailable'].items()) for event in old_events)
        downstream_invalid = any(row['asset'] == 'Nyhamna' and any(month_touched(row, month) for month in (prior, target)) for row in old_anomalies)
        if downstream or downstream_invalid:
            reasons.append('Nyhamna restriction/invalid capacity in pair; upstream attribution unverified')
        if reasons:
            exclusions.append({'asset': asset, 'target': target, 'reference': prior, 'reasons': reasons, 'ceilings': ceilings})
            continue
        ceiling = max(present)
        pair = [field_month_effects(month_frames(month, ceiling)[0], month, asset, ceiling,
                                   reference['normal_throughput_mcm_d'], scope) for month in (prior, target)]
        deltas = {'persistence': 0., 'fixed80': .8 * (pair[0]['monthly_unavailable_capacity_mcm_d'] - pair[1]['monthly_unavailable_capacity_mcm_d']),
                  'p90_12m': pair[0]['monthly_loss_mcm_d'] - pair[1]['monthly_loss_mcm_d']}
        for method, delta in deltas.items():
            prediction = observed[prior] + delta
            comparisons.append({'asset': asset, 'target': target, 'reference': prior, 'method': method,
                                'prediction_mcm_d': prediction, 'observed_target_mcm_d': observed[target],
                                'observed_reference_mcm_d': observed[prior], 'change_mcm_d': delta,
                                'error_mcm_d': prediction - observed[target], 'normal_reference': reference,
                                'technical_capacity_mcm_d': ceiling,
                                'target_observed_above_ceiling': observed[target] > ceiling,
                                'change_type': 'recovery' if deltas['fixed80'] > 1e-9 else 'restriction' if deltas['fixed80'] < -1e-9 else 'unchanged'})
        effects.extend({'target_origin': target, **effect} for effect in pair)
    metrics = [{'method': method, 'asset': asset, 'unit': 'monthly-average mcm/d',
                **error_statistics([row['error_mcm_d'] for row in comparisons if row['method'] == method])}
               for method in ('persistence', 'fixed80', 'p90_12m')]
    influence = [{'removed_target': target, 'method': method,
                  **error_statistics([row['error_mcm_d'] for row in comparisons if row['method'] == method and row['target'] != target])}
                 for target in sorted({row['target'] for row in comparisons}) for method in ('persistence', 'fixed80', 'p90_12m')]
    return {'asset': asset, 'classification': 'Conditional historical mapping proposal', 'comparisons': comparisons,
            'metrics': metrics, 'exclusions': exclusions, 'monthly_effects': effects, 'leave_one_pair_out': influence,
            'source_warnings': warnings, 'capacity_anomalies': anomalies,
            'production_provenance': [row for row in provenance if row['field'] == 'AASTA HANSTEEN'],
            'invalid_production': [row for row in invalid if row['field'] == 'AASTA HANSTEEN'],
            'limitations': 'Revised-history retrospective; no origin-known schedule/publication-lag reconstruction. Nyhamna restriction/anomaly pairs excluded. No 2026 fitting or scoring. Annual capability can overstate declining expected output.'}


def run(folder=OUTPUT):
    receipt = folder / 'verification.json'
    if receipt.exists() and read_json(receipt).get('status') == 'Passed':
        raise FileExistsError('Preserve completed v8 runs; select a new captured folder')
    if not (folder / 'safety-before.json').exists():
        # A new offline replay folder contains copied captures only. Preserve
        # earlier runs and operational files before creating its derived outputs.
        save_json(folder / 'safety-before.json', protected_state())
    snapshot = read_json(folder / 'raw-snapshot.json')
    baseline = read_json(BASELINE / 'results.json')
    with patch.object(socket.socket, 'connect', blocked_connection), patch.object(socket, 'create_connection', blocked_connection):
        calculation = calculate_snapshot(snapshot)
        contract = validate_contract(build_contract(calculation, snapshot))
        if calculation != baseline['calculation'] or contract != baseline['contract']:
            raise ValueError('Pinned v7 physical calculation/contract must reproduce exactly')
        historical = historical_notices(read_json(folder / 'historical-point-catalogue.json')['records'] +
                                        read_json(folder / 'current-year-point-catalogue.json')['records'])
        events, ledger, _, _ = capacity_events(snapshot)
        inventory = point_inventory(snapshot, contract, historical, ledger)
        expanded = validate_universe_contract(expanded_contract(contract, inventory))
        rich = rich_basis_diagnostics(snapshot, events)
        route = route_scenarios(snapshot, events, read_json(folder / 'st-fergus-route-observations.json'))
        evaluation = evaluate_aasta(folder)
    field_catalogue = read_json(ROOT / 'outputs/norway_review/maintenance-throughput_20261116-v3/field-catalogue.json')
    field_sources = {row['fields']['source_obj']['discovery_field_name']: row['sid'] for row in field_catalogue['records']
                     if row['fields'].get('source_obj', {}).get('discovery_field_name')}
    # Refreshed constituent records have stronger field identity metadata than
    # legacy catalogue aliases. Retain absent identities as null in the ledger.
    field_sources.update({row['fields']['source_obj']['discovery_field_name']: row['sid']
                          for capture in snapshot['production'] for row in capture['records']})
    fields = sorted({field for point in inventory for field in point['connected_fields']})
    field_inventory = [{'field': field, 'connected_points': [point['node'] for point in inventory if field in point['connected_fields']],
                        'marketed_source_id': field_sources.get(field),
                        'warning': 'Association only; repeated membership is not additive production. Source identity does not establish inlet equivalence.'} for field in fields]
    infrastructure = [{'pipeline_or_route': name, 'from': upstream, 'to': downstream, 'basis': basis,
                       'independently_notified_point': False, 'evidence_id': 'transport', 'spare_capacity_verified': False,
                       'production_loss_mcm_d': None} for name, upstream, downstream, basis in INFRASTRUCTURE]
    prior_evaluation = read_json(V5 / 'results.json')['evaluation']
    result = {'version': 'maintenance-universe-v8', 'research_only': True, 'created_at': datetime.now(timezone.utc).isoformat(),
              'month': snapshot['month'], 'as_of': snapshot['as_of'], 'contract': expanded, 'calculation': calculation,
              'baseline_reconciliation': {'v7_calculation_exact': True, 'v7_contract_exact_before_extension': True,
                                          'v7_results_sha256': file_hash(BASELINE / 'results.json')},
              'point_inventory': inventory, 'field_inventory': field_inventory, 'infrastructure': infrastructure,
              'historical_notice_inventory': historical, 'scope_evidence': evidence_rows(),
              'rich_basis_diagnostics': rich, 'route_diagnostics': route, 'aasta_evaluation': evaluation,
              'preserved_evaluation': {'source': str((V5 / 'results.json').relative_to(ROOT)),
                                       'metrics': [row for row in prior_evaluation['metrics'] if row['cohort'] == 'strict' and row['method'] in ('persistence', 'fixed80', 'p90_12m')],
                                       'status': 'Inherited v5 scores; new Aasta mapping is a separate cohort, never pooled as a national score'},
              'discovery_provenance': {name: {'sha256': file_hash(folder / (name + '.json')),
                                            **{key: read_json(folder / (name + '.json')).get(key) for key in ('query', 'retrieved_at', 'outcome', 'purpose')}}
                                       for name in ('historical-point-catalogue', 'current-year-point-catalogue', 'gassco-flow-catalogue', 'aasta-capacity-pre2026', 'st-fergus-route-observations')},
              'decision': {'new_active_production_point_estimates': [], 'new_fallback_eligible_points': [],
                           'proposed_extensions': ['Full discovered point visibility', 'Conditional Aasta historical mapping', 'Rich-gas binding thresholds', 'St Fergus route sensitivities'],
                           'operational_approval': False, 'national_additive_loss_mcm_d': None}}
    save_json(folder / 'results.json', result)
    save_json(folder / 'dashboard-shadow.json', expanded)
    save_json(folder / 'scope-evidence.json', result['scope_evidence'])
    tables = {'point-inventory': inventory, 'field-mapping': field_inventory, 'infrastructure': infrastructure,
              'historical-notice-inventory': historical, 'notice-ledger': calculation['notice_ledger'],
              'historical-comparisons': evaluation['comparisons'], 'historical-exclusions': evaluation['exclusions'],
              'historical-metrics': evaluation['metrics'],
              'rich-basis-thresholds': [{'asset': row['asset'], 'dry_group_capability_mcm_d': row['reference']['normal_throughput_mcm_d'], **state}
                                        for row in rich['groups'] for state in row['states']]}
    tables.update({key: value for key, value in csv_tables(expanded).items() if key not in ('route-exit-items',)})
    for name, rows in tables.items():
        write_csv(folder / (name + '.csv'), rows)
    from norway.analysis.maintenance_universe_report import render
    render(folder)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    folder = args.output.resolve()
    if folder.parent != ROOT / 'outputs/norway_review':
        raise ValueError('Use a flat research run under outputs/norway_review')
    result = run(folder)
    print(result['contract']['coverage'])


if __name__ == '__main__':
    main()

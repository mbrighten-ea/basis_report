"""V8 scope diagnostics around the existing physical/interval calculation.

No retrieval or rendering. Unknown production effects remain null. Capacity
envelopes and route-nomination scenarios have different quantity roles and must
never be selected as production adjustments.
"""
from collections import defaultdict
import math
import statistics

from norway.analysis.maintenance_impact_reconciliation import calendar_days, frames
from norway.analysis.maintenance_throughput import normal_throughput, field_month_effects
from norway.analysis.maintenance_throughput_research import aggregate_fields
from norway.analysis.maintenance_universe_scopes import canonical_point, RICH_GROUPS


def historical_notices(records):
    """Deduplicate capacity kinds by event, node and latest revision/publication.

    Metadata discovery contains no capacity values. Counts describe identities,
    including explicitly dismissed notices, not validated positive outages.
    """
    latest = {}
    for record in records:
        meta = record['fields']['source_obj']
        point = canonical_point(meta['affected_asset_or_unit'])
        key = (point, meta['event_id'])
        rank = (int(meta['revision']), meta['publication_date_time'])
        row = latest.get(key)
        if row is None or rank > row['rank']:
            row = {'point': point, 'notice_id': key[1], 'rank': rank, 'revision': int(meta['revision']),
                   'published_at': meta['publication_date_time'], 'status': meta.get('event_status'),
                   'table': meta['table'], 'type': meta.get('type_of_unavailability'), 'source_ids': []}
            latest[key] = row
        if rank == row['rank']:
            row['source_ids'].append(record['sid'])
    return [{key: value for key, value in row.items() if key != 'rank'}
            for _, row in sorted(latest.items())]


def descriptive_field_rates(snapshot):
    """Validate the captured marketed-gas unit before descriptive conversion.

    This includes permitted 2026 observations for capability only. Historical
    evaluation uses its separate pre-2026 capture and loader.
    """
    values, sources, exclusions = {}, {}, []
    for capture in snapshot['production']:
        for record in capture['records']:
            fields = record['fields']
            if (fields.get('unit'), fields.get('frequency'), fields.get('energy_product')) != ('bcm', 'monthly', 'natural_gas'):
                raise ValueError('Incompatible marketed-production metadata')
            name = fields['source_obj']['discovery_field_name']
            sources[name] = {'sid': record['sid'], 'retrieved_at': capture['retrieved_at'],
                             'publication_vintage': capture.get('publication_vintage')}
            observations = values.setdefault(name, {})
            for stamp, value in record['points'].items():
                month = stamp[:7]
                if month >= snapshot['month']:
                    continue
                if not math.isfinite(value) or value < 0:
                    exclusions.append({'field': name, 'month': month, 'value_bcm': value,
                                       'reason': 'Invalid observation excluded, never imputed'})
                    continue
                observations[month] = 1000 * value / len(calendar_days(month))
    return values, sources, exclusions


def group_capability(field_rates, sources, fields):
    combined = aggregate_fields(field_rates, fields)
    latest = max(combined, default=None)
    result = {'fields': fields, 'sources': [sources.get(field) for field in fields],
              'last_observation_month': latest, 'normal_throughput_mcm_d': None,
              'quantity_role': 'Marketed dry-gas group capability diagnostic, not inlet throughput',
              'reference': None, 'reason': None}
    if latest is None:
        result['reason'] = 'Missing comparable constituent observations; no zero filling'
        return result
    year, month = map(int, latest.split('-'))
    origin = f'{year + (month == 12):04}-{month % 12 + 1:02}'
    try:
        reference = normal_throughput(combined, origin, 'p90', window_months=12)
        result.update({'reference': reference, 'normal_throughput_mcm_d': reference['normal_throughput_mcm_d']})
    except ValueError as error:
        result['reason'] = str(error)
    return result


def compatible_scope(explanation):
    return {'compatible': True, 'status': 'Conditional research diagnostic', 'explanation': explanation,
            'production_unit': 'mcm/d', 'capacity_unit': 'mcm/d'}


def restriction_envelope(events, month, asset):
    """Maximum same-basis throughput loss, not a marketed production estimate.

    Q=C makes every merged absolute restriction binding in the shared engine.
    The resulting U envelope is an upper scenario in the notice's own volume
    basis. It does not supply missing scope, dry-gas conversion or routing.
    """
    own = [event for event in events if event['asset'] == asset]
    if not own:
        return None
    ceiling = max(event.get('absolute_reference_ceiling') or max(event['technical'].values()) for event in own)
    intervals, _ = frames(own, month, {asset: ceiling})
    effect = field_month_effects(intervals, month, asset, ceiling, ceiling,
                                compatible_scope('Saturated own-capacity envelope only; not production'))
    return {'asset': asset, 'unit': 'mcm/d in notified node basis',
            'quantity_role': 'Same-basis saturated restriction scenario; not a production estimate',
            'technical_capacity_mcm_d': ceiling, 'monthly_upper_node_throughput_loss_mcm_d': effect['monthly_loss_mcm_d'],
            'physical_production_loss_mcm_d': None, 'daily': effect['daily'],
            'notice_allocation_monthly_mcm_d': effect['notice_allocation_monthly_mcm_d'],
            'aggregation_allowed': False, 'operational_adjustment_eligible': False}


def rich_basis_diagnostics(snapshot, events):
    rates, sources, invalid = descriptive_field_rates(snapshot)
    groups = []
    for asset, fields in RICH_GROUPS.items():
        reference = group_capability(rates, sources, fields)
        normal = reference['normal_throughput_mcm_d']
        notices = []
        for event in events:
            if event['asset'] != asset:
                continue
            states = sorted({(event['technical'][stamp], available)
                             for stamp, available in event['available'].items() if event['unavailable'][stamp] > 0})
            for ceiling, available in states:
                notices.append({'notice_id': event['event_id'], 'technical_capacity_mcm_d': ceiling,
                                'available_capacity_mcm_d': available,
                                'rich_to_dry_binding_threshold': available / normal if normal else None,
                                'rich_to_dry_ceiling_threshold': ceiling / normal if normal else None})
        groups.append({'asset': asset, 'reference': reference, 'states': notices,
                       'physical_loss_mcm_d': None,
                       'interpretation': 'If inlet Q=alpha*dry Q on a matched group, a restriction binds when alpha>A/dry Q. Alpha is unknown; no numeric conversion is selected. C/dry Q is the threshold at which the counterfactual reaches C.',
                       'blocker': 'Missing field/group rich-to-dry factors or same-basis metered inlet observations; proportional group allocation and cross-node gas lift are not verified.',
                       'capacity_envelope': restriction_envelope(events, snapshot['month'], asset)})
    return {'groups': groups, 'excluded_observations': invalid}


def route_reference(capture, month):
    """One nomination stream, never summed with aliases or called metered flow.

    The existing adapter averages intraday rate-like values into Oslo dates.
    Provider metadata says mcm, while the published series is daily nomination
    volume; interpretation as a daily rate equivalent is explicit/conditional.
    """
    candidates = [record for record in capture['records'] if record['points']]
    if len(candidates) != 1:
        return {'normal_throughput_mcm_d': None, 'reason': 'Expected one nonempty alias; scope must be reviewed'}
    record = candidates[0]
    fields = record['fields']
    if fields.get('unit') != 'mcm' or fields.get('frequency') != 'intraday':
        raise ValueError('Unreviewed route source unit/frequency')
    by_month = defaultdict(dict)
    for stamp, value in record['points'].items():
        day = stamp[:10]
        if day[:7] >= month:
            continue
        if not math.isfinite(value) or value < 0:
            raise ValueError('Invalid route observation; never repaired')
        if day in by_month[day[:7]]:
            raise ValueError('Duplicate local date in route capture')
        by_month[day[:7]][day] = value
    monthly, incomplete = {}, []
    for name, days in by_month.items():
        if sorted(days) == calendar_days(name):
            monthly[name] = statistics.mean(days.values())
        else:
            incomplete.append(name)
    try:
        reference = normal_throughput(monthly, month, 'p90', window_months=12)
    except ValueError as error:
        reference = {'normal_throughput_mcm_d': None, 'reason': str(error)}
    return {**reference, 'sid': record['sid'], 'retrieved_at': capture['retrieved_at'],
            'source_unit': fields['unit'], 'source_metadata': fields,
            'transformation': 'Existing @localize:Europe/Oslo@A:d; complete local-date month means; prior 12-month P90',
            'monthly_nomination_rate_equivalent_mcm_d': monthly, 'incomplete_months': incomplete,
            'maximum_daily_nomination_mcm_d': max((value for days in by_month.values() for value in days.values()), default=None),
            'zero_days': sum(value == 0 for days in by_month.values() for value in days.values()),
            'quantity_role': 'Nominated Vesterled route capability proxy; not Norwegian production or verified unconstrained throughput',
            'publication_vintage_verified': False, 'empty_alias_ids': [row['sid'] for row in capture['records'] if not row['points']]}


def route_scenarios(snapshot, events, capture):
    reference = route_reference(capture, snapshot['month'])
    envelope = restriction_envelope(events, snapshot['month'], 'St Fergus')
    scenarios = []
    if envelope:
        own = [event for event in events if event['asset'] == 'St Fergus']
        ceiling = envelope['technical_capacity_mcm_d']
        intervals, _ = frames(own, snapshot['month'], {'St Fergus': ceiling})
        for method, normal in (('prior_12m_monthly_p90', reference.get('normal_throughput_mcm_d')),
                               ('maximum_daily_nomination_diagnostic', reference.get('maximum_daily_nomination_mcm_d'))):
            if normal is None:
                continue
            effect = field_month_effects(intervals, snapshot['month'], 'St Fergus', ceiling, normal,
                                        compatible_scope('Vesterled nomination proxy only; not national production'))
            scenarios.append({'method': method, 'normal_route_throughput_mcm_d': normal,
                              'monthly_displaced_route_throughput_mcm_d': effect['monthly_loss_mcm_d'],
                              'no_rerouting_production_loss_scenario_mcm_d': effect['monthly_loss_mcm_d'],
                              'full_rerouting_production_loss_scenario_mcm_d': 0.0,
                              'physical_production_loss_mcm_d': None, 'daily': effect['daily'],
                              'notice_allocation_monthly_mcm_d': effect['notice_allocation_monthly_mcm_d'],
                              'condition': 'Only if nominated volume represents the restricted Norwegian stream, sustainable throughput and same-basis capacity; no/full rerouting are endpoints, not established feasible states.'})
    return {'asset': 'St Fergus', 'reference': reference, 'scenarios': scenarios,
            'capacity_envelope': envelope, 'physical_loss_mcm_d': None,
            'reason': 'Vesterled dry-gas route is identified separately from FUKA and FLAGS/SEGAL. Actual spare capacity on Statpipe and other exits, linepack and upstream attribution are not established.',
            'aggregation_allowed': False}


def validate_universe_contract(contract):
    """Validate the proposed expanded file boundary without a 22-node limit."""
    if contract['schema_version'] != 'norway-maintenance-shadow-contract-v2-research' or not contract['research_only']:
        raise ValueError('Unapproved contract version or use')
    if contract['national_additive_loss_mcm_d'] is not None:
        raise ValueError('No national aggregation is supported')
    nodes = contract['nodes']
    if len({node['node'] for node in nodes}) != len(nodes):
        raise ValueError('Duplicate physical point')
    if len(nodes) != contract['coverage']['total_relevant_points_inventoried']:
        raise ValueError('Coverage denominator differs from the inventory')
    expected_days = calendar_days(contract['month'])
    for node in nodes:
        if node['method'] not in ('physical', 'conditional_physical', 'fixed80_fallback', 'unknown', 'inactive'):
            raise ValueError('Unrecognised method')
        if node['aggregation_allowed'] or node['operational_adjustment_eligible']:
            raise ValueError('Scope diagnostics cannot authorise production adoption or addition')
        if [row['date'] for row in node['daily']] != expected_days:
            raise ValueError('Incomplete, duplicate or unordered calendar coverage')
        if node['monthly']['denominator_calendar_days'] != len(expected_days):
            raise ValueError('Incorrect monthly denominator')
        for key in ('physical_loss_mcm_d', 'estimated_loss_mcm_d', 'fallback_estimate_mcm_d', 'fixed80_benchmark_mcm_d'):
            daily = [row[key] for row in node['daily']]
            monthly = node['monthly'][key]
            if any(value is None for value in daily):
                if monthly is not None:
                    raise ValueError('Unknown daily effect became known monthly effect')
            elif monthly is None or not math.isclose(monthly, statistics.mean(daily), abs_tol=1e-9):
                raise ValueError('Daily/monthly reconciliation failed')
            if any(value is not None and (not math.isfinite(value) or value < 0) for value in (*daily, monthly)):
                raise ValueError('Invalid negative or nonfinite loss')
        if node['method'] in ('unknown', 'inactive') and node['monthly']['estimated_loss_mcm_d'] is not None:
            raise ValueError('Unknown production cannot be zero or a retained Excel deduction')
        if node['method'] in ('physical', 'conditional_physical') and node['monthly']['physical_loss_mcm_d'] is None:
            raise ValueError('Physical tier lacks a calculation')
        if node['method'] != 'fixed80_fallback' and node['monthly']['fallback_estimate_mcm_d'] is not None:
            raise ValueError('Benchmark is not automatically an eligible fallback')
    return contract

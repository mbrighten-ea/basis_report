"""Authoritative production-maintenance assembly, independent of I/O and UI.

The interval engine calculates losses. This module selects evidenced references
and disjoint production streams, then hands their profile to the existing MTD
accounting. Route displacement is retained separately from production loss.
"""
from copy import deepcopy
import math
import statistics

import pandas as pd

from . import field_construction, production
from .maintenance_backend import attributed_profiles, summarize_streams
from .maintenance_references import workbook_references, group_reference
from .site_impacts import utc
from .workbooks import month_row
from .analysis.maintenance_accounting import month_dates, timing_account
from .analysis.maintenance_assumptions import converted_effect
from .analysis.maintenance_impact_reconciliation import frames, physical, FEEDS
from .analysis.maintenance_shadow import capacity_events, operating_references
from .analysis.maintenance_shadow_inputs import production_source_rows, production_refresh_summary
from .analysis.maintenance_tiers import capacity_benchmark, fallback_scope, notice_benchmarks
from .analysis.maintenance_universe import descriptive_field_rates, group_capability
from .analysis.maintenance_universe_scopes import EXTRA_POINTS, RICH_GROUPS

VERSION = 'production-maintenance-workflow-1'
DIRECT_NODES = ('Dvalin', 'Ormen Lange', 'Visund', 'Oseberg', 'Troll', 'Aasta Hansteen')
# The reference is the current workbook's seven-feed total, found by field name
# and validated (d7a_reference_issues); it is never a fixed number or column.
# It was 14.681454 mcm/d when D7A was reviewed (23/26 Nov workbooks).
D7A_FIELDS = ('SLEIPNER', 'GUNGNE', 'GUDRUN', 'SIGYN', 'GINA KROG', 'UTGARD', 'EIRIN')
D7A_ASSUMPTION = ('Reviewed Sleipner notices assume the D7A local export stream and α=1.00 '
                  'for analyst decision support. Gassco identifies the asset as Sleipner only.')
D7A_ATTRIBUTION = ('The affected meter, connected feeds and gas-volume basis remain unconfirmed. '
                   'The conditional calculation assigns the restriction to the seven local marketed feeds '
                   'and excludes transit through the riser.')
ALPHAS = (.9, 1., 1.1, 1.2)
RICH_ASSUMPTION = ('Matched complete marketed groups; inlet Q=alpha*dry Q and dry loss=inlet loss/alpha. '
    'Central alpha=1.00 is assumed, not measured. Groups are disjoint; no additional induced gas-lift '
    'loss is estimated. Gas-lift/corridor interactions remain an unquantified scenario risk.')


def point_inventory(snapshot, notices):
    points = {r['asset']: deepcopy(r) for r in snapshot['node_mappings']}
    for name, (kind, fields, dependencies, reason, _) in EXTRA_POINTS.items():
        points[name] = dict(asset=name, node_type=kind, connected_fields=fields,
                            dependencies=dependencies, reason=reason, classification='Not assessed')
    for notice in notices:
        name = notice['asset']
        if name not in points:
            points[name] = dict(asset=name, connected_fields=[], dependencies=[], classification='Not assessed',
                node_type='exit' if 'Exit' in notice['source_metadata'].get('table', '') else 'unmapped',
                reason='New notice point: production mapping and capacity basis not established')
    return points


def notice_history(snapshot):
    """Retain cancellations and captured revisions independently of active loss."""
    rows = {}
    for record in snapshot['events']['records']:
        meta = record['fields'].get('source_obj', {})
        key = (meta.get('event_id'), meta.get('affected_asset_or_unit'), meta.get('revision'), meta.get('publication_date_time'))
        row = rows.setdefault(key, {'event_id': key[0], 'raw_node': key[1], 'revision': key[2],
            'published_at': key[3], 'status': meta.get('event_status'),
            'classification': meta.get('type_of_unavailability'), 'description': meta.get('event_description') or meta.get('description'),
            'source_retrieved_at': snapshot['events']['retrieved_at'], 'source_as_of': snapshot['as_of'], 'series': []})
        row['series'].append({'source_id': record['sid'], 'capacity_type': meta.get('capacity_type'),
            'unit': record['fields'].get('unit'), 'first_observation': min(record['points'], default=None),
            'last_observation': max(record['points'], default=None),
            'signed_value_range': [min(record['points'].values()), max(record['points'].values())] if record['points'] else None})
    return list(rows.values())


def stream_record(mapping, effect, month, notices):
    return {'node': mapping['asset'], 'connected_fields': mapping['connected_fields'],
        'quantity_role': 'production', 'volume_basis': 'marketed_equivalent_mcm_d',
        'effect_basis': 'standalone_upstream', 'joint_eligible': True,
        'status': mapping['classification'], **attributed_profiles(effect['intervals'], month, notices)}


# Analyst-approved D7A scope (23 and 26 Nov): (event, revision) -> (start, end, unavailable, available).
# Each entry is the reviewed anchor of an event. A later revision of the same
# event inherits the treatment when only its end changes (27 Nov decision):
# the interval engine then recalculates the loss from the notified hours.
REVIEWED_D7A = {
    ('2026-378',1):('2026-11-22T05:00:00+00:00','2026-11-23T05:00:00+00:00',5.5,7.7),
    ('2026-379',2):('2026-11-24T05:00:00+00:00','2026-11-26T05:00:00+00:00',6.1,7.1)}
D7A_TECHNICAL_MCM_D = 13.2


def d7a_anchor(notice):
    """Reviewed (revision, start, end, unavailable, available) for this event, or None."""
    reviewed = sorted(rev for event, rev in REVIEWED_D7A if event == notice['event_id'])
    if not reviewed:
        return None
    revision = notice['revision'] if notice['revision'] in reviewed else reviewed[-1]
    return (revision, *REVIEWED_D7A[(notice['event_id'], revision)])


def d7a_anchor_changes(notice):
    """Changes that take a Sleipner restriction outside the reviewed D7A treatment.

    Only the end may differ from the reviewed anchor. Start, technical,
    unavailable and available capacity must be unchanged and constant, and the
    revision may not precede the reviewed one. An empty list admits the notice.
    """
    label = f"{notice['event_id']} rev. {notice['revision']:03d}"
    anchor = d7a_anchor(notice)
    if anchor is None:
        return [f'{label} is not a reviewed event']
    revision, start, _, unavailable, available = anchor
    changes = []
    if notice['revision'] < revision:
        changes.append(f'precedes reviewed rev. {revision:03d}')
    if notice['start_utc'] != start:
        changes.append(f"starts {utc_label(notice['start_utc'])} (reviewed {utc_label(start)})")
    for kind, approved in (('Technical Capacity', D7A_TECHNICAL_MCM_D), ('Unavailable Capacity', unavailable),
                           ('Available Capacity', available)):
        values = notice['raw_ranges'].get(kind) or []
        if not values or any(not math.isclose(rate, approved, rel_tol=0., abs_tol=1e-6) for rate in values):
            shown = '–'.join(f'{v:g}' for v in dict.fromkeys(values)) or 'missing'
            changes.append(f'{kind.split()[0].lower()} {shown} mcm/d (reviewed {approved:g})')
    return [label + ': ' + '; '.join(changes)] if changes else []


def reviewed_d7a_notices(notices):
    """Apply the local-feed assumption only to reviewed events, all-or-nothing.

    Every Sleipner restriction must be a reviewed event whose identity, start and
    capacities are unchanged; a duration-only revision is admitted automatically.
    """
    restrictions = [n for n in notices if n['positive_restriction'] or n.get('reference_event_id')]
    if any(d7a_anchor_changes(notice) for notice in restrictions):
        return []
    return restrictions


def d7a_reference_issues(reference, book, month):
    """Validate the current workbook D7A reference without a fixed value or column.

    The seven feeds are found by their row-23 field names. Each must be a
    complete, finite, non-negative mcm/d rate for the month, from a distinct
    column that enters the national aggregate exactly once; otherwise the
    group would leave the accepted aggregation boundary.
    """
    issues = [f'{field} missing from the workbook' for field in reference['missing_fields']]
    components = reference['components']
    for item in components:
        if item.get('unit') != 'mcm/d' or item.get('month') != month:
            issues.append(f"{item['field']} is not a {month} mcm/d rate")
        elif not isinstance(item.get('reference_mcm_d'), (int, float)) or not math.isfinite(item['reference_mcm_d']) \
                or item['reference_mcm_d'] < 0:
            issues.append(f"{item['field']} has no finite non-negative rate")
    columns = [item.get('column') for item in components]
    if len(set(columns)) != len(columns):
        issues.append('feeds share a workbook column')
    if issues:
        return issues
    try:
        row = month_row(book, production.SHEET, 'E', month)
        coefficients = field_construction.aggregate_coefficients(
            book, row, field_construction.component_columns(book, row))
    except (ValueError, KeyError, TypeError) as error:
        return [f'national aggregation boundary could not be verified ({error})']
    for item in components:
        if coefficients.get(item['column']) != 1:
            issues.append(f"{item['field']} ({item['source_cell']}) enters the national total "
                          f"{coefficients.get(item['column'], 0):g} times, not once")
    if not issues and not reference['normal_throughput_mcm_d'] > 0:
        issues.append('seven-feed total is not positive')
    return issues


# Analyst decision, 27 Nov 2026: Gassco notice 2026-380 (Troll) states technical
# 137.3, available 121.3 and unavailable 17.0 mcm/d, but 137.3 - 121.3 = 16.0.
# Provisionally use the explicitly notified unavailable capacity (central) and
# show the implied 16.0 as a sensitivity. This is specific to this notice and
# its exact values; it is not a rule that the larger loss is correct. Any other
# identity failure, or changed values, remains unresolved.
PROVISIONAL_CAPACITY = {
    ('2026-380', 'Troll'): {'technical': 137.3, 'available': 121.3, 'unavailable': 17.0,
                            'central': 'unavailable'},
}
CAPACITY_KINDS = ('Technical Capacity', 'Available Capacity', 'Unavailable Capacity')


def notice_records(snapshot, notice):
    """Raw capacity records of one captured revision, keyed by capacity type."""
    raw_asset = notice['source_metadata'].get('affected_asset_or_unit')
    found = {}
    for record in snapshot['events']['records']:
        meta = record['fields'].get('source_obj', {})
        if (meta.get('event_id'), meta.get('affected_asset_or_unit'), meta.get('publication_date_time')) == \
                (notice['event_id'], raw_asset, notice['published_at']) and str(meta.get('revision')).isdigit() \
                and int(meta['revision']) == notice['revision']:
            found[meta.get('capacity_type')] = record
    return found


def provisional_capacity_events(snapshot, notices, capacity_unknown):
    """Admit an authorised constant capacity inconsistency with a central and alternative basis.

    Units, timezone, hourly alignment and every value must match the authorised
    triplet exactly; anything else stays unresolved. Returns the central events
    and the alternative event per (event, asset) for the sensitivity.
    """
    central, alternatives = [], {}
    for notice in notices:
        basis = PROVISIONAL_CAPACITY.get((notice['event_id'], notice['asset']))
        if basis is None or notice['event_id'] not in capacity_unknown.get(notice['asset'], []):
            continue
        records = notice_records(snapshot, notice)
        if set(records) != set(CAPACITY_KINDS) or any(
                r['fields'].get('unit') not in ('mcm_d', 'mcm/d') or r['fields'].get('timezone') != 'Europe/Oslo'
                for r in records.values()):
            continue
        points = {kind: {utc(t): v for t, v in records[kind]['points'].items()} for kind in CAPACITY_KINDS}
        hours = set(points['Technical Capacity'])
        expected = dict(zip(CAPACITY_KINDS, (basis['technical'], basis['available'], basis['unavailable'])))
        if not hours or any(set(points[kind]) != hours for kind in CAPACITY_KINDS) or any(
                not math.isclose(v, expected[kind], rel_tol=0., abs_tol=1e-9)
                for kind in CAPACITY_KINDS for v in points[kind].values()):
            continue
        technical = points['Technical Capacity']
        notified_u = basis['technical'] - basis['available'] if basis['central'] == 'available' else basis['unavailable']
        alternative_u = basis['unavailable'] if basis['central'] == 'available' else basis['technical'] - basis['available']

        def event(unavailable):
            return {'event_id': notice['event_id'], 'asset': notice['asset'], 'revision': notice['revision'],
                    'publication_at': notice['published_at'], 'metadata': notice['source_metadata'],
                    'sids': notice['source_ids'], 'technical': dict(technical),
                    'unavailable': {t: unavailable for t in technical},
                    'available': {t: technical[t] - unavailable for t in technical},
                    'absolute_reference_ceiling': max(technical.values())}
        central.append(event(notified_u))
        alternatives[(notice['event_id'], notice['asset'])] = event(alternative_u)
        capacity_unknown[notice['asset']].remove(notice['event_id'])
        if not capacity_unknown[notice['asset']]:
            del capacity_unknown[notice['asset']]
        central_label = 'notified unavailable' if basis['central'] == 'unavailable' else 'technical − notified available'
        alternative_label = 'technical − notified available' if basis['central'] == 'unavailable' else 'notified unavailable'
        notice.update(positive_restriction=True,
            capacity_status='Provisional: source capacity identity inconsistent',
            source_inconsistency={'technical_mcm_d': basis['technical'], 'available_mcm_d': basis['available'],
                'unavailable_mcm_d': basis['unavailable'], 'implied_unavailable_mcm_d': basis['technical'] - basis['available'],
                'central_unavailable_mcm_d': notified_u, 'central_basis': central_label,
                'alternative_unavailable_mcm_d': alternative_u, 'alternative_basis': alternative_label,
                'warning': capacity_detail(notice)})
    return central, alternatives


def duration_uncertain(notice):
    """Source remark flags an uncertain duration (kept, never resolved here)."""
    remark = str(notice['source_metadata'].get('remarks') or '').lower()
    return 'uncertain' in remark and 'duration' in remark


def extended_to_month_end(event, month):
    """The same constant restriction persisting from its end to the month end (sensitivity only)."""
    dates = month_dates(month)
    month_end = (pd.Timestamp(dates[-1], tz='Europe/Oslo') + pd.DateOffset(days=1)).tz_convert('UTC')
    last = max(event['technical'])
    extended = deepcopy(event)
    stamp = last + pd.Timedelta(hours=1)
    while stamp < month_end:
        for kind in ('technical', 'available', 'unavailable'):
            extended[kind][stamp] = event[kind][last]
        stamp += pd.Timedelta(hours=1)
    return extended


def target_change(accounting, node, alternative_daily, month, observed_dates):
    """Change in the monthly loss and in delta_known (= target and outlook) if one
    node's profile were replaced, everything else held fixed."""
    stream = next((s for s in accounting['streams'] if s['node'] == node), None)
    if stream is None:
        return None
    total = {day: accounting['daily_loss_mcm_d'][day] - stream['daily_loss_mcm_d'][day] + alternative_daily[day]
             for day in accounting['daily_loss_mcm_d']}
    result = {'monthly_loss_change_mcm_d': statistics.mean(total.values()) - statistics.mean(accounting['daily_loss_mcm_d'].values()),
              'target_change_mcm_d': None}
    if observed_dates and accounting.get('timing') and accounting['timing'].get('delta_known_mcm_d') is not None:
        changed = timing_account(total, month, observed_dates)
        result['target_change_mcm_d'] = changed['delta_known_mcm_d'] - accounting['timing']['delta_known_mcm_d']
    return result


def capacity_detail(notice):
    """State a constant-valued capacity identity failure, e.g. C - A != U.

    Diagnostic only; unresolved notices stay unresolved. Varying or missing
    series return None and keep the generic reason.
    """
    ranges = notice.get('raw_ranges') or {}
    values = [ranges.get(kind) for kind in ('Technical Capacity', 'Available Capacity', 'Unavailable Capacity')]
    if any(not v or v[0] != v[1] for v in values):
        return None
    technical, available, unavailable = (v[0] for v in values)
    if math.isclose(technical - available, unavailable, rel_tol=0., abs_tol=1e-6):
        return None
    return (f"{notice['event_id']} rev. {notice['revision']:03d}: technical {technical:g} − available "
            f"{available:g} = {technical - available:g}, but unavailable is {unavailable:g} mcm/d")


def utc_label(stamp):
    return stamp[8:10]+' Nov '+stamp[11:16]+' UTC' if stamp and stamp[5:7]=='11' else str(stamp)


def d7a_scope_differences(notices):
    """Name how captured Sleipner restrictions differ from the reviewed D7A treatment.

    Diagnostic only: the gate is reviewed_d7a_notices. A changed end is not a
    difference; it is recalculated and disclosed on the admitted notice.
    """
    return [change for notice in notices if notice['positive_restriction'] or notice.get('reference_event_id')
            for change in d7a_anchor_changes(notice)]


def reference_for(mapping, workbook, historical):
    """Prefer a complete workbook group; never complete it with licence guesses."""
    reference = group_reference(mapping['connected_fields'], workbook)
    if reference['normal_throughput_mcm_d'] is not None:
        return reference
    return {**deepcopy(historical), 'workbook_reference_unavailable': reference,
            'selection_reason': 'Complete comparable workbook group unavailable; historical reference retained'}


def incremental_field_profile(events, month, node, group, notices):
    """Use the larger binding loss when a field is already included in a restricted group."""
    pair = (node, group)
    ceilings = {n['node']: n['technical_capacity_mcm_d'] for n in pair}
    normal = {n['node']: min(n['normal_throughput_mcm_d'], ceilings[n['node']]) for n in pair}
    intervals, _ = frames([e for e in events if e['asset'] in ceilings], month, ceilings)
    rows = []
    field_name, group_name = node['node'], group['node']
    for interval in intervals:
        available = interval['available']
        field_loss = max(0., normal[field_name] - available[field_name])
        group_loss = max(0., normal[group_name] - available[group_name])
        rows.append({'date': interval['day'], 'fraction_of_day': interval['weight'],
                     'marketed_equivalent_loss_mcm_d': max(0., field_loss - group_loss),
                     'binding_notice_ids': interval['binding'][field_name]})
    return attributed_profiles(rows, month, notices)


def incremental_nyhamna(events, nodes, references, month, notices):
    """Reuse the reviewed surviving-feed network; standalone plant is not added."""
    ceilings = {name: nodes[name]['technical_capacity_mcm_d'] for name in (*FEEDS, 'Nyhamna')
                if name in nodes and nodes[name]['technical_capacity_mcm_d'] is not None}
    q = {}
    for name in FEEDS:
        value = references[name].get('normal_throughput_mcm_d')
        if value is None:
            raise ValueError('Nyhamna feed reference missing: ' + name)
        # This is min(Q,C) from the physical equation, not a source correction.
        q[name] = min(value, ceilings[name]) if name in ceilings else value
    intervals, _ = frames([e for e in events if e['asset'] in ceilings], month, ceilings)
    result = physical(intervals, ceilings, q, month=month, attribution=True)
    records = [{'date': r['day'], 'fraction_of_day': r['weight'], 'hours': r['hours'],
                'marketed_equivalent_loss_mcm_d': d['plant_extra_loss'],
                'surviving_upstream_feed_mcm_d': d['feed_after_fields'],
                'available_processing_capacity_mcm_d': d['plant_available_marketed_equivalent'],
                'binding_notice_ids': r['binding']['Nyhamna']}
               for r, d in zip(intervals, result['diagnostics'])]
    stream = {'node': 'Nyhamna', 'connected_fields': list(nodes['Nyhamna']['connected_fields']),
        'quantity_role': 'production', 'volume_basis': 'marketed_equivalent_mcm_d',
        'effect_basis': 'incremental_downstream', 'joint_eligible': True, 'network_reconciled': True,
        'required_upstream_nodes': [n for n in FEEDS if nodes[n]['active']],
        'status': 'Conditional incremental plant estimate; alpha=1, no omitted feed',
        **attributed_profiles(records, month, notices)}
    return stream, {'intervals': records, 'bounded_feed_references_mcm_d': q,
                    'assumption': 'Three reviewed feeds; plant volume-basis alpha=1; no omitted feed',
                    'standalone_plant_added': False}


def notice_sensitivities(events, notices, alternatives, node_inputs, accounting, month, observed_dates):
    """Quantify bounded input uncertainty without changing the central accounting.

    Two cases, each recomputed by the same interval engine for one node with
    all other streams held fixed:
    - an authorised provisional capacity basis versus its alternative basis;
    - an admitted notice whose source flags an uncertain duration, if the same
      restriction persisted to month end (a within-month bound, not a forecast).
    """
    results = []
    lookup = {(n['event_id'], n['asset']): n for n in notices}

    def recompute(node, replaced):
        q, ceiling = node_inputs[node]
        own = [replaced.get((e['event_id'], e['asset']), e) for e in events]
        effect = converted_effect(own, month, node, q, 1., ceiling=ceiling)
        return target_change(accounting, node, {r['date']: r['marketed_equivalent_loss_mcm_d'] for r in effect['daily']},
                             month, observed_dates)

    for key, alternative in alternatives.items():
        notice = lookup[key]
        if key[1] not in node_inputs:
            continue
        inconsistency = notice['source_inconsistency']
        change = recompute(key[1], {key: alternative})
        label = f"{notice['event_id']} rev. {notice['revision']:03d} ({notice['asset']})"
        results.append({'kind': 'source_inconsistency', 'event_id': notice['event_id'], 'asset': notice['asset'],
            'label': label, **inconsistency, **change,
            'statement': (f"{label}: provisional loss uses the {inconsistency['central_basis']} capacity of "
                f"{inconsistency['central_unavailable_mcm_d']:g} mcm/d. The source notice is inconsistent "
                f"({inconsistency['warning']}).")})
    month_end = (pd.Timestamp(month_dates(month)[-1], tz='Europe/Oslo') + pd.DateOffset(days=1)).tz_convert('UTC')
    standalone = {s['node'] for s in accounting['streams'] if s['effect_basis'] == 'standalone_upstream'}
    for event in events:
        notice = lookup.get((event['event_id'], event['asset']))
        if (notice is None or event['asset'] not in node_inputs or event['asset'] not in standalone
                or not duration_uncertain(notice) or notice['source_metadata'].get('event_status') != 'Active'
                or max(event['technical']) + pd.Timedelta(hours=1) >= month_end):
            continue
        key = (event['event_id'], event['asset'])
        change = recompute(event['asset'], {key: extended_to_month_end(event, month)})
        results.append({'kind': 'uncertain_duration', 'event_id': event['event_id'], 'asset': event['asset'],
            'label': f"{notice['event_id']} rev. {notice['revision']:03d} ({notice['asset']})",
            'remark': notice['source_metadata'].get('remarks'), 'notified_end_utc': notice['end_exclusive_utc'],
            'bound': 'same restriction to month end',
            'scope': ('own stream only; Nyhamna incremental plant loss not recomputed' if event['asset'] in FEEDS
                      else 'own stream'), **change})
    for result in results:
        notice = lookup[(result['event_id'], result['asset'])]
        notice.setdefault('input_sensitivities', []).append({k: v for k, v in result.items() if k != 'statement'})
    return results


def calculate(snapshot, book, observed_dates):
    """Return serialisable detailed evidence and one known-loss profile.

    The central scenario is qualified: rich-group conversion and entry proxies
    are assumptions, while routes remain separate risks. An unsupported active
    production restriction makes the central contribution unavailable.
    """
    month = snapshot['month']
    events, notices, capacity_unknown, warnings = capacity_events(snapshot)
    provisional, provisional_alternatives = provisional_capacity_events(snapshot, notices, capacity_unknown)
    events = events + provisional
    notice_lookup = {r['event_id']: r for r in notices}
    mappings = point_inventory(snapshot, notices)
    workbook = workbook_references(book, month)
    historical, exclusions = operating_references(snapshot)
    rates, source_ids, invalid = descriptive_field_rates(snapshot)
    for name, fields in RICH_GROUPS.items():
        historical[name] = group_capability(rates, source_ids, fields)
    historical['Aasta Hansteen'] = historical.get('Aasta Hansteen feed', {})
    references = {name: reference_for(mapping, workbook, historical.get(name, {}))
                  for name, mapping in mappings.items() if mapping['connected_fields']}
    # Reserve the feeds of active production points before selecting field proxies.
    # Nyhamna has its own incremental downstream calculation.
    active_fields = {}
    for name in {e['asset'] for e in events if e.get('absolute_reference_ceiling') is not None} | set(capacity_unknown):
        mapping = mappings[name]
        if name != 'Nyhamna' and mapping.get('node_type') not in ('exit', 'route_transfer'):
            active_fields[name] = mapping['connected_fields']
    approved_d7a = reviewed_d7a_notices([n for n in notices if n['asset'] == 'Sleipner']) if 'Sleipner' not in capacity_unknown else []
    if approved_d7a:
        active_fields['Sleipner'] = D7A_FIELDS
    nodes, streams, effects, sensitivities, blockers, route_risks = {}, [], {}, [], [], []
    field_overlaps, node_inputs = {}, {}
    covered = snapshot['events'].get('forecast_month') == month and bool(snapshot['events']['records'])
    if not covered:
        blockers.append({'node': 'Gassco notice capture',
                         'reason': f'No verified Gassco notice capture for {month}', 'contribution_mcm_d': None})
    for name, mapping in mappings.items():
        own_notices = [r for r in notices if r['asset'] == name]
        own = [e for e in events if e['asset'] == name]
        positive = [e for e in own if e.get('absolute_reference_ceiling') is not None]
        ceiling = max((e['absolute_reference_ceiling'] for e in positive), default=None)
        active = bool(positive or name in capacity_unknown)
        reference = references.get(name, {})
        d7a = approved_d7a if name == 'Sleipner' else None
        field_assumption = None
        fields = mapping['connected_fields']
        mapped_field = (active and len(fields) == 1 and name not in (*DIRECT_NODES, *RICH_GROUPS, 'Sleipner')
                        and mapping.get('node_type') in (None, 'rich_entry', 'production_hub'))
        if mapped_field and reference.get('normal_throughput_mcm_d') is None:
            reference = group_capability(rates, source_ids, fields)
        if d7a:
            mapping = {**mapping, 'connected_fields': list(D7A_FIELDS), 'classification': 'Conditional D7A estimate',
                       'reason': D7A_ASSUMPTION, 'dependencies': [D7A_ATTRIBUTION]}
            reference = group_reference(mapping['connected_fields'], workbook)
        node = {'node': name, 'connected_fields': mapping['connected_fields'], 'active': active if covered else None,
            'assessment_status': mapping['classification'], 'scope_reason': mapping['reason'],
            'dependencies': mapping['dependencies'], 'notice_ids': [r['event_id'] for r in own_notices],
            'technical_capacity_mcm_d': ceiling, 'normal_throughput_reference': reference,
            'normal_throughput_mcm_d': reference.get('normal_throughput_mcm_d'),
            'physical_loss_mcm_d': None, 'selected_loss_mcm_d': None,
            'fixed80_benchmark_mcm_d': None, 'fallback_estimate_mcm_d': None,
            'daily': [{'date': d, 'marketed_equivalent_loss_mcm_d': None} for d in month_dates(month)],
            'method': 'inactive', 'reason': 'No active restriction in the captured month',
            'historical_reference': historical.get(name), 'effect_basis': 'standalone_upstream', 'unit': 'mcm/d'}
        nodes[name] = node
        if ceiling is not None:
            benchmark = capacity_benchmark(own, month, name, ceiling)
            node.update(fixed80_benchmark_mcm_d=benchmark['monthly_loss_mcm_d'],
                        daily_fixed80_benchmark_mcm_d=benchmark['daily'])
        route = mapping.get('node_type') in ('exit', 'route_transfer') or name == 'St Fergus'
        reason = None
        if not covered:
            node.update(method='unknown', reason='Current restrictions unknown without a verified notice capture')
            continue
        elif not active:
            node.update(selected_loss_mcm_d=0., daily=[{'date': d, 'marketed_equivalent_loss_mcm_d': 0.,
                'binding_status': 'no_restriction'} for d in month_dates(month)])
            continue
        elif route:
            node.update(method='route_scenario', reason=mapping['reason'])
            route_risks.append({'node': name, 'reason': mapping['reason'], 'contribution_mcm_d': None})
            continue
        elif name in capacity_unknown:
            reason = 'Unresolved capacity observations/reference state: ' + ', '.join(capacity_unknown[name])
            details = [capacity_detail(n) for n in own_notices if n['event_id'] in capacity_unknown[name]]
            if any(details):
                reason += ' (' + '; '.join(d for d in details if d) + ')'
        elif d7a and d7a_reference_issues(reference, book, month):
            reason = ('The D7A treatment needs a valid seven-feed workbook reference: '
                      + '; '.join(d7a_reference_issues(reference, book, month)) + '.')
        elif mapped_field:
            field = fields[0]
            shared = [other for other, feeds in active_fields.items() if other != name and field in feeds]
            if reference.get('normal_throughput_mcm_d') is None:
                reason = f'{name}: no workbook or historical production rate for {field}'
            elif shared and (len(shared) != 1 or len(active_fields[shared[0]]) == 1):
                reason = f'{name}: incremental loss on {field} is unresolved alongside {", ".join(sorted(shared))}'
            else:
                if shared:
                    field_overlaps[name] = shared[0]
                source = 'workbook' if reference.get('method') == 'workbook_maintenance_free_group' else 'historical'
                field_assumption = f'{name}: use the {source} marketed rate for {field} as the affected feed at α=1.'
                mapping = {**mapping, 'classification': 'Mapped field estimate', 'reason': field_assumption}
                node['scope_reason'] = field_assumption
        elif not d7a and name not in (*DIRECT_NODES, *RICH_GROUPS, 'Nyhamna'):
            ids = ', '.join(r['event_id'] for r in own_notices if r['positive_restriction'] or r.get('reference_event_id'))
            reason = f'{name} ({ids}): affected production stream or incremental loss is unknown'
            if name == 'Sleipner':
                reason += ('. The D7A treatment covers reviewed events (2026-378, 2026-379) whose start and capacities '
                           'are unchanged; only the end may be revised. Outside that scope: '
                           + '; '.join(d7a_scope_differences(own_notices)) + '.')
        elif ceiling is None:
            reason = 'No absolute positive-notice capacity reference'
        elif name == 'Nyhamna':
            node['effect_basis'] = 'incremental_downstream'
            continue
        if reason:
            node.update(method='unknown', reason=reason)
            blockers.append({'node': name, 'reason': reason, 'contribution_mcm_d': None})
            continue
        q = reference.get('normal_throughput_mcm_d')
        if q is None:
            fallback = fallback_scope(mapping)
            if fallback['scope_eligible']:
                # Q=C generates the merged capacity envelope in the same engine.
                envelope = converted_effect(events, month, name, ceiling, 1., ceiling=ceiling, include_intervals=True)
                for r in envelope['intervals']:
                    r['marketed_equivalent_loss_mcm_d'] *= .8
                record = stream_record(mapping, envelope, month, notice_lookup)
                streams.append(record)
                node.update(method='fixed80_fallback', fallback_estimate_mcm_d=node['fixed80_benchmark_mcm_d'],
                    selected_loss_mcm_d=node['fixed80_benchmark_mcm_d'], reason=fallback['reason'],
                    daily=[{'date': d, 'marketed_equivalent_loss_mcm_d': v} for d,v in record['daily_loss_mcm_d'].items()])
                continue
            reason = reference.get('reason') or 'No complete workbook or eligible historical throughput reference'
            node.update(method='unknown', reason=reason)
            blockers.append({'node': name, 'reason': reason, 'contribution_mcm_d': None})
            continue
        effect = converted_effect(events, month, name, q, 1., ceiling=ceiling, include_intervals=True)
        effects[name] = effect
        node_inputs[name] = (q, ceiling)
        streams.append(stream_record(mapping, effect, month, notice_lookup))
        node.update(method='physical' if name == 'Dvalin' else 'conditional_physical',
            assessment_status='Physical estimate' if name == 'Dvalin' else 'Conditional physical estimate',
            physical_loss_mcm_d=effect['marketed_equivalent_loss_mcm_d'],
            selected_loss_mcm_d=effect['marketed_equivalent_loss_mcm_d'], daily=effect['daily'],
            reason=RICH_ASSUMPTION if name in RICH_GROUPS else mapping['reason'])
        if d7a:
            for notice in d7a:
                reviewed_revision, _, reviewed_end, _, _ = d7a_anchor(notice)
                notice.update(conditional_mapping=D7A_ASSUMPTION, physical_reason=D7A_ATTRIBUTION,
                    assumed_fields=mapping['connected_fields'], normal_throughput_mcm_d=q, alpha=effect['alpha'],
                    d7a_reviewed_revision=reviewed_revision, d7a_reviewed_end_utc=reviewed_end,
                    d7a_duration_revised=notice['end_exclusive_utc'] != reviewed_end)
            node.update(physical_loss_mcm_d=None, assessment_status=mapping['classification'])
        if field_assumption:
            node.update(physical_loss_mcm_d=None, assessment_status=mapping['classification'])
        p90 = historical.get(name, {}).get('normal_throughput_mcm_d')
        node['p90_diagnostic'] = (converted_effect(events, month, name, p90, 1., ceiling=ceiling)
                                  if p90 is not None else None)
        if name in RICH_GROUPS:
            for alpha in ALPHAS:
                sensitivity = converted_effect(events, month, name, q, alpha, ceiling=ceiling)
                sensitivities.append(sensitivity)
    for name, group_name in field_overlaps.items():
        node, group = nodes[name], nodes[group_name]
        if name not in effects:
            continue
        record = next(s for s in streams if s['node'] == name)
        if group_name not in effects or list(field_overlaps.values()).count(group_name) > 1:
            reason = f'{name}: cannot separate the additional field loss within {group_name}'
            streams.remove(record)
            node.update(method='unknown', selected_loss_mcm_d=None, reason=reason,
                        daily=[{'date': d, 'marketed_equivalent_loss_mcm_d': None} for d in month_dates(month)])
            blockers.append({'node': name, 'reason': reason, 'contribution_mcm_d': None})
            continue
        profile = incremental_field_profile(events, month, node, group, notice_lookup)
        record.update(profile, effect_basis='incremental_mapped_field', included_in=group_name)
        node.update(effect_basis=record['effect_basis'], selected_loss_mcm_d=statistics.mean(profile['daily_loss_mcm_d'].values()),
                    daily=[{'date': d, 'marketed_equivalent_loss_mcm_d': loss} for d, loss in profile['daily_loss_mcm_d'].items()],
                    reason=node['reason'] + f' Count only loss above the simultaneous {group_name} loss.')
    network = None
    if nodes['Nyhamna']['active'] and not any(r['node'] == 'Nyhamna' for r in blockers):
        if any(r['node'] in FEEDS for r in blockers):
            reason = 'Unknown upstream restriction prevents incremental downstream reconciliation'
            blockers.append({'node': 'Nyhamna', 'reason': reason, 'contribution_mcm_d': None})
            nodes['Nyhamna'].update(method='unknown', reason=reason)
        else:
            try:
                stream, network = incremental_nyhamna(events, nodes, references, month, notice_lookup)
                streams.append(stream)
                profile = stream['daily_loss_mcm_d']
                nodes['Nyhamna'].update(method='conditional_physical', selected_loss_mcm_d=statistics.mean(profile.values()),
                    physical_loss_mcm_d=statistics.mean(profile.values()),
                    daily=[{'date': d, 'marketed_equivalent_loss_mcm_d': v} for d,v in profile.items()],
                    reason=network['assumption'])
            except ValueError as error:
                blockers.append({'node': 'Nyhamna', 'reason': str(error), 'contribution_mcm_d': None})
                nodes['Nyhamna'].update(method='unknown', reason=str(error))
    required = [n['node'] for n in nodes.values() if n['active'] and n['method'] != 'route_scenario']
    accounting = summarize_streams(streams, month, observed_dates, blockers, required_active_nodes=required)
    if covered and not required and not blockers:
        accounting['complete_known_adjustment'] = True
        accounting['status'] = 'No active production restriction in complete dated capture; routing risks separate'
    input_sensitivities = notice_sensitivities(events, notices, provisional_alternatives, node_inputs,
                                               accounting, month, observed_dates)
    rows = production_source_rows(snapshot)
    benchmarks, exits = notice_benchmarks(snapshot)
    for notice in notices:
        node = nodes[notice['asset']]
        notice['method'] = node['method']
        if (node['assessment_status'] == 'Mapped field estimate' and node['method'] != 'unknown'
                and (notice['positive_restriction'] or notice.get('reference_event_id'))):
            notice['estimated_feed_basis'] = node['reason']
        notice['production_role'] = 'separate_routing_risk' if node['method'] == 'route_scenario' or not node['connected_fields'] else node['effect_basis']
        if node['method'] == 'unknown' and not node['connected_fields']:
            notice['production_role'] = 'unmapped_production'
        if notice['asset'] == 'Sleipner' and 'Sleipner' in effects and 'conditional_mapping' not in notice:
            # A zero-capacity-loss sibling can coexist with the approved event.
            notice.update(method='inactive', production_role='no_active_restriction')
        notice['attributed_monthly_loss_mcm_d'] = next((statistics.mean(s['notice_profiles'][notice['event_id']].values())
            for s in streams if s['node'] == node['node'] and notice['event_id'] in s['notice_profiles']), None)
    return {'schema_version': VERSION, 'month': month, 'as_of': snapshot['as_of'],
        'accounting': accounting, 'nodes': list(nodes.values()), 'physical_effects': effects,
        'notices': notices, 'notice_history': notice_history(snapshot), 'notice_benchmarks': benchmarks,
        'route_exit_items': exits, 'capacity_unknown': capacity_unknown, 'capacity_warnings': warnings,
        'network': network, 'rich_sensitivities': sensitivities, 'route_risks': route_risks,
        'input_sensitivities': input_sensitivities,
        'workbook_references': workbook, 'historical_references': historical,
        'production_exclusions': exclusions + invalid, 'source_status': rows,
        'production_refresh_summary': production_refresh_summary(rows),
        'assumptions': [RICH_ASSUMPTION, 'Entry mappings and Nyhamna no-omitted-feed alpha=1 remain conditional',
            'Workbook maintenance-free monthly expected rates are constant within restriction intervals, not a daily Excel forecast',
            'MTD baseline already contains realised restrictions; no monthly Excel deduction is added back or subtracted again']
            + [n['conditional_mapping'] for n in notices if 'conditional_mapping' in n]
            + [s['statement'] for s in input_sensitivities if s['kind'] == 'source_inconsistency']
            + list(dict.fromkeys(n['estimated_feed_basis'] for n in notices if 'estimated_feed_basis' in n)),
        'coverage': {'inventoried_points': len(nodes), 'active_points': sum(n['active'] is True for n in nodes.values()),
            'notices': len(notices), 'quantified_production_nodes': accounting['selected_nodes'],
            'production_blockers': blockers, 'routing_separate': route_risks,
            'complete_for_declared_production_scenario': accounting['complete_known_adjustment']},
        'national_validated_loss_mcm_d': None, 'operationally_applied': False}

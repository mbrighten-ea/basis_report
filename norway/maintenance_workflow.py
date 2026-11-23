"""Authoritative production-maintenance assembly, independent of I/O and UI.

The interval engine calculates losses. This module selects evidenced references
and disjoint production streams, then hands their profile to the existing MTD
accounting. Route displacement is retained separately from production loss.
"""
from copy import deepcopy
import math
import statistics

from .maintenance_backend import attributed_profiles, summarize_streams
from .maintenance_references import workbook_references, group_reference
from .analysis.maintenance_accounting import month_dates
from .analysis.maintenance_assumptions import converted_effect
from .analysis.maintenance_impact_reconciliation import frames, physical, FEEDS
from .analysis.maintenance_shadow import capacity_events, operating_references
from .analysis.maintenance_shadow_inputs import production_source_rows, production_refresh_summary
from .analysis.maintenance_tiers import capacity_benchmark, fallback_scope, notice_benchmarks
from .analysis.maintenance_universe import descriptive_field_rates, group_capability
from .analysis.maintenance_universe_scopes import EXTRA_POINTS, RICH_GROUPS

VERSION = 'production-maintenance-workflow-1'
DIRECT_NODES = ('Dvalin', 'Ormen Lange', 'Visund', 'Oseberg', 'Troll', 'Aasta Hansteen')
D7A_FIELDS = ('SLEIPNER', 'GUNGNE', 'GUDRUN', 'SIGYN', 'GINA KROG', 'UTGARD', 'EIRIN')
D7A_REFERENCE_MCM_D = 14.681454  # Reviewed workbook group, rounded to six decimal places.
D7A_ASSUMPTION = ('Sleipner 2026-378 assumes the D7A local export stream and α=1.00 '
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


def reviewed_d7a_notice(notices):
    """Apply the local-feed assumption only to the reviewed, isolated restriction."""
    restrictions = [n for n in notices if n['positive_restriction'] or n.get('reference_event_id')]
    if len(restrictions) == 1:
        notice = restrictions[0]
        if (notice['event_id'] == '2026-378' and notice['revision'] == 1
                and notice['start_utc'] == '2026-11-22T05:00:00+00:00'
                and notice['end_exclusive_utc'] == '2026-11-23T05:00:00+00:00'):
            return notice
    return None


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


def calculate(snapshot, book, observed_dates):
    """Return serialisable detailed evidence and one known-loss profile.

    The central scenario is qualified: rich-group conversion and entry proxies
    are assumptions, while routes remain separate risks. An unsupported active
    production restriction makes the central contribution unavailable.
    """
    month = snapshot['month']
    events, notices, capacity_unknown, warnings = capacity_events(snapshot)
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
    approved_d7a = reviewed_d7a_notice([n for n in notices if n['asset'] == 'Sleipner']) if 'Sleipner' not in capacity_unknown else None
    if approved_d7a:
        active_fields['Sleipner'] = D7A_FIELDS
    nodes, streams, effects, sensitivities, blockers, route_risks = {}, [], {}, [], [], []
    field_overlaps = {}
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
        elif d7a and (reference['missing_fields'] or not math.isclose(reference['normal_throughput_mcm_d'],
                D7A_REFERENCE_MCM_D, rel_tol=0., abs_tol=0.0000005)):
            reason = 'Sleipner 2026-378 requires the reviewed seven-feed D7A workbook reference of 14.681454 mcm/d'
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
            if name == 'Sleipner' and any(r['event_id'] == '2026-378' for r in own_notices):
                reason += '. D7A approval covers only the isolated 22-23 November restriction in revision 001.'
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
        streams.append(stream_record(mapping, effect, month, notice_lookup))
        node.update(method='physical' if name == 'Dvalin' else 'conditional_physical',
            assessment_status='Physical estimate' if name == 'Dvalin' else 'Conditional physical estimate',
            physical_loss_mcm_d=effect['marketed_equivalent_loss_mcm_d'],
            selected_loss_mcm_d=effect['marketed_equivalent_loss_mcm_d'], daily=effect['daily'],
            reason=RICH_ASSUMPTION if name in RICH_GROUPS else mapping['reason'])
        if d7a:
            d7a.update(conditional_mapping=D7A_ASSUMPTION, physical_reason=D7A_ATTRIBUTION,
                       assumed_fields=mapping['connected_fields'], normal_throughput_mcm_d=q, alpha=effect['alpha'])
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
        'workbook_references': workbook, 'historical_references': historical,
        'production_exclusions': exclusions + invalid, 'source_status': rows,
        'production_refresh_summary': production_refresh_summary(rows),
        'assumptions': [RICH_ASSUMPTION, 'Entry mappings and Nyhamna no-omitted-feed alpha=1 remain conditional',
            'Workbook maintenance-free monthly expected rates are constant within restriction intervals, not a daily Excel forecast',
            'MTD baseline already contains realised restrictions; no monthly Excel deduction is added back or subtracted again']
            + [n['conditional_mapping'] for n in notices if 'conditional_mapping' in n]
            + list(dict.fromkeys(n['estimated_feed_basis'] for n in notices if 'estimated_feed_basis' in n)),
        'coverage': {'inventoried_points': len(nodes), 'active_points': sum(n['active'] is True for n in nodes.values()),
            'notices': len(notices), 'quantified_production_nodes': accounting['selected_nodes'],
            'production_blockers': blockers, 'routing_separate': route_risks,
            'complete_for_declared_production_scenario': accounting['complete_known_adjustment']},
        'national_validated_loss_mcm_d': None, 'operationally_applied': False}

"""Bounded follow-up to maintenance_risk; never changes registered review state.

Run --capture once for authorised, read-only source queries; subsequent analysis
uses only the evidence files in the new experiment directory.
"""
import argparse
import calendar
from copy import deepcopy
from datetime import date, datetime, time, timedelta, timezone
import hashlib
import json
from pathlib import Path
import statistics
from zoneinfo import ZoneInfo

from norway import maintenance, sources
from norway.workbooks import DEFAULT_STATE, ROOT, digest
from norway.experiments import maintenance_risk as previous

OUTPUT = DEFAULT_STATE / 'analysis/actuals-maintenance-vintages-2026-10-23-v1'
PRIOR = DEFAULT_STATE / 'analysis/maintenance-risk-2026-10-22-v1'
OSLO = ZoneInfo('Europe/Oslo')


def write_new(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)


def guards():
    result = previous.protections()
    for path in [*PRIOR.glob('*'), Path(previous.__file__)]:
        if path.is_file():
            result['files'][str(path)] = digest(path)
    return result


def parsed(role, bundle):
    key = bundle['sources'][role]['sha256']
    return json.loads((DEFAULT_STATE / '.state/parsed' / (key + '-ooxml-1.json')).read_text(encoding='utf-8'))


def month_end_cutoff(month):
    first = date.fromisoformat(month + '-01')
    end = date(first.year, first.month, calendar.monthrange(first.year, first.month)[1])
    local_end = datetime.combine(end + timedelta(days=1), time(), OSLO) - timedelta(seconds=1)
    return local_end.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')


def saved_query(folder, identity, loader):
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    path = folder / 'evidence' / (key + '.json')
    if path.exists():
        record = json.loads(path.read_text(encoding='utf-8'))
        assert record['identity'] == identity
        return record
    started = datetime.now(timezone.utc).isoformat()
    data = loader()
    record = {'identity': identity, 'retrieved_at': started, 'data': data}
    write_new(path, record)
    print('Captured', identity.get('kind'), identity.get('month', identity.get('cutoff', '')), flush=True)
    return record


def capture(folder, bundle):
    """Explicit finite source plan; data are saved outside accepted source caches."""
    import shooju
    from norway.flow_evidence import identifiers
    connection = sources.connection()
    sids = identifiers(parsed('flows', bundle))
    cutoffs = ['2026-10-19T09:00:00', '2026-10-21T09:00:00',
               '2026-10-22T03:59:59', '2026-10-22T09:03:30',
               '2026-10-22T23:59:59', '2026-10-23T09:00:00']
    for cutoff in cutoffs:
        def load_routes(cutoff=cutoff):
            query = 'sid=(' + ','.join('"' + sid + '"' for sid in sids) + ')@asof:' + cutoff
            records = list(connection.scroll(query,
                fields=['unit', 'frequency', 'lifecycle_stage', 'description', 'timezone',
                        'source', 'source_url', 'source_obj', 'updated_at'],
                df='2026-10-18', dt='2026-10-23T23:59:59', max_points=-1,
                max_series=len(sids)+1, serializer=shooju.pd_series))
            assert len(records) <= len(sids)
            return [{'sid': row['series_id'].split('@')[0], 'fields': row.get('fields', {}),
                     'points': {str(t): float(v) for t, v in row.get('points', {}).items()}}
                    for row in records]
        saved_query(folder, {'kind': 'raw-delivery-vintage', 'cutoff': cutoff,
                            'sids': sids, 'from': '2026-10-18', 'through': '2026-10-23'}, load_routes)
    # All 16 original seasonal samples are necessary for consistent rolling
    # training. Evaluation remains on the original seven common origins.
    samples = bundle['maintenance']['forecast_history']['samples']
    fixed = json.loads((PRIOR / 'results.json').read_text(encoding='utf-8'))['fixed_holdout_comparison']['fixed_months']
    for sample in samples:
        month = sample['month']
        cutoff = month_end_cutoff(month)
        identity = {'kind': 'aggregate-month-end', 'month': month, 'cutoff': cutoff,
                    'sid': sample['source_sid'], 'local_operating_calendar': 'Europe/Oslo'}
        saved_query(folder, identity, lambda month=month, cutoff=cutoff, sample=sample:
            maintenance.read_series(connection, sample['source_sid'], month+'-01',
                maintenance.calendar_dates(month)[-1], cutoff, sign=-1))
        if month not in fixed:
            continue
        # Existing parser is reused with an experiment-local cache. No accepted
        # catalogue or review database is refreshed or written.
        identity = {'kind': 'events-month-end', 'month': month, 'cutoff': cutoff}
        def load_events(month=month, cutoff=cutoff):
            with sources.read_policy(True):
                record = maintenance.archive_events(folder / 'event-cache', month, cutoff)
            if not record['available']:
                raise RuntimeError('Read-only month-end event query failed: ' + str(record.get('reason')))
            return record
        saved_query(folder, identity, load_events)


def evidence(folder, kind, **criteria):
    matches = []
    for path in (folder / 'evidence').glob('*.json'):
        record = json.loads(path.read_text(encoding='utf-8'))
        identity = record.get('identity', {})
        if not identity:
            continue
        if identity['kind'] == kind and all(identity.get(k) == v for k, v in criteria.items()):
            matches.append(record)
    if len(matches) != 1:
        raise ValueError(f'Expected one saved {kind} record matching {criteria}; found {len(matches)}')
    return matches[0]


def capture_before_days(folder, bundle):
    """Exactly seven origins times nine daily information cutoffs, no search."""
    connection = sources.connection()
    fixed = json.loads((PRIOR / 'results.json').read_text(encoding='utf-8'))['fixed_holdout_comparison']['fixed_months']
    for sample in bundle['maintenance']['forecast_history']['samples']:
        if sample['month'] not in fixed:
            continue
        for operating_date in maintenance.calendar_dates(sample['month'])[-9:]:
            start = datetime.combine(date.fromisoformat(operating_date), time(), OSLO)
            cutoff = (start.astimezone(timezone.utc) - timedelta(seconds=1)).strftime('%Y-%m-%dT%H:%M:%S')
            identity = {'kind': 'aggregate-before-day', 'month': sample['month'],
                        'operating_date': operating_date, 'cutoff': cutoff, 'sid': sample['source_sid']}
            saved_query(folder, identity, lambda day=operating_date, cutoff=cutoff, sample=sample:
                maintenance.read_series(connection, sample['source_sid'], day, day, cutoff, sign=-1))


def observation_status(source_kind, period_end, captured_at, final=False):
    """Isolated proposed rule: numeric coverage is not reporting-period finality.

    Period bounds must come from verified source evidence. No implicit midnight
    shift, universal gas-day boundary or field/source-name exception is used.
    This function is deliberately not wired into the accepted application.
    """
    captured = datetime.fromisoformat(captured_at)
    end = datetime.fromisoformat(period_end) if period_end else None
    if captured.tzinfo is None or (end is not None and end.tzinfo is None):
        raise ValueError('Explicit timezone required for reporting-period completeness')
    complete = end <= captured if end is not None else None
    confirmed = source_kind == 'measured_production' and complete is True and final
    status = 'Confirmed production' if confirmed else (
        'Completed nomination proxy' if source_kind == 'nomination' and complete else
        'Provisional nomination proxy' if source_kind == 'nomination' else
        'Provisional or unverified production')
    return {'period_complete': complete, 'confirmed_production_actual': confirmed, 'status': status}


def route_totals(records):
    """Require the eight populated destinations; alias absence is not zero flow."""
    nonempty = [r for r in records if r['points']]
    if len(nonempty) != 8:
        raise ValueError('Expected eight populated workbook delivery series')
    keys = set.intersection(*(set(r['points']) for r in nonempty))
    return {day[:10]: sum(r['points'][day] for r in nonempty) for day in sorted(keys)}


def production_analysis(folder, bundle):
    from norway import forecast, production, review
    p = bundle['production']
    daily = p['daily_comparison']
    assert daily[-1] == {'date': '2026-10-22', 'actual_mcm_d': 300.7}
    books = {role: parsed(role, bundle) for role in ('production', 'flows')}
    tracking = books['flows']['sheets']['Tracking']
    extracted = review.daily_observations(books['flows'], '2026-10', '2026-10-22')
    assert abs(extracted[-1]['total'] - 300.7) < 1e-8
    assert abs(sum(r['total'] for r in extracted)/22-p['diagnostics']['actual_mtd_mcm_d']) < 1e-8
    risk = bundle['maintenance']['selected_forecast']['new_unplanned']
    automatic = forecast.standard_maintenance(bundle['maintenance'], p['diagnostics'], risk)['controls']
    old = forecast.practical_reconciliation(p['diagnostics'], daily, p.get('operating_assumptions') or {},
        risk, automatic, site_impact=bundle['maintenance']['site_impact'])
    original_loss = old['maintenance_impact_summary']['daily_production_loss_mcm_d']
    packages = {s['package_type']: s['gassco_change_mcm_d'] for s in p['candidates'] if s.get('package_type')}
    comparisons = []
    for cutoff in ('2026-10-22', '2026-10-21'):
        observations = [r for r in daily if r['date'] <= cutoff]
        rate = statistics.mean(r['actual_mcm_d'] for r in observations)
        d = production.diagnostics(p['diagnostics']['forecast_mcm_d'], rate, '2026-10',
                                   [r['date'] for r in observations])
        assumptions = deepcopy(p.get('operating_assumptions') or {})
        assumptions.setdefault('basis', 'Frozen daily values; completed-day nomination proxy sensitivity')
        assumptions.setdefault('losses', []).append({
            'label': 'Frozen new-unplanned allowance, 23-31 October',
            'classification': 'unplanned', 'bridge_role': 'maintenance',
            'overlap_group': 'Frozen unplanned allowance', 'included_in_net_baseline': False,
            'physical_impact_evidence': 'Unchanged accepted 50% heuristic on 9.64 mcm capacity exposure',
            'daily_production_loss_mcm_d': original_loss})
        c = forecast.discrepancy_bridge(d, observations, assumptions)
        residual = c['remaining_difference_mcm_d']
        comparisons.append({'complete_production_proxy_through': cutoff,
            'maintenance_information_cutoff_utc': bundle['maintenance']['requested_vintage_cutoff'],
            'observed_days': d['observed_days'], 'remaining_days': d['remaining_days'],
            'confirmed_proxy_volume_mcm': sum(r['actual_mcm_d'] for r in observations),
            'mtd_mcm_d': rate, 'workbook_forecast_mcm_d': d['forecast_mcm_d'],
            'observed_discrepancy_mcm_d': d['observed_discrepancy_mcm_d'],
            'required_remaining_mcm_d': d['required_remaining_rate_to_hold_forecast_mcm_d'],
            'forecast_remaining_mcm_d': c['scenario_outlook']['expected_remaining_days_mcm_d'],
            'illustrative_month_end_mcm_d': c['scenario_outlook']['expected_month_end_mcm_d'],
            'maintenance_loss_profile_mcm_d': original_loss,
            'maintenance_gas_loss_volume_mcm': sum(original_loss.values()),
            'maintenance_full_month_effect_mcm_d': c['maintenance_full_month_change_mcm_d'],
            'residual_before_fields_mcm_d': residual,
            'package_residuals_mcm_d': {name: residual-effect for name, effect in packages.items()},
            'conditional_coverage_mcm_d': p['candidate_coverage']['including_conditional_coverage_mcm_d'],
            'supported_coverage_mcm_d': p['candidate_coverage']['supported_coverage_mcm_d'],
            'remaining_production_dates': c['scenario_outlook']['inputs']['remaining_dates']})
        assert abs(rate*d['observed_days'] + d['required_remaining_rate_to_hold_forecast_mcm_d']*d['remaining_days']
                   - d['forecast_mcm_d']*31) < 1e-8
    assert abs(comparisons[0]['residual_before_fields_mcm_d']-old['remaining_difference_mcm_d']) < 1e-8
    captures = []
    for path in (folder/'evidence').glob('*.json'):
        record = json.loads(path.read_text(encoding='utf-8'))
        if record.get('identity', {}).get('kind') != 'raw-delivery-vintage':
            continue
        captures.append({'cutoff_utc': record['identity']['cutoff'], 'retrieved_at': record['retrieved_at'],
                         'daily_totals_mcm_d': route_totals(record['data'])})
    snapshots = []
    for path in (DEFAULT_STATE/'.state/registrations').glob('*.json'):
        registration = json.loads(path.read_text(encoding='utf-8'))
        src = registration['sources']['flows']
        book = json.loads((DEFAULT_STATE/'.state/parsed'/(src['sha256']+'-ooxml-1.json')).read_text(encoding='utf-8'))
        values = review.daily_observations(book, '2026-10', '2026-10-31')
        snapshots.append({'registration_id': registration['id'], 'registered_at': registration['registered_at'],
                          'flows_sha256': src['sha256'], 'last_days': values[-3:]})
    return {'trace': {'flows_cell': 'Tracking!C36', 'date_cell': 'Tracking!B36',
        'raw_destination_cells': {col+'36': tracking[col+'36'] for col in 'DEFGHIJK'},
        'date_cache': tracking['B36'], 'total_cache': tracking['C36'],
        'source_definitions': {f'Tracking!B{i}': tracking[f'B{i}'] for i in range(1, 10)},
        'production_mtd_cell': 'Production mcm_d!HP465',
        'production_mtd_cache': books['production']['sheets']['Production mcm_d']['HP465'],
        'sources': bundle['sources']}, 'vintage_comparisons': sorted(captures, key=lambda r:r['cutoff_utc']),
        'registered_snapshot_comparisons': snapshots, 'cutoff_sensitivity': comparisons,
        'unchanged_packages_mcm_d': packages,
        'decision': 'Not justified as a confirmed complete-day physical production actual. Current gas-day nomination/provisional proxy evidence; exact provider period mapping still unverified. No systematic workbook date shift found. Propose explicit period/finality/semantic validation; operational adoption remains unapproved.'}


def event_timing(before, after, dates):
    """Nonadditive event ledger, kept separate from the aggregate target."""
    def latest(events):
        result = {}
        for event in events:
            key = (event['event_id'], event['asset'])
            if key not in result or event['revision'] > result[key]['revision']:
                result[key] = event
        return result
    initial, final = latest(before['events']), latest(after['events'])
    rows = []
    metadata_changed = []
    for key in sorted(initial.keys() | final.keys()):
        a, z = initial.get(key, {}), final.get(key, {})
        if a.get('revision') != z.get('revision'):
            metadata_changed.append({'event_id': key[0], 'asset': key[1],
                'old_revision': a.get('revision'), 'new_revision': z.get('revision'),
                'latest_publication_utc': (z or a)['publication_at']})
        for day in dates:
            change = z.get('daily_unavailable_mcm_d', {}).get(day, 0.) - a.get('daily_unavailable_mcm_d', {}).get(day, 0.)
            if abs(change) < 1e-8:
                continue
            publication = datetime.fromisoformat((z or a)['publication_at'])
            start = datetime.combine(date.fromisoformat(day), time(), OSLO)
            end = datetime.combine(date.fromisoformat(day)+timedelta(days=1), time(), OSLO)
            timing = 'before operating date' if publication < start else (
                'during operating date' if publication < end else 'after operating date')
            rows.append({'event_id': key[0], 'asset': key[1], 'operating_date': day,
                'event_capacity_change_mcm_d': change, 'latest_publication_utc': publication.isoformat(),
                'latest_revision_timing': timing,
                'caution': 'Latest revision time is not necessarily first announcement or time this capacity value became known; overlapping event changes are nonadditive.'})
    return {'event_day_changes': rows, 'metadata_revision_changes': metadata_changed,
        'nonadditive_positive_exposure_mcm': sum(max(0., r['event_capacity_change_mcm_d']) for r in rows),
        'nonadditive_negative_exposure_mcm': sum(min(0., r['event_capacity_change_mcm_d']) for r in rows)}


def maintenance_analysis(folder, bundle):
    prior = json.loads((PRIOR/'results.json').read_text(encoding='utf-8'))
    fixed = prior['fixed_holdout_comparison']['fixed_months']
    samples = bundle['maintenance']['forecast_history']['samples']
    training = []
    comparisons = []
    events = []
    for sample in samples:
        month = sample['month']
        dates = maintenance.calendar_dates(month)
        future = dates[-9:]
        current = evidence(folder, 'aggregate-month-end', month=month)
        month_end = [current['data']['points'][day] for day in dates]
        original = sample['origin_profile_mcm_d']
        final = sample['outcome_profile_mcm_d']
        training.append({'month': month, 'month_end_available_utc': current['identity']['cutoff'],
            'plus_seven_available_utc': sample['outcome_cutoff'],
            'full_profile_unchanged': all(abs(a-z)<1e-8 for a,z in zip(month_end, final)),
            'month_end_profile_mcm_d': month_end})
        if month not in fixed:
            continue
        initial_future = sum(original[-9:])
        final_future = sum(final[-9:])
        month_end_future = sum(month_end[-9:])
        differences = [a-z for a,z in zip(final[-9:], month_end[-9:])]
        preday = [evidence(folder, 'aggregate-before-day', month=month, operating_date=day)['data']['points'][day]
                  for day in future]
        preday_net = sum(a-z for a,z in zip(preday, original[-9:]))
        after_starts = [a-z for a,z in zip(month_end[-9:], preday)]
        target = final_future - initial_future
        backfill = final_future - month_end_future
        comparisons.append({'month': month, 'review_cutoff_utc': sample['origin_cutoff'],
            'month_end_cutoff_utc': current['identity']['cutoff'], 'plus_seven_cutoff_utc': sample['outcome_cutoff'],
            'known_future_at_origin_mcm': initial_future,
            'final_future_at_month_end_mcm': month_end_future,
            'final_future_at_plus_seven_mcm': final_future,
            'net_revisions_month_end_mcm': month_end_future-initial_future,
            'net_revisions_plus_seven_mcm': target,
            'post_month_end_net_change_mcm': backfill,
            'post_month_end_positive_mcm': sum(max(0., v) for v in differences),
            'post_month_end_negative_mcm': sum(min(0., v) for v in differences),
            'post_month_end_share_of_net_target': backfill/target if abs(target)>1e-8 else None,
            'before_day_future_exposure_mcm': sum(preday), 'before_day_net_revisions_mcm': preday_net,
            'after_day_starts_net_change_mcm': sum(after_starts),
            'after_day_starts_positive_mcm': sum(max(0., v) for v in after_starts),
            'after_day_starts_negative_mcm': sum(min(0., v) for v in after_starts),
            'before_day_profile_mcm_d': dict(zip(future, preday)),
            'interpretation': 'Before-day series stitches distinct UTC information cutoffs immediately before Oslo calendar midnight for each operating date. Later differences include legitimate same-day outages as well as later corrections; they are not all retrospective or lost production.'})
        end_events = evidence(folder, 'events-month-end', month=month)['data']['data']
        with sources.read_policy(False):
            start_events = maintenance.archive_events(DEFAULT_STATE, month, sample['origin_cutoff'])['data']
            after_events = maintenance.archive_events(DEFAULT_STATE, month, sample['outcome_cutoff'])['data']
        events.append({'month': month,
            'origin_to_month_end': event_timing(start_events, end_events, future),
            'month_end_to_plus_seven': event_timing(end_events, after_events, future)})
    scores = {}
    errors = []
    for vintage, target_key in [('Plus seven', 'net_revisions_plus_seven_mcm'),
                               ('Month end', 'net_revisions_month_end_mcm')]:
        for method in ('Zero', 'Direct', 'Conditional total'):
            rows = []
            for fold in prior['fixed_holdout_comparison']['origins']:
                outcome = next(c for c in comparisons if c['month'] == fold['month'])[target_key]
                prediction = fold['forecasts_mcm'][method]
                row = {'month': fold['month'], 'prediction': prediction, 'actual': outcome}
                rows.append(row)
                errors.append({**row, 'vintage': vintage, 'method': method, 'error_mcm': prediction-outcome})
            scores.setdefault(vintage, {})[method] = previous.metrics(rows)
    # The alternative target is identical in every training profile. Releasing
    # it seven days earlier also changes no available training cohort: all
    # actual review origins fall after both prior-month release timestamps.
    availability = []
    for test in samples:
        old = sorted(s['month'] for s in samples if s['outcome_cutoff'] < test['origin_cutoff'])
        new = sorted(s['month'] for s in samples if month_end_cutoff(s['month']) < test['origin_cutoff'])
        availability.append({'origin': test['month'], 'cohort_unchanged': old == new,
                             'old_available_months': old, 'new_available_months': new})
    equivalent = all(r['full_profile_unchanged'] for r in training) and all(r['cohort_unchanged'] for r in availability)
    return {'fixed_origins': fixed, 'aggregate_outcomes': comparisons, 'event_diagnostics': events,
        'frozen_prediction_scores': scores, 'individual_errors': errors, 'training_profile_checks': training,
        'training_availability_checks': availability, 'consistent_training_target_equivalent': equivalent,
        'consistent_month_end_training_scores': deepcopy(scores['Month end']) if equivalent else None,
        'training_replay_basis': 'Numerical target/feature and information-cohort equivalence verified for every original training sample and origin. Unchanged inputs imply identical rolling selection, fitting and predictions; no retuning or fictitious release timestamp. The accepted eligibility helper hardcodes a post-month-end outcome condition and was not altered.',
        'october_reference_mcm': 98.8, 'october_new_unplanned_reference_mcm': 9.64,
        'decision': 'No material aggregate month-end backfill in the fixed experiment. Retain existing capacity models/evaluation; no historical average backfill correction or new capacity-to-gas conversion.'}


def render_report(result):
    def table(headers, rows):
        return '\n'.join(['| '+' | '.join(headers)+' |', '| '+' | '.join(['---']*len(headers))+' |']+
            ['| '+' | '.join(map(str, row))+' |' for row in rows])
    def number(value):
        return f'{value:.3f}'
    production = result['production']
    old, new = production['cutoff_sensitivity']
    maintenance_result = result['maintenance']
    revision_dates = [
        ('2026-10-19', '2026-10-19T09:00:00'), ('2026-10-20', '2026-10-21T09:00:00'),
        ('2026-10-21', '2026-10-22T09:03:30'), ('2026-10-22', '2026-10-22T09:03:30')]
    vintages = {r['cutoff_utc']: r['daily_totals_mcm_d'] for r in production['vintage_comparisons']}
    latest = vintages['2026-10-23T09:00:00']
    lines = ['# Production actual-day quality and maintenance outcome vintages', '',
        '**Decision:** introduce an explicit provisional/source-quality rule for production observations, subject to review before adoption. '+
        'Retain the maintenance models and their historical evaluation: no month-end aggregate backfill was found. '+
        'The frozen review, operational cutoffs and assumptions have not been changed.', '',
        '## Production: 300.7 is a source-reconciled nomination proxy, not a verified final production actual', '',
        '`Flows → Tracking!B36` labels 22 October; `C36` contains 300.7. Raw cells D:K reconcile to '+
        'Zeebrugge 42.8, Dunkerque 44.8, Emden 80.5, Dornum 54.8, Easington 43.9, SEGAL 15.7, '+
        'St Fergus 0.0 and Nybro 18.2 mcm/d. Groups M:P reconcile independently. The same workbook expressions feed '+
        '`Production mcm_d!HP465` via Gassco_raw. Source identifiers and formulas are retained in results.json. '+
        'The production/flows files were registered at 22 October 09:03:30/09:03:33 UTC; those are ingestion times, not publication times.', '',
        'The provider labels these series `actual`, `intraday`, unit `mcm`, and “Gassco Flows daily data”. '+
        'The workbook applies the daily-mean operator `@A:d`; raw provider observations in this window are midnight-labelled daily scalars. '+
        'Metadata do not supply a settled-day flag or period-end timestamp. The returned `updated_at` is '+
        'a series update timestamp (23 October 07:03 UTC in the Easington probe), not a historical per-point publication time.', '',
        'Direct source evidence resolves the semantics: the Gassco page is headed **Exit Nomination – History** and its point catalogue '+
        'identifies Sum Exit Nominations NCS. [Gassco’s publication principles, sections 2–3](https://umm.gassco.no/resources/Principles%20for%20publication%20on%20umm.pdf) '+
        'describe current-gas-day nominations and historical final daily nominations. Neither is independently measured field production. '+
        'The saved current page/catalogue corroborate the document. Direct chart-history endpoints returned 404, so no live-chart period-boundary metadata is claimed.', '',
        '[Gassled terms, definition of Day](https://gassco.eu/wp-content/uploads/2023/03/gassled-terms-and-conditions.pdf) '+
        'use a morning-to-morning gas day dated by its start, with different boundaries for certain SEGAL-related exits. '+
        'A midnight label alone does not establish that operating period. No systematic workbook-versus-provider date shift was found; '+
        'the exact importer mapping from gas-day period to label is not independently documented. Therefore we do not move all dates by one day '+
        'or infer incompleteness from registration time alone. The latest row cannot be justified as a **confirmed complete-day physical production actual**. '+
        'It should be treated as a provisional nomination proxy until period/finality evidence is supplied.', '',
        '### Small historical-vintage check', '',
        table(['Date label', 'Initial query cutoff UTC', 'Initial total', '23 Oct 09:00 total', 'Revision mcm/d'], [
            [day, cutoff, number(vintages[cutoff][day]), number(latest[day]), number(latest[day]-vintages[cutoff][day])]
            for day, cutoff in revision_dates]), '',
        'Three of four selected dates changed; this is a bounded diagnostic, not an estimated population revision frequency. '+
        'The older registered flow snapshot contains 19 October at 335.89; the newer one contains 337.90 on the same date. '+
        'The 22 October row is still 300.7 in the 22 October end-of-day query but becomes 302.7 in the following morning’s vintage. '+
        'At 22 October 03:59 UTC the provider’s latest available label was 20 October; by 09:03 it also exposed 21 and 22 October. '+
        'This bounds availability but does not identify an exact first-publication timestamp. Variable publication lag and later revisions '+
        'make a universal one-day-finality rule unsafe. Post-review observations are used only to diagnose revisions, never as inputs to the frozen sensitivity.', '',
        'The application’s current “complete” rule checks numeric raw destinations, reconciled totals, duplicates and consecutive date coverage. '+
        'It does not test reporting-period completion, nomination-versus-production meaning, or final/provisional status. '+
        'The verified defect is that numeric coverage is presented as confirmed actuality/finality. '+
        'An isolated `observation_status` function now requires explicit source kind, timezone-aware period end and finality evidence. '+
        'It never promotes nominations to physical production actuals. **It is not wired into the dashboard or accepted cutoff selection.**', '',
        '### Frozen cutoff sensitivity, with maintenance information retained on 22 October', '',
        table(['Metric', 'Frozen through 22 Oct', 'Completed-day proxy through 21 Oct'], [
            ['Observed / remaining dates', f"{old['observed_days']} / {old['remaining_days']}", f"{new['observed_days']} / {new['remaining_days']}"],
            ['MTD average mcm/d', number(old['mtd_mcm_d']), number(new['mtd_mcm_d'])],
            ['MTD discrepancy mcm/d', number(old['observed_discrepancy_mcm_d']), number(new['observed_discrepancy_mcm_d'])],
            ['Required remaining rate mcm/d', number(old['required_remaining_mcm_d']), number(new['required_remaining_mcm_d'])],
            ['Illustrative remaining rate mcm/d', number(old['forecast_remaining_mcm_d']), number(new['forecast_remaining_mcm_d'])],
            ['Illustrative month-end average mcm/d', number(old['illustrative_month_end_mcm_d']), number(new['illustrative_month_end_mcm_d'])],
            ['Maintenance-conditioned residual mcm/d', number(old['residual_before_fields_mcm_d']), number(new['residual_before_fields_mcm_d'])],
            *[['Residual after '+name+' mcm/d', number(old['package_residuals_mcm_d'][name]), number(new['package_residuals_mcm_d'][name])]
              for name in production['unchanged_packages_mcm_d']]]), '',
        'All original daily values are preserved: the alternative uses 6,962.13 mcm through 21 October and forecasts ten whole labelled dates, 22–31. '+
        'It uses completed reporting-day **nomination proxies**, not newly verified physical production. '+
        'The original workbook target stays 326.379112 mcm/d. Required remaining rate = (31 × target − proxy volume) / 10. '+
        'The MTD-continuation baseline is a conditional assumption; excluding a low provisional day raises that baseline, not observed gas production.', '',
        'Maintenance information remains the frozen 22 October evidence; announcements are not rewound to 21 October. '+
        'The existing 9.64 mcm new-unplanned exposure and 50% assumption retain exactly **4.82 mcm** gas-loss volume '+
        'on 23–31 October, with full-month effect −0.155484 mcm/d. We do not multiply the nine-day allowance by ten or '+
        'invent a production loss for 22 October. Its nine-day loss profile averages 0.482 mcm/d across the alternative ten forecast dates. '+
        'Unchanged conditional package capacity is 2.485425 mcm/d, verified supported capacity zero. '+
        'The broad-package residual rises from 1.108615 to 2.509979 mcm/d. No candidates or manual inputs were regenerated.', '',
        '## Maintenance: month-end and +7 aggregate targets are identical', '',
        'We queried actual historical aggregate vintages at Europe/Oslo month-end, converted to UTC: September ends at 21:59:59 UTC, '+
        'October at 22:59:59 after the clock change. The original review and +7 cutoffs remain exactly as frozen. '+
        'Operating-date labels follow the existing Oslo daily convention. All 16 original seasonal training profiles '+
        'and the seven fixed development origins were retained; no current October outcome or new final holdout was inspected.', '',
        table(['Origin', 'Known future at review', 'Final future at month end', 'Final future at +7', 'Backfill mcm', 'Share of net revisions'], [
            [row['month'], number(row['known_future_at_origin_mcm']), number(row['final_future_at_month_end_mcm']),
             number(row['final_future_at_plus_seven_mcm']), number(row['post_month_end_net_change_mcm']), '0%']
            for row in maintenance_result['aggregate_outcomes']]), '',
        'Positive and negative aggregate post-month-end changes are both zero on every future date. '+
        'This is stronger than a cancelling net zero. Event catalogues do contain later metadata revisions: '+
        'October 2023 Oseberg changes −4.5 mcm event exposure; September 2024 Åsgard changes +1.575. '+
        'These are overlapping event-level quantities, not additive aggregate changes. Other later revision numbers change '+
        'no future-day event capacity. A late timestamp therefore cannot be used as an aggregate backfill estimate. '+
        'The saved event/date ledger retains sign, physical date and latest publication timing; it does not pretend to recover the first announcement from a latest-revision timestamp.', '',
        table(['Method', 'Original MAE / bias mcm', 'Month-end MAE / bias mcm'], [
            [method, ' / '.join(number(scores[method][key]) for key in ('mae_mcm', 'bias_mcm')),
             ' / '.join(number(maintenance_result['frozen_prediction_scores']['Month end'][method][key]) for key in ('mae_mcm', 'bias_mcm'))]
            for scores in [maintenance_result['frozen_prediction_scores']['Plus seven']]
            for method in ('Direct', 'Zero', 'Conditional total')]), '',
        table(['Origin', 'Month-end net outcome', 'Direct error', 'Zero error', 'Total-model error'], [
            [row['month'], number(row['net_revisions_month_end_mcm'])]+[
                number(next(e['error_mcm'] for e in maintenance_result['individual_errors']
                            if e['month']==row['month'] and e['method']==method and e['vintage']=='Month end'))
                for method in ('Direct', 'Zero', 'Conditional total')]
            for row in maintenance_result['aggregate_outcomes']]), '',
        'Rankings and errors are unchanged. For consistent month-end training, every full historical profile '+
        '(features and targets) is numerically identical, and releasing the outcome earlier changes no training cohort '+
        'at any original review origin. We verified both conditions for all 16 samples, so rolling selection and fitted '+
        'predictions are exactly equivalent without retuning. This is an equivalence-verified replay, not a claim that '+
        'the accepted eligibility helper natively supports new outcome dates. The seven reused origins remain development evidence.', '',
        '### Stricter before-operating-date information', '',
        'A further 63 exact historical aggregate queries reconstruct the capacity known just before each of the nine '+
        'Oslo calendar dates. These are daily knowledge vintages, not one forecast-origin snapshot or gas-day start boundaries.', '',
        table(['Origin', 'Net revisions known before each date', 'Further change after dates begin', 'Final net revisions mcm'], [
            [row['month'], number(row['before_day_net_revisions_mcm']), number(row['after_day_starts_net_change_mcm']),
             number(row['net_revisions_month_end_mcm'])] for row in maintenance_result['aggregate_outcomes']]), '',
        'Across the seven cases, 297.018 mcm of signed change arrives after the affected calendar date begins '+
        '(31.7% of the 937.722 mcm final net revisions). This includes genuine same-day outages, not only '+
        'retrospective corrections. The latest event metadata cannot separate their announcement histories exactly. '+
        'It affects advance actionability, not the month-end-backfill result or whether restrictions physically occurred. '+
        'Forecasting unannounced maintenance is precisely intended to allow for some information not known before its operating day. '+
        'No arbitrary “actionable fraction” is subtracted from the October forecast.', '',
        '## Recommendation and scope', '',
        '**Production:** adopt an explicitly provisional-data/source-quality policy only after review of the isolated proposal. '+
        'Use separate complete-production/proxy and maintenance-information cutoffs. The 21 October alternative is a material sensitivity, '+
        'not a silent replacement or a validated central forecast. Obtain the importer’s reporting-period mapping and '+
        'a finality/settled-production indicator before calling the feed confirmed production.','',
        '**Maintenance:** retain the existing capacity models, evaluation and fixed +98.80 mcm reference. '+
        'There is no evidence here of systematic overstatement from post-month-end aggregate revisions. '+
        'The prior concern is resolved for this sample; stop investigating that particular backfill hypothesis. '+
        'The operational 9.64 mcm allowance is unchanged, and no new capacity-to-production conversion is introduced.','',
        '**Next action:** review the provisional-observation rule and the 21 October proxy sensitivity for operational adoption. '+
        'Then redirect modelling work to field-adjustment forecast accuracy rather than further month-end-backfill analysis.','',
        '## Reproduction and integrity', '',
        'Run with the mandated interpreter and PYTHONPATH=.; `--analyse --checks` uses saved evidence only. '+
        '`--capture` and `--capture-before-days` are explicit bounded read-only source actions and reuse existing experiment captures. '+
        'They never refresh the accepted cache or review database. The evidence directory retains query cutoffs and retrieval times.','',
        '```powershell',
        f"& '{ROOT.parent / '.envs/env1.0/python.exe'}' norway/experiments/vintage_completeness.py --analyse --checks",
        '```', '',
        'Only the follow-up experiment, its tests and this new analysis directory were added. '+
        'Source workbooks, registered snapshots, accepted modules, saved review database, prior experiment and Git staging '+
        'are hash-checked against the initial guard. No Excel execution, source saves, Shooju writes, operational adoption, commit or push. '+
        (f"{result['verification']['tests_run']} targeted tests passed, with {result['verification']['flows_rows']} flows regression rows verified. "
         if result.get('verification') else '')+
        'Exact hashes, test results, query evidence and individual-origin calculations are in results.json.', '']
    return '\n'.join(lines)


def analyse(folder, run_checks):
    import io
    import unittest
    baseline_guard = json.loads((folder/'initial-guards.json').read_text(encoding='utf-8'))
    assert guards() == baseline_guard, 'Protected inputs changed since the experiment began'
    with sources.read_policy(False):
        bundle = previous.frozen()
        result = {'experiment': 'actuals-maintenance-vintages-2026-10-23-v1',
            'reference_run_id': bundle['run_id'], 'reference_registration_id': bundle['registration_id'],
            'production': production_analysis(folder, bundle),
            'maintenance': maintenance_analysis(folder, bundle)}
        if run_checks:
            modules = ['norway.experiments.test_vintage_completeness',
                       'norway.tests.test_review.ArithmeticTests',
                       'norway.tests.test_conditional_forecast', 'norway.tests.test_total_maintenance',
                       'norway.tests.test_review.WorkbookBenchmarkTests.test_at_least_37_consecutive_rows_and_all_intermediate_caches']
            stream = io.StringIO()
            checked = unittest.TextTestRunner(stream=stream, verbosity=1).run(unittest.defaultTestLoader.loadTestsFromNames(modules))
            if not checked.wasSuccessful():
                raise AssertionError(stream.getvalue())
            from norway.tests.reference import reference_opened
            from norway import flows
            with reference_opened() as (_, books):
                rows = flows.benchmark(books['flows'])
            assert len(rows) == 51 and all(row['verified'] for row in rows)
            result['verification'] = {'tests_run': checked.testsRun, 'failures': 0, 'errors': 0,
                'skipped': len(checked.skipped), 'flows_rows': len(rows), 'output': stream.getvalue()}
    assert guards() == baseline_guard
    result['integrity'] = {'protected_files_unchanged': True, 'files_sha256': baseline_guard['files'],
        'git_head': baseline_guard['head'], 'index_sha256': hashlib.sha256(baseline_guard['index'].encode()).hexdigest(),
        'script_sha256': digest(Path(__file__)),
        'evidence_sha256': {str(p.relative_to(folder)): digest(p) for p in folder.rglob('*.json')
                           if p.name not in ('results.json', 'initial-guards.json')}}
    if (folder/'results.json').exists():
        saved = json.loads((folder/'results.json').read_text(encoding='utf-8'))
        for key in ('reference_run_id', 'reference_registration_id', 'production', 'maintenance'):
            assert result[key] == saved[key], 'Frozen replay differs: '+key
        print('Offline scientific results reproduce exactly; existing output files preserved.')
        return
    write_new(folder/'results.json', result)
    with (folder/'REPORT.md').open('x', encoding='utf-8') as stream:
        stream.write(render_report(result))
    print(json.dumps({'report': str(folder/'REPORT.md'), 'tests': result.get('verification'),
        'protected_files_unchanged': True}, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--capture', action='store_true')
    parser.add_argument('--capture-before-days', action='store_true')
    parser.add_argument('--analyse', action='store_true')
    parser.add_argument('--checks', action='store_true')
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    before = guards()
    if not (args.output / 'initial-guards.json').exists():
        write_new(args.output / 'initial-guards.json', before)
    if args.capture:
        capture(args.output, previous.frozen())
    if args.capture_before_days:
        capture_before_days(args.output, previous.frozen())
    if args.analyse:
        analyse(args.output, args.checks)
    assert guards() == before, 'Protected inputs, old experiments, review history or index changed'


if __name__ == '__main__':
    main()

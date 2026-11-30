"""Real-formula, interval, source and dashboard workflow verification."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
import statistics
from unittest.mock import patch

import pytest

from norway import production, maintenance_forecast
from norway.maintenance_references import workbook_references, group_reference
from norway.maintenance_workflow import calculate
from norway.maintenance_waterfall import workflow_review
from norway.analysis.maintenance_accounting_inputs import load_inputs
from norway.analysis.maintenance_accounting import month_dates
from norway.analysis.maintenance_shadow_inputs import refresh_snapshot
from norway.analysis.maintenance_workflow_run import OUTPUT


@pytest.fixture(scope='module')
def sleipner_capture():
    from norway.analysis.maintenance_accounting_inputs import read_registered_book

    sources=json.loads((OUTPUT/'follow-up-20261123-sources.json').read_bytes())
    prior=json.loads((OUTPUT/'follow-up-20261123-results.json').read_bytes())
    book,_=read_registered_book(prior['workbook_registration']['sources']['production'])
    dates=[row['date'] for row in sources['actuals_refresh']['snapshot']['observations']]
    return sources['maintenance_snapshot'], book, dates, prior


def test_approved_d7a_ledger_changes_only_the_reviewed_stream(sleipner_capture):
    snapshot, book, dates, prior=sleipner_capture
    result=calculate(snapshot, book, dates)
    account=result['accounting']
    assert account['complete_known_adjustment'] and not account['unresolved']
    assert not result['operationally_applied'] and result['national_validated_loss_mcm_d'] is None
    streams=account['streams']
    assert [s for s in streams if s['node']!='Sleipner']==prior['accounting']['streams']
    stream=next(s for s in streams if s['node']=='Sleipner')
    assert len(stream['connected_fields'])==7
    assert set(stream['connected_fields']).isdisjoint(prior['accounting']['selected_fields'])
    case=json.loads((OUTPUT/'sleipner-2026-378-accounting-check.json').read_bytes())['candidate_full_d7a_case']
    assert stream['daily_loss_mcm_d']==stream['notice_profiles']['2026-378']==stream['category_profiles']['known_unplanned']
    assert stream['daily_loss_mcm_d']==pytest.approx(case['daily_loss'])
    for day,loss in account['daily_loss_mcm_d'].items():
        assert loss==pytest.approx(prior['accounting']['daily_loss_mcm_d'][day]+case['daily_loss'][day])
    effect=result['physical_effects']['Sleipner']
    assert [r for r in effect['intervals'] if r['binding_notice_ids']]==case['binding_intervals']
    assert account['timing']['delta_known_mcm_d']==pytest.approx(case['timing']['delta_known_mcm_d'])
    notice=next(n for n in result['notices'] if n['event_id']=='2026-378')
    assert notice['source_metadata']['type_of_unavailability']=='Unplanned'
    assert notice['alpha']==1. and notice['normal_throughput_mcm_d']==pytest.approx(14.681454)
    assert notice['conditional_mapping'] in result['assumptions']
    assert notice['joint_asset_attribution_mcm_d'] is None
    assert notice['attributed_monthly_loss_mcm_d']==pytest.approx(5.5/30)
    node=next(n for n in result['nodes'] if n['node']=='Sleipner')
    assert node['physical_loss_mcm_d'] is None and node['selected_loss_mcm_d']==pytest.approx(5.5/30)


def d7a_follow_up_snapshot(original):
    snapshot=deepcopy(original)
    snapshot['as_of']='2026-11-26T10:00:00+00:00'
    template=[record for record in original['events']['records']
        if record['fields']['source_obj']['event_id']=='2026-378']
    for record in deepcopy(template):
        meta=record['fields']['source_obj']
        meta.update(event_id='2026-379',revision='002',publication_date_time='2026-11-24T19:24:28+0100',event_status='Active')
        record['sid']=record['sid'].replace('2026-378','2026-379')
        value={'Technical Capacity':13.2,'Available Capacity':7.1,'Unavailable Capacity':6.1}[meta['capacity_type']]
        record['points']={(datetime.fromisoformat(stamp)+timedelta(days=offset)).isoformat():value
            for stamp in record['points'] for offset in (2,3)}
        snapshot['events']['records'].append(record)
    return snapshot


def test_approved_follow_up_d7a_notice_restores_complete_monthly_target(sleipner_capture):
    original,book,dates,_=sleipner_capture
    dates=month_dates('2026-11')[:24]
    prior=calculate(original,book,dates)
    result=calculate(d7a_follow_up_snapshot(original),book,dates)
    account=result['accounting']
    assert account['complete_known_adjustment'] and not account['unresolved']
    stream=next(stream for stream in account['streams'] if stream['node']=='Sleipner')
    assert set(stream['notice_profiles'])=={'2026-378','2026-379'}
    follow_up=stream['notice_profiles']['2026-379']
    assert sum(follow_up.values())==pytest.approx(12.2)
    assert follow_up['2026-11-24']==pytest.approx(4.575)
    assert follow_up['2026-11-25']==pytest.approx(6.1)
    assert follow_up['2026-11-26']==pytest.approx(1.525)
    assert [stream for stream in account['streams'] if stream['node']!='Sleipner']==[
        stream for stream in prior['accounting']['streams'] if stream['node']!='Sleipner']
    notices=[notice for notice in result['notices'] if notice['asset']=='Sleipner' and notice['positive_restriction']]
    assert all(notice['alpha']==1. and notice['conditional_mapping'] for notice in notices)
    node=next(node for node in result['nodes'] if node['node']=='Sleipner')
    assert node['physical_loss_mcm_d'] is None
    daily=[{'date':day,'actual_mcm_d':320.} for day in month_dates('2026-11')[:24]]
    diagnostics=production.diagnostics(319.,320.,'2026-11',[row['date'] for row in daily])
    bridge=workflow_review(result,diagnostics,daily,{},controls={
        'maintenance_impact_method':'Direct production loss','maintenance_direct_loss_mcm_d':0.})
    assert bridge['complete'] and not bridge['unresolved_components']
    assert bridge['remaining_difference_mcm_d']==pytest.approx(
        bridge['current_deviation_mcm_d']+bridge['planned_maintenance_effect_mcm_d']+
        bridge['extra_unplanned_risk_full_month_change_mcm_d'])


@pytest.mark.parametrize('change,admitted',[('revision',True),('earlier_revision',False),('dates',False),
                                            ('capacity',False),('extra_notice',False)])
def test_follow_up_d7a_admits_only_reviewed_events_with_unchanged_start_and_capacity(sleipner_capture,change,admitted):
    from norway.analysis.maintenance_shadow import capacity_events
    from norway.maintenance_workflow import reviewed_d7a_notices

    original,book,dates,_=sleipner_capture
    snapshot=d7a_follow_up_snapshot(original)
    for record in snapshot['events']['records']:
        meta=record['fields']['source_obj']
        if meta['event_id']!='2026-379':
            continue
        # A later revision with identical content is a routine reissue.
        if change=='revision':meta['revision']='003'
        if change=='earlier_revision':meta['revision']='001'
        if change=='extra_notice':meta['event_id']='unreviewed-sleipner-notice'
        if change=='dates':  # a moved start is a new outage period, not a duration revision
            record['points']={(datetime.fromisoformat(stamp)+timedelta(hours=1)).isoformat():value
                for stamp,value in record['points'].items()}
        if change=='capacity':
            value={'Technical Capacity':13.2,'Available Capacity':7.,'Unavailable Capacity':6.2}[meta['capacity_type']]
            record['points']=dict.fromkeys(record['points'],value)
    _,notices,unresolved,_=capacity_events(snapshot)
    assert not unresolved
    assert bool(reviewed_d7a_notices([notice for notice in notices if notice['asset']=='Sleipner']))==admitted


def extended_revision_snapshot(original, hours=24, revision='003', as_of='2026-11-27T10:00:00+00:00'):
    """Mirror live 2026-379 rev. 003: same capacities, end extended by 24 h."""
    snapshot=d7a_follow_up_snapshot(original)
    snapshot['as_of']=as_of
    for record in snapshot['events']['records']:
        meta=record['fields']['source_obj']
        if meta['event_id']!='2026-379':
            continue
        meta.update(revision=revision,publication_date_time='2026-11-25T19:46:09+0100',remarks='Uncertain duration')
        last=max(datetime.fromisoformat(stamp) for stamp in record['points'])
        value=next(iter(record['points'].values()))
        record['points'].update({(last+timedelta(hours=hour)).isoformat():value for hour in range(1,hours+1)})
    return snapshot


def test_duration_only_revision_inherits_d7a_and_recalculates_the_loss(sleipner_capture):
    original,book,_,_=sleipner_capture
    dates=month_dates('2026-11')[:26]
    approved=calculate(d7a_follow_up_snapshot(original),book,dates)
    result=calculate(extended_revision_snapshot(original),book,dates)
    account=result['accounting']
    assert account['complete_known_adjustment'] and not account['unresolved']
    stream=next(s for s in account['streams'] if s['node']=='Sleipner')
    revised=stream['notice_profiles']['2026-379']
    # Same start and capacity; the end moves 24 h, so exactly one more day of 6.1 mcm/d.
    assert sum(revised.values())==pytest.approx(12.2+6.1)
    assert revised['2026-11-26']==pytest.approx(6.1) and revised['2026-11-27']==pytest.approx(1.525)
    assert stream['notice_profiles']['2026-378']==next(s for s in approved['accounting']['streams']
                                                     if s['node']=='Sleipner')['notice_profiles']['2026-378']
    notice=next(n for n in result['notices'] if n['event_id']=='2026-379')
    assert notice['conditional_mapping'] and notice['d7a_duration_revised']
    assert notice['d7a_reviewed_revision']==2 and notice['d7a_reviewed_end_utc']=='2026-11-26T05:00:00+00:00'
    assert notice['attributed_monthly_loss_mcm_d']==pytest.approx(18.3/30)
    assert not next(n for n in result['notices'] if n['event_id']=='2026-378')['d7a_duration_revised']
    # The uncertain duration is kept as a bounded sensitivity, not resolved or added.
    duration=[s for s in result['input_sensitivities'] if s['kind']=='uncertain_duration' and s['event_id']=='2026-379']
    assert len(duration)==1 and duration[0]['remark']=='Uncertain duration'
    remaining_days=.75+3  # 27 Nov 06:00 Oslo to month end: rest of 27 Nov, then 28-30 Nov
    assert duration[0]['monthly_loss_change_mcm_d']==pytest.approx(6.1*remaining_days/30)
    assert duration[0]['target_change_mcm_d']<0
    others=[s for s in account['streams'] if s['node']!='Sleipner']
    assert others==[s for s in approved['accounting']['streams'] if s['node']!='Sleipner']


@pytest.mark.parametrize('hours,revision',[(72,'004'),(24*8,'004')])
def test_further_duration_revisions_stay_within_the_month(sleipner_capture,hours,revision):
    original,book,_,_=sleipner_capture
    dates=month_dates('2026-11')[:26]
    result=calculate(extended_revision_snapshot(original,hours=hours,revision=revision),book,dates)
    account=result['accounting']
    assert account['complete_known_adjustment']
    profile=next(s for s in account['streams'] if s['node']=='Sleipner')['notice_profiles']['2026-379']
    # Only November hours count; a restriction beyond 1 Dec 00:00 Oslo is outside this month.
    end=min(datetime.fromisoformat('2026-11-26T05:00:00+00:00')+timedelta(hours=hours),
            datetime.fromisoformat('2026-11-30T23:00:00+00:00'))
    notified_hours=(end-datetime.fromisoformat('2026-11-24T05:00:00+00:00')).total_seconds()/3600
    assert sum(profile.values())==pytest.approx(6.1*notified_hours/24)
    assert set(profile)==set(month_dates('2026-11'))
    if hours>100:  # already reaches month end, so no further within-month bound
        assert not [s for s in result['input_sensitivities'] if s['event_id']=='2026-379']


def test_overlapping_duration_revision_and_sibling_notice_are_not_double_counted(sleipner_capture):
    """378 moved to overlap 379: the merged engine takes the lower availability per hour."""
    original,book,_,_=sleipner_capture
    dates=month_dates('2026-11')[:26]
    snapshot=extended_revision_snapshot(original)
    for record in snapshot['events']['records']:
        meta=record['fields']['source_obj']
        if meta['event_id']=='2026-378':
            # Duration-only revision of 378 that runs into the 379 period (start unchanged).
            meta.update(revision='002')
            last=max(datetime.fromisoformat(stamp) for stamp in record['points'])
            value=next(iter(record['points'].values()))
            record['points'].update({(last+timedelta(hours=h)).isoformat():value for h in range(1,49)})
    result=calculate(snapshot,book,dates)
    stream=next(s for s in result['accounting']['streams'] if s['node']=='Sleipner')
    # 24 Nov 06:00-26 Nov 06:00 Oslo is restricted by both: available min(7.7,7.1)=7.1, loss 6.1 not 11.6.
    assert stream['daily_loss_mcm_d']['2026-11-25']==pytest.approx(6.1)
    assert max(stream['daily_loss_mcm_d'].values())<=6.1+1e-9
    assert sum(sum(p.values()) for p in stream['notice_profiles'].values())==pytest.approx(sum(stream['daily_loss_mcm_d'].values()))


def test_current_workbook_reference_replaces_the_approval_time_value(sleipner_capture):
    """The 27 Nov workbook changed Eirin to a depletion formula (1.0217 mcm/d)."""
    original,book,_,_=sleipner_capture
    dates=month_dates('2026-11')[:24]
    references=workbook_references(book,'2026-11')
    references['EIRIN']=deepcopy(references['EIRIN'])
    references['EIRIN']['reference_mcm_d']=1.0217151755313076
    with patch('norway.maintenance_workflow.workbook_references',return_value=references):
        result=calculate(d7a_follow_up_snapshot(original),book,dates)
    assert result['accounting']['complete_known_adjustment']
    notice=next(n for n in result['notices'] if n['event_id']=='2026-379')
    assert notice['normal_throughput_mcm_d']==pytest.approx(14.265169,abs=5e-7)
    # 7.1 available is below both references, so the notified 6.1 is the loss either way.
    assert notice['attributed_monthly_loss_mcm_d']==pytest.approx(12.2/30)


@pytest.mark.parametrize('change',['unit','month','negative','shared_column','aggregate_twice'])
def test_invalid_workbook_feed_reference_blocks_d7a_and_names_the_input(sleipner_capture,change):
    original,book,_,_=sleipner_capture
    dates=month_dates('2026-11')[:24]
    from norway import field_construction
    references=deepcopy(workbook_references(book,'2026-11'))
    if change=='unit':references['GUNGNE']['unit']='kSm3/d'
    if change=='month':references['GUNGNE']['month']='2026-10'
    if change=='negative':references['GUNGNE']['reference_mcm_d']=-1.
    if change=='shared_column':references['EIRIN']['column']=references['UTGARD']['column']
    real=field_construction.aggregate_coefficients

    def coefficients(book,row,columns):
        found=real(book,row,columns)
        # A feed counted twice in the national formula leaves the aggregation boundary.
        return {**found,references['EIRIN']['column']:2} if change=='aggregate_twice' else found
    with patch('norway.maintenance_workflow.workbook_references',return_value=references), \
         patch.object(field_construction,'aggregate_coefficients',coefficients):
        result=calculate(d7a_follow_up_snapshot(original),book,dates)
    assert not result['accounting']['complete_known_adjustment']
    reason=next(b['reason'] for b in result['accounting']['unresolved'] if b['node']=='Sleipner')
    assert reason.startswith('The D7A treatment needs a valid seven-feed workbook reference: ')
    expected={'unit':'GUNGNE is not a 2026-11 mcm/d rate','month':'GUNGNE is not a 2026-11 mcm/d rate',
              'negative':'GUNGNE has no finite non-negative rate','shared_column':'feeds share a workbook column',
              'aggregate_twice':'EIRIN (Production mcm_d!'}[change]
    assert expected in reason
    assert all('conditional_mapping' not in n for n in result['notices'])


def troll_rows(original, values=(137.3,121.3,17.), event_id='2026-380', revision='002'):
    rows=deepcopy([r for r in original['events']['records'] if r['fields']['source_obj']['event_id']=='2026-378'])
    for row in rows:
        meta=row['fields']['source_obj']
        meta.update(event_id=event_id,affected_asset_or_unit='Troll',revision=revision)
        row['sid']=row['sid'].replace('2026-378',event_id)
        row['points']=dict.fromkeys(row['points'],dict(zip(('Technical Capacity','Available Capacity',
            'Unavailable Capacity'),values))[meta['capacity_type']])
    return rows


def test_troll_2026_380_uses_the_notified_unavailable_capacity_with_sensitivity(sleipner_capture):
    original,book,dates,_=sleipner_capture
    snapshot={**original,'events':{**original['events'],'records':original['events']['records']+troll_rows(original)}}
    result=calculate(snapshot,book,dates)
    account=result['accounting']
    assert account['complete_known_adjustment'] and 'Troll' in account['selected_nodes']
    notice=next(n for n in result['notices'] if n['event_id']=='2026-380')
    # Live 2026-380 rev. 002: 137.3 - 121.3 = 16.0, but 17.0 is notified.
    assert notice['capacity_status']=='Provisional: source capacity identity inconsistent'
    assert notice['source_inconsistency']['warning']==('2026-380 rev. 002: technical 137.3 − available 121.3 = 16, '
                                                       'but unavailable is 17 mcm/d')
    stream=next(s for s in account['streams'] if s['node']=='Troll')
    node=next(n for n in result['nodes'] if n['node']=='Troll')
    # Interval engine: loss = min(Q,C) - min(Q,A) with A = 137.3 - 17 = 120.3 (central).
    expected=min(node['normal_throughput_mcm_d'],137.3)-min(node['normal_throughput_mcm_d'],120.3)
    assert sum(stream['notice_profiles']['2026-380'].values())==pytest.approx(expected)
    sensitivity=next(s for s in result['input_sensitivities'] if s['kind']=='source_inconsistency')
    assert sensitivity['central_unavailable_mcm_d']==17. and sensitivity['alternative_unavailable_mcm_d']==pytest.approx(16.)
    assert sensitivity['monthly_loss_change_mcm_d']==pytest.approx(-1./30)
    assert any('2026-380 rev. 002 (Troll): provisional loss' in a for a in result['assumptions'])
    # Unchanged accounting for every other node.
    baseline=calculate(original,book,dates)
    assert [s for s in account['streams'] if s['node']!='Troll']==[s for s in baseline['accounting']['streams'] if s['node']!='Troll']


@pytest.mark.parametrize('values,event_id',[((137.3,121.3,18.),'2026-380'),((137.3,120.,17.),'2026-380'),
                                            ((137.3,121.3,17.),'2026-381')])
def test_other_capacity_identity_failures_remain_unresolved(sleipner_capture,values,event_id):
    original,book,dates,_=sleipner_capture
    rows=troll_rows(original,values,event_id)
    result=calculate({**original,'events':{**original['events'],'records':original['events']['records']+rows}},book,dates)
    reason=next(b['reason'] for b in result['accounting']['unresolved'] if b['node']=='Troll')
    assert reason.startswith(f'Unresolved capacity observations/reference state: {event_id} ({event_id} rev. 002: technical')
    assert not result['accounting']['complete_known_adjustment']
    assert 'Troll' not in result['accounting']['selected_nodes']
    assert not result['input_sensitivities']


def test_troll_provisional_basis_needs_aligned_hours(sleipner_capture):
    original,book,dates,_=sleipner_capture
    rows=troll_rows(original)
    unavailable=next(r for r in rows if r['fields']['source_obj']['capacity_type']=='Unavailable Capacity')
    unavailable['points'].pop(max(unavailable['points']))
    result=calculate({**original,'events':{**original['events'],'records':original['events']['records']+rows}},book,dates)
    assert 'Troll' in {b['node'] for b in result['accounting']['unresolved']}


@pytest.mark.parametrize('change',['other_notice','additional_notice','changed_capacity','missing_capacity','missing_feed'])
def test_d7a_approval_fails_closed_outside_reviewed_scope(sleipner_capture,change):
    original, book, dates, _=sleipner_capture
    rows=deepcopy([r for r in original['events']['records'] if r['fields']['source_obj']['event_id']=='2026-378'])
    records=list(rows)
    snapshot={**original, 'events': {**original['events'], 'records': records}}
    if change in ('other_notice','additional_notice'):
        if change=='additional_notice':
            records.extend(deepcopy(rows))
        for row in rows:
            row['fields']['source_obj']['event_id']='other-sleipner-test'
    if change=='changed_capacity':  # a new revision that changes capacity is a material change
        for row in rows:
            row['fields']['source_obj']['revision']='002'
            kind=row['fields']['source_obj']['capacity_type']
            row['points']=dict.fromkeys(row['points'],{'Technical Capacity':13.2,'Available Capacity':7.2,
                                                       'Unavailable Capacity':6.}[kind])
    if change=='missing_capacity':
        records.remove(rows[0])
    references=workbook_references(book, snapshot['month'])
    if change=='missing_feed':
        del references['GUNGNE']
    with patch('norway.maintenance_workflow.workbook_references',return_value=references):
        result=calculate(snapshot, book, dates)
    assert not result['accounting']['complete_known_adjustment']
    assert [b['node'] for b in result['coverage']['production_blockers']]==['Sleipner']
    assert 'Sleipner' not in result['accounting']['selected_nodes']
    assert all('conditional_mapping' not in n for n in result['notices'])


def test_inactive_sleipner_notice_keeps_its_own_evidence(sleipner_capture):
    original, book, dates, _=sleipner_capture
    rows=[r for r in original['events']['records'] if r['fields']['source_obj']['event_id']=='2026-378']
    inactive=deepcopy(rows)
    for row in inactive:
        meta=row['fields']['source_obj']
        meta['event_id']='inactive-sleipner-test'
        row['sid']=row['sid'].replace('2026-378',meta['event_id'])
        rate=0. if meta['capacity_type']=='Unavailable Capacity' else 13.2
        row['points']=dict.fromkeys(row['points'],rate)
    result=calculate({**original,'events':{**original['events'],'records':rows+inactive}},book,dates)
    assert result['accounting']['complete_known_adjustment']
    assert result['accounting']['selected_nodes']==['Sleipner']
    notice=next(n for n in result['notices'] if n['event_id']=='inactive-sleipner-test')
    assert notice['method']=='inactive' and 'conditional_mapping' not in notice
    assert notice['attributed_monthly_loss_mcm_d'] is None
    assert set(result['accounting']['streams'][0]['notice_profiles'])=={'2026-378'}


@pytest.mark.parametrize('case', ['mapped', 'historical', 'missing_rate', 'shared_feed', 'separate_days', 'unmapped'])
def test_mapped_field_estimate_uses_available_inputs_once(sleipner_capture, case):
    original, book, dates, _ = sleipner_capture
    template = [r for r in original['events']['records']
                if r['fields']['source_obj']['event_id'] == '2026-378']
    shared_field = case in ('shared_feed', 'separate_days')
    records = list(template) if shared_field else []
    asset = 'Gina Krog' if shared_field else 'Unknown Test Site' if case == 'unmapped' else 'Skarv'
    # Two simultaneous full restrictions on the same field share one stream.
    for event_id in ('test-field-1', 'test-field-2'):
        for row in deepcopy(template):
            meta = row['fields']['source_obj']
            meta.update(event_id=event_id, affected_asset_or_unit=asset)
            row['sid'] = row['sid'].replace('2026-378', event_id)
            rate = 0. if meta['capacity_type'] == 'Available Capacity' else 13.2
            row['points'] = dict.fromkeys(row['points'], rate)
            if case == 'separate_days':
                from datetime import datetime, timedelta
                row['points'] = {(datetime.fromisoformat(t) + timedelta(days=2)).isoformat(): rate for t in row['points']}
            records.append(row)
    snapshot = {**original, 'events': {**original['events'], 'records': records}, 'production': []}
    refs = {} if case in ('historical', 'missing_rate') else workbook_references(book, original['month'])
    if case == 'historical':
        sample = deepcopy(original['production'][0])
        record = sample['records'][0]
        record['fields']['source_obj']['discovery_field_name'] = 'SKARV'
        record['sid'] = 'synthetic-historical-field'
        snapshot['production'] = [{**sample, 'records': [record]}]
    with patch('norway.maintenance_workflow.workbook_references', return_value=refs):
        result = calculate(snapshot, book, dates)
    account = result['accounting']
    node = next(n for n in result['nodes'] if n['node'] == asset)
    if case == 'mapped':
        assert account['complete_known_adjustment'] and account['selected_nodes'] == [asset]
        loss = min(refs['SKARV']['reference_mcm_d'], 13.2)
        assert loss > 0
        assert node['selected_loss_mcm_d'] == pytest.approx(loss / 30)
        assert node['physical_loss_mcm_d'] is None
        assert all('workbook marketed rate for SKARV' in n['estimated_feed_basis'] for n in result['notices'])
        assert all(n['attributed_monthly_loss_mcm_d'] == pytest.approx(loss / 60) for n in result['notices'])
    elif case == 'historical':
        assert account['complete_known_adjustment'] and node['selected_loss_mcm_d'] > 0
        assert node['normal_throughput_reference']['sources'][0]['sid'] == 'synthetic-historical-field'
        assert all('historical marketed rate' in n['estimated_feed_basis'] for n in result['notices'])
    elif shared_field:
        assert account['complete_known_adjustment'] and set(account['selected_nodes']) == {'Gina Krog', 'Sleipner'}
        field_loss = min(refs['GINA KROG']['reference_mcm_d'], 13.2)
        extra = field_loss if case == 'separate_days' else max(0., field_loss - 5.5)
        assert node['selected_loss_mcm_d'] == pytest.approx(extra / 30)
        assert sum(account['daily_loss_mcm_d'].values()) == pytest.approx(5.5 + extra)
    else:
        assert not account['complete_known_adjustment'] and asset not in account['selected_nodes']
        assert node['selected_loss_mcm_d'] is None
        if case == 'missing_rate':
            assert 'no workbook or historical production rate' in node['reason']
        else:
            assert all(n['production_role'] == 'unmapped_production' for n in result['notices'])


@pytest.fixture(scope='module')
def real():
    data=load_inputs()
    data['workflow']=calculate(data['snapshot'],data['book'],[r['date'] for r in data['actuals']['observations']])
    return data


def test_real_workbook_references_preserve_nonmaintenance_inputs_and_troll(real):
    refs=real['workflow']['workbook_references']
    assert refs['VISUND']['reference_mcm_d'] == pytest.approx(13.112)
    assert refs['DVALIN']['reference_mcm_d'] == pytest.approx(8.191795931548693)
    assert refs['TROLL']['reference_mcm_d'] == pytest.approx(132.98068683633903)
    assert refs['TROLL']['original_net_mcm_d'] == pytest.approx(130.60437280690056)
    assert refs['TROLL']['neutralised_maintenance'][0]['cell'] == 'regression_Troll inputs!D75'
    # Sleipner's +1.9 and Gina Krog's MIN cap survive the actual expression path.
    assert '+1.9' in refs['SLEIPNER']['formula']
    assert 'MIN(' in refs['GINA KROG']['formula']
    from norway.workbooks import cell
    assert refs['SLEIPNER']['reference_mcm_d'] == pytest.approx(max(cell(real['book'],production.SHEET,'BT466'),0.)+1.9)
    assert refs['GINA KROG']['reference_mcm_d'] == pytest.approx(min(max(cell(real['book'],production.SHEET,'AK466'),0.),cell(real['book'],production.SHEET,'AL466')))
    assert refs['NJORD']['reference_mcm_d'] == refs['NJORD']['original_net_mcm_d']
    assert group_reference(['OSEBERG','OSEBERG SØR','OSEBERG ØST','TUNE'],refs)['normal_throughput_mcm_d'] is None


def test_real_complete_scenario_uses_disjoint_groups_and_incremental_plant(real):
    result=real['workflow']
    assert result['coverage']['inventoried_points'] == 33
    assert result['coverage']['notices'] == 26
    assert len(result['accounting']['selected_nodes']) == 9
    assert result['accounting']['timing']['delta_known_mcm_d'] == pytest.approx(1.6928470540201863)
    assert result['accounting']['complete_known_adjustment']
    fields=[f for s in result['accounting']['streams'] if s['effect_basis']=='standalone_upstream' for f in s['connected_fields']]
    assert len(fields)==len(set(fields))
    plant=next(s for s in result['accounting']['streams'] if s['node']=='Nyhamna')
    assert plant['effect_basis']=='incremental_downstream' and plant['monthly_loss_mcm_d']==0
    assert not result['network']['standalone_plant_added']
    assert result['route_risks'][0]['node']=='St Fergus'
    assert result['route_risks'][0]['contribution_mcm_d'] is None
    assert result['national_validated_loss_mcm_d'] is None
    dornum=next(n for n in result['notices'] if n['event_id']=='2026-136')
    assert dornum['production_role']=='separate_routing_risk'


def test_real_daily_notice_category_and_interval_reconciliation(real):
    result=real['workflow']
    for stream in result['accounting']['streams']:
        for day,loss in stream['daily_loss_mcm_d'].items():
            assert loss == pytest.approx(sum(p[day] for p in stream['notice_profiles'].values()))
            assert loss == pytest.approx(sum(p[day] for p in stream['category_profiles'].values()))
        assert stream['monthly_loss_mcm_d'] == pytest.approx(statistics.mean(stream['daily_loss_mcm_d'].values()))
    for effect in result['physical_effects'].values():
        for row in effect['intervals']:
            assert 0 <= row['production_with_maintenance_mcm_d'] <= row['available_capacity_mcm_d']
            assert 0 <= row['loss_mcm_d'] <= row['production_without_maintenance_mcm_d']
            assert row['production_without_maintenance_mcm_d'] <= row['technical_capacity_mcm_d']
    assert any(r.get('binding_status')=='non_binding' for n in result['nodes'] for r in n['daily'])
    assert any(r.get('binding_status')=='binding' for n in result['nodes'] for r in n['daily'])


def test_actual_cutoff_and_unknown_fallback_feed_existing_waterfall_once(real):
    daily=real['actuals']['observations']
    d=production.diagnostics(324.0589122914134,statistics.mean(r['actual_mcm_d'] for r in daily),'2026-11',[r['date'] for r in daily])
    evidence=deepcopy(real['frozen_bundle']['maintenance'])
    evidence['exposure_history']=real['old_export']['maintenance']['forecast_history']
    evidence['forecast_history']={'samples':[]}
    result=workflow_review(real['workflow'],d,daily,evidence,field_revision_mcm_d=.3)
    assert result['complete'] and result['future_unknown_forecast']['fallback']
    assert result['known_maintenance_accounting']['observation_cutoff']=='2026-11-15'
    known=result['planned_maintenance_effect_mcm_d']
    unknown=result['extra_unplanned_risk_full_month_change_mcm_d']
    target=d['deviation_mcm_d']+known+unknown
    assert result['remaining_difference_mcm_d']==pytest.approx(target)
    assert result['unexplained_residual_mcm_d']==pytest.approx(target-.3)
    assert result['scenario_outlook']['expected_month_end_mcm_d']==pytest.approx(d['forecast_mcm_d']+target)
    assert not result['legacy_known_adjustment_added'] and not result['full_month_substitution_applied']
    assert result['waterfall_steps'][4]['change_mcm_d']==-.3
    assert result['maintenance_production_assumption']['assumed_production_loss_remaining_mcm_d'] is not None
    assert all(s['month']<'2026' for s in result['future_unknown_forecast']['samples'])


def sample(month='2025-11',remaining=19,rate=2):
    dates=month_dates(month)
    day=len(dates)-remaining
    profile=dict.fromkeys(dates[day:],rate)
    return {'month':month,'origin_cutoff':dates[day-1]+'T23:59:59','outcome_cutoff':
        ('2025-12-07' if month=='2025-11' else str(int(month[:4])+1)+'-01-07')+'T23:59:59',
        'complete':True,'remaining_days':remaining,'classification':{'supported':True,'daily_envelope_mcm_d':profile,
            'new_event_count':1,'exposed_days':remaining,'events':[]}}


def test_fallback_exposure_includes_zeros_deduplicates_and_weights_horizon_once():
    samples=[sample(),sample('2024-12'),sample('2023-12')]
    samples[0]['classification']['daily_envelope_mcm_d'][next(iter(samples[0]['classification']['daily_envelope_mcm_d']))]=0.
    # All are winter except November, so use three autumn samples for September.
    for year in (2025,2024,2023):
        s=sample();s['month']=f'{year}-11';s['origin_cutoff']=f'{year}-11-11T23:59:59';s['outcome_cutoff']=f'{year}-12-07T23:59:59'
        s['classification']['daily_envelope_mcm_d']={f'{year}-11-{d:02}':(0. if d==12 else 2.) for d in range(12,31)}
        samples.append(s)
    a=maintenance_forecast.daily_exposure_fallback(samples+samples,'2026-11','2026-11-17',13)
    b=maintenance_forecast.daily_exposure_fallback(samples,'2026-11','2026-11-17',10)
    assert a['sample_count']==3 and a['eligible_daily_exposure_days']==57
    assert a['central_remaining_mcm_d']==pytest.approx(36/19)
    assert a['central_remaining_mcm_d']==b['central_remaining_mcm_d']
    assert a['central_full_month_mcm_d']==pytest.approx(a['central_remaining_mcm_d']*13/30)
    s=sample('2026-11');s['outcome_cutoff']='2026-12-07T23:59:59'
    assert maintenance_forecast.daily_exposure_fallback([s],'2026-11','2026-11-17',13)['central_remaining_mcm_d'] is None


def test_exact_horizon_precedes_fallback_and_no_evidence_stays_unknown():
    samples=[]
    for year in (2023,2024,2025):
        s=sample();s.update(month=f'{year}-11',origin_cutoff=f'{year}-11-11T23:59:59',outcome_cutoff=f'{year}-12-07T23:59:59',new_unplanned_remaining_mcm_d=2.)
        s['classification']['daily_envelope_mcm_d']={f'{year}-11-{d:02}':2. for d in range(12,31)}
        samples.append(s)
    d=production.diagnostics(300.,300.,'2026-11',month_dates('2026-11')[:11])
    evidence={'forecast_history':{'samples':samples}}
    result=maintenance_forecast.workflow_assessment(evidence,d)['new_unplanned']
    assert result['supported'] and not result.get('fallback')
    result=maintenance_forecast.workflow_assessment({'forecast_history':{'samples':[]}},d)['new_unplanned']
    assert not result['supported'] and result['central_remaining_mcm_d'] is None


def test_unresolved_production_blocks_complete_target_without_zero_imputation(real):
    w=deepcopy(real['workflow']);w['accounting']['unresolved']=[{'node':'X','reason':'Unknown new production node'}]
    w['accounting']['complete_known_adjustment']=False
    daily=real['actuals']['observations'];d=production.diagnostics(320.,statistics.mean(r['actual_mcm_d'] for r in daily),'2026-11',[r['date'] for r in daily])
    r=workflow_review(w,d,daily,real['old_export']['maintenance'])
    assert r['planned_maintenance_effect_mcm_d'] is None
    assert r['remaining_difference_mcm_d'] is None and not r['complete']
    assert r['scenario_outlook']['expected_month_end_mcm_d'] is None


def test_headroom_conversion_cannot_replace_authoritative_known_profile(real):
    daily=real['actuals']['observations']
    d=production.diagnostics(320.,statistics.mean(r['actual_mcm_d'] for r in daily),'2026-11',[r['date'] for r in daily])
    controls={'maintenance_impact_method':'Capacity headroom','maintenance_headroom':{
        'asset':'Test bottleneck','effective_capacity_mcm_d':100.,'normal_throughput_mcm_d':90.,
        'baseline_unavailability_mcm_d':30.,'future_known_unavailability_mcm_d':15.,
        'exposure_share_pct':100.,'basis':'Test only: distinct known-schedule recovery'}}
    result=workflow_review(real['workflow'],d,daily,real['old_export']['maintenance'],controls=controls)
    assert result['isolated_future_unknown_conversion']['scheduled_change_remaining_mcm_d']==-15.
    assert result['planned_maintenance_effect_mcm_d']==pytest.approx(real['workflow']['accounting']['timing']['delta_known_mcm_d'])
    loss=result['isolated_future_unknown_conversion']['assumed_production_loss_remaining_mcm_d']
    assert result['extra_unplanned_risk_full_month_change_mcm_d']==pytest.approx(-loss*d['remaining_days']/d['days_in_month'])


def test_saved_loss_share_cannot_convert_missing_future_unknown_exposure(real):
    daily=real['actuals']['observations']
    d=production.diagnostics(320.,statistics.mean(r['actual_mcm_d'] for r in daily),'2026-11',[r['date'] for r in daily])
    controls={'maintenance_impact_method':'Effective loss share','maintenance_loss_share_pct':50.}
    result=workflow_review(real['workflow'],d,daily,{},controls=controls)
    assert result['unavailable_future_unknown_conversion']
    assert result['extra_unplanned_risk_full_month_change_mcm_d'] is None
    assert result['remaining_difference_mcm_d'] is None and not result['complete']
    assert controls['maintenance_impact_method']=='Effective loss share'


def test_invalid_actuals_rejected_at_workflow_boundary(real):
    daily=deepcopy(real['actuals']['observations'])
    daily[0]['actual_mcm_d']=-1.
    d=production.diagnostics(320.,statistics.mean(r['actual_mcm_d'] for r in daily),'2026-11',[r['date'] for r in daily])
    with pytest.raises(ValueError,match='finite and nonnegative'):
        workflow_review(real['workflow'],d,daily,{})


def test_full_month_capture_can_retain_dismissed_records_without_changing_legacy_query(real):
    calls=[]
    def fetch(connection,query,**kwargs):
        calls.append(query)
        raise RuntimeError('Synthetic source failure only')
    snap=refresh_snapshot('2026-11-17T12:00:00Z','2026-11',real['snapshot'],connection=object(),fetch=fetch,include_dismissed=True)
    assert 'Dismissed' not in calls[0]
    assert '2026-10-31' in calls[0] and '2026-12-01' in calls[0]
    assert snap['events']['fallback'] and all(r['fallback'] for r in snap['production'])


def test_direct_missing_throughput_selects_reserve_fallback_but_not_processing(real):
    with patch('norway.maintenance_workflow.workbook_references',return_value={}), \
         patch('norway.maintenance_workflow.operating_references',return_value=({},[])):
        result=calculate(real['snapshot'],real['book'],month_dates('2026-11')[:15])
    node=next(n for n in result['nodes'] if n['node']=='Dvalin')
    assert node['method']=='fixed80_fallback'
    assert node['physical_loss_mcm_d'] is None
    assert node['selected_loss_mcm_d']==node['fixed80_benchmark_mcm_d']
    assert next(n for n in result['nodes'] if n['node']=='Visund')['selected_loss_mcm_d'] is None
    assert next(n for n in result['nodes'] if n['node']=='Nyhamna')['selected_loss_mcm_d'] is None
    assert not result['accounting']['complete_known_adjustment']


def test_new_unmapped_production_notice_cannot_disappear_or_become_zero(real):
    snapshot=deepcopy(real['snapshot'])
    rows=[]
    for record in snapshot['events']['records']:
        if record['fields']['source_obj'].get('event_id')!='2026-170':continue
        changed=deepcopy(record)
        changed['sid']+='-synthetic-test-only'
        changed['fields']['source_obj'].update(event_id='synthetic-test-only',affected_asset_or_unit='Unmapped Test Field')
        rows.append(changed)
    assert len(rows)==3
    snapshot['events']['records']+=rows
    result=calculate(snapshot,real['book'],month_dates('2026-11')[:15])
    node=next(n for n in result['nodes'] if n['node']=='Unmapped Test Field')
    assert node['method']=='unknown' and node['selected_loss_mcm_d'] is None
    assert all(r['marketed_equivalent_loss_mcm_d'] is None for r in node['daily'])
    assert not result['accounting']['complete_known_adjustment']


def test_real_dashboard_chart_values_controls_and_no_network_reruns(real):
    from contextlib import contextmanager
    from datetime import datetime,timezone
    from pathlib import Path
    from report_outputs import temporary_directory
    from streamlit.testing.v1 import AppTest
    from norway import production_actuals,ui_session,maintenance_loading,field_scenarios
    from norway.analysis.maintenance_accounting_inputs import ROOT
    from norway.tests.test_field_workflow import field_edit
    p=ROOT/'outputs/norway_review/maintenance-workflow_20261118'
    captured=json.loads((p/'input-capture.json').read_text(encoding='utf-8'))
    snapshot=json.loads((p/'raw-snapshot.json').read_text(encoding='utf-8'))
    b=production_actuals.attach(real['frozen_bundle'],captured['actuals'],maintenance_history=captured['history'])
    b['maintenance_snapshot']=snapshot
    b['maintenance']['exposure_history']=captured['exposure_history']
    @contextmanager
    def opened(*args,**kwargs):
        yield {'original_file_status':{}},{'production':real['book'],'flows':real['flows']}
    with temporary_directory('norway') as temporary:
        with patch('norway.sources.connection',side_effect=AssertionError('Offline AppTest cannot retrieve')), \
             patch('norway.workbooks.DEFAULT_STATE',Path(temporary)), \
             patch('norway.ui_session.current_workbooks',side_effect=lambda state,bundle,*args,**kwargs:(bundle or b,{},None,False)), \
             patch('norway.ui_session.actuals_context',side_effect=lambda session,state,bundle,**kwargs:(bundle,{'snapshot':captured['actuals'],'status':'cached','message':'Captured response replay'})), \
             patch('norway.workbooks.opened',opened), \
             patch('norway.sources.cached_read',return_value={'available':True,'data':snapshot,'retrieved_at':snapshot['events']['retrieved_at']}):
            app=AppTest.from_file(str(ROOT/'norway/dashboard.py'))
            app.session_state['review_bundle']=b
            app.run(timeout=90)
            assert not app.exception,list(app.exception)
            bundle=app.session_state['review_bundle']
            assert bundle['maintenance_workflow']['coverage']['complete_for_declared_production_scenario']
            def bridge_meta():
                return next(json.loads(x.proto.spec)['layout']['meta'] for x in app.get('plotly_chart')
                            if 'stage_starts_mcm_d' in x.proto.spec)
            initial=bridge_meta()
            assert initial['current_mtd_mcm_d']==pytest.approx(327.8535294117647)
            assert initial['target_mcm_d']==pytest.approx(5.182368316578898)
            assert initial['review_steps'][1]['change_mcm_d']==pytest.approx(1.7787442517831056)
            assert initial['review_steps'][2]['change_mcm_d']==pytest.approx(-.3909930555555555)
            assert initial['conditional_outlook_mcm_d']==pytest.approx(329.2412806079923)
            assert any('future unknown outage allowance' in x.proto.alt for x in app.get('plotly_chart'))
            with patch('norway.maintenance_workflow.calculate',side_effect=AssertionError('Widget rerun recalculated physical loss')):
                next(w for w in app.checkbox if w.label=='Show all eligible fields').check().run(timeout=90)
                table=next(t for t in app.dataframe if t.key and t.key.startswith('_field_editor_'))
                name=table.value['Field'].iloc[0]
                field_edit(app,name,{'Change':.01,'Apply':True})
                assert not app.exception,list(app.exception)
                selected=bridge_meta()
                assert selected['selected_mcm_d']==pytest.approx(.01)
                assert selected['target_mcm_d']==initial['target_mcm_d']
                assert selected['residual_mcm_d']==pytest.approx(initial['target_mcm_d']-.01)
                field_edit(app,name,{'Apply':False})
                assert bridge_meta()['selected_mcm_d']==0
                field_edit(app,name,{'Apply':True})
                next(w for w in app.button if w.label=='Reset').click().run(timeout=90)
                assert bridge_meta()['selected_mcm_d']==0
                app.switch_page('fields_page.py').run(timeout=90)
                assert not app.exception,list(app.exception)
                app.switch_page('production_page.py').run(timeout=90)
                assert not app.exception,list(app.exception)
                assert bridge_meta()['target_mcm_d']==initial['target_mcm_d']

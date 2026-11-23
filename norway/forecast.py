"""Conditional volume accounting. Inputs are production rates, never capacity proxies."""
from datetime import date, timedelta
from copy import deepcopy
import statistics

from .production import numeric
from .maintenance_forecast import quantile
from . import policy


def standard_maintenance(evidence,diagnostics,capacity_forecast,configuration=None,operating_assumptions=None):
    """Select a reproducible working method; never infer verification from a number."""
    config = deepcopy(policy.MAINTENANCE_IMPACT if configuration is None else configuration)
    share = config.get('heuristic_effective_loss_share_pct')
    if not numeric(share) or not 0<=share<=100:
        raise ValueError('Configured heuristic loss share must be between 0 and 100 percent')
    controls = deepcopy(policy.MAINTENANCE_CONTROLS)
    provenance = {'configuration':config,'as_of':diagnostics['data_as_of'],
        'reporting_month':diagnostics['data_as_of'][:7],'approved':False,
        'selection_order':['verified asset headroom','historical site replay','validated historical production response','configured heuristic'],
        'excluded_evidence':[]}
    def finish(origin,reason):
        return {'controls':controls,'provenance':{**provenance,'origin':origin,'reason':reason}}
    if not diagnostics['remaining_days']:
        controls['maintenance_impact_method']='No loss selected'
        return finish('confirmed full month','No remaining days; no future maintenance allowance')
    if any(loss.get('classification')=='unplanned' and loss.get('announced') is not True
            and loss.get('maintenance_case')!='known_events' for loss in (operating_assumptions or {}).get('losses',[])):
        controls['maintenance_impact_method']='No loss selected'
        return finish('explicit operating allowance','Unplanned losses already specified in operating assumptions; generic allowance not added again')
    assessment = evidence.get('production_impact_assessment',{})
    from . import site_impacts
    replay=site_impacts.replay(capacity_forecast,diagnostics)
    provenance['site_replay']=replay
    def relevant(record):
        return (isinstance(record,dict) and record.get('reporting_month')==diagnostics['data_as_of'][:7]
            and isinstance(record.get('as_of'),str) and record['as_of']<=diagnostics['data_as_of']
            and record.get('baseline_reconciled') is True and record.get('overlap_reconciled') is True
            and isinstance(record.get('provenance'),str) and bool(record['provenance'].strip()))
    headroom = assessment.get('verified_headroom')
    if relevant(headroom) and headroom.get('verified') is True:
        try:
            effect = maintenance_production_assumption(capacity_forecast,method='Capacity headroom',headroom=headroom.get('inputs'))
            if effect['assumed_production_loss_remaining_mcm_d'] is not None:
                controls.update(maintenance_impact_method='Capacity headroom',maintenance_headroom=deepcopy(headroom['inputs']))
                provenance['evidence']=deepcopy(headroom)
                return finish('verified asset headroom','Comparable effective capacity, throughput and incremental restrictions verified')
        except (ValueError,TypeError) as exc:
            provenance['excluded_evidence'].append(str(exc))
    if replay['supported']:
        controls.update(maintenance_impact_method='Direct production loss',
            maintenance_direct_loss_mcm_d=replay['central_remaining_loss_mcm_d'])
        return finish('historical site replay','Historical new unplanned restrictions screened through contemporaneous site headroom and shared physical groups')
    response = assessment.get('validated_response')
    if relevant(response) and response.get('validated') is True and response.get('backtest_supported') is True and response.get('target')=='new_unplanned_capacity_envelope':
        coefficient = response.get('effective_production_loss_share')
        if numeric(coefficient) and 0<=coefficient<=1 and capacity_forecast.get('supported'):
            controls.update(maintenance_impact_method='Effective loss share',maintenance_loss_share_pct=100*coefficient)
            provenance['evidence']=deepcopy(response)
            return finish('validated historical production response','Validated response to comparable new unplanned outages')
    controls['maintenance_loss_share_pct']=share
    if capacity_forecast.get('supported'):
        controls['maintenance_impact_method']='Effective loss share'
        return finish('provisional heuristic',f'Configured {share:g}% loss share; no stronger verified production-impact evidence')
    controls['maintenance_impact_method']='No loss selected'
    return finish('insufficient capacity history','Configured share retained but not applied to missing capacity exposure; direct loss override available')


def capacity_headroom(effective_capacity_mcm_d, normal_throughput_mcm_d, known_unavailability_mcm_d,
                      additional_unavailability_mcm_d):
    """Screen one effective bottleneck, not a sum of overlapping plant/field losses."""
    values = (effective_capacity_mcm_d,normal_throughput_mcm_d,known_unavailability_mcm_d,additional_unavailability_mcm_d)
    if any(not numeric(v) or v < 0 for v in values) or not effective_capacity_mcm_d:
        raise ValueError('Headroom requires finite nonnegative rates and positive effective capacity')
    if normal_throughput_mcm_d > effective_capacity_mcm_d or known_unavailability_mcm_d > effective_capacity_mcm_d:
        raise ValueError('Throughput or known unavailability exceeds effective capacity; verify comparable units and asset scope')
    available = max(0.,effective_capacity_mcm_d-known_unavailability_mcm_d)
    restricted = max(0.,available-additional_unavailability_mcm_d)
    known_loss = max(0.,normal_throughput_mcm_d-available)
    total_loss = max(0.,normal_throughput_mcm_d-restricted)
    return {'known_available_capacity_mcm_d':available,'available_after_addition_mcm_d':restricted,
        'operating_headroom_mcm_d':max(0.,available-normal_throughput_mcm_d),
        'known_potential_loss_mcm_d':known_loss,'total_potential_loss_mcm_d':total_loss,
        'incremental_production_loss_mcm_d':total_loss-known_loss,
        'over_capacity_exposure':known_unavailability_mcm_d+additional_unavailability_mcm_d>effective_capacity_mcm_d}


def maintenance_production_assumption(capacity_forecast, effective_loss_share_pct=None, method=None,
                                     capacity_case='Central', headroom=None, direct_loss_mcm_d=None):
    """An opt-in sensitivity, never an empirically established conversion factor."""
    if effective_loss_share_pct is not None and (not numeric(effective_loss_share_pct) or not 0 <= effective_loss_share_pct <= 100):
        raise ValueError('Assumed effective loss share must be between 0 and 100 percent')
    capacity = capacity_forecast.get('central_remaining_mcm_d')
    method = method or ('Effective loss share' if effective_loss_share_pct is not None else 'No loss selected')
    if method not in ('No loss selected','Effective loss share','Capacity headroom','Direct production loss') or capacity_case not in ('Lower','Central','Higher'):
        raise ValueError('Unsupported production-impact method or outage case')
    selected = method != 'No loss selected'
    if method in ('Effective loss share','Capacity headroom') and selected and (not capacity_forecast.get('supported') or not numeric(capacity) or capacity < 0):
        raise ValueError('A supported capacity forecast is required for an assumed loss share')
    bounds = capacity_forecast.get('empirical_10_90_remaining_mcm_d')
    if capacity_case != 'Central' and method in ('Effective loss share','Capacity headroom') and (not bounds or len(bounds)!=2):
        raise ValueError('Historical range is unavailable for a lower/higher outage case')
    exposure = capacity if capacity_case == 'Central' or not bounds else bounds[0 if capacity_case=='Lower' else 1]
    central_loss = loss = None
    scheduled_change, screening, headroom_samples = 0., None, []
    timing_basis = 'Remaining-mean screen; unknown outage timing can understate intermittent binding restrictions'
    if method == 'Effective loss share' and effective_loss_share_pct is not None:
        central_loss,loss = (value*effective_loss_share_pct/100 for value in (capacity,exposure))
    elif method == 'Direct production loss' and direct_loss_mcm_d is not None:
        if not numeric(direct_loss_mcm_d) or direct_loss_mcm_d < 0:
            raise ValueError('Direct production loss must be finite and nonnegative')
        central_loss = loss = direct_loss_mcm_d
    elif method == 'Capacity headroom' and headroom is not None:
        required = {'asset','effective_capacity_mcm_d','normal_throughput_mcm_d','baseline_unavailability_mcm_d',
            'future_known_unavailability_mcm_d','exposure_share_pct','basis'}
        if not isinstance(headroom,dict) or set(headroom)!=required or any(not isinstance(headroom[k],str) or not headroom[k].strip() for k in ('asset','basis')):
            raise ValueError('Headroom requires asset identity, comparable capacity/throughput inputs and their basis')
        share = headroom['exposure_share_pct']
        if not numeric(share) or not 0 <= share <= 100:
            raise ValueError('Asset exposure share must be between 0 and 100 percent')
        c,q = headroom['effective_capacity_mcm_d'],headroom['normal_throughput_mcm_d']
        baseline = capacity_headroom(c,q,headroom['baseline_unavailability_mcm_d'],0.)
        known = capacity_headroom(c,q,headroom['future_known_unavailability_mcm_d'],0.)
        central = capacity_headroom(c,q,headroom['future_known_unavailability_mcm_d'],capacity*share/100)
        screening = capacity_headroom(c,q,headroom['future_known_unavailability_mcm_d'],exposure*share/100)
        scheduled_change = known['known_potential_loss_mcm_d']-baseline['known_potential_loss_mcm_d']
        central_loss,loss = central['incremental_production_loss_mcm_d'],screening['incremental_production_loss_mcm_d']
        # Screen eligible historical daily envelopes before averaging: a harmless
        # monthly mean can conceal short binding outages. No new timing is invented.
        for sample in capacity_forecast.get('samples',[]):
            profile = sample.get('classification',{}).get('daily_envelope_mcm_d',{})
            if (not sample.get('complete') or len(profile)!=sample.get('remaining_days') or
                    not profile or any(not numeric(v) or v<0 for v in profile.values())):
                continue
            rate = statistics.mean(capacity_headroom(c,q,headroom['future_known_unavailability_mcm_d'],v*share/100)
                ['incremental_production_loss_mcm_d'] for v in profile.values())
            headroom_samples.append({'month':sample['month'],'origin_cutoff':sample['origin_cutoff'],
                'outcome_cutoff':sample['outcome_cutoff'],'production_loss_remaining_mcm_d':rate})
        if len(headroom_samples)>=3 and len(headroom_samples)==capacity_forecast.get('sample_count'):
            losses = [s['production_loss_remaining_mcm_d'] for s in headroom_samples]
            central_loss = statistics.median(losses) if capacity_forecast.get('method')=='Median' else statistics.mean(losses)
            loss = central_loss if capacity_case=='Central' else quantile(losses,.1 if capacity_case=='Lower' else .9)
            timing_basis = 'Eligible historical daily new-event envelopes screened before averaging; analyst transfer to current bottleneck, not predicted event dates'
    return {'method':method,'capacity_case':capacity_case,'capacity_remaining_mcm_d': capacity,
        'selected_capacity_remaining_mcm_d':exposure,'assumed_effective_loss_share_pct': effective_loss_share_pct,
        'central_production_loss_remaining_mcm_d':central_loss,
        'assumed_production_loss_remaining_mcm_d':loss,
        'expected_unplanned_component_mcm_d':min(central_loss,loss) if loss is not None else None,
        'prudential_increment_mcm_d':max(0.,loss-central_loss) if loss is not None else 0.,
        'scheduled_change_remaining_mcm_d':scheduled_change,
        'headroom_inputs':headroom if method=='Capacity headroom' else None,'headroom_screening':screening,
        'headroom_timing_basis':timing_basis if method=='Capacity headroom' else None,'headroom_samples':headroom_samples,
        'estimated_production_loss_remaining_mcm_d': None,
        'status': 'evidence-informed approximation using analyst inputs' if loss is not None else 'no loss selected; future losses are not assumed absent',
        'basis': 'One effective bottleneck; headroom before and after additional exposure. Analyst inputs must allow for routing and shared restrictions. Remaining-mean exposure timing is approximate.' if method=='Capacity headroom' else
            'Explicit analyst production-impact assumption; no empirical factor is claimed. Higher case replaces central exposure: only its incremental loss is a downside allowance.'}


def loss_sensitivity(diagnostics, daily, assumptions=None, additional_loss_mcm_d=0, scheduled_loss_mcm_d=0, maintenance_loss_mcm_d=0, prudential_loss_mcm_d=0):
    """An explicit incremental production-loss scenario, never a capacity conversion."""
    if any(not numeric(rate) or rate < 0 for rate in (additional_loss_mcm_d, scheduled_loss_mcm_d, maintenance_loss_mcm_d,prudential_loss_mcm_d)):
        raise ValueError('Additional production loss must be finite and nonnegative')
    inputs = deepcopy(assumptions if assumptions is not None else {})
    if not isinstance(inputs, dict):
        raise ValueError('Conditional forecast assumptions must be a JSON object')
    total_loss = additional_loss_mcm_d + scheduled_loss_mcm_d + maintenance_loss_mcm_d + prudential_loss_mcm_d
    if total_loss:
        base = month_end(diagnostics, daily, inputs)
        dates = base['inputs']['remaining_dates']
        if not dates:
            raise ValueError('No remaining days for an additional loss scenario')
        inputs.setdefault('basis', 'Observed MTD continuation with analyst-defined incremental production-loss assumptions')
        for classification, label, rate, role in [
                ('planned', 'Scheduled maintenance (analyst loss assumption)', scheduled_loss_mcm_d, 'maintenance'),
                ('unplanned', 'Additional unplanned maintenance (production approximation)', maintenance_loss_mcm_d, 'maintenance'),
                ('operational', 'Outage downside allowance (higher case increment only)', prudential_loss_mcm_d, 'prudential'),
                ('operational', 'Other operating loss (analyst assumption)', additional_loss_mcm_d, 'manual')]:
            if rate:
                group = ('Additional maintenance revisions (analyst loss assumption)' if role=='manual' else
                    'Forecast unplanned maintenance (analyst loss share)' if classification=='unplanned' else label)
                inputs.setdefault('losses', []).append({'label': label, 'classification': classification,
                    'overlap_group': group, 'included_in_net_baseline': False, 'bridge_role': role,
                    'maintenance_case': 'known_events' if classification=='planned' else 'unknown_unplanned' if role in ('maintenance','prudential') else None,
                    'value_type': 'conditional production-impact approximation; not an independently validated loss estimate',
                    'physical_impact_evidence': 'Assumed net incremental production loss relative to the chosen operating baseline, after embedded outages and shared-facility overlap; requires analyst confirmation',
                    'daily_production_loss_mcm_d': {day: rate for day in dates}})
        if inputs.get('remaining_rate_range_mcm_d') is not None:
            bounds = [value - total_loss for value in inputs['remaining_rate_range_mcm_d']]
            if bounds[0] < 0:
                raise ValueError('Additional loss exceeds the lower net production scenario')
            inputs['remaining_rate_range_mcm_d'] = bounds
    return month_end(diagnostics, daily, inputs)


def discrepancy_bridge(diagnostics, daily, assumptions=None, additional_loss_mcm_d=0, field_revision_mcm_d=0, scheduled_loss_mcm_d=0, maintenance_loss_mcm_d=0, prudential_loss_mcm_d=0):
    """Explain weighting and scenario losses without prescribing a residual target."""
    base = month_end(diagnostics, daily, assumptions)
    scenario = loss_sensitivity(diagnostics, daily, assumptions, additional_loss_mcm_d, scheduled_loss_mcm_d, maintenance_loss_mcm_d,prudential_loss_mcm_d)
    if not numeric(field_revision_mcm_d):
        raise ValueError('Field revision must be a finite monthly forecast change')
    complete = base['expected_month_end_mcm_d'] is not None and scenario['expected_month_end_mcm_d'] is not None
    gap = diagnostics['observed_discrepancy_mcm_d']
    rate_effect = ((base['baseline']['remaining_net_rate_mcm_d'] - diagnostics['actual_mtd_mcm_d']) *
        diagnostics['remaining_days'] / diagnostics['days_in_month'] if complete and diagnostics['remaining_days'] else 0 if complete else None)
    components = []
    if rate_effect:
        components.append({'label': 'Operating change (assumed)', 'full_month_change_mcm_d': rate_effect,
            'basis': base['baseline']['basis'], 'remaining_rate_change_mcm_d': base['baseline']['remaining_net_rate_mcm_d'] - diagnostics['actual_mtd_mcm_d']})
    for loss in scenario['incremental_loss_transformations']:
        components.append({'label': loss.get('label', loss['classification'].title() + ' production-loss assumption'),
            'bridge_role': loss.get('bridge_role', 'maintenance' if loss['classification'] in ('planned', 'unplanned') else 'manual'),
            'classification': loss['classification'], 'full_month_change_mcm_d': -loss['full_month_average_loss_mcm_d'],
            'remaining_rate_change_mcm_d': -loss['remaining_days_mean_loss_mcm_d'],
            'basis': loss['physical_impact_evidence']})
    return {'value_type': 'conditional sensitivity, not a required forecast adjustment',
        'observed_mtd_discrepancy_mcm_d': gap,
        'continuation_basis': 'Observed MTD production rate, not the workbook monthly forecast',
        'production_change_components': components,
        'maintenance_full_month_change_mcm_d': sum(c['full_month_change_mcm_d'] for c in components if c.get('bridge_role') == 'maintenance'),
        'manual_full_month_change_mcm_d': sum(c['full_month_change_mcm_d'] for c in components if c.get('bridge_role') == 'manual'),
        'prudential_full_month_change_mcm_d': sum(c['full_month_change_mcm_d'] for c in components if c.get('bridge_role') == 'prudential'),
        'additional_remaining_days_loss_mcm_d': additional_loss_mcm_d,
        'additional_lost_volume_mcm': additional_loss_mcm_d * diagnostics['remaining_days'],
        'additional_full_month_loss_mcm_d': additional_loss_mcm_d * diagnostics['remaining_days'] / diagnostics['days_in_month'],
        'remaining_difference_mcm_d': scenario['difference_from_workbook_mcm_d'],
        'required_remaining_rate_mcm_d': base['required_remaining_rate_mcm_d'],
        'remaining_operating_rate_mcm_d': base['baseline']['remaining_net_rate_mcm_d'],
        'remaining_rate_effect_mcm_d': rate_effect,
        'declared_incremental_loss_full_month_mcm_d': sum(x['full_month_average_loss_mcm_d'] for x in base['incremental_loss_transformations']),
        'proposed_field_revision_mcm_d': field_revision_mcm_d,
        'simulated_workbook_forecast_mcm_d': diagnostics['forecast_mcm_d'] + field_revision_mcm_d,
        'unexplained_residual_mcm_d': scenario['difference_from_workbook_mcm_d'] - field_revision_mcm_d if complete else None,
        'baseline_outlook': base, 'scenario_outlook': scenario, 'complete': complete,
        'unquantified_risk': 'Additional unplanned production risk remains unquantified; an assumed zero loss is not a zero-risk estimate',
        'applied': False, 'published': False}


def monthly_review(diagnostics, daily, assumptions, capacity_forecast, controls,
                   field_revision_mcm_d=0., site_impact=None, workbook_calendar=None):
    """Monthly Excel review: MTD gap plus changes in maintenance conditions.

    The dated future profile below is a conditional review scenario, never an
    inferred Excel daily forecast. Site deltas already net overlapping groups
    and compare remaining losses with losses embedded in observed MTD output.
    """
    from . import known_maintenance
    d = diagnostics
    dates = [(date.fromisoformat(d['data_as_of']) + timedelta(days=i+1)).isoformat()
             for i in range(d['remaining_days'])]
    effect = maintenance_production_assumption(capacity_forecast,
        controls.get('maintenance_loss_share_pct'), controls.get('maintenance_impact_method'),
        controls.get('maintenance_capacity_case','Central'), controls.get('maintenance_headroom'),
        controls.get('maintenance_direct_loss_mcm_d'))
    selection = controls.get('known_maintenance_change')
    # Older saved assumptions use a different baseline and must be reselected.
    incompatible_selection = bool(selection and selection.get('baseline') != 'observed_mtd')
    if incompatible_selection:
        selection = None
    selected = known_maintenance.selected_profile(d, selection) if dates else None
    loss_delta = (site_impact or {}).get('known_incremental_daily_loss_mcm_d')
    loss_profile = (site_impact or {}).get('quantified_daily_production_loss_mcm_d',{})
    observed_dates = [row['date'] for row in daily]
    if loss_profile and all(day in loss_profile for day in observed_dates+dates):
        if any(not numeric(v) or v < 0 for v in loss_profile.values()):
            raise ValueError('Known maintenance profile requires nonnegative finite production losses')
        observed_loss = statistics.mean(loss_profile[day] for day in observed_dates)
        loss_delta = {day:loss_profile[day]-observed_loss for day in dates}
    if loss_delta is not None and set(loss_delta) != set(dates):
        # A refresh cannot roll an old event-loss horizon into a new cutoff.
        loss_delta = None
    known = selected if selected is not None else ({day:-v for day,v in loss_delta.items()}
        if loss_delta is not None else None)
    if effect['headroom_screening'] is not None:
        if selected is not None:
            raise ValueError('Headroom includes known maintenance; remove the overlapping known-event assumption')
        known = {day:-effect['scheduled_change_remaining_mcm_d'] for day in dates}
    if known is not None and (set(known) != set(dates) or any(not numeric(v) for v in known.values())):
        raise ValueError('Known production change must cover each remaining date with a finite gas rate')
    gains = {day:max(0.,(known or {}).get(day,0.)) for day in dates}
    inputs = {'remaining_daily_net_production_mcm_d':{
        day:d['actual_mtd_mcm_d']+gains[day] for day in dates},
        'basis':'Monthly forecast review: observed MTD conditions plus quantified known-maintenance changes'}
    losses = {day:max(0.,-(known or {}).get(day,0.)) for day in dates}
    if any(losses.values()):
        inputs['losses'] = [{'label':'Known maintenance change from MTD conditions',
            'classification':'planned','bridge_role':'maintenance','maintenance_case':'known_events',
            'overlap_group':'Reconciled known schedule','included_in_net_baseline':False,
            'physical_impact_evidence':selection['basis'] if selection else 'Site headroom and physical overlap reconciled against MTD conditions',
            'daily_production_loss_mcm_d':losses}]
    risk = effect['assumed_production_loss_remaining_mcm_d'] if dates else 0.
    result = discrepancy_bridge(d, daily, inputs, field_revision_mcm_d=field_revision_mcm_d,
        maintenance_loss_mcm_d=(effect['expected_unplanned_component_mcm_d'] or 0.) if dates else 0.,
        prudential_loss_mcm_d=effect['prudential_increment_mcm_d'] if dates else 0.)
    result.update(maintenance_production_assumption=effect,central_outlook=result['scenario_outlook'],
        known_site_recovery_daily_mcm_d=gains,known_event_daily_change_mcm_d=known,
        known_site_recovery_remaining_mcm_d=sum(gains.values())/len(dates) if dates else 0.)
    result['maintenance_impact_summary']=maintenance_rates(result,d,site_impact)
    known_maintenance.annotate(result,d,site_impact,selection,known is not None)
    planned = sum((known or {}).values())/d['days_in_month']
    unknown = -risk*len(dates)/d['days_in_month'] if risk is not None else None
    gap = d['actual_mtd_mcm_d']-d['forecast_mcm_d']
    unresolved = []
    if not d['complete_daily_coverage']: unresolved.append('Complete dated MTD observations unavailable')
    if dates and risk is None: unresolved.append('Future unplanned production-loss allowance unavailable')
    if controls.get('maintenance_prior_sensitivity'): unresolved.append('Prior-cutoff sensitivity only')
    if assumptions or any(controls.get(k) for k in ('additional_loss_mcm_d','scheduled_loss_mcm_d','maintenance_total_loss_override_mcm_d')):
        unresolved.append('Legacy operating/combined overrides require review under the six-component method')
    target = gap+planned+unknown if unknown is not None and not unresolved else None
    result.update(review_method='monthly-forecast-review-1',current_deviation_mcm_d=gap,
        value_type='Provisional monthly forecast-review adjustment; analyst approval required',
        planned_maintenance_effect_mcm_d=planned,
        maintenance_full_month_change_mcm_d=planned+unknown if unknown is not None else None,
        extra_unplanned_risk_full_month_change_mcm_d=unknown,
        remaining_difference_mcm_d=target,quantified_subtotal_mcm_d=target,
        unexplained_residual_mcm_d=target-field_revision_mcm_d if target is not None else None,
        complete=target is not None,unresolved_components=unresolved,
        excluded_known_risks=known_maintenance_risks(site_impact,d) if dates and
            (known is None or not (site_impact or {}).get('production_impact_quantified') and selected is None) else [],
        known_incremental_production_change_mcm_d=planned if known is not None or not dates else None,
        production_change_components=[{'label':'Planned maintenance','bridge_role':'maintenance','full_month_change_mcm_d':planned},
            {'label':'Future unplanned maintenance','bridge_role':'maintenance','full_month_change_mcm_d':unknown}])
    result['recommendation_context'].update(automatic_balancing_allowed=target is not None,
        review_method=result['review_method'],limitation='Provisional monthly review; unquantified known effects are excluded risks, not verified zero.')
    quantified_sites=set((site_impact or {}).get('quantified_operating_sites',[]))
    if loss_profile and quantified_sites:
        result['excluded_known_risks']=[risk for risk in result['excluded_known_risks']
            if risk.get('asset') not in quantified_sites]
    if incompatible_selection:
        result['excluded_known_risks'].append({'asset':'Saved daily-calendar assumption (reselect relative to MTD)',
            'treatment':'Not applied: baseline differs from the approved monthly review'})
    for key in ('remaining_rate_effect_mcm_d','remaining_operating_rate_mcm_d'):
        result.pop(key,None)
    result['known_production_loss_profile_mcm_d'] = deepcopy(loss_profile)
    result['known_maintenance_sensitivity']['cases'] = []
    if selection and target is not None:
        result['known_maintenance_sensitivity']['cases'] = [{'label':f'{share:.0%} of selected net known change',
            'change_mcm_d':share*planned,'gap_mcm_d':gap+share*planned+unknown,
            'expected_month_end_mcm_d':d['forecast_mcm_d']+gap+share*planned+unknown} for share in (0.,.5,1.)]
    scenario = result['scenario_outlook']
    scenario.update(expected_month_end_mcm_d=d['forecast_mcm_d']+target if target is not None else None,
        difference_from_workbook_mcm_d=target,status='Provisional monthly forecast review' if target is not None else '; '.join(unresolved))
    if target is None:
        scenario['expected_remaining_days_mcm_d'] = None
        result['maintenance_impact_summary']['forecast_remaining_production_mcm_d'] = None
    result['waterfall_steps'] = monthly_review_steps(result)
    result['unknown_maintenance_sensitivity'] = [{'loss_share_pct':share,
        'full_month_change_mcm_d':-capacity_forecast['central_remaining_mcm_d']*share/100*len(dates)/d['days_in_month']}
        for share in (25.,50.,75.)] if capacity_forecast.get('supported') else []
    return result


def monthly_review_steps(result):
    """The selected total is subtracted once in the continuous bridge."""
    target=result['remaining_difference_mcm_d']
    selected=result['proposed_field_revision_mcm_d']
    values=[result['current_deviation_mcm_d'],result['planned_maintenance_effect_mcm_d'],
        result['extra_unplanned_risk_full_month_change_mcm_d'],target,-selected,
        target-selected if target is not None else None]
    labels=['Current deviation','Planned maintenance','Future unplanned maintenance',
        'Adjustment target','Selected field adjustments','Remaining residual']
    return [{'label':label,'change_mcm_d':value,'display_mcm_d':selected if i==4 else value,
        'measure':'absolute' if i in (3,5) else 'relative'} for i,(label,value) in enumerate(zip(labels,values))]


def practical_reconciliation(diagnostics,daily,assumptions,capacity_forecast,controls,field_revision_mcm_d=0.,site_impact=None,workbook_calendar=None):
    """Historical dated-calendar method; active review uses monthly_review."""
    result = _reconciliation_scenario(diagnostics,daily,assumptions,capacity_forecast,controls,
        field_revision_mcm_d,site_impact,workbook_calendar)
    if workbook_calendar and workbook_calendar.get('mapped_fields') and not result.get('calendar_comparison') and result.get('daily_baseline_valid',True):
        profile=workbook_calendar['daily_mcm_d']
        days=diagnostics['days_in_month']
        expected_observed=sum(profile[r['date']] for r in daily)/len(daily)
        realised=sum(r['actual_mcm_d']-profile[r['date']] for r in daily)/days
        result['calendar_comparison']={'workbook_observed_days_mcm_d':expected_observed,
            'observed_minus_comparable_workbook_mcm_d':diagnostics['actual_mtd_mcm_d']-expected_observed,
            'observed_full_month_effect_mcm_d':realised,
            'embedded_known_release_remaining_mcm_d':
                result['baseline_outlook']['baseline']['remaining_net_rate_mcm_d']-expected_observed if diagnostics['remaining_days'] else 0.}
        result['workbook_calendar']=workbook_calendar
        result['scenario_outlook']['workbook_expected_daily_mcm_d']=profile
        scenario=result['scenario_outlook']
        transformations=scenario['incremental_loss_transformations']
        known_losses=sum(r['lost_volume_mcm'] for r in transformations if r.get('maintenance_case')=='known_events'
            or r.get('announced') or r['classification']=='planned')
        baseline_delta=sum(value-profile[day] for day,value in scenario['baseline']['daily_net_production_mcm_d'].items())
        known_monthly=(baseline_delta-known_losses)/days
        result['known_incremental_production_change_mcm_d']=known_monthly
        cases=result['maintenance_cases']
        if controls.get('maintenance_total_loss_override_mcm_d') is None:
            cases['known_events'].update(full_month_change_mcm_d=known_monthly,
                applied_full_month_change_mcm_d=known_monthly,quantified=True)
        else:
            result['known_incremental_production_change_mcm_d']=None
        result['production_change_components']=[c for c in result['production_change_components'] if c.get('bridge_role') is not None]
        result['quantified_subtotal_mcm_d']=result['remaining_difference_mcm_d']
        result['quantified_subtotal_outlook_mcm_d']=result['scenario_outlook']['expected_month_end_mcm_d']
        unresolved=[]
        if controls.get('maintenance_prior_sensitivity'):
            unresolved.append('Prior risk sensitivity only; current-cutoff forecast remains incomplete')
        if any(not r.get('quantified') for r in workbook_calendar.get('mapping',[])):
            unresolved.append('Embedded workbook daily deductions are incomplete')
        if diagnostics['remaining_days'] and result['extra_unplanned_risk_full_month_change_mcm_d'] is None:
            unresolved.append('Additional future unplanned gas loss is unquantified')
        if diagnostics['remaining_days'] and site_impact and not site_impact.get('production_impact_quantified') and not controls.get('known_maintenance_change'):
            if (site_impact.get('known_incremental_daily_loss_mcm_d') is not None and site_impact.get('complete')
                    and any(k in assumptions for k in ('remaining_net_rate_mcm_d','remaining_daily_net_production_mcm_d',
                        'normal_remaining_rate_mcm_d','remaining_production_cap_mcm_d'))):
                unresolved.append('Explicit net forward baseline must reconcile quantified known-event overlap')
            else:
                result['excluded_known_risks']=known_maintenance_risks(site_impact,diagnostics)
                result['recommendation_context']['automatic_balancing_allowed']=True
                result['known_incremental_production_change_mcm_d']=None
        result['unresolved_components']=unresolved
        if unresolved:
            result['complete']=False
            result['remaining_difference_mcm_d']=result['unexplained_residual_mcm_d']=None
            result['recommendation_context']['automatic_balancing_allowed']=False
            for name in ('scenario_outlook','central_outlook'):
                result[name].update(expected_month_end_mcm_d=None,difference_from_workbook_mcm_d=None,
                    status='Incomplete: '+'; '.join(unresolved))
    if workbook_calendar and any(not r.get('quantified') for r in workbook_calendar.get('mapping',[])):
        result.update(daily_baseline_valid=False,calendar_comparison=None,
            quantified_subtotal_mcm_d=None,quantified_subtotal_outlook_mcm_d=None)
        result['scenario_outlook']['workbook_expected_daily_mcm_d']={}
    if diagnostics['remaining_days'] and not result.get('calendar_comparison') and result.get('daily_baseline_valid',True):
        result['complete'] = False
        result['unresolved_components'] = ['Pinned daily baseline or compatible dated maintenance accounting unavailable']
        result['remaining_difference_mcm_d'] = result['unexplained_residual_mcm_d'] = None
        result['recommendation_context']['automatic_balancing_allowed'] = False
        for name in ('scenario_outlook','central_outlook'):
            result[name].update(expected_month_end_mcm_d=None,difference_from_workbook_mcm_d=None,
                status='Incomplete maintenance-adjusted requirement')
    return result


def known_maintenance_risks(site_impact,diagnostics):
    """Excluded effects remain identified risks, never certified zero losses."""
    events=(site_impact or {}).get('schedule_diagnostic',{}).get('events',[])
    future=[{**event,'treatment':'Excluded: incremental net gas impact unquantified'} for event in events
        if event.get('end_inclusive','9999')>diagnostics['data_as_of']]
    return future or [{'treatment':'Excluded: incremental known-event net gas impact unquantified; inspect saved site evidence'}]


def _reconciliation_scenario(diagnostics,daily,assumptions,capacity_forecast,controls,field_revision_mcm_d=0.,site_impact=None,workbook_calendar=None):
    """Keep expected outage losses, downside stance and workbook changes independent."""
    if (workbook_calendar and workbook_calendar.get('mapped_fields') and diagnostics['complete_daily_coverage'] and not assumptions
            and controls.get('maintenance_total_loss_override_mcm_d') is None
            and controls.get('maintenance_impact_method') != 'Capacity headroom'
            and not controls.get('scheduled_loss_mcm_d')
            and (not controls.get('known_maintenance_change') or
                 controls['known_maintenance_change'].get('baseline') == 'workbook_calendar')):
        return calendar_reconciliation(diagnostics, daily, capacity_forecast, controls,
            workbook_calendar, field_revision_mcm_d, site_impact)
    inputs = deepcopy(assumptions)
    if workbook_calendar and workbook_calendar.get('mapped_fields') and not any(k in inputs for k in (
            'remaining_net_rate_mcm_d','remaining_daily_net_production_mcm_d','normal_remaining_rate_mcm_d')):
        inputs['remaining_daily_net_production_mcm_d']={day:value for day,value in workbook_calendar['daily_mcm_d'].items()
            if day>diagnostics['data_as_of']}
        inputs['basis']='Pinned workbook daily path; explicit incremental maintenance assumptions'
    from . import known_maintenance
    selection = controls.get('known_maintenance_change')
    if selection and selection.get('baseline')=='workbook_calendar':
        raise ValueError('Workbook-calendar known changes require the mapped daily baseline without a conflicting operating or total-maintenance override')
    selected_change = known_maintenance.selected_profile(diagnostics, selection)
    if selected_change is not None and (controls.get('scheduled_loss_mcm_d', 0.) or
            controls.get('maintenance_total_loss_override_mcm_d') is not None or
            controls.get('maintenance_impact_method') == 'Capacity headroom' or
            any(k in inputs for k in ('remaining_net_rate_mcm_d', 'remaining_daily_net_production_mcm_d',
                'normal_remaining_rate_mcm_d', 'remaining_production_cap_mcm_d')) or
            any(r.get('bridge_role') == 'maintenance' or r.get('classification') in ('planned', 'unplanned')
                for r in inputs.get('losses', []))):
        raise ValueError('Known-event change requires an unadjusted MTD continuation baseline; reconcile other maintenance/operating overrides first')
    override=controls.get('maintenance_total_loss_override_mcm_d')
    if override is not None:
        if not numeric(override) or override<0:
            raise ValueError('Maintenance override must be a nonnegative remaining-days gas-loss rate')
        if any(r.get('classification') in ('planned','unplanned') or r.get('bridge_role')=='maintenance' for r in inputs.get('losses',[])):
            raise ValueError('Reconcile explicit operating maintenance losses before overriding the total maintenance impact')
        rate=override if diagnostics['remaining_days'] else 0.
        effect=maintenance_production_assumption(capacity_forecast,method='Direct production loss',direct_loss_mcm_d=rate)
        result=discrepancy_bridge(diagnostics,daily,inputs,controls.get('additional_loss_mcm_d',0.),field_revision_mcm_d,maintenance_loss_mcm_d=rate)
        effect.update(method='Total maintenance gas-loss override',assumed_production_loss_remaining_mcm_d=rate,
            central_production_loss_remaining_mcm_d=rate,expected_unplanned_component_mcm_d=None,prudential_increment_mcm_d=0.,
            status='Analyst total incremental maintenance loss; replaces automatic scheduled/unplanned deductions')
        result.update(maintenance_production_assumption=effect,central_outlook=result['scenario_outlook'],known_site_recovery_remaining_mcm_d=0.)
        result['maintenance_impact_summary']=maintenance_rates(result,diagnostics,site_impact)
        return known_maintenance.annotate(result, diagnostics, site_impact)
    effect = maintenance_production_assumption(capacity_forecast,controls.get('maintenance_loss_share_pct'),
        controls.get('maintenance_impact_method'),controls.get('maintenance_capacity_case','Central'),
        controls.get('maintenance_headroom'),controls.get('maintenance_direct_loss_mcm_d'))
    scheduled = controls.get('scheduled_loss_mcm_d',0.)
    recovery,gains=0.,{}
    if effect['headroom_screening'] is not None:
        if scheduled:
            raise ValueError('Headroom already includes scheduled changes; remove the separate scheduled-loss assumption')
        change = effect['scheduled_change_remaining_mcm_d']
        scheduled = max(0.,change)
        if change < 0:  # Recovery is incremental to restrictions already in the MTD baseline.
            base = month_end(diagnostics,daily,inputs)
            for key in ('remaining_net_rate_mcm_d','normal_remaining_rate_mcm_d','embedded_daily_production_loss_mcm_d'):
                inputs.pop(key,None)
            inputs['remaining_daily_net_production_mcm_d'] = {day:value-change for day,value in base['baseline']['daily_net_production_mcm_d'].items()}
            inputs['basis'] = 'Declared operating baseline plus headroom-screened scheduled recovery; '+effect['headroom_inputs']['basis']
            gains={day:-change for day in base['inputs']['remaining_dates']}
            recovery=-change
            if inputs.get('remaining_rate_range_mcm_d') is not None:
                inputs['remaining_rate_range_mcm_d'] = [v-change for v in inputs['remaining_rate_range_mcm_d']]
    known = ({d: -v for d, v in selected_change.items()} if selected_change is not None else
        (site_impact or {}).get('known_incremental_daily_loss_mcm_d'))
    applied_known = effect['headroom_screening'] is not None
    if (known is not None and diagnostics['remaining_days'] and not scheduled and effect['method']!='Capacity headroom'
            and not any(k in assumptions for k in ('remaining_net_rate_mcm_d','remaining_daily_net_production_mcm_d','normal_remaining_rate_mcm_d','remaining_production_cap_mcm_d'))
            and not any(r.get('bridge_role')=='maintenance' or r.get('classification') in ('planned','unplanned') for r in inputs.get('losses',[]))):
        base=month_end(diagnostics,daily,inputs)
        applied_known = True
        if set(known)!=set(base['inputs']['remaining_dates']) or any(not numeric(v) for v in known.values()):
            raise ValueError('Known site impact must cover every remaining date')
        gains={d:max(0.,-v) for d,v in known.items()}
        recovery=sum(gains.values())/diagnostics['remaining_days']
        if recovery:
            inputs['remaining_daily_net_production_mcm_d']={d:v+gains[d] for d,v in base['baseline']['daily_net_production_mcm_d'].items()}
            inputs['basis']=('Observed MTD plus explicitly selected net known-event gas change; '+selection['basis']
                if selection else 'Observed MTD baseline plus reconciled site maintenance recovery')
        losses={d:max(0.,v) for d,v in known.items()}
        if any(losses.values()):
            inputs.setdefault('basis','Observed MTD continuation with headroom-screened site maintenance')
            inputs.setdefault('losses',[]).append({'label':'Known site maintenance incremental production loss',
                'classification':'operational','bridge_role':'maintenance','maintenance_case':'known_events','overlap_group':'Reconciled known site groups',
                'included_in_net_baseline':False,'physical_impact_evidence':selection['basis'] if selection else 'Source site headroom, overlap and MTD baseline reconciled',
                'daily_production_loss_mcm_d':losses})
    expected_loss = effect['expected_unplanned_component_mcm_d'] or 0.
    result = discrepancy_bridge(diagnostics,daily,inputs,controls.get('additional_loss_mcm_d',0.),
        field_revision_mcm_d,scheduled,expected_loss,effect['prudential_increment_mcm_d'])
    result['maintenance_production_assumption'] = effect
    result['central_outlook'] = loss_sensitivity(diagnostics,daily,inputs,controls.get('additional_loss_mcm_d',0.),
        scheduled,effect['central_production_loss_remaining_mcm_d'] or 0.)
    result['known_site_recovery_remaining_mcm_d']=recovery
    result['known_site_recovery_daily_mcm_d']=gains
    result['known_event_daily_change_mcm_d'] = (
        {d:-effect['scheduled_change_remaining_mcm_d'] for d in result['scenario_outlook']['inputs']['remaining_dates']}
        if effect['headroom_screening'] is not None else
        {d:-v for d,v in known.items()} if applied_known and known is not None else None)
    if recovery:
        change=sum(gains.values())/diagnostics['days_in_month']
        # Attribute the recovery to maintenance without counting it again in the
        # generic operating-rate bar. Keep the baseline rate diagnostic intact.
        operating=next((c for c in result['production_change_components'] if c.get('bridge_role') is None),None)
        if operating is None:
            operating={'label':'Other operating baseline change','full_month_change_mcm_d':0.,
                'remaining_rate_change_mcm_d':0.,'basis':inputs.get('basis')}
            result['production_change_components'].append(operating)
        operating['full_month_change_mcm_d']-=change
        operating['remaining_rate_change_mcm_d']-=recovery
        result['production_change_components']=[c for c in result['production_change_components'] if abs(c['full_month_change_mcm_d'])>1e-10]
        result['production_change_components'].append({'label':'Known maintenance recovery','bridge_role':'maintenance',
            'full_month_change_mcm_d':change,'remaining_rate_change_mcm_d':recovery,'basis':inputs.get('basis')})
        result['maintenance_full_month_change_mcm_d']+=change
    result['maintenance_impact_summary']=maintenance_rates(result,diagnostics,site_impact)
    return known_maintenance.annotate(result, diagnostics, site_impact, selection, applied_known)


def calendar_reconciliation(d, daily, capacity_forecast, controls, calendar, field_revision=0., site_impact=None):
    """Observed volumes plus the workbook's dated net path, with explicit scenarios.

    Field selections explain/implement the target in Excel separately. They are
    subtracted from the unallocated target, never deducted from the outlook twice.
    """
    from . import known_maintenance
    profile = calendar['daily_mcm_d']
    observed_dates = [r['date'] for r in daily]
    if any(day not in profile for day in observed_dates):
        raise ValueError('Workbook calendar does not cover reported production dates')
    future = [day for day in profile if day > d['data_as_of']]
    expected_observed = sum(profile[day] for day in observed_dates)/len(observed_dates)
    deviation = d['actual_mtd_mcm_d']-expected_observed
    selected = controls.get('known_maintenance_change')
    incremental = known_maintenance.selected_profile(d, selected) if selected else dict.fromkeys(future, 0.)
    known_profile=(site_impact or {}).get('known_incremental_daily_loss_mcm_d')
    known_profile_verified=known_profile is not None and (site_impact or {}).get('production_impact_quantified',(site_impact or {}).get('complete',False))
    if selected is None and known_profile_verified:
        if set(known_profile)!=set(future) or any(not numeric(v) for v in known_profile.values()):
            raise ValueError('Known net gas profile must cover the remaining dated window')
        incremental={day:-loss for day,loss in known_profile.items()}
    remaining = {day: profile[day]+incremental[day]
        for day in future}
    inputs = {'remaining_daily_net_production_mcm_d': remaining,
        'basis': 'Pinned workbook daily path plus explicitly dated incremental known gas changes; observations affect elapsed dates only'}
    effect = maintenance_production_assumption(capacity_forecast, controls.get('maintenance_loss_share_pct'),
        controls.get('maintenance_impact_method'), controls.get('maintenance_capacity_case','Central'),
        controls.get('maintenance_headroom'), controls.get('maintenance_direct_loss_mcm_d'))
    result = discrepancy_bridge(d, daily, inputs, controls.get('additional_loss_mcm_d',0.),
        field_revision, maintenance_loss_mcm_d=effect['expected_unplanned_component_mcm_d'] or 0.,
        prudential_loss_mcm_d=effect['prudential_increment_mcm_d'])
    scenario = result['scenario_outlook']
    days, n = d['days_in_month'], len(future)
    incremental_month = sum(incremental.values())/days
    observed_month = sum(r['actual_mcm_d']-profile[r['date']] for r in daily)/days
    components = [c for c in result['production_change_components'] if c.get('bridge_role') in ('maintenance','manual','prudential')]
    components.extend([
        {'label':'Additional known changes not yet embedded','bridge_role':'known',
         'full_month_change_mcm_d':incremental_month,'remaining_rate_change_mcm_d':incremental_month*days/n if n else 0.}])
    context = {'version':calendar['version'], 'conditional':bool(n), 'observed_days':len(daily),
        'baseline':'calendar-matched workbook net production', 'known_maintenance_quantified':True,
        'known_maintenance_coverage':'partial: verified direct field deductions; unmatched site/host effects unresolved',
        'automatic_balancing_allowed':True, 'known_maintenance_selection':selected,
        'limitation':'Conditional working scenario, not a diagnosed permanent field error or confirmed restart. Additional unknown-maintenance field allocations are bookkeeping, not predictions of which field fails.'}
    scenario.update(recommendation_context=context, workbook_expected_daily_mcm_d=profile)
    result.update(recommendation_context=context, production_change_components=components,
        value_type='calendar-matched conditional national adjustment target',
        continuation_basis=inputs['basis'], observed_mtd_mcm_d=d['actual_mtd_mcm_d'],
        original_workbook_forecast_mcm_d=d['forecast_mcm_d'],
        calendar_comparison={'workbook_observed_days_mcm_d':expected_observed,
            'observed_minus_comparable_workbook_mcm_d':deviation, 'observed_full_month_effect_mcm_d':observed_month,
            'workbook_remaining_days_mcm_d':sum(profile[day] for day in future)/n if n else None,
            'embedded_known_release_remaining_mcm_d':sum(profile[day]-expected_observed for day in future)/n if n else 0.,
            'realised_contribution_mcm_d':observed_month},
        workbook_calendar=calendar, known_maintenance_schedule=(site_impact or {}).get('schedule_diagnostic',{}),
        known_incremental_production_change_mcm_d=incremental_month,
        unmatched_known_incremental_production_change_mcm_d=None,
        known_incremental_remaining_rate_change_mcm_d=incremental_month*days/n if n else 0.,
        known_event_daily_change_mcm_d=incremental,
        known_site_recovery_daily_mcm_d=incremental,
        known_site_recovery_remaining_mcm_d=incremental_month*days/n if n else 0.,
        maintenance_production_assumption=effect,
        remaining_days_baseline={'rate_mcm_d':sum(profile[day] for day in future)/n if n else None,'basis':calendar['basis']})
    result['central_outlook'] = loss_sensitivity(d,daily,inputs,controls.get('additional_loss_mcm_d',0.),
        maintenance_loss_mcm_d=effect['central_production_loss_remaining_mcm_d'] or 0.)
    risk_month = -(effect['assumed_production_loss_remaining_mcm_d'] or 0.)*n/days
    result['extra_unplanned_risk_full_month_change_mcm_d'] = risk_month if effect['assumed_production_loss_remaining_mcm_d'] is not None or not n else None
    result['maintenance_impact_summary'] = maintenance_rates(result,d,site_impact)
    result['maintenance_full_month_change_mcm_d'] += incremental_month
    cases = known_maintenance.maintenance_cases(result)
    known_case = cases['known_events']
    known_case.update(label='Incremental known future maintenance', full_month_change_mcm_d=incremental_month,
        applied_full_month_change_mcm_d=incremental_month,
        remaining_rate_change_mcm_d=incremental_month*days/n if n else 0.,
        applied_remaining_rate_change_mcm_d=incremental_month*days/n if n else 0.,
        status='Mapped field deductions already embedded; recovery redistributed in daily baseline. Unmatched incremental site effects unresolved.',
        embedded_release_remaining_mcm_d=result['calendar_comparison']['embedded_known_release_remaining_mcm_d'],
        unresolved_incremental_mcm_d=None, coverage='partial')
    result['maintenance_cases'] = cases
    scenario['maintenance_cases'] = cases
    result['known_maintenance_sensitivity'] = {'cases':[],'range_established':False,
        'basis':'Only explicitly dated incremental net gas changes; embedded recovery is already in the baseline'}
    result['unknown_maintenance_sensitivity'] = [{'loss_share_pct':share,
        'expected_month_end_mcm_d':scenario['expected_month_end_mcm_d']-risk_month-
            (effect.get('selected_capacity_remaining_mcm_d') or capacity_forecast.get('central_remaining_mcm_d') or 0.)*share/100*n/days}
        for share in (0.,50.,100.)] if capacity_forecast.get('supported') and scenario['expected_month_end_mcm_d'] is not None else []
    if result['complete'] and abs(observed_month+sum(c['full_month_change_mcm_d'] for c in components)-result['remaining_difference_mcm_d']) > 1e-8:
        raise ValueError('Calendar bridge does not reconcile to conditional month-end forecast')
    if abs(statistics.mean(profile.values())-d['forecast_mcm_d']) > 1e-8:
        raise ValueError('Pinned daily path does not reconcile to the workbook monthly forecast')
    result['dated_reconciliation'] = [
        {'date':day,'workbook_mcm_d':value,'actual_mcm_d':next((r['actual_mcm_d'] for r in daily if r['date']==day),None),
         'period':'realised' if day in observed_dates else 'future',
         'incremental_known_mcm_d':incremental.get(day),
         'expected_mcm_d':next((r['expected_mcm_d'] for r in scenario['remaining_daily_production'] if r['date']==day),None)}
        for day,value in profile.items()]
    unresolved = []
    if controls.get('maintenance_prior_sensitivity'):
        unresolved.append('Prior risk sensitivity only; current-cutoff forecast remains incomplete')
    if not result['complete']:
        unresolved.append('Complete dated observations unavailable')
    if any(not r.get('quantified') for r in calendar.get('mapping',[])):
        unresolved.append('Embedded workbook daily deductions are incomplete')
    if n and effect['assumed_production_loss_remaining_mcm_d'] is None:
        unresolved.append('Additional future unplanned gas loss is unquantified')
    if n and selected is None and site_impact and not site_impact.get('production_impact_quantified') and not known_profile_verified:
        result['excluded_known_risks']=known_maintenance_risks(site_impact,d)
        context['known_maintenance_quantified'] = False
        known_case.update(full_month_change_mcm_d=None,remaining_rate_change_mcm_d=None,quantified=False,
            status='Excluded unquantified incremental net gas risk; not a verified zero')
        result['known_incremental_production_change_mcm_d'] = None
    # The partial subtotal is audit evidence, never an apparently complete target.
    result['quantified_subtotal_mcm_d'] = result['remaining_difference_mcm_d']
    result['quantified_subtotal_outlook_mcm_d'] = scenario['expected_month_end_mcm_d']
    result['daily_baseline_valid']=not any('Embedded workbook' in s for s in unresolved)
    if not result['daily_baseline_valid']:
        result['calendar_comparison']=None
        scenario['workbook_expected_daily_mcm_d']={}
        result['quantified_subtotal_mcm_d']=None
        result['quantified_subtotal_outlook_mcm_d']=None
    result['unresolved_components'] = unresolved
    if unresolved:
        result['complete'] = False
        context['automatic_balancing_allowed'] = False
        for outlook in (scenario,result['central_outlook']):
            outlook.update(expected_month_end_mcm_d=None,difference_from_workbook_mcm_d=None,
                status='Incomplete: '+'; '.join(unresolved))
        result.update(remaining_difference_mcm_d=None,unexplained_residual_mcm_d=None)
    return result


def maintenance_rates(reconciliation,diagnostics,site_impact=None):
    """One volume calculation, with daily and full-month denominators explicit."""
    remaining,days=diagnostics['remaining_days'],diagnostics['days_in_month']
    losses=[r for r in reconciliation['scenario_outlook']['incremental_loss_transformations']
        if r.get('bridge_role', 'maintenance' if r['classification'] in ('planned','unplanned') else 'manual') in ('maintenance','prudential')]
    gross={d:sum(r['applied_daily_production_loss_mcm_d'].get(d,0.) for r in losses)
        for d in reconciliation['scenario_outlook']['inputs']['remaining_dates']}
    gains=reconciliation.get('known_site_recovery_daily_mcm_d',{})
    profile={d:v-gains.get(d,0.) for d,v in gross.items()}
    volume=sum(profile.values())
    recovery=reconciliation.get('known_site_recovery_remaining_mcm_d',0.)
    selected=reconciliation['maintenance_production_assumption']['assumed_production_loss_remaining_mcm_d']
    return {'unit':'mcm/d','remaining_days':remaining,'calendar_days':days,'daily_production_loss_mcm_d':profile,
        'total_lost_volume_mcm':volume,'gross_lost_volume_mcm':sum(gross.values()),'remaining_days_mean_loss_mcm_d':volume/remaining if remaining else 0.,
        'known_recovery_remaining_mcm_d':recovery,'net_remaining_production_loss_mcm_d':volume/remaining if remaining else 0.,
        'full_month_production_effect_mcm_d':-volume/days,
        'unplanned_loss_selected':selected is not None or not remaining,'known_site_coverage_complete':bool((site_impact or {}).get('complete')),
        'known_site_status':(site_impact or {}).get('known_loss_status','Known-site production impact unverified'),
        'forecast_remaining_production_mcm_d':reconciliation['scenario_outlook']['expected_remaining_days_mcm_d'],
        'interpretation':'Remaining-period gas loss and monthly-average effect use the same lost volume. Negative net loss is a recovery; site gaps are not zero maintenance.'}


def month_end(diagnostics, daily, assumptions=None):
    """Use confirmed volumes plus explicit net remaining-day assumptions.

    A future net baseline must be explicit. Observations never imply future rates.
    Unknown outage risk stays unknown; zero applied losses are not a zero-risk claim.
    Losses require unique physical overlap groups and evidence of incrementality.
    """
    d, inputs = diagnostics, assumptions if assumptions is not None else {}
    if not isinstance(inputs, dict):
        raise ValueError('Conditional forecast assumptions must be a JSON object')
    allowed = {'remaining_net_rate_mcm_d', 'remaining_daily_net_production_mcm_d', 'normal_remaining_rate_mcm_d',
               'embedded_daily_production_loss_mcm_d', 'remaining_production_cap_mcm_d',
               'constraint_evidence', 'basis', 'losses', 'remaining_rate_range_mcm_d'}
    if set(inputs) - allowed:
        raise ValueError('Unknown conditional forecast inputs')
    start = date.fromisoformat(d['data_as_of']) + timedelta(days=1)
    dates = [(start + timedelta(days=i)).isoformat() for i in range(d['remaining_days'])]
    gross = inputs.get('normal_remaining_rate_mcm_d')
    if sum(k in inputs for k in ('normal_remaining_rate_mcm_d', 'remaining_net_rate_mcm_d', 'remaining_daily_net_production_mcm_d')) > 1:
        raise ValueError('Choose normal gross production or an already net baseline')
    embedded = inputs.get('embedded_daily_production_loss_mcm_d', {})
    if embedded and gross is None:
        raise ValueError('Embedded maintenance cannot be deducted again from a net baseline')
    if not isinstance(embedded, dict) or set(embedded) - set(dates) or any(not numeric(v) or v < 0 for v in embedded.values()):
        raise ValueError('Embedded production losses must be valid remaining-day rates')
    baseline_specified = not dates or any(k in inputs for k in (
        'normal_remaining_rate_mcm_d','remaining_net_rate_mcm_d','remaining_daily_net_production_mcm_d'))
    # The placeholder keeps diagnostic shapes available but is never a forecast.
    rate = gross if gross is not None else inputs.get('remaining_net_rate_mcm_d', d['forecast_mcm_d'])
    if not numeric(rate) or rate < 0 or (inputs and (not isinstance(inputs.get('basis'), str) or not inputs['basis'].strip())):
        raise ValueError('Finite nonnegative remaining net rate and assumption basis required')
    profile = {day: rate - embedded.get(day, 0) for day in dates}
    if 'remaining_daily_net_production_mcm_d' in inputs:
        profile = inputs['remaining_daily_net_production_mcm_d']
        if not isinstance(profile, dict) or set(profile) != set(dates) or any(not numeric(v) or v < 0 for v in profile.values()):
            raise ValueError('Daily net production requires one nonnegative rate for every remaining date')
        profile = dict(profile)
    cap = inputs.get('remaining_production_cap_mcm_d')
    if cap is not None:
        if not numeric(cap) or cap < 0 or not isinstance(inputs.get('constraint_evidence'), str) or not inputs['constraint_evidence'].strip():
            raise ValueError('Operating/shared-facility cap requires a finite production limit and evidence')
        profile = {day: min(value, cap) for day, value in profile.items()}
    baseline_profile = dict(profile)
    transformations, groups = [], set()
    losses = inputs.get('losses', [])
    if not isinstance(losses, list) or any(not isinstance(loss, dict) for loss in losses):
        raise ValueError('Incremental losses must be a list of loss records')
    for loss in losses:
        if loss.get('classification') not in ('planned', 'unplanned', 'operational'):
            raise ValueError('Production loss requires an explicit classification')
        group = loss.get('overlap_group')
        if not isinstance(group, str) or not group.strip() or group in groups:
            raise ValueError('Overlapping losses: supply one net estimate per physical group')
        groups.add(group)
        if loss.get('included_in_net_baseline') is not False or not isinstance(loss.get('physical_impact_evidence'), str) or not loss['physical_impact_evidence'].strip():
            raise ValueError('Incremental production loss must exclude embedded maintenance and cite physical evidence')
        units = ('daily_production_loss_mcm_d', 'total_lost_volume_mcm', 'full_month_average_loss_mcm_d')
        if sum(k in loss for k in units) != 1 or not dates:
            raise ValueError('Choose exactly one loss unit: daily production rates, total lost volume, or full-month equivalent; remaining days required')
        if 'daily_production_loss_mcm_d' in loss:
            points = loss['daily_production_loss_mcm_d']
            if not isinstance(points, dict) or not points or set(points) - set(dates) or any(not numeric(v) or v < 0 for v in points.values()):
                raise ValueError('Loss profile requires remaining-day nonnegative production rates')
            timing = 'Explicit daily production-loss profile'
        else:
            value = loss.get('total_lost_volume_mcm', loss.get('full_month_average_loss_mcm_d'))
            if not numeric(value) or value < 0:
                raise ValueError('Loss volume or monthly equivalent must be finite and nonnegative')
            volume = value if 'total_lost_volume_mcm' in loss else value * d['days_in_month']
            points = {day: volume / len(dates) for day in dates}
            timing = 'Total loss spread uniformly over remaining days for this scenario; timing unverified'
        probability = loss.get('occurrence_probability', 1.0)
        if not numeric(probability) or not 0 <= probability <= 1:
            raise ValueError('Loss occurrence probability must be between zero and one')
        for day, value in points.items():
            profile[day] -= value * probability
        volume = sum(points.values()) * probability
        transformations.append({**loss, 'occurrence_probability': probability,
            'timing_assumption': timing, 'applied_daily_production_loss_mcm_d': {day: value * probability for day, value in points.items()},
            'unweighted_lost_volume_mcm': sum(points.values()), 'lost_volume_mcm': volume,
            'remaining_days_mean_loss_mcm_d': volume / len(dates),
            'full_month_average_loss_mcm_d': volume / d['days_in_month']})
    if any(v < 0 for v in profile.values()):
        raise ValueError('Production losses exceed remaining net production')
    actual_dates = [r['date'] for r in daily]
    if len(actual_dates) != len(set(actual_dates)) or sorted(actual_dates) != [
            (date.fromisoformat(d['data_as_of'][:7] + '-01') + timedelta(days=i)).isoformat()
            for i in range(d['elapsed_days'])]:
        coverage = False
    else:
        coverage = d['complete_daily_coverage'] and all(numeric(r['actual_mcm_d']) and r['actual_mcm_d'] >= 0 for r in daily)
    confirmed = sum(r['actual_mcm_d'] for r in daily) if coverage else None
    future_volume = sum(profile.values())
    expected = (confirmed + future_volume) / d['days_in_month'] if coverage and baseline_specified else None
    bounds = inputs.get('remaining_rate_range_mcm_d')
    if bounds is not None:
        if not isinstance(bounds, (list, tuple)) or len(bounds) != 2 or any(not numeric(v) or v < 0 for v in bounds) or not bounds[0] <= (future_volume / len(dates) if dates else 0) <= bounds[1]:
            raise ValueError('Remaining net rate range must bracket the adjusted central rate')
    uncertainty = ([(confirmed + v * len(dates)) / d['days_in_month'] for v in bounds]
                   if bounds is not None and coverage else ([expected, expected] if coverage and not dates else None))
    recent = sorted(daily, key=lambda r: r['date'])[-7:]
    return {'method': '(sum confirmed daily actuals + sum expected remaining daily production) / calendar days',
        'required_remaining_rate_mcm_d': (d['forecast_mcm_d'] * d['days_in_month'] - confirmed) / len(dates)
            if coverage and dates else None,
        'required_remaining_rate_basis': 'Accounting rate required to achieve the unchanged monthly workbook forecast; not expected production',
        'inputs': {'daily_actuals': daily, 'assumptions': inputs, 'calendar_days': d['days_in_month'],
                   'remaining_dates': dates, 'workbook_forecast_mcm_d': d['forecast_mcm_d']},
        'baseline': {'remaining_net_rate_mcm_d': sum(baseline_profile.values()) / len(dates) if dates else None,
            'normal_remaining_rate_mcm_d': gross, 'embedded_daily_production_loss_mcm_d': embedded,
            'remaining_production_cap_mcm_d': cap, 'daily_net_production_mcm_d': baseline_profile,
            'basis': inputs.get('basis', 'No dated future baseline supplied; outlook incomplete'),
            'embedded_maintenance_handling': 'Deduct only changes incremental to this operating baseline. Workbook deductions are separate model assumptions; their existence does not verify event timing or inclusion in this baseline.'},
        'confirmed_volume_mcm': confirmed, 'remaining_volume_mcm': future_volume,
        'recent_operating_reference': {'dates': [r['date'] for r in recent],
            'mean_mcm_d': sum(r['actual_mcm_d'] for r in recent) / len(recent) if recent and all(numeric(r['actual_mcm_d']) for r in recent) else None,
            'interpretation': 'Recent aggregate observed rate; outages/recoveries not removed, not an independently verified normal operating rate'},
        'remaining_daily_production': [{'date': k, 'expected_mcm_d': v} for k, v in profile.items()],
        'expected_remaining_days_mcm_d': future_volume / len(dates) if dates else None,
        'expected_month_end_mcm_d': expected,
        'difference_from_workbook_mcm_d': expected - d['forecast_mcm_d'] if expected is not None else None,
        'incremental_loss_transformations': transformations,
        'incremental_planned_full_month_loss_mcm_d': sum(x['full_month_average_loss_mcm_d'] for x in transformations if x['classification'] == 'planned'),
        'incremental_unplanned_full_month_loss_mcm_d': sum(x['full_month_average_loss_mcm_d'] for x in transformations if x['classification'] == 'unplanned'),
        'uncertainty_range_mcm_d': uncertainty,
        'uncertainty_label': 'Confirmed full month; no remaining-day uncertainty' if coverage and not dates else
            'Analyst conditional scenario range; not a calibrated confidence interval' if bounds else
            'Unavailable: field availability and outage timing not quantified',
        'unplanned_risk_status': 'Only explicit supported losses applied; additional unquantified outage risk remains',
        'status': 'incomplete daily actual coverage' if not coverage else 'missing dated future baseline' if not baseline_specified else
            'confirmed full-month production' if not dates else 'conditional analyst assumptions',
        'complete_daily_coverage': coverage, 'applied': False, 'published': False}

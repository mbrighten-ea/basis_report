"""Independent construction-aware explanations. No national-residual sizing.

All rates are full-month mcm/d. Case ranges are competing review assumptions,
not confidence intervals, deliverability claims or executable control bounds.
"""
import calendar
import hashlib
import json
import statistics

from . import production, field_ranges
from .field_construction import month_index

VERSION='net-field-evidence-ranges-6'
DEFAULTS={'trend_windows':[3,6,12],'minimum_seasonal_years':2,
    'profile_dip_ratio':0.8,'maximum_source_lag_months':6,'plateau_mad_multiplier':2.,
    'recommendation_source_lag_months':3}


def configuration_identity(config=None):
    return hashlib.sha256(json.dumps({**DEFAULTS,**(config or {})},sort_keys=True).encode()).hexdigest()


def robust_trend(history, window, target):
    points=history[-window:]
    if len(points)<window or window<3: return None
    dates=[month_index(p['month']) for p in points]; values=[p['mcm_d'] for p in points]
    if len(set(dates))!=len(dates) or dates[-1]-dates[0]!=window-1: return None
    slope=statistics.median((values[j]-values[i])/(dates[j]-dates[i]) for i in range(window) for j in range(i+1,window))
    level=statistics.median(v-slope*(d-dates[-1]) for v,d in zip(values,dates))
    return {'months':[p['month'] for p in points],'slope_mcm_d_per_month':slope,
        'value_mcm_d':max(0.,level+slope*(month_index(target)-dates[-1])),
        'lead_months':month_index(target)-dates[-1]}


def operating_references(history,month,facts,config):
    raw=[p for p in history if p['month']<month and production.numeric(p.get('mcm_d'))]
    first=next((i for i,p in enumerate(raw) if p['mcm_d']>0),len(raw))
    eligible=raw[first:]  # Retain raw zeros; exclude only pre-production leading zeros from fitting.
    regime=max([f.get('regime_from','0000-00') for f in facts]+['0000-00'])
    comparable=[p for p in eligible if p['month']>=regime]
    trends={str(w):robust_trend(comparable,w,month) for w in config['trend_windows']}
    references=[]
    if comparable:
        references.append({'id':'latest','value_mcm_d':comparable[-1]['mcm_d'],'months':[comparable[-1]['month']]})
    if len(comparable)>=3:
        references.append({'id':'median-3','value_mcm_d':statistics.median(p['mcm_d'] for p in comparable[-3:]),
            'months':[p['month'] for p in comparable[-3:]]})
    references += [{'id':'trend-'+w,**t} for w,t in trends.items() if t]
    seasonal=[p for p in comparable if p['month'][5:]==month[5:] and int(month[:4])-3<=int(p['month'][:4])<int(month[:4])]
    trend6=trends.get('6')
    # Display a detrended seasonal sensitivity; never select the raw old median.
    seasonal_reference=None
    if len(seasonal)>=config['minimum_seasonal_years'] and trend6:
        adjusted=[max(0.,p['mcm_d']+trend6['slope_mcm_d_per_month']*(month_index(month)-month_index(p['month']))) for p in seasonal]
        seasonal_reference={'id':'detrended-seasonal','value_mcm_d':statistics.median(adjusted),
            'raw_same_month_median_mcm_d':statistics.median(p['mcm_d'] for p in seasonal),
            'months':[p['month'] for p in seasonal],'status':'Sensitivity only; regime comparability and rolling skill unverified'}
    valid=[v for v in trends.values() if v]
    behaviour='sparse or conflicting evidence'
    if len(comparable)>=3:
        recent=[p['mcm_d'] for p in comparable[-3:]]
        if len(eligible)<24:
            # Measure scatter after removing the short trend: a steady ramp's
            # own slope must not count as evidence of a plateau.
            short=robust_trend(comparable,3,month)
            if short:
                slope=short['slope_mcm_d_per_month']
                residuals=[v-slope*i for i,v in enumerate(recent)]
                centre=statistics.median(residuals)
                scatter=statistics.median(abs(v-centre) for v in residuals)
                plateau=abs(slope)*2<=config['plateau_mad_multiplier']*scatter+1e-10
                behaviour='recent plateau' if plateau else 'commissioning/ramp-up'
        elif valid and all(t['slope_mcm_d_per_month']<0 for t in valid): behaviour='persistent decline'
        elif valid and all(t['slope_mcm_d_per_month']>0 for t in valid): behaviour='temporary restriction/recovery'
        elif valid and all(abs(t['slope_mcm_d_per_month'])<=1e-10 for t in valid): behaviour='recent plateau'
        elif seasonal_reference and any(f.get('seasonal_programme') for f in facts): behaviour='seasonal/swing operation'
    if any(f.get('structural_change') for f in facts): behaviour='structural change'
    estimates=[p for p in comparable if p.get('source_type')=='Estimated actuals']
    for ref in references:
        ref['estimated_months']=[p['month'] for p in estimates if p['month'] in ref['months']]
        ref['independent_observations']=sum(p.get('independent_observation',True) for p in comparable if p['month'] in ref['months'])
    return {'raw_history':raw,'eligible_history':comparable,'trends':trends,'references':references,
        'estimated_months':[p['month'] for p in estimates],
        'seasonal_sensitivity':seasonal_reference,'operating_behaviour':behaviour,
        'source_lag_months':month_index(month)-month_index(comparable[-1]['month']) if comparable else None,
        'information_timing':'Revised cached monthly sources; publication metadata retained separately'}


def recovery_assessment(field, construction, source, refs, facts, month,as_of=None):
    """Separate an observed interruption, workbook recovery and confirmed recovery.

    Completed estimates extend chronology and change scenario suitability. They
    never increase the number of independent observations or prove their own model.
    """
    reported=source['history']; estimated=source.get('estimated_history',[])
    latest=reported[-1] if reported else None
    recent=refs['eligible_history'][-3:]
    last=recent[-1] if recent else None
    current=field['cached_mcm_d']
    events=construction.get('operating_events',{})
    restrictions=events.get('matching_events',[])
    monthly=[e for e in restrictions if e.get('start','9999')<=month+'-31' and e.get('end_inclusive','0000')>=month+'-01']
    ongoing=[e for e in monthly if e.get('end_inclusive','0000')>(as_of or month+'-01')]
    recovered=any(f.get('recovery_supported') for f in facts)
    interruption=any(f.get('interruption_period') for f in facts) or bool(restrictions)
    rebound=bool(last and production.numeric(current) and current>last['mcm_d']+1e-8)
    preceding=[p['mcm_d'] for p in reported[-4:-1]]
    weak=bool(latest and preceding and latest['mcm_d']<statistics.median(preceding))
    state=('Recovery supported by operating update; field gas rate remains conditional' if recovered else
           'Ongoing restriction; capacity loss is not a field gas loss' if ongoing else
           'Workbook assumes recovery; restart not confirmed' if rebound and (weak or interruption) else
           'Recent workbook assessment; operating status remains conditional')
    sequence=[f"{p['month']} {p['mcm_d']:.3f} ({'estimated' if p.get('source_type')=='Estimated actuals' else 'reported'})" for p in recent]
    if production.numeric(current): sequence.append(f'{month} {current:.3f} (forecast)')
    reported_refs=operating_references(reported,month,facts,DEFAULTS)
    # Compare recovery with the field's own recent operating levels, not a
    # universal decline curve. Scatter permits normal month-to-month movement.
    preceding_rates=[p['mcm_d'] for p in reported[-4:] if production.numeric(p.get('mcm_d'))]
    movement=statistics.median(abs(b-a) for a,b in zip(preceding_rates,preceding_rates[1:])) if len(preceding_rates)>1 else 0.
    recovery_reference=max(preceding_rates) if preceding_rates else None
    reasonable=bool(rebound and recovery_reference is not None and current<=recovery_reference+movement+1e-8)
    dependent=bool(last and last.get('source_type')=='Estimated actuals' and
        ('formula' in last.get('estimate_origin','').lower() or last.get('original_formula')))
    quantified=[f for f in facts if any(f.get(k) for k in
        ('delayed_restart_confirmed','limited_recovery_confirmed','ongoing_restriction_confirmed','structural_change'))
        and f.get('unit')=='mcm/d' and f.get('scope')=='licence-field gas'
        and production.numeric(f.get('operating_case_mcm_d')) and not f.get('comparison_scope_unresolved')]
    relevant_periods={month,*[p['month'] for p in reported[-2:]],*[p['month'] for p in estimated]}
    named_interruption=any(str(f.get('interruption_period',''))[:7] in relevant_periods for f in facts)
    direction=lambda values:sorted({1 if r['value_mcm_d']>current else -1 if r['value_mcm_d']<current else 0 for r in values}) if production.numeric(current) else []
    return {'status':state,'sequence':sequence,'reported_latest':latest,'latest_completed':last,
        'estimated_history':estimated,'independent_observations_added':0,'workbook_rebound':rebound,
        'recovery_supported':recovered,'interruption_context':bool(interruption or weak),
        'reasonable_workbook_recovery':reasonable,'pre_interruption_reference_mcm_d':recovery_reference,
        'recent_reported_movement_mcm_d':movement,'latest_estimate_dependent':dependent,
        'quantified_operating_cases':[f['id'] for f in quantified],
        'reported_weakness':weak,
        'named_interruption_timing':named_interruption,
        'review_month_restrictions':monthly,'ongoing_restrictions':ongoing,'events':restrictions,
        'event_coverage_available':events.get('event_read_available',False),
        'reported_only_references':reported_refs['references'],
        'reported_only_directions':direction(reported_refs['references']),
        'effective_directions':direction(refs['references']),
        'estimate_dependence':'Completed workbook estimates inform scenarios; carried formulas do not independently confirm outage persistence or recovery',
        'finding':'; '.join(sequence)+'. '+state+'.'}


def integrated_rate(daily_rates,month):
    """Daily lost volume divided by the full calendar month, including leap days."""
    days=calendar.monthrange(int(month[:4]),int(month[5:7]))[1]
    if any(d[:7]!=month or not production.numeric(v) or v<0 for d,v in daily_rates.items()):
        raise ValueError('Loss dates/rates do not match the review month')
    return sum(daily_rates.values())/days


def capacity_loss(unavailable,headroom):
    return max(0.,unavailable-headroom) if production.numeric(unavailable) and production.numeric(headroom) and unavailable>=0 and headroom>=0 else None


def operating_adjustment(source,month,facts,config,value):
    reported=[point for point in source['history'] if point.get('source_type')!='Estimated actuals'
        and point.get('independent_observation',True)]
    references=operating_references(reported,month,facts,config)
    lag=references['source_lag_months']
    if lag is None or lag>config['recommendation_source_lag_months']: return None
    trends=[reference for reference in references['references'] if reference['id'].startswith('trend-')]
    median=next((reference for reference in references['references'] if reference['id']=='median-3'),None)
    if len(trends)<2 or not median: return None
    evidence=[median,*trends]
    rates=[reference['value_mcm_d'] for reference in evidence]
    latest=references['eligible_history'][-1]['mcm_d']
    if not (all(rate>value+1e-8 for rate in [latest,*rates]) or
            all(rate<value-1e-8 for rate in [latest,*rates])): return None
    rate=min(rates,key=lambda rate:abs(rate-value))
    observed=[point['mcm_d'] for point in references['eligible_history'][-6:]]
    if not min(observed)<=rate<=max(observed): return None
    return {'rate_mcm_d':rate,'references':evidence}


def review_field(field,construction,source,facts,diagnostics,config=None):
    config={**DEFAULTS,**(config or {})}
    month=diagnostics['data_as_of'][:7]; asof=diagnostics.get('review_as_of',diagnostics['data_as_of'])
    facts=[f for f in facts if f.get('published_at','0000')[:10]<=asof and f.get('effective_from','0000')[:10]<=asof
        and (not f.get('effective_to') or asof<=f['effective_to'][:10])]
    refs=operating_references(source.get('effective_history',source['history']),month,facts,config)
    recovery=recovery_assessment(field,construction,source,refs,facts,month,asof)
    value=field['cached_mcm_d']; col=field['column']; issues=[]; counter=[]
    family=construction['forecast_construction']; deduction=construction.get('explicit_deduction')
    if family=='historical seasonal average' and refs['seasonal_sensitivity']:
        refs['operating_behaviour']='seasonal/swing operation'
    loss=deduction['effective_deduction_mcm_d'] if deduction else 0.
    manual=construction.get('existing_manual_mcm_d',0.)
    cases=[]
    def case(identity,kind,rate,assumption,support,opposing=None):
        if identity=='workbook' or production.numeric(rate) and rate>=0:
            cases.append({'id':identity,'kind':kind,'forecast_mcm_d':rate,'assumption_replaced':assumption,
                'support':support,'counter_evidence':opposing or [],'conditional':identity!='workbook',
                'value_state':'numeric' if production.numeric(rate) else 'missing',
                'trace':{'rate_mcm_d':rate,'calendar_days':diagnostics['days_in_month'],'full_month_volume_mcm':rate*diagnostics['days_in_month'] if production.numeric(rate) else None},
                'includes_aggregate_unplanned':False})
    case('workbook','baseline',value,'None',['Unchanged source workbook'])
    latest=refs['eligible_history'][-1] if refs['eligible_history'] else None
    start=construction['parameters'].get('6',{}).get('value')
    for fact in facts:
        if fact.get('expected_construction') and family not in fact['expected_construction']:
            issues.append('Curated method context conflicts with the new formula: '+fact['id'])
        if fact.get('special_method') and family!='specialised model':
            issues.append('Curated specialised method conflicts with the active formula: '+fact['id'])
        if fact.get('commissioned') and isinstance(start,str) and start[:7]!=fact['commissioned'][:7]:
            issues.append('Commissioning parameter conflicts with '+fact['id'])
    if latest and isinstance(start,str) and latest['mcm_d']>0 and latest['month']<start[:7]:
        issues.append('Positive source gas predates model commissioning')
    if latest and latest['model_state']=='missing': issues.append('Positive source has a blank historical component' if latest['mcm_d']>0 else 'Historical component missing; raw source zero is distinct')
    if latest and latest['mcm_d']>0 and value==0:
        issues.append('Zero forecast with positive latest source gas; lifecycle or scope investigation required')
    if any(f.get('comparison_scope_unresolved') for f in facts): issues.append('Licence-field versus host/helper scope unresolved')
    if source.get('duplicate_mapping'): issues.append('Source gas maps to multiple components; joint scope unresolved')
    if not construction['reproduction']['verified']: issues.append('Baseline construction unreconciled: '+str(construction['reproduction'].get('limitation')))
    if construction.get('aggregate_scope_limitation'): issues.append(construction['aggregate_scope_limitation'])
    if refs['source_lag_months'] is not None and refs['source_lag_months']>config['maximum_source_lag_months']:
        issues.append('Latest source is stale for current operating comparison')
    for p in refs['eligible_history'][-12:]:
        if p.get('source_type')!='Estimated actuals' and not p.get('model_is_actual',True) and production.numeric(p.get('model_value')):
            counter.append('Historical helper '+str(p.get('model_cell'))+' remains modelled despite an available source actual')
    helper=construction.get('helper_actual_comparison')
    if helper and production.numeric(helper['helper_value_mcm_d']):
        counter.append(f"{helper['helper_cell']} is a modelled underlying helper ({helper['helper_value_mcm_d']:.6g}); matched raw field gas is {helper['raw_field_mcm_d']:.6g} mcm/d. Scope and loss reconciliation required.")
    status='Unresolved'; central=None; selected=None
    trend_values=[t['value_mcm_d'] for t in refs['trends'].values() if t]
    fresh=refs['source_lag_months'] is not None and refs['source_lag_months']<=config['maximum_source_lag_months']
    if family=='specialised model':
        status='No change supported'; central=value; selected='workbook'
        counter.append('Specialised capacity/annual-programme model; recent summer output is not a winter cap')
    elif production.numeric(value) and field.get('pipeline_coefficient',0)<=0 and not construction.get('aggregate_scope_limitation'):
        status='Outside target / inactive'
        issues.append('Zero or negative pipeline aggregate coefficient; no positive national coverage claimed')
    elif not production.numeric(value):
        issues.append('Current component is missing, not zero')
    else:
        profile=field.get('profile_diagnostics',{}).get('forecast_profile')
        if profile and profile.get('isolated_forecast_dip') and not any(f.get('profile_dip_explained') for f in facts):
            factors=[p['value'] for p in profile['lookup_cells']]
            # Only interpolate the profile CORE; current manual addition stays once.
            repaired=(factors[0]+factors[2])/2*profile['scale_mcm_d']+profile['manual_component_mcm_d']
            case('profile-core-repair','profile repair',repaired,'Selected age factor; hold scale and current manual offset fixed',
                [f'Adjacent factors {factors[0]:.9g} and {factors[2]:.9g}', 'Existing manual input retained exactly once'],
                ['Generic-template provenance and shared-facility headroom unverified'])
            central=repaired; selected='profile-core-repair'; status='Conditional adjustment'
        if any(f.get('profile_dip_explained') for f in facts): counter.append('Documented timing explains the dip; profile smoothing withheld')
        for ref in refs['references']:
            # Raw history is NET gas. Using it as a gross reference is an explicit
            # normal-operation assumption, never an automatic loss add-back.
            # Source observations are already NET gas. Deducting the current
            # maintenance again would silently count an unknown historical loss twice.
            rate=ref['value_mcm_d']
            case(ref['id'],'operating-reference revision',rate,
                'Replace whole net forecast with historical net reference; loss timing must reconcile' if deduction and loss>0 else 'One-month net operating reference; keep the workbook trajectory unchanged',
                [ref['id']+' uses '+', '.join(ref['months'])+f" -> {rate:.6f} mcm/d"],
                ['Historical net gas and current underlying-minus-maintenance forecast are not directly comparable without historical loss evidence'] if deduction and loss>0 else
                ['Historical reference is an optional one-month operating scenario'])
            cases[-1]['allocation_eligible']=not (deduction and loss>0)
            cases[-1]['scenario_eligible']=not (deduction and loss>0)
            cases[-1]['evidence_role']='balancing flexibility'
            cases[-1]['estimated_months']=ref.get('estimated_months',[])
            # Recovery contradicts extrapolation of an earlier interruption.
            # Keep the reference inspectable; it cannot be the recommended cut.
            if recovery['recovery_supported'] and production.numeric(value) and rate<value:
                cases[-1].update(allocation_eligible=False,
                    allocation_blocker='Operating update supports recovery; old low output does not establish a new cut')
        if refs['operating_behaviour']=='seasonal/swing operation' and refs['seasonal_sensitivity']:
            seasonal=refs['seasonal_sensitivity']
            case('seasonal-programme-sensitivity','operating-reference revision',seasonal['value_mcm_d'],
                'Trend-adjusted seasonal net reference; annual operating programme needs reconciliation',
                ['Comparable seasonal months '+', '.join(seasonal['months'])],
                ['Historical net gas and annual programme are not verified deliverability; do not cap winter at a summer median'])
            cases[-1]['allocation_eligible']=False
        # A verified gas-loss series permits a named normalization, never raw
        # capacity additions. The raw observations remain unchanged in refs.
        normalized=[]
        for p in refs['eligible_history']:
            lost=p.get('verified_lost_gas_mcm_d')
            valid=p.get('loss_evidence') and p.get('loss_available_at','9999')[:10]<=asof
            if production.numeric(lost) and lost>=0 and valid:
                normalized.append({**p,'mcm_d':p['mcm_d']+lost})
        if normalized:
            rate=max(0.,statistics.median(p['mcm_d'] for p in normalized[-3:])-loss)
            case('verified-loss-normalization','maintenance replacement',rate,
                'Prior net reference with explicitly verified lost gas restored; current effective loss retained once',
                [p['loss_evidence'] for p in normalized],['Normalization is conditional on matched field scope'])
            if not selected: central=rate; selected='verified-loss-normalization'; status='Conditional adjustment'
        if family=='annual net recurrence':
            history=refs['eligible_history']
            for ref in construction.get('historical_references',[]):
                i=next((i for i,p in enumerate(history) if p['month']==ref.get('month')),None)
                if i is None or i==0 or i==len(history)-1: continue
                a,b,c=history[i-1:i+2]
                normal=(a['mcm_d']+c['mcm_d'])/2
                if b['mcm_d']>0 and b['mcm_d']<normal*config['profile_dip_ratio']:
                    factor=(value-manual)/b['mcm_d']
                    case('reference-low-sensitivity','maintenance replacement',max(0.,normal*factor+manual),
                        'Isolated prior net reference replaced by adjacent observed level',
                        ['Named counterfactual; original low observation retained'],
                        ['Cause unverified: no maintenance loss inferred from a low point'])
                    break
        for fact in facts:
            rate=fact.get('operating_case_mcm_d')
            if fact['id'] in recovery['quantified_operating_cases']:
                case('structural-'+fact['id'],'construction correction',rate,
                    'Dated, scope-matched post-change operating assumption',[fact['source']],
                    ['Conditional operating assumption; a capacity limit is not guaranteed output'])
                cases[-1]['evidence_role']='independent operating correction'
                if not selected or selected=='profile-core-repair':
                    central=rate; selected='structural-'+fact['id']; status='Conditional adjustment'
        if manual:
            case('manual-input-review','balancing-only',max(0.,value-manual),
                'Existing underlying manual input only', ['Existing manual input '+str(manual)+' is visible'],
                ['Analyst rationale not supplied; no automatic deletion of judgement'])
            counter.append('Compare the already-adjusted forecast; manual input '+str(manual)+' already counted')
        recent_estimate=source.get('estimated_history',[])
        if recent_estimate and not (deduction and loss>0) and family!='historical seasonal average':
            last_estimate=recent_estimate[-1]
            persistence=last_estimate['mcm_d']
            case('completed-estimate-persistence','recovery sensitivity',persistence,
                'Vary full-month recovery between the workbook and persistence of the latest completed estimate',
                [recovery['finding'],last_estimate['estimate_origin']],
                ['Persistence is a reversible sensitivity; a dependent estimate is not confirmed field output'])
            cases[-1].update(evidence_role='balancing flexibility',estimated_months=[last_estimate['month']],
                scenario_eligible=True,
                # A model dip alone does not justify using persistence to fill
                # the national residual. Keep it available for analyst testing.
                allocation_eligible=not recovery['recovery_supported'] and (
                    not recovery['latest_estimate_dependent'] or
                    recovery['named_interruption_timing'] and recovery['reported_weakness']),
                interpolation_basis='Any intermediate full-month rate represents a mixture of persistence and workbook recovery; elapsed estimates may change too')
            if recovery['workbook_rebound']:
                # Do not let multiple overlapping old trend windows bypass the
                # explicit recovery question. The persistence endpoint remains
                # available separately, with its dependence made visible.
                for item in cases:
                    if item['kind']=='operating-reference revision' and item['forecast_mcm_d']<value:
                        item.update(allocation_eligible=False,allocation_blocker='Workbook recovery must be assessed separately from old trend extrapolation')
        if deduction:
            counter.append('Effective deduction '+format(loss,'.9g')+' already includes additions and offsets; no duplicate maintenance release')
        recent_reported=source['history'][-3:]
        if len(recent_reported)==3 and production.numeric(value) and not (deduction and loss>0) and family!='historical seasonal average':
            observed=[p['mcm_d'] for p in recent_reported]
            # A baseline inside recently measured variation permits modest
            # alternatives on either side. This is not capacity or a new curve.
            if min(observed)<=value<=max(observed):
                for side,endpoint in (('lower',min(observed)),('upper',max(observed))):
                    if abs(endpoint-value)<=1e-8: continue
                    case('recent-reported-'+side,'operating-reference revision',endpoint,
                        'One-month alternative within the recent reported operating range',
                        [p['month']+f" reported {p['mcm_d']:.6f} mcm/d" for p in recent_reported],
                        ['Recent variation is not verified deliverability or evidence of a forecast error'])
                    lower_recovery=endpoint<value and recovery['workbook_rebound']
                    eligible=not lower_recovery or not recovery['recovery_supported'] and (
                        not recovery['latest_estimate_dependent'] and not recovery['interruption_context'] or
                        recovery['named_interruption_timing'] and recovery['reported_weakness'])
                    cases[-1].update(evidence_role='balancing flexibility',scenario_eligible=True,allocation_eligible=eligible)
        maintenance_review=construction.get('maintenance_comparison') or {}
        verified_loss=maintenance_review.get('verified_incremental_loss')
        if verified_loss and not verified_loss.get('blocked'):
            revised=max(0.,value+verified_loss['full_month_change_mcm_d'])
            case('verified-maintenance-revision','maintenance replacement',revised,verified_loss['basis'],
                [verified_loss['evidence']],[])
            cases[-1]['trace']['incremental_loss']=verified_loss
            cases[-1]['allocation_eligible']=True
            if not selected: central=revised; selected='verified-maintenance-revision'; status='Conditional adjustment'
        replacement=maintenance_review.get('replacement')
        if replacement:
            case('latest-maintenance-source','maintenance replacement',replacement['forecast_mcm_d'],replacement['assumption'],
                [str(maintenance_review.get('source_sid'))+' at '+str(maintenance_review.get('vintage_cutoff'))],
                maintenance_review['conditions'])
            cases[-1]['allocation_eligible']=replacement['allocation_eligible']
            cases[-1]['trace']['source_replacement']=replacement['trace']
            if replacement['allocation_eligible'] and not selected:
                central=replacement['forecast_mcm_d']; selected='latest-maintenance-source'; status='Conditional adjustment'
        if not selected and fresh and len(trend_values)>=2:
            lo,hi=min(trend_values),max(trend_values)
            if lo<=value<=hi or (deduction and loss>0):
                central=value; selected='workbook'; status='No change supported'
            elif family not in ('manual or bespoke growth assumption','unresolved custom construction'):
                directions={1 if v>value else -1 if v<value else 0 for v in trend_values}
                status='Balancing opportunity'
                counter.append('Recent operating references span '+f'{lo:.3f} to {hi:.3f} mcm/d; no independent error in the workbook assumption is established')
        if refs['operating_behaviour'] in ('commissioning/ramp-up','recent plateau') and latest:
            # Retain a current level instead of extrapolating a young ramp.
            if selected=='trend-6': central=None; selected=None
            case('recent-plateau','operating-reference revision',latest['mcm_d'],
                'Hold latest post-start output; do not extrapolate the early ramp', ['Young field / recent operating level'],
                ['Plateau duration and current capacity unverified'])
            cases[-1]['allocation_eligible']=not bool(deduction and loss>0)
        if any(f.get('profile_dip_explained') for f in facts):
            central=value; selected='workbook'; status='No change supported'
        decline_construction='YEAR(' in (construction.get('underlying_formula') or '') or family=='generic production-age profile'
        if not selected and latest and production.numeric(value) and (
                recovery['recovery_supported'] or recovery['reasonable_workbook_recovery']
                and not recovery['quantified_operating_cases'] or refs['operating_behaviour']=='persistent decline'
                and decline_construction and value<=latest['mcm_d']):
            # Keep a field-specific decline already in the workbook. Overlapping
            # statistical windows do not independently establish a model error.
            central=value; selected='workbook'; status='No change supported'
        if not selected and not issues and not manual and not loss and family not in (
                'manual or bespoke growth assumption','unresolved custom construction','historical seasonal average') and not (
                recovery['ongoing_restrictions'] or recovery['named_interruption_timing'] or
                refs['operating_behaviour'] in ('commissioning/ramp-up','seasonal/swing operation','structural change')):
            adjustment=operating_adjustment(source,month,facts,config,value)
            if adjustment:
                central=adjustment['rate_mcm_d']; selected='reported-operating-adjustment'; status='Conditional adjustment'
                case(selected,'operating-reference revision',central,
                    'Move the one-month net forecast to the nearest consistent reported operating reference; retain the workbook trajectory',
                    [reference['id']+' uses '+', '.join(reference['months'])+
                        f" -> {reference['value_mcm_d']:.6f} mcm/d" for reference in adjustment['references']],
                    ['Overlapping windows are not independent confirmations; a reasonable field adjustment, not proof of workbook error or deliverability'])
                cases[-1].update(evidence_role='independent operating correction',allocation_eligible=True,
                    scenario_eligible=True,estimated_months=[])
        if issues:
            central=None; selected=None; status='Investigation only'
        elif not selected and fresh and source['history'] and production.numeric(value):
            central=value; selected='workbook'; status='No change supported'
        elif not latest and value==0:
            central=0.; selected='workbook'; status='Outside target / inactive'
        elif central is None and status=='Unresolved':
            status='Balancing opportunity' if len(cases)>1 else 'Investigation only'
    # Vary the actual seasonal construction by omitting one reported reference
    # year at a time. Preserve the current manual judgement exactly once.
    if family=='historical seasonal average' and production.numeric(value):
        reported={p['month']:p['mcm_d'] for p in source['history']}
        seasonal_refs=[r for r in construction.get('historical_references',[]) if r.get('month') in reported
            and production.numeric(r.get('value')) and abs(reported[r['month']]-r['value'])<1e-8]
        if len(seasonal_refs)>=3:
            for omitted in seasonal_refs:
                retained=[r for r in seasonal_refs if r is not omitted]
                rate=statistics.mean(r['value'] for r in retained)+manual
                case('seasonal-omit-'+omitted['month'],'seasonal construction sensitivity',rate,
                    'Alternative weighting of the workbook same-month reported years; existing manual judgement retained once',
                    ['Retained reported months '+', '.join(r['month'] for r in retained)],
                    ['Exploratory seasonal weighting; programme and shared headroom remain unverified'])
                cases[-1].update(scenario_eligible=True,allocation_eligible=False)
    for fact in facts:
        for alternative in fact.get('net_daily_alternatives',[]):
            # Dated net-gas alternatives must reconcile to this exact monthly
            # baseline. Capacity series and unreconciled gross losses are rejected.
            baseline=alternative.get('baseline_daily_mcm_d',{})
            revised=alternative.get('alternative_daily_mcm_d',{})
            days=calendar.monthrange(int(month[:4]),int(month[5:7]))[1]
            dates={month+f'-{day:02}' for day in range(1,days+1)}
            if fact.get('scope')!='licence-field gas' or fact.get('unit')!='mcm/d' or not alternative.get('baseline_reconciled') or not alternative.get('overlap_reconciled'):continue
            if set(baseline)!=dates or set(revised)!=dates:continue
            try:
                base_rate=integrated_rate(baseline,month);rate=integrated_rate(revised,month)
            except ValueError:continue
            if not production.numeric(value) or abs(base_rate-value)>1e-8:continue
            case('daily-operating-'+fact['id']+'-'+alternative['id'],'dated operating sensitivity',rate,
                alternative['basis'],[fact['source']],['Explicit net production timing scenario; no capacity conversion'])
            cases[-1].update(scenario_eligible=True,allocation_eligible=False,
                daily_profile=revised,baseline_daily_profile=baseline)
    comparable=field_ranges.comparable_range(source.get('profile_comparisons',[]),value,month,facts,
        construction.get('operating_events',{}).get('matching_events',[]),manual)
    normal_variability=refs['operating_behaviour'] not in ('commissioning/ramp-up','temporary restriction/recovery','structural change','seasonal/swing operation') and not recovery['ongoing_restrictions']
    comparable['normal_variability_comparable']=normal_variability
    if not normal_variability:
        comparable['operating_limitation']='Recovery, ramp-up, structural change, seasonal programme or ongoing restriction needs a named operating scenario; percentiles are exploratory diagnostics only'
    if comparable['available'] and normal_variability:
        reported = [p['mcm_d'] for p in comparable['observations'][-12:]]
        for side,key in (('down','lower_mcm_d'),('up','upper_mcm_d')):
            case('profile-deviation-'+side,'profile variability',comparable[key],
                'Reported variability relative to this field workbook trajectory, with current manual judgement included once',
                [str(comparable['count'])+' comparable reported months over 24 months; P10/P90',comparable['validation']],
                ['Exploratory range; event coverage may be incomplete; not a physical limit or calibrated interval'])
            screened=bool(reported and min(reported)-1e-8 <= comparable[key] <= max(reported)+1e-8 and not bool(deduction and loss>0))
            cases[-1].update(scenario_eligible=screened,allocation_eligible=False,
                evidence_role='exploratory profile variability',percentile=10 if side=='down' else 90,
                range_screen='Within recent reported levels; still exploratory' if screened else
                    'Outside recent reported operating levels: investigative only, no demonstrated capability')
        for side, key in (('down','lower_mcm_d'),('up','upper_mcm_d')):
            rate = comparable['sensitivity'][key]
            # Recent achieved levels are a sanity screen, not a capability claim.
            # Outlying revised-profile percentiles remain exploratory evidence.
            screened = bool(reported and min(reported)-1e-8 <= rate <= max(reported)+1e-8
                and not bool(deduction and loss>0))
            case('profile-interior-'+side,'profile variability',rate,
                'Optional P20/P80 reported deviation around the actual workbook trajectory; screened against recent reported operating levels',
                [str(comparable['count'])+' comparable reported months; narrower P20/P80 sensitivity',comparable['validation']],
                ['Conditional normal operating variability, not a physical limit; no specific future outage identified'])
            cases[-1].update(scenario_eligible=screened,allocation_eligible=screened,
                evidence_role='balancing flexibility',percentile=20 if side=='down' else 80,
                allocation_blocker=None if screened else 'Outside recent reported operating levels or current maintenance: investigative only')
    # A scope conflict is material even for specialised or outside-target models.
    if issues and status!='Outside target / inactive': central=None; selected=None; status='Investigation only'
    historical_rates=[r['value_mcm_d'] for r in refs['references']]
    historical_range={'lower_mcm_d':min(historical_rates) if historical_rates else None,
        'upper_mcm_d':max(historical_rates) if historical_rates else None,
        'quantity':'Historical net marketed gas references; descriptive, not achievable capacity',
        'directly_comparable_to_forecast':not bool(deduction and loss>0),
        'explanation':'Historical net gas includes its own unknown interruptions; compare current underlying production and current deduction separately' if deduction and loss>0
            else 'Regime-compatible net operating references; not a physical production bound'}
    analytic=[c for c in cases if c['kind'] not in ('baseline','balancing-only') and c.get('allocation_eligible',True)]
    rates=[c['forecast_mcm_d'] for c in analytic]
    lower=min(rates) if rates else None; upper=max(rates) if rates else None
    if selected=='workbook' and production.numeric(value):
        reason=('Retain workbook construction and its current maintenance deduction; historical net observations do not establish a loss-normalised replacement.'
            if deduction and loss>0 else 'Retain '+family+': '+recovery['finding'])
    elif selected:
        reason=next(c['assumption_replaced'] for c in cases if c['id']==selected)+'. Conditional operating case; not verified deliverability.'
    else:
        reason='; '.join(issues) if issues else recovery['finding']+' No independent correction established; optional scenarios are shown separately.'
    findings=sorted({n for f in facts for n in f.get('findings',[])})
    if field.get('pipeline_coefficient',0)<0: findings.append('N-001')
    if family=='unresolved custom construction' or not latest: findings.append('N-010')
    if any('blank historical' in s for s in issues): findings.append('N-003')
    return {'method':VERSION,'field':field['field'],'column':col,
        'curated_context':facts,'generated_evidence':{'construction':construction,'source':source,
            'operating':refs,'recovery':recovery,'comparable_range':comparable,'historical_evidence_range':historical_range,'scope_issues':issues,'counter_evidence':list(dict.fromkeys(counter)),
            'pipeline_coefficient':field.get('pipeline_coefficient')},
        'decision':{'status':status,'selected_case':selected,'suggested_forecast_mcm_d':central,
            'suggested_change_mcm_d':central-value if production.numeric(central) and production.numeric(value) else None,
            'lower_review_mcm_d':lower,'upper_review_mcm_d':upper,'cases':cases,
            'balancing_only':{'lower_mcm_d':min([value,*rates]) if rates and production.numeric(value) else None,
                'upper_mcm_d':max([value,*rates]) if rates and production.numeric(value) else None,
                'basis':'Explicit competing operating cases; analyst choice, not an independent correction'},
            'physical_limit':None,'execution_status':'Not yet mapped','reason':reason,'findings':sorted(set(findings))}}

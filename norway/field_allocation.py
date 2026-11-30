"""Evidence → suitability → directional scope → exact joint scenario allocation.

Independent cases are immutable inputs. The residual chooses direction and an
allocation, never an independent field forecast. All rates are full-month mcm/d.
"""
from copy import deepcopy
from . import production

TOLERANCE=1e-8
MINIMUM_ACTIONABLE_CHANGE=0.05
PRIORITIES={1:'Correctable forecast assumption',2:'Supported operating adjustment',
    3:'Needs operating verification',4:'Balancing option'}


def actionable(change):
    """Materiality of an automated action; never a bound on manual edits."""
    return production.numeric(change) and abs(change)>=MINIMUM_ACTIONABLE_CHANGE


def directional_cases(field,record,option,direction,for_allocation=True):
    g=record['generated_evidence']; d=record['decision']; current=field['cached_mcm_d']
    bounds=d.get('executable_control_range')
    excluded=list(g['scope_issues'])
    if not bounds or not option or not option.get('scenario_available') or option.get('review_only'):
        excluded.append('Net field accounting unavailable')
    if not production.numeric(current) or g.get('pipeline_coefficient',0)<=0:
        excluded.append('Missing, inactive or outside positive pipeline scope')
    if g['construction']['forecast_construction']=='specialised model':
        excluded.append('Specialised capacity and annual programme retained; generic operating references cannot resize it')
    if excluded or direction==0:
        return [],list(dict.fromkeys(excluded))
    refs=g['operating']; trends=[t['value_mcm_d'] for t in refs['trends'].values() if t]
    agree=bool(trends and all(direction*(v-current)>TOLERANCE for v in trends))
    recovery=g.get('recovery',{})
    freshness=refs.get('source_lag_months')
    low,high=bounds['minimum_forecast_mcm_d'],bounds['maximum_forecast_mcm_d']
    if high is None:high=float('inf')
    manual=g['construction'].get('existing_manual_mcm_d',0.) or 0.
    loss=(g['construction'].get('explicit_deduction') or {}).get('effective_deduction_mcm_d',0.)
    choices=[]; unavailable=[]
    for case in d['cases']:
        target=case['forecast_mcm_d']; kind=case['kind']
        eligible=case.get('allocation_eligible',True) if for_allocation else case.get('scenario_eligible',case.get('allocation_eligible',True))
        if kind in ('baseline','balancing-only') or not production.numeric(target): continue
        if direction*(target-current)<=TOLERANCE: continue
        if not eligible:
            unavailable.append(case.get('allocation_blocker') or case.get('range_screen') or
                'Named '+case['id']+' case remains investigative; operating/recovery assumptions are not established for allocation')
            continue
        # Directional alternatives remain visible even against the independent
        # judgement. The package pins that separate correction before balancing.
        if kind=='operating-reference revision' and (loss>0 or freshness is None or freshness>6): continue
        if kind=='operating-reference revision' and refs['operating_behaviour']=='seasonal/swing operation':
            # A summer/latest level is not a bound on a swing field's winter
            # programme. A scope-matched named programme case is required.
            unavailable.append('Seasonal/swing programme is not reconciled; recent monthly references are investigative')
            continue
        if case.get('constraints',{}).get('outcome')=='Adjustment contradicted': continue
        discrete=kind in ('profile repair','construction correction','maintenance replacement')
        if discrete and abs(target-case.get('unbounded_forecast_mcm_d',target))>TOLERANCE:
            continue  # A binding operating cap cannot turn part of a coherent repair into that repair.
        if discrete and not low-TOLERANCE<=target<=high+TOLERANCE: continue
        endpoint=max(low,min(high,target))
        if direction*(endpoint-current)<=TOLERANCE: continue
        conditions=list(dict.fromkeys(case['counter_evidence']+case.get('constraints',{}).get('uncertainties',[])))
        if kind in ('construction correction','maintenance replacement'):
            priority=1 if not conditions else 3
        elif kind=='profile repair': priority=3
        elif kind=='recovery sensitivity': priority=4
        else: priority=2 if agree and len(trends)>=2 and not manual else 4
        if case.get('evidence_role')=='balancing flexibility': priority=4
        if case.get('evidence_role')=='independent operating correction': priority=2
        elif recovery.get('estimated_history') and priority==2: priority=3
        # Latest/median values cannot outrank coherent trends merely by being larger.
        if refs['operating_behaviour']=='persistent decline' and direction>0 and case['id'] in ('latest','median-3','recent-plateau'): continue
        quality=[p.get('quality','unverified') for p in refs.get('eligible_history',[])[-12:]]
        if priority==2 and any(q in ('provisional','stale') for q in quality): priority=3
        if manual: conditions.append('Existing manual input is already included; this is an additional one-month assumption')
        evidence_months=[m for r in refs['references'] if r['id']==case['id'] for m in r['months']]
        clarity=0 if discrete else 1
        # Lexicographic ordering, not a weighted confidence score. Materiality is
        # reported, never used to prefer the biggest field automatically.
        operating_context=(0 if recovery.get('named_interruption_timing') else
            1 if recovery.get('events') else 2)
        dependent=bool(case.get('estimated_months') and recovery.get('latest_estimate_dependent'))
        key=(priority,clarity,1 if dependent else 0,operating_context,0 if agree and not dependent else 1,len(conditions),freshness if freshness is not None else 999,
            1 if manual else 0,field['field'].casefold(),field['column'],case['id'])
        unbounded=case.get('unbounded_forecast_mcm_d',target)
        software_endpoint=bounds.get('software_minimum_mcm_d' if direction<0 else 'software_maximum_mcm_d')
        software_label='Software continuity limit'+(' ('+format(bounds['legacy_continuity_fraction'],'.0%')+' of workbook rate)' if 'legacy_continuity_fraction' in bounds else '')
        limiting=(software_label if software_endpoint is not None and abs(endpoint-software_endpoint)<TOLERANCE
            and abs(endpoint-unbounded)>TOLERANCE else 'Executable control bound' if abs(endpoint-target)>TOLERANCE else
            case.get('operating_limiting_factor') or 'Named scenario endpoint')
        comparison='; '.join(recovery.get('sequence',[])) or '; '.join(case['support'])
        choices.append({'column':field['column'],'field':field['field'],'case_id':case['id'],'priority':priority,
            'priority_label':PRIORITIES[priority],'mode':'discrete' if discrete else 'continuous',
            'workbook_mcm_d':current,'endpoint_mcm_d':endpoint,'maximum_change_mcm_d':endpoint-current,
            'assumption':case['assumption_replaced'],'support':case['support'],'counter_evidence':conditions,
            'interpolation_basis':case.get('interpolation_basis','Continuous optional net-field scenario between the workbook and this reference'),
            'calendar_days':case.get('trace',{}).get('calendar_days'),
            'ranking_key':list(key),'ranking_reason':PRIORITIES[priority]+'; '+comparison+
                ('; existing manual input retained once' if manual else ''),
            'unbounded_forecast_mcm_d':unbounded,'evidence_operating_limit':case.get('evidence_operating_limit'),
            'executable_endpoint_mcm_d':endpoint,'limiting_factor':limiting,
            'shared_restriction':case.get('constraints',{}).get('shared_capacity_checks') or None,
            'unresolved_shared_assets':case.get('constraints',{}).get('unknown_constraint_assets'),
            'evidence_months':evidence_months,'historical_evidence_range':g.get('historical_evidence_range'),
            'physical_limit':d.get('physical_limit'),'executable_control_range':bounds,
            'allocation_eligible':case.get('allocation_eligible',True),
            'headroom_verified':bool(case.get('constraints',{}).get('shared_capacity_checks')) and
                not bool(case.get('constraints',{}).get('unknown_constraint_assets'))})
    choices.sort(key=lambda c:c['ranking_key'])
    # Preserve each named endpoint and its explanation. A weaker outer
    # sensitivity must not silently enlarge the best-supported case.
    return sorted(choices,key=lambda c:c['ranking_key']),[] if choices else list(dict.fromkeys(unavailable)) or ['No supported field scenario in this direction']


def adjustment_ranges(field,record,option):
    """Target-independent scenarios, executable bounds and physical evidence.

    Missing endpoints stay None. The software interval is never promoted to an
    operating case. Conditional scenarios can remain editable but unallocated.
    """
    result={}
    decision=record['decision']; current=field['cached_mcm_d']
    independent=next((c for c in decision['cases'] if c['id']==decision.get('selected_case')),None)
    executable=bool(option and option.get('scenario_available') and not option.get('review_only'))
    bounds=(decision.get('executable_control_range') or {}) if executable else {}
    for name,direction in (('down',-1),('up',1)):
        choices,excluded=directional_cases(field,record,option,direction,False)
        outer=max(choices,key=lambda c:direction*c['maximum_change_mcm_d']) if choices else None
        evidence=independent if independent and production.numeric(current) and production.numeric(independent['forecast_mcm_d']) and direction*(independent['forecast_mcm_d']-current)>TOLERANCE else None
        bound_key='minimum' if direction<0 else 'maximum'
        result[name]={'scenario_endpoint_mcm_d':outer['endpoint_mcm_d'] if outer else None,
            'change_mcm_d':outer['maximum_change_mcm_d'] if outer else None,
            'unbounded_case_mcm_d':outer['unbounded_forecast_mcm_d'] if outer else None,
            'evidence_supported_endpoint_mcm_d':evidence['forecast_mcm_d'] if evidence else None,
            'independent_unbounded_case_mcm_d':evidence.get('unbounded_forecast_mcm_d',evidence['forecast_mcm_d']) if evidence else None,
            'scenario_editability_bound_mcm_d':bounds.get(bound_key+'_forecast_mcm_d'),
            'physical_deliverability_limit':(decision.get('physical_limit') or {}).get(bound_key+'_mcm_d'),
            'binding_reason':outer['limiting_factor'] if outer else None,
            'assumption':outer['assumption'] if outer else None,'options':choices,'excluded_reasons':excluded}
    result['executable_control_range']=bounds or None
    # An inspect-only field can still have useful named evidence on either
    # side. Do not turn that range into a fictitious spreadsheet control.
    analytical = [c for c in decision['cases'] if c['kind'] not in ('baseline','balancing-only')
        and (c.get('scenario_eligible', c.get('allocation_eligible', True)) or c.get('evidence_role')=='exploratory profile variability')
        and production.numeric(c.get('forecast_mcm_d'))]
    for name, direction in (('down', -1), ('up', 1)):
        cases = [c for c in analytical if production.numeric(current)
            and direction*(c['forecast_mcm_d']-current)>TOLERANCE]
        outer = max(cases, key=lambda c:direction*c['forecast_mcm_d']) if cases else None
        result[name]['investigative_endpoint_mcm_d'] = outer['forecast_mcm_d'] if outer else None
        result[name]['investigative_basis'] = outer['assumption_replaced'] if outer else None
        result[name]['execution'] = 'Conditional executable control' if executable else 'Inspect only; net field scope unresolved'
    return result


def coverage_reasons(field, record, option):
    """Nonexclusive exclusions: implementation gaps differ from operating evidence."""
    g=record['generated_evidence']; d=record['decision']; reasons=[]
    if not (option and option.get('scenario_available') and not option.get('review_only')):
        reasons.append('Net field accounting unavailable')
    if not (option and option.get('excel_mapping',{}).get('verified')):
        reasons.append('No optional mapped Excel input')
    if not g['construction']['reproduction']['verified']:
        reasons.append('Formula construction unresolved')
    coefficient=g.get('pipeline_coefficient')
    if not production.numeric(coefficient) or coefficient<=0:
        reasons.append('No positive national pipeline effect')
    if not field.get('independent_accounting',True) or any('scope' in r.lower() or 'licence' in r.lower() for r in g['scope_issues']):
        reasons.append('Shared control or licence/host scope unresolved')
    ranges=d.get('adjustment_ranges') or adjustment_ranges(field,record,option)
    if any(production.numeric(ranges.get(side,{}).get('investigative_endpoint_mcm_d')) for side in ('down','up')):
        reasons.append('Named investigative flexibility available')
    if production.numeric(d.get('suggested_change_mcm_d')) and abs(d['suggested_change_mcm_d'])<TOLERANCE:
        reasons.append('No independent forecast correction identified')
    if not any(ranges.get(side,{}).get('options') for side in ('down','up')):
        reasons.append('No supported executable operating case')
    return reasons


def rank(fields,records,options,target):
    direction=1 if production.numeric(target) and target>TOLERANCE else -1 if production.numeric(target) and target<-TOLERANCE else 0
    by_col={f['column']:f for f in fields}; candidates=[]; inventory=[]
    for record in records:
        col=record['column']
        choices,excluded=(directional_cases(by_col[col],record,options.get(col),direction) if production.numeric(target) else
            ([],['Field ranges are independent of the unavailable monthly target; optional balancing withheld']))
        candidates.extend(choices)
        maximum=max(choices,key=lambda c:direction*c['maximum_change_mcm_d'])['maximum_change_mcm_d'] if choices else None
        inventory.append({'column':col,'field':record['field'],'direction':direction,
            'independent_change_mcm_d':record['decision'].get('suggested_change_mcm_d'),
            'coverage_reasons':coverage_reasons(by_col[col],record,options.get(col)),
            'adjustment_ranges':record['decision'].get('adjustment_ranges') or adjustment_ranges(by_col[col],record,options.get(col)),
            'maximum_scenario_change_mcm_d':maximum,'rank':None,'priority':None,'excluded_reasons':excluded,
            'case_options':choices,'recommended_change_mcm_d':0.,'recommended_forecast_mcm_d':None})
    for case in candidates:
        fraction = 1. if case['mode']=='discrete' or case['priority'] <= 2 else .5
        case['suggested_change_mcm_d'] = case['maximum_change_mcm_d']*fraction
        case['suggested_forecast_mcm_d'] = case['workbook_mcm_d']+case['suggested_change_mcm_d']
        case['suggestion_reason'] = ('Full coherent named correction' if case['mode']=='discrete' else
            'Supported named operating scenario' if fraction==1. else
            'Modest halfway scenario inside this named directional alternative; optional allocation, not an independent correction. '+case['assumption'])
    # Keep all evidence endpoints in adjustment_ranges, but do not feed small
    # suggestions into allocation or round them into apparently material actions.
    candidates=[c for c in candidates if actionable(c['suggested_change_mcm_d'])]
    candidates.sort(key=lambda c:c['ranking_key'])
    for index,case in enumerate(candidates,1): case['rank']=index
    order=[]
    for case in candidates:
        if case['column'] not in order: order.append(case['column'])
    rows={r['column']:r for r in inventory}
    for index,col in enumerate(order,1):
        preferred=next(c for c in candidates if c['column']==col)
        rows[col].update(rank=preferred['rank'],priority=preferred['priority'],
            directional_suggested_change_mcm_d=preferred['suggested_change_mcm_d'],
            directional_suggestion_reason=preferred['suggestion_reason'])
    for row in inventory:
        row.setdefault('directional_suggested_change_mcm_d', None)
        if row['case_options'] and row['directional_suggested_change_mcm_d'] is None:
            row['excluded_reasons'].append('Automated suggestions below 0.05 mcm/d; ranges remain inspectable')
        row.setdefault('directional_suggestion_reason', '; '.join(row['excluded_reasons']))
    return candidates,inventory


def allocate(candidates,target,simulate,pinned=None,excluded=(),allow_retry=True):
    """Small deterministic greedy search, with bounded monotonic interpolation.

    simulate accepts {column:absolute forecast}, checks controls/shared limits,
    and returns the existing simulator's exact aggregate effect.
    """
    pinned=dict(pinned or {}); excluded=set(excluded); selected=dict(pinned)
    simulation=simulate(selected); trace=[]; allocations={}; used=set(pinned)
    direction=1 if target-simulation['gassco_change_mcm_d']>=0 else -1
    cache={}
    def trial(values):
        key=tuple(sorted(values.items()))
        if key not in cache:
            try: cache[key]=(simulate(values),None)
            except (ValueError,TypeError) as exc: cache[key]=(None,str(exc))
        return cache[key]
    for candidate in candidates:
        col=candidate['column']
        if col in pinned or col in excluded: continue
        if col in used and (candidate['mode']=='discrete' or allocations[col]['mode']=='discrete'): continue
        if col in used and candidate['case_id'] in {stage['case_id'] for stage in allocations[col].get('stages',[])}: continue
        remaining=direction*(target-simulation['gassco_change_mcm_d'])
        if remaining<=TOLERANCE: break
        baseline=candidate['workbook_mcm_d']; endpoint=candidate.get('suggested_forecast_mcm_d',candidate['endpoint_mcm_d'])
        if not actionable(endpoint-baseline): continue
        previous=selected.get(col,baseline)
        if direction*(endpoint-previous)<=TOLERANCE: continue
        end,error=trial({**selected,col:endpoint})
        before=simulation['gassco_change_mcm_d']
        if candidate['mode']=='discrete':
            if end is None or direction*(end['gassco_change_mcm_d']-target)>TOLERANCE:
                trace.append({'column':col,'case_id':candidate['case_id'],'disposition':'Full coherent correction does not fit or coexist', 'limitation':error})
                continue
            accepted=end; value=endpoint
        else:
            # Sample monotonic response before interpolating. The root search
            # retains verified feasible lower points when a shared limit binds.
            middle,mid_error=trial({**selected,col:(previous+endpoint)/2})
            if middle and direction*(middle['gassco_change_mcm_d']-before)<-TOLERANCE: continue
            if end and middle and direction*(end['gassco_change_mcm_d']-middle['gassco_change_mcm_d'])<-TOLERANCE: continue
            if end and direction*(end['gassco_change_mcm_d']-target)<=TOLERANCE:
                accepted=end; value=endpoint
            else:
                lo,hi=0.,1.; accepted=None; value=None
                low_effect=before
                high_effect=end['gassco_change_mcm_d'] if end else None
                for _ in range(48):
                    # Secant interpolation is exact on linear segments; every
                    # trial still passes the joint simulator. Unknown/shared
                    # boundaries use bisection rather than an assumed response.
                    fraction=(lo+(target-low_effect)/(high_effect-low_effect)*(hi-lo)
                        if high_effect is not None and abs(high_effect-low_effect)>TOLERANCE else (lo+hi)/2)
                    if not lo<fraction<hi: fraction=(lo+hi)/2
                    attempt=previous+(endpoint-previous)*fraction
                    result,problem=trial({**selected,col:attempt})
                    if result is None or direction*(result['gassco_change_mcm_d']-target)>0:
                        hi=fraction
                        high_effect=result['gassco_change_mcm_d'] if result else None
                    elif direction*(result['gassco_change_mcm_d']-before)>=-TOLERANCE:
                        lo=fraction; accepted=result; value=attempt
                        low_effect=result['gassco_change_mcm_d']
                    else: break
                    if result and abs(result['gassco_change_mcm_d']-target)<TOLERANCE/4:
                        accepted=result; value=attempt; break
                if accepted is None: continue
        effect=direction*(accepted['gassco_change_mcm_d']-before)
        if effect<=TOLERANCE: continue
        if not actionable(value-baseline):
            trace.append({'column':col,'case_id':candidate['case_id'],
                'disposition':'Residual-limited change below 0.05 mcm/d; not recommended'})
            continue
        selected[col]=value; used.add(col); simulation=accepted
        prior_allocation=allocations.get(col)
        at_endpoint=abs(value-candidate['endpoint_mcm_d'])<TOLERANCE
        at_suggestion=abs(value-endpoint)<TOLERANCE
        reason=('The full named scenario endpoint is selected.' if at_endpoint else
                'The modest proposed interior scenario is selected; the wider endpoint remains an alternative.' if at_suggestion else
                'Residual-limited amount inside the proposed interior scenario; the wider endpoint remains an alternative.')
        allocations[col]={**candidate,'forecast_mcm_d':value,'change_mcm_d':value-baseline,
            'full_month_change_volume_mcm':(value-baseline)*candidate['calendar_days'] if candidate.get('calendar_days') else None,
            'analytical_case_fraction':(value-baseline)/(candidate['unbounded_forecast_mcm_d']-baseline)
                if production.numeric(candidate.get('unbounded_forecast_mcm_d')) and abs(candidate['unbounded_forecast_mcm_d']-baseline)>TOLERANCE else None,
            'stages':(prior_allocation.get('stages',[]) if prior_allocation else [])+[{'case_id':candidate['case_id'],
                'from_mcm_d':previous,'to_mcm_d':value,'priority':candidate['priority'],
                'incremental_aggregate_change_mcm_d':accepted['gassco_change_mcm_d']-before}],
            'incremental_aggregate_change_mcm_d':accepted['gassco_change_mcm_d']-before+(prior_allocation['incremental_aggregate_change_mcm_d'] if prior_allocation else 0.),
            'allocation_reason':f"Up to {candidate['maximum_change_mcm_d']:+.6f} mcm/d is available under this scenario. Uses {value-baseline:+.6f} mcm/d "+
                ('as the full coherent correction. ' if candidate['mode']=='discrete' else 'within its continuous range. ')+reason,
            'recommendation_at_endpoint':at_endpoint}
    gap=target-simulation['gassco_change_mcm_d']
    # If a high-ranked case blocks joint coverage, try leaving it out.
    # At most four alternatives; no general optimisation framework.
    retries=[]
    if allow_retry and abs(gap)>TOLERANCE:
        alternatives=list(allocations.values())[:4]
        for item in alternatives:
            alternative=allocate(candidates,target,simulate,pinned,excluded|{item['column']},False)
            retries.append({'excluded':item['column'],'remaining_mcm_d':alternative['remaining_mcm_d']})
            if abs(alternative['remaining_mcm_d'])+TOLERANCE<abs(gap):
                alternative['combination_checks']=retries
                return alternative
    return {'target_mcm_d':target,'recommended_total_mcm_d':simulation['gassco_change_mcm_d'],
        'optional_balancing_total_mcm_d':sum(stage['incremental_aggregate_change_mcm_d']
            for a in allocations.values() for stage in a['stages'] if stage['priority']==4),
        'remaining_mcm_d':gap,'complete':abs(gap)<=TOLERANCE,'selected_forecasts':selected,
        'allocations':allocations,'simulation':simulation,'pinned_forecasts':pinned,'excluded_columns':sorted(excluded),
        'trace':trace,'combination_checks':retries,
        'minimum_actionable_change_mcm_d':MINIMUM_ACTIONABLE_CHANGE,
        'interpretation':'Scenario reconciliation; not proof of deliverability or forecast error elimination'}

"""Field maintenance comparisons from the existing immutable maintenance capture.

No ingestion or network requests here. Source refresh remains maintenance_loading's
bounded action. Capacity restrictions and modelled gas deductions are different.
"""
import calendar
from . import candidate_rules, production


def incremental_loss(field,as_of):
    """Use only explicitly reconciled field GAS losses, never capacity notices.

    This optional verified evidence is absent from current source captures. Keep
    the unsupported path visible rather than inventing field throughput/MTD.
    """
    item=field.get('verified_maintenance_reconciliation') or {}
    month=as_of[:7]; days=calendar.monthrange(int(month[:4]),int(month[5:7]))[1]
    if not (item.get('verified') and item.get('scope')=='licence-field gas' and item.get('column')==field['column']
            and item.get('unit')=='mcm/d' and item.get('month')==month and item.get('available_at','9999')[:10]<=as_of
            and item.get('evidence') and item.get('aggregate_overlap_resolved') is True): return None
    if item.get('included_in_aggregate_outlook'):
        return {'blocked':'Same loss is already included in the aggregate production-loss outlook'}
    revised=item.get('daily_revised_loss_mcm_d',{}); embedded=item.get('daily_embedded_loss_mcm_d',{})
    future=[month+f'-{d:02}' for d in range(int(as_of[8:10])+1,days+1)]
    if not future or not all(production.numeric(revised.get(d)) and production.numeric(embedded.get(d))
            and revised[d]>=0 and embedded[d]>=0 for d in future): return None
    volume=sum(revised[d]-embedded[d] for d in future)
    return {'loss_volume_mcm':volume,'full_month_change_mcm_d':-volume/days,'dates':future,
        'evidence':item['evidence'],'available_at':item['available_at'],
        'basis':'Remaining-day revised field gas loss minus embedded loss; elapsed losses stay in MTD'}


def compare(construction, events, as_of):
    deduction=construction.get('explicit_deduction')
    relevant=candidate_rules.current_constraints(events,as_of[:7],as_of)
    latest=(deduction or {}).get('latest_operational') or {}
    cutoff=latest.get('vintage_cutoff')
    timely=bool(cutoff and cutoff[:10]<=as_of)
    current=(deduction or {}).get('source_assumption_mcm_d')
    updated=latest.get('monthly_assumption_mcm_d') if timely else None
    return {'active_branch':construction.get('active_maintenance_branch'),
        'workbook_source_mcm_d':current,'effective_deduction_mcm_d':(deduction or {}).get('effective_deduction_mcm_d'),
        'latest_model_assumption_mcm_d':updated,'source_change_mcm_d':updated-current
            if production.numeric(updated) and production.numeric(current) else None,
        'source_sid':latest.get('sid'),'retrieved_at':latest.get('retrieved_at'),'vintage_cutoff':cutoff,
        'source_quality':'EA modelled maintenance assumption; not measured lost gas',
        'restrictions':relevant['matching_events'],'event_read_available':relevant.get('event_read_available',False),
        'coverage_warnings':relevant.get('coverage_warnings',[]),
        'replacement':None,'conditions':[],
        'overlap_policy':'No capacity add-back; elapsed losses stay in MTD; aggregate unplanned allowance is unchanged'}


def reconcile(book,row,field,construction,events,as_of):
    from .field_construction import reproduce
    result=compare(construction,events,as_of)
    result['verified_incremental_loss']=incremental_loss(field,as_of)
    deduction=construction.get('explicit_deduction') or {}
    change=result['source_change_mcm_d']
    if production.numeric(change) and abs(change)>1e-8:
        if result['active_branch']=='current source' and deduction.get('source_cell'):
            replacement=reproduce(book,row,field,{deduction['source_cell']:result['latest_model_assumption_mcm_d']})
            rate=replacement.get('recalculated_mcm_d')
            if production.numeric(rate):
                result['replacement']={'forecast_mcm_d':rate,'trace':replacement['trace'],
                    'assumption':'Replace the active EA maintenance source boundary; preserve additions, manual offsets and gross production',
                    'allocation_eligible':False}
                result['conditions'].append('Monthly revision needs elapsed/remaining attribution and aggregate-loss overlap reconciliation before allocation')
        else:
            result['conditions'].append('Latest current-source value does not replace an inactive historical fallback')
    if result['restrictions']:
        result['conditions'].append('Published restrictions need scope-matched throughput/headroom; unavailable capacity is not lost gas')
    if not result['event_read_available']:
        result['conditions'].append('Current field/facility event coverage is unavailable')
    return result

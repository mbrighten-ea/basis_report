"""Compact field judgement; calculations and provenance remain inspectable."""
import pandas as pd
import streamlit as st
from . import field_evidence, production, ui


def rate(value):
    return f'{value:.4f}' if production.numeric(value) else 'Not established'


def explanation_sections(field,record,month,analyst=None,allocation=None):
    """Human text from the same immutable evidence used by charts and exports."""
    d=record['decision']; g=record['generated_evidence']; r=g.get('recovery',{})
    current=field['cached_mcm_d']; central=d.get('suggested_forecast_mcm_d')
    label=pd.Timestamp(month).strftime('%B')
    source=g['source']; recent=sorted(source.get('history',[])[-2:]+source.get('estimated_history',[]),key=lambda p:p['month'])[-3:]
    observations=[]
    for p in recent:
        category='estimated from the workbook formula' if p in source.get('estimated_history',[]) and (
            'formula' in p.get('estimate_origin','').lower() or p.get('original_formula')) else (
            'estimated in the workbook' if p in source.get('estimated_history',[]) else 'reported')
        observations.append(pd.Timestamp(p['month']).strftime('%B')+' '+rate(p['mcm_d'])+' ('+category+')')
    workbook=f'{rate(current)} mcm/d in {label}. '
    if r.get('workbook_rebound'): workbook+='The workbook assumes recovery from the latest completed month. '
    elif g['operating']['operating_behaviour']=='persistent decline': workbook+='The workbook retains its field-specific decline and maintenance assumptions. '
    else: workbook+='The field-specific profile and existing manual changes are included. '
    workbook+='; '.join(observations)+(' mcm/d.' if observations else '')
    construction=g['construction']; deduction=construction.get('explicit_deduction')
    if deduction:
        workbook+=' The net rate already includes the effective maintenance deduction of '+rate(deduction['effective_deduction_mcm_d'])+' mcm/d.'
    elif construction.get('existing_manual_mcm_d'):
        workbook+=f" The existing {construction['existing_manual_mcm_d']:+.4f} mcm/d analyst input is included once."
    if production.numeric(central) and abs(central-current)>1e-8:
        selected=next(c for c in d['cases'] if c['id']==d['selected_case'])
        basis='An isolated dip in the workbook profile supports a conditional alternative' if selected['kind']=='profile repair' else 'Dated, scope-matched field evidence supports a conditional alternative'
        change=basis+f' of {rate(central)} mcm/d. '
        change+='The operating assumption remains conditional on the matched field gas scope.'
    elif production.numeric(central):
        change='Keeping the workbook is the best-supported field view. '
        if r.get('recovery_supported'):
            change+='The available operating update supports recovery; it does not establish an exact field gas rate.'
        elif r.get('workbook_rebound'):
            change+='A delayed restart or continuing restriction could lower output, but a lower field gas rate has not been established. '
            if r.get('latest_estimate_dependent'): change+='The completed-month formula estimate does not confirm continued weakness. '
            change+='A dated restart restriction or measured review-month field gas output would test that assumption.'
        else: change+='Recent production alone does not establish an error in this month’s profile or maintenance assumption.'
    else:
        change=('Reported field production is unavailable; completed estimates alone cannot establish an independent correction.' if not source.get('history') else
            'An independent correction is not established. Field scope or forecast reproduction needs resolution before a recommendation can be validated.')
    if r.get('named_interruption_timing') and not r.get('recovery_supported'):
        change+=' The local evidence identifies planned interruption timing; a scheduled end does not confirm restart.'
    restrictions=r.get('review_month_restrictions',[])
    if restrictions:
        event=restrictions[0]
        change+=' The cached '+str(event.get('asset','field'))+' restriction covers '+event['start']+' to '+event['end_inclusive']+'; capacity unavailability is not automatically a field gas loss.'
    else:
        hosts=list(dict.fromkeys(a for f in record.get('curated_context',[]) for a in f.get('shared_assets',[])))
        if hosts: change+=' '+', '.join(hosts)+' are shared infrastructure; their capacity does not establish this field’s gas loss.'
    ranges=d.get('adjustment_ranges',{})
    def endpoint(side):
        v=ranges.get(side,{}).get('change_mcm_d')
        return f'{v:+.4f} mcm/d' if production.numeric(v) else 'Not established'
    interval='Downside '+endpoint('down')+' | Upside '+endpoint('up')+'. '
    interval+='Conditional one-month alternatives; not a verified physical maximum. '
    comparable=g.get('comparable_range',{})
    if comparable.get('available') and comparable.get('normal_variability_comparable'):
        interval+=f"Profile variability uses {comparable['count']} comparable reported months. Screened P20/P80 cases are optional alternatives; wider P10/P90 diagnostics remain in Technical details. "
    elif comparable.get('operating_limitation'):
        interval+='Recovery or seasonal changes require named operating alternatives; the percentile diagnostic stays exploratory. '
    interval+='Independent change: '+(f'{central-current:+.4f} mcm/d.' if production.numeric(central) else 'Not established.')
    independent_allocation=bool(allocation and allocation.get('role')=='independent forecast correction')
    suggested=allocation['change_mcm_d'] if allocation and not independent_allocation else 0.
    selection='Your adjustment '+(f'{analyst-current:+.4f} | Your forecast {rate(analyst)} mcm/d. Included.'
        if production.numeric(analyst) else 'Not applied. Not included; remembered edits remain drafts.')
    selection+=f' Suggested balancing adjustment {suggested:+.4f} mcm/d.'
    if independent_allocation:selection+=' The recommendation uses the full independent conditional correction.'
    return {'Workbook forecast':workbook,'Why might it change?':change,
        'Reasonable adjustment range':interval,'Your selection':selection}



def recommendation_points(field,record,row,allocation=None,compact=False):
    """Summarise the existing field decision without changing recommendations."""
    decision=record['decision']; evidence=record['generated_evidence']
    current=field['cached_mcm_d']; suggested=decision.get('suggested_forecast_mcm_d')
    selected=next((case for case in decision['cases'] if case['id']==decision['selected_case']),{})
    recovery=evidence.get('recovery',{})
    number=ui.analytical_number
    points=[]
    if production.numeric(suggested) and production.numeric(current) and abs(suggested-current)>1e-8:
        basis=('An isolated workbook-profile dip supports a conditional repair.' if selected.get('kind')=='profile repair'
            else 'Dated, scope-matched evidence supports a conditional alternative.')
        points.append('**Field view:** '+('' if compact else number(suggested)+' mcm/d ('+number(suggested-current,True)+'). ')+basis)
    elif production.numeric(suggested):
        points.append('**Field view:** retain the workbook forecast'+('' if compact else ' of '+number(current)+' mcm/d')+'. '+
            ('An operating update supports recovery, without establishing an exact gas rate.' if recovery.get('recovery_supported') else
             'A lower rate after the assumed restart is not established.' if recovery.get('workbook_rebound') else
             'Recent output alone does not establish a profile or maintenance error.'))
    else:
        points.append('**Field view:** an independent correction is not established; field scope or forecast reproduction remains unresolved.'
            if evidence['source'].get('history') else '**Field view:** reported field production is unavailable; workbook estimates alone cannot establish a correction.')
    if allocation:
        role='Independent correction' if allocation.get('role')=='independent forecast correction' else 'Optional balancing assumption'
        heading='Recommendation' if allocation.get('role')=='independent forecast correction' else 'Optional allocation'
        points.append('**'+heading+':** '+('' if compact else number(allocation['change_mcm_d'],True)+' mcm/d. ')+role+'. '+
            ('The coherent correction is indivisible.' if allocation.get('role')=='independent forecast correction' else
             'A bounded partial change is permitted; this is not an independent field forecast.'))
    else:
        reasons=row.get('excluded_reasons',[])
        points.append('**Recommendation:** not included. '+('; '.join(reasons) if reasons else
            'No material compatible change is selected for the national target.'))
    observations=[]
    source=evidence['source']
    for key,label in (('history','reported'),('estimated_history','workbook estimate / last forecast; not reported')):
        history=sorted(source.get(key,[]),key=lambda p:p['month'])
        if history:
            point=history[-1]
            origin=point.get('observation_source')
            observations.append(pd.Timestamp(point['month']).strftime('%b %Y')+' '+number(point['mcm_d'])+' mcm/d ('+
                label+('; '+origin if origin else '')+')')
    if observations:
        points.append('**History:** '+'; '.join(observations)+'.'+
            (' Estimates do not independently confirm interruption or recovery.' if source.get('estimated_history') else ''))
        if source.get('actuals_source_status') and 'unavailable' in source['actuals_source_status']:
            points[-1]+=' '+source['actuals_source_status']+'.'
    ranges=decision.get('adjustment_ranges',{})
    inspect_only=not ranges.get('executable_control_range')
    endpoint='investigative_endpoint_mcm_d' if inspect_only else 'change_mcm_d'
    down=ranges.get('down',{}).get(endpoint); up=ranges.get('up',{}).get(endpoint)
    if inspect_only and any(production.numeric(v) for v in (down,up)):
        points.append('**Inspect-only range:** '+number(down)+' to '+number(up)+' mcm/d. National field accounting is unresolved; these are not executable changes.')
    elif not inspect_only:
        points.append('**Conditional changes:** down '+number(down,True)+' / up '+number(up,True)+
            ' mcm/d. One-month alternatives; not verified physical limits.')
    else:
        points.append('**Range:** no supported executable adjustment range is established.')
    uncertainties=[]
    if recovery.get('named_interruption_timing') and not recovery.get('recovery_supported'):
        uncertainties.append('A scheduled interruption end does not confirm restart.')
    restrictions=recovery.get('review_month_restrictions',[])
    if restrictions:
        event=restrictions[0]
        uncertainties.append(str(event.get('asset','Field'))+' restriction: '+event['start']+' to '+event['end_inclusive']+'. Capacity unavailable is not gas lost.')
    uncertainties.extend(selected.get('counter_evidence',[])[:2])
    physical=decision.get('physical_limit') or {}
    if not production.numeric(physical.get('maximum_mcm_d')) and not any('headroom' in text.lower() for text in uncertainties):
        uncertainties.append('Technical capacity and shared-facility headroom are unverified.')
    if uncertainties:
        points.append('**Limits:** '+' '.join(text.rstrip('. ')+'.' for text in dict.fromkeys(uncertainties)))
    return points


def history(field,record,bundle,analyst=None,package=None):
    allocated=(package or {}).get('allocations',{}).get(field['column'])
    suggested=(package or {}).get('selected_forecasts',{}).get(field['column'])
    ui.plot(field_evidence.monthly_chart(field,bundle['reporting_month'],record,analyst,package_value=suggested,
            package_role='Suggested scenario · independent correction' if allocated and allocated.get('role')=='independent forecast correction' else 'Suggested scenario · optional balancing'),
        'Reported actuals, workbook estimates, workbook forecast and one-month suggested and selected scenarios; later forecasts remain the workbook values')


def recommendations(field,record,package=None):
    """Keep the decision, evidence and limits beside the field editor."""
    allocated=(package or {}).get('allocations',{}).get(field['column'])
    row=next((r for r in (package or {}).get('inventory',[]) if r['column']==field['column']),{})
    st.markdown('**Recommendation evidence**')
    # Bounds are already available in the alternative selector's help. Keep the
    # complete range qualifications and exploratory cases in technical details.
    points=recommendation_points(field,record,row,allocated,compact=True)
    st.markdown('\n'.join('- '+point for point in points
        if not point.startswith(('**Conditional changes:**','**Inspect-only range:**','**Range:**'))))


def technical_details(field,record,bundle,analyst=None,package=None):
    allocated=(package or {}).get('allocations',{}).get(field['column'])
    row=next((r for r in (package or {}).get('inventory',[]) if r['column']==field['column']),{})
    evidence = st.expander('Evidence & technical details', on_change='rerun', key='field_evidence')
    if not evidence.open:
        return
    with evidence:
        st.markdown('\n'.join('- '+point for point in recommendation_points(field,record,row,allocated)))
        directional=row.get('directional_suggested_change_mcm_d')
        if production.numeric(directional):
            st.caption('Exploratory directional change: '+ui.analytical_number(directional,True)+' mcm/d'+
                (' · not in the recommended package' if not allocated else ''),help=row.get('directional_suggestion_reason',''))
        ui.plot(field_evidence.supporting_chart(record),'Recent operating comparisons; historical net output is not physical capacity')
        ranges=record['decision'].get('adjustment_ranges',{})
        ui.table([{'Direction':side.title(),'Change (mcm/d)':ranges.get(side,{}).get('change_mcm_d'),
            'Assumption':ranges.get(side,{}).get('assumption'),'Limit':ranges.get(side,{}).get('binding_reason')}
            for side in ('down','up')],significant_figures=True)
        for fact in record['curated_context']:
            st.caption(fact['published_at']+' — '+fact['text']+' [Source]('+fact['source']+')')
        st.json({'record':record,'allocation':allocated,'recommendation':row,
            'explanation':explanation_sections(field,record,bundle['reporting_month'],analyst,allocated),
            'selection_policy':'Suitability precedes size. Coherent corrections remain indivisible; optional operating scenarios can use a bounded partial change.'},expanded=False)


def details(field,record,bundle,analyst=None,package=None):
    """Retain the existing combined helper for callers outside the Fields layout."""
    recommendations(field,record,package)
    technical_details(field,record,bundle,analyst,package)

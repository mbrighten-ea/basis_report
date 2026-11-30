"""Small shared presentation helpers and the Settings dialog."""
from datetime import date, datetime, timedelta
from copy import deepcopy
import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from . import forecast, history, maintenance_forecast, policy, ui_session, reporting, performance, observation_quality, known_maintenance
from .production import numeric
from .workbooks import ROOT

DESTINATIONS = {'DK_PL': 'Denmark / Poland', 'UK': 'UK', 'FR_BE': 'France / Belgium', 'NL_DE': 'Netherlands / Germany'}
RED, NAVY, BLUE = '#AC0B3D', '#0A1728', '#3D82DB'
SLATE, GREEN, PURPLE = '#50729F', '#7AA64E', '#A255B3'
FORECAST_BASELINE, ADJUSTED = BLUE, RED
CONTRIBUTION_POSITIVE, CONTRIBUTION_NEGATIVE = GREEN, '#E17D8E'
MAINTENANCE_DEFAULTS = policy.MAINTENANCE_CONTROLS
KNOWN_MAINTENANCE_LABEL = 'Known maintenance and outages'
FUTURE_UNKNOWN_LABEL = 'Future unknown outages'
FIELD_SCENARIO_LABEL = 'Workbook with selected fields'
MAINTENANCE_OUTLOOK_LABEL = 'Maintenance-implied outlook'
RESIDUAL_LABEL = 'Outlook gap after field changes'
WATERFALL_DISPLAY_LABELS = (
    'Current MTD minus workbook forecast', KNOWN_MAINTENANCE_LABEL,
    FUTURE_UNKNOWN_LABEL, 'Outlook minus workbook forecast',
    'Selected field adjustments', RESIDUAL_LABEL)
MAINTENANCE_UNITS = {
    'daily_unavailability':'mcm/d unavailable capacity for each source date; not gas loss',
    'realised_exposure_mcm':'mcm unavailable-capacity exposure integrated over elapsed production dates',
    'announced_future_exposure_mcm':'mcm unavailable-capacity exposure integrated over remaining production dates',
    'further_net_exposure_mcm':'mcm signed future capacity revisions; new-unplanned risk is not added again',
    'new_unplanned_envelope_exposure_mcm':'mcm additional new-event capacity envelope; separate non-additive risk target',
    'remaining_days_mean_loss_mcm_d':'mcm/d net incremental gas loss averaged over remaining production dates',
    'total_lost_volume_mcm':'mcm total net incremental gas loss over remaining production dates; negative means recovery',
    'full_month_production_effect_mcm_d':'mcm/d effect averaged over all calendar days in the reporting month; negative means loss',
    'maintenance_total_loss_override_mcm_d':'mcm/d over remaining days; replaces automatic maintenance gas-loss assumptions',
    'maintenance_loss_share_pct':'percent assumed production impact on the selected new-unplanned capacity envelope; not automatically a calibrated physical factor',
    'additional_loss_mcm_d':'mcm/d other incremental operating loss over remaining days; separate from maintenance',
    'scheduled_loss_mcm_d':'mcm/d incremental scheduled production loss over remaining days, not unavailable capacity'}


def analytical_number(value, signed=False):
    """Round only the displayed text; model values and editable inputs stay exact."""
    if not numeric(value):
        return 'Unavailable'
    return format(value, '+.3g' if signed else '.3g')


def review_metadata(bundle):
    """Keep observation and workbook dates together; source detail stays in Settings."""
    d=bundle['production']['diagnostics']
    source=bundle['sources']['production']
    snapshot=source.get('workbook_last_saved_at')
    forecast_date=date.fromisoformat(snapshot[:10]).strftime('%d %b') if snapshot else 'unknown'
    month=date.fromisoformat(bundle['reporting_month']+'-01').strftime('%B %Y')
    cutoff=date.fromisoformat(d['data_as_of']).strftime('%d %b')
    origin='Shooju' if bundle.get('actuals_snapshot') else 'workbook Tracking'
    return f'{month} · Actuals through {cutoff} ({origin}) · Workbook saved {forecast_date}'+maintenance_vintage(bundle)


def maintenance_vintage(bundle):
    """Short notice-capture vintage; a retained capture after a failure is flagged."""
    source=(bundle.get('maintenance_workflow') or {}).get('source_context') or {}
    retrieved=source.get('maintenance_retrieved_at')
    if not bundle.get('maintenance_workflow'):
        return ''
    if not retrieved:
        return ' · Maintenance notices unavailable'
    stamp=datetime.fromisoformat(retrieved).strftime('%d %b %H:%M UTC')
    return ' · Maintenance notices '+stamp+(' (retained; refresh failed)' if source.get('maintenance_fallback') else '')


def production_period_note(bundle):
    """Describe the existing reported-date policy, without filtering observations."""
    d=bundle['production']['diagnostics']
    boundary=date.fromisoformat(d['data_as_of'])
    period=(f"Forecast {(boundary+timedelta(days=1)).strftime('%d %b')}–{boundary.replace(day=d['days_in_month']).strftime('%d %b')} "
        f"({d['remaining_days']} remaining days)." if d['remaining_days'] else 'Completed month; no remaining forecast days.')
    quality=observation_quality.summary(bundle)
    qualification='Latest day is provisional and remains included.' if quality['status']=='Provisional' else ''
    return f"MTD includes reported values through {boundary.strftime('%d %b')}. {period} {qualification}".strip()


def maintenance_case_summary(cases):
    case=cases['unknown_unplanned']
    value=case['full_month_change_mcm_d']
    return (f'{FUTURE_UNKNOWN_LABEL}: {value:+.2f} mcm/d full-month gas effect' if value is not None
        else f'{FUTURE_UNKNOWN_LABEL}: gas effect not determined')


def maintenance_case_metrics(bridge):
    """Embedded recovery, unembedded changes and future risk use distinct bases."""
    for text in maintenance_status(bridge):
        st.caption(text)


def maintenance_status(bridge):
    if bridge.get('review_method')=='workbook-reference-maintenance-workflow-1':
        value=bridge['planned_maintenance_effect_mcm_d']
        return [(KNOWN_MAINTENANCE_LABEL+': '+analytical_number(value,True)+' mcm/d full-month change relative to current MTD conditions.'),
            'Workbook deductions and the legacy known adjustment are not added again. Rich-group conversion is conditional; routes are separate risks.']
    if bridge.get('review_method') == 'monthly-forecast-review-1':
        return [f"{KNOWN_MAINTENANCE_LABEL}: {bridge['planned_maintenance_effect_mcm_d']:+.3f} mcm/d monthly effect relative to current MTD conditions.",
            'Unquantified known-event effects are excluded risks, not verified zero.' if bridge.get('excluded_known_risks') else
            'Known production effects are net of overlapping restrictions.']
    cases=bridge.get('maintenance_cases') or known_maintenance.maintenance_cases(bridge)
    known=cases['known_events']
    calendar=bridge.get('calendar_comparison')
    lines=[]
    if calendar:
        release=calendar['embedded_known_release_remaining_mcm_d']
        lines.append(f'Recovery already in Excel: {release:+.2f} mcm/d remaining-day rate versus elapsed days; partly mapped and conditional on the workbook path. No extra monthly gain.')
    selection=bridge.get('known_maintenance_selection')
    # Calendar reconciliation records the selected assumption on the outlook.
    selection=selection or bridge.get('recommendation_context',{}).get('known_maintenance_selection')
    value=bridge.get('known_incremental_production_change_mcm_d')
    context=bridge.get('recommendation_context',{})
    if context.get('extra_known_assumption_selected') or selection or value is not None and abs(value)>1e-10:
        lines.append(f'Extra adjustment selected: {value or 0.:+.2f} mcm/d full-month effect. Unmatched physical impact remains not determined.')
    else:
        lines.append('Extra known effect not in Excel: Not determined. Site throughput and dated routing are not fully reconciled.')
    if cases['combined_override']:
        lines.append(f"Combined maintenance override: {cases['unallocated_full_month_change_mcm_d']:+.2f} mcm/d full-month effect; known/unknown split not established.")
    return lines


def maintenance_decision_metrics(bundle, estimate, bridge, compact=False):
    schedule=estimate['monthly_reconciliation']['announced_remaining_mean_mcm_d']
    risk=estimate['new_unplanned']['central_remaining_mcm_d']
    effect=bridge['maintenance_cases']['unknown_unplanned']['full_month_change_mcm_d']
    if forecast_draft(bundle).get('maintenance_prior_sensitivity'):
        effect=None
    with st.container(horizontal=True,gap='small'):
        for label,value,signed,help_text in zip(
            (('Known capacity','Extra capacity','Gas effect') if compact else
             ('Known remaining capacity','Additional future capacity','Additional gas effect (month)')),
            (schedule,risk,effect),(False,False,True),
            ('Known schedule, remaining-day average capacity; not production lost.',
             'Not-yet-announced risk, remaining-day average capacity; timing unknown.',
             'Full-month production-average effect under the selected assumption; 50% is provisional, not calibrated.')):
            with st.container(width=120 if compact else 250):
                text=(f'{value:+.2f}' if signed else f'{value:.2f}') if value is not None else 'Not determined'
                st.metric(label,text if value is not None else '—',help=help_text)
                if value is None:
                    st.caption('Unavailable')
    effect=bridge.get('maintenance_production_assumption',{})
    share=effect.get('assumed_effective_loss_share_pct')
    assumption=f'; provisional {share:g}% gas-loss share' if share is not None else '; selected conditional gas-loss assumption'
    combined=f'Combined capacity {schedule+risk:.2f} mcm/d. ' if numeric(schedule) and numeric(risk) else ''
    st.caption(combined+'Gas effect: full-month mcm/d'+assumption+'.')
    if not compact:
        maintenance_case_metrics(bridge)


def maintenance_reconciliation_text(rates):
    """Format the engine's one lost-volume calculation with both denominators."""
    volume=rates['total_lost_volume_mcm']
    label='gas recovery' if volume<0 else 'incremental gas loss'
    return (f"{rates['remaining_days']} remaining days · {abs(volume):.2f} mcm total estimated {label} · "
        f"{rates['full_month_production_effect_mcm_d']:+.2f} mcm/d full-month average effect ({rates['calendar_days']} days)")


@st.cache_data(show_spinner=False, max_entries=32)
def maintenance_assessment(registration, month, as_of, run_id, method, scope, _evidence, _diagnostics):
    return maintenance_forecast.assessment(_evidence, _diagnostics, method, scope)


def assessed_maintenance(bundle, method='Rolling validation choice', scope='Rolling validation choice'):
    if bundle.get('maintenance_workflow'):
        return maintenance_forecast.workflow_assessment(bundle['maintenance'],bundle['production']['diagnostics'],method,scope)
    if not bundle.get('run_id'):
        return maintenance_forecast.assessment(bundle['maintenance'],bundle['production']['diagnostics'],method,scope)
    from .production_actuals import identity
    evidence_id=bundle['run_id']+':'+identity(bundle['maintenance'].get('forecast_history'))
    return maintenance_assessment(bundle['registration_id'],bundle['reporting_month'],bundle['requested_as_of'],
        evidence_id,method,scope,bundle['maintenance'],bundle['production']['diagnostics'])


def context():
    state, bundle, books = st.session_state['_review_context']
    if bundle is None:
        st.caption('Place both Norwegian model workbooks in excel_files and reload to begin.')
        st.stop()
    return state, bundle, books


def draft(bundle):
    from . import review_methods
    scope = bundle['registration_id'] + ':' + bundle['reporting_month'] + ':' + bundle['requested_as_of']+':'+review_methods.scope(bundle)
    drafts=st.session_state.setdefault('scenario_drafts', {})
    if scope not in drafts:
        prefix=bundle['registration_id']+':'+bundle['reporting_month']+':'+bundle['requested_as_of']+':'
        old=next((v for k,v in reversed(list(drafts.items())) if k.startswith(prefix) and v.get('field_choices')
                  and (k.startswith(prefix+review_methods.selected(bundle)+':')
                       or all('input_semantics' not in c for c in v['field_choices'].values()))),None)
        if old:
            # Identical immutable registration/month: these absolute drafts use
            # the same original baseline. Revalidate before applying any effect.
            drafts[scope]=deepcopy(old)
            drafts[scope].pop('simulation',None)
            drafts[scope].pop('recommended_package',None)
            drafts[scope].update(active_fields={},pending_changes=[],restore_notice='Field choices retained for the same workbook; recalculated against current evidence')
    return drafts.setdefault(scope, {
        'flows': dict(bundle['flows']['baseline']['controls']), 'fields': {}, 'field': None,
        'provisional': False, 'supply': bundle['flows']['baseline']['total_supply']})


def forecast_draft(bundle):
    """Keep dated forecast assumptions separate from enduring field controls."""
    # Field-method selection must not reset an analyst's maintenance conversion.
    dated = draft(bundle).setdefault('forecast_by_as_of', {})
    if bundle['requested_as_of'] not in dated:
        d = bundle['production']['diagnostics']
        estimate = assessed_maintenance(bundle)
        saved = bundle['maintenance'].get('selected_scenario',{})
        inputs = saved.get('operating_assumptions',bundle['production'].get('operating_assumptions',
            bundle['production']['conditional_forecast']['inputs']['assumptions']))
        standard = forecast.standard_maintenance(bundle['maintenance'],d,estimate['new_unplanned'],operating_assumptions=inputs)
        dated[bundle['requested_as_of']] = {**deepcopy(standard['controls']), 'forecast_inputs':deepcopy(inputs),
            'maintenance_standard':standard,'maintenance_mode':'standard','maintenance_run_id':bundle.get('run_id')}
        if saved.get('selection_mode')=='override' and saved.get('as_of')==bundle['requested_as_of']:
            dated[bundle['requested_as_of']].update(deepcopy(saved['controls']),maintenance_mode='override')
    outlook=dated[bundle['requested_as_of']]
    # Old saved controls are evidence of the former method, not active settings.
    for obsolete in ('operating_deviation_persistence','known_recovery_fraction'):
        outlook.pop(obsolete,None)
    if 'maintenance_standard' in outlook:
        saved_controls=outlook['maintenance_standard']['controls']
        outlook['maintenance_standard']['controls']={k:v for k,v in saved_controls.items() if k in MAINTENANCE_DEFAULTS}
    if outlook.get('maintenance_run_id')!=bundle.get('run_id'):
        if outlook.get('maintenance_mode')=='standard':
            d=bundle['production']['diagnostics']
            estimate=assessed_maintenance(bundle)
            standard=forecast.standard_maintenance(bundle['maintenance'],d,estimate['new_unplanned'],
                operating_assumptions=outlook['forecast_inputs'])
            outlook.update(deepcopy(standard['controls']),maintenance_standard=standard)
            for key in list(st.session_state):
                if key.startswith(('persist_','recovery_','_loss_','_scheduled_loss_','_maintenance_method_','_maintenance_scope_','_maintenance_share_','_impact_')):
                    del st.session_state[key]
        outlook['maintenance_run_id']=bundle.get('run_id')
    return outlook


def maintenance_selection(bundle):
    controls = forecast_draft(bundle)
    standard = controls['maintenance_standard']
    return {'selection_mode':controls.get('maintenance_mode','override'), 'standard':deepcopy(standard),
        'analyst_overrides':{k:deepcopy(controls.get(k,v)) for k,v in MAINTENANCE_DEFAULTS.items()
            if controls.get(k,v)!=standard['controls'].get(k)},
        'active_method':controls.get('maintenance_impact_method')}


def maintenance_label(bundle):
    if bundle.get('maintenance_workflow'):
        return 'Workbook-reference physical known losses; conditional entry/group mappings. Future unknown outages: existing loss conversion, exact horizon or labelled daily-exposure fallback.'
    controls=forecast_draft(bundle)
    selection=maintenance_selection(bundle)
    if selection['selection_mode']=='standard':
        origin=selection['standard']['provenance']['origin']
        if origin=='provisional heuristic':
            return f"Standard · heuristic {controls['maintenance_loss_share_pct']:g}% · not calibrated or an approved EA forecast"
        return 'Standard · '+origin
    if controls.get('maintenance_total_loss_override_mcm_d') is not None:
        return f"Analyst override · {controls['maintenance_total_loss_override_mcm_d']:.2f} mcm/d remaining-period gas loss"
    label='Analyst-defined override · '+str(controls.get('maintenance_impact_method') or 'No loss selected')
    if controls.get('maintenance_impact_method')=='Effective loss share' and controls.get('maintenance_loss_share_pct') is not None:
        label+=f" {controls['maintenance_loss_share_pct']:g}%"
    return label+' · '+controls.get('maintenance_capacity_case','Central').lower()


@performance.timed('production.outlook')
def production_outlook(bundle):
    outlook = forecast_draft(bundle)
    if bundle.get('maintenance_workflow'):
        from .maintenance_waterfall import workflow_review
        result=workflow_review(bundle['maintenance_workflow'],bundle['production']['diagnostics'],
            bundle['production']['daily_comparison'],bundle['maintenance'],
            field_revision_mcm_d=draft(bundle).get('simulation',{}).get('gassco_change_mcm_d',0.),
            controls=outlook if outlook.get('maintenance_mode')=='override' else None)
        result['maintenance_selection']=maintenance_selection(bundle)
        return result
    capacity = maintenance_outlook(bundle)['new_unplanned']
    effective = outlook
    unavailable = (bool(bundle.get('actuals_snapshot')) and bundle['production']['diagnostics']['remaining_days']
        and not capacity['supported'] and outlook.get('maintenance_impact_method') in ('Effective loss share','Capacity headroom'))
    if unavailable:
        # Keep the analyst's controls intact. An advanced cutoff may lack saved
        # capacity exposure; its selected conversion cannot be calculated yet.
        effective = {**outlook,'maintenance_impact_method':'No loss selected'}
    result = forecast.monthly_review(bundle['production']['diagnostics'],bundle['production']['daily_comparison'],
        outlook['forecast_inputs'],capacity,effective,
        draft(bundle).get('simulation',{}).get('gassco_change_mcm_d',0.),site_impact=bundle['maintenance'].get('site_impact'),
        workbook_calendar=bundle['maintenance'].get('workbook_calendar'))
    result['maintenance_selection'] = maintenance_selection(bundle)
    if unavailable:
        result['maintenance_selection']['unavailable_capacity_conversion'] = {
            'selected_method':outlook['maintenance_impact_method'],
            'status':'Not calculated: no saved capacity evidence for this actuals horizon; controls retained'}
    result['waterfall_steps'] = forecast.monthly_review_steps(result)
    return result


@performance.timed('maintenance.assessment')
def maintenance_outlook(bundle):
    controls = forecast_draft(bundle)
    return assessed_maintenance(bundle,
        controls.get('maintenance_method','Rolling validation choice'), controls.get('maintenance_scope','Rolling validation choice'))


def maintenance_effect(bundle):
    return production_outlook(bundle)['maintenance_production_assumption']


def maintenance_controls(bundle):
    outlook = forecast_draft(bundle)
    d = bundle['production']['diagnostics']
    outlook.setdefault('additional_loss_mcm_d',0.)
    outlook.setdefault('scheduled_loss_mcm_d',0.)
    if not d['remaining_days']:
        outlook['additional_loss_mcm_d'] = outlook['scheduled_loss_mcm_d'] = 0.
        outlook['maintenance_loss_share_pct'] = None
        outlook['maintenance_impact_method'] = 'No loss selected'
        outlook['maintenance_headroom'] = outlook['maintenance_direct_loss_mcm_d'] = None
        outlook['maintenance_total_loss_override_mcm_d'] = None
        outlook['known_maintenance_change'] = None
    scope = bundle['registration_id'] + bundle['reporting_month'] + bundle['requested_as_of']
    return outlook, d, scope


def maintenance_snapshot(bundle):
    controls = forecast_draft(bundle)
    estimate = maintenance_outlook(bundle)
    reconciliation = production_outlook(bundle)
    return {'controls':deepcopy({k:controls.get(k,default) for k,default in MAINTENANCE_DEFAULTS.items()}),
        **maintenance_selection(bundle),'operating_assumptions':deepcopy(controls['forecast_inputs']),
        'as_of':bundle['requested_as_of'], 'forecast':{k:{a:b for a,b in v.items() if a not in ('samples','backtest')}
        for k,v in estimate.items() if k in ('net_revisions','new_unplanned')},
        'actuals_rollforward':deepcopy(controls.get('actuals_rollforward', [])),
        'production_outlook':reconciliation['scenario_outlook'],
        'central_month_end_mcm_d':reconciliation['central_outlook']['expected_month_end_mcm_d'],
        'production_loss_assumption':maintenance_effect(bundle),
        'production_rates':reconciliation['maintenance_impact_summary'],
        'maintenance_cases':reconciliation['maintenance_cases'],
        'calendar_comparison':reconciliation.get('calendar_comparison'),
        'workbook_calendar':reconciliation.get('workbook_calendar'),
        'unknown_maintenance_sensitivity':reconciliation.get('unknown_maintenance_sensitivity'),
        'unit_conventions':dict(MAINTENANCE_UNITS),
        'production_period_policy':production_period_note(bundle),
        'recommendation_context':reconciliation['recommendation_context'],
        'known_maintenance_schedule':reconciliation['known_maintenance_schedule'],
        'known_maintenance_sensitivity':reconciliation['known_maintenance_sensitivity']}


def known_maintenance_control(bundle, disclosure=True):
    """Opt-in gas assumption; capacity diagnostics never supply the rate."""
    controls, d, scope = maintenance_controls(bundle)
    bridge = production_outlook(bundle)
    diagnostic = bundle['maintenance'].get('site_impact',{}).get('schedule_diagnostic',{})
    calendar = bundle['maintenance'].get('workbook_calendar')
    with st.expander('Incremental known maintenance assumptions') if disclosure else st.container():
        before, after = diagnostic.get('observed_unavailable_capacity_mcm_d'), diagnostic.get('remaining_unavailable_capacity_mcm_d')
        if numeric(before) and numeric(after):
            st.caption(f'Unavailable capacity: {before:.2f} mcm/d over observed dates; {after:.2f} over remaining dates. This is a timing diagnostic, not a gas-production conversion.')
        st.caption('Select a net known-maintenance change relative to current MTD conditions; exclude overlapping known and unknown losses. Capacity is not gas loss.')
        selected = controls.get('known_maintenance_change') or {}
        if d['remaining_days']:
            first = date.fromisoformat(d['data_as_of'])+timedelta(days=1)
            last = first.replace(day=d['days_in_month'])
            with st.form('known_events_'+scope):
                a,b,c = st.columns(3)
                preset=st.selectbox('Known-event scenario',['Dated net gas change','No quantified change from MTD conditions'])
                event_identity=st.text_input('Event identity / scope',value=selected.get('event_identity',''))
                rate = a.number_input('Net gas change (mcm/d)', value=float(selected.get('change_mcm_d',0.)),step=.5,
                    help='Positive recovery; negative additional known loss. Applied only to selected remaining dates. This is not unavailable capacity.')
                start = b.date_input('From',value=date.fromisoformat(selected.get('start',first.isoformat())),min_value=first,max_value=last)
                end = c.date_input('Through',value=date.fromisoformat(selected.get('end',last.isoformat())),min_value=first,max_value=last)
                basis = st.text_input('Production evidence / assumption basis',value=selected.get('basis',''))
                reconciled = st.checkbox('Conditional analyst assumption: change is relative to MTD conditions and excludes overlapping known/unknown losses',value=bool(selected))
                apply = st.form_submit_button('Apply known-event assumption')
            if apply:
                if preset=='No quantified change from MTD conditions':
                    rate=0.
                    basis=basis or 'Conditional analyst assumption: no net known-maintenance change from MTD conditions'
                candidate = {'baseline':'observed_mtd','baseline_reconciled':reconciled,'overlap_reconciled':reconciled,
                    'basis':basis,'change_mcm_d':rate,'start':start.isoformat(),'end':end.isoformat(),
                    'event_identity':event_identity,'status':'Conditional analyst assumption; not an approved EA forecast'}
                trial = {**controls,'known_maintenance_change':candidate}
                try:
                    forecast.monthly_review(d,bundle['production']['daily_comparison'],controls['forecast_inputs'],
                        maintenance_outlook(bundle)['new_unplanned'],trial,site_impact=bundle['maintenance'].get('site_impact'),
                        workbook_calendar=bundle['maintenance'].get('workbook_calendar'))
                except (ValueError,TypeError) as exc:
                    st.error(str(exc))
                else:
                    controls.update(known_maintenance_change=candidate,maintenance_mode='override')
                    st.session_state.pop('prepared_bundle',None)
                    st.rerun()
            if selected and st.button('Clear known-event assumption'):
                controls['known_maintenance_change']=None
                st.session_state.pop('prepared_bundle',None)
                st.rerun()
        sensitivity=bridge['known_maintenance_sensitivity']
        if sensitivity['range_established']:
            table([{'Assumption':r['label'],'Month-end mcm/d':r['expected_month_end_mcm_d'],
                'Gap to workbook mcm/d':r['gap_mcm_d']} for r in sensitivity['cases']])
            st.caption(sensitivity['basis'])
            if calendar:
                st.caption('Forecast additional maintenance: explicit capacity-to-gas sensitivity')
                table(bridge.get('unknown_maintenance_sensitivity',[]))
        else:
            st.caption('Recovery amount / range: not established. The unchanged-continuation case applies no quantified relief; it does not assert zero recovery.')


def use_maintenance_draft(bundle, proposal, validate_only=False):
    expected = {r:s['sha256'] for r,s in bundle['sources'].items()}
    snapshot = proposal.get('maintenance_scenario') or {}
    if (proposal.get('registration_id') != bundle['registration_id'] or proposal.get('reporting_month') != bundle['reporting_month'] or
            proposal.get('source_hashes') != expected or snapshot.get('as_of') != bundle['requested_as_of']):
        raise ValueError('Maintenance draft belongs to a different workbook, period or as-of date')
    controls = deepcopy(snapshot['controls'])
    for obsolete in ('operating_deviation_persistence','known_recovery_fraction'):
        controls.pop(obsolete,None)
    if not {'maintenance_method','maintenance_scope','additional_loss_mcm_d','scheduled_loss_mcm_d'} <= set(controls) or set(controls)-set(MAINTENANCE_DEFAULTS):
        raise ValueError('Unsupported maintenance draft controls')
    controls = {**MAINTENANCE_DEFAULTS,**controls}  # Previously saved drafts remain valid.
    outlook = forecast_draft(bundle)
    estimate = maintenance_forecast.assessment(bundle['maintenance'],bundle['production']['diagnostics'],controls['maintenance_method'],controls['maintenance_scope'])
    inputs=deepcopy(snapshot.get('operating_assumptions',outlook['forecast_inputs']))
    forecast.monthly_review(bundle['production']['diagnostics'],bundle['production']['daily_comparison'],
        inputs,estimate['new_unplanned'],controls,site_impact=bundle['maintenance'].get('site_impact'),workbook_calendar=bundle['maintenance'].get('workbook_calendar'))
    if validate_only:
        return
    outlook.update(controls)
    outlook['forecast_inputs']=inputs
    outlook['maintenance_mode']=snapshot.get('selection_mode','override')
    if snapshot.get('standard'):
        outlook['maintenance_standard']=deepcopy(snapshot['standard'])
    for key in list(st.session_state):
        if key.startswith(('persist_','recovery_','_loss_','_scheduled_loss_','_maintenance_method_','_maintenance_scope_','_maintenance_share_','_use_maintenance_share_','_impact_')):
            del st.session_state[key]
    st.session_state.pop('prepared_bundle',None)


def remember(model, name, widget):
    model[name] = st.session_state[widget]
    if name in MAINTENANCE_DEFAULTS:
        model['maintenance_mode']='override'
    st.session_state.pop('prepared_bundle', None)


def reset_maintenance_standard(bundle):
    outlook=forecast_draft(bundle)
    estimate=maintenance_forecast.assessment(bundle['maintenance'],bundle['production']['diagnostics'])
    standard=forecast.standard_maintenance(bundle['maintenance'],bundle['production']['diagnostics'],estimate['new_unplanned'],
        operating_assumptions=outlook['forecast_inputs'])
    outlook.update(deepcopy(standard['controls']),maintenance_standard=standard,maintenance_mode='standard')
    outlook.pop('maintenance_override_error',None)
    for key in list(st.session_state):
        if key.startswith(('persist_','recovery_','_loss_','_scheduled_loss_','_maintenance_method_','_maintenance_scope_','_maintenance_share_','_impact_')):
            del st.session_state[key]
    st.session_state.pop('prepared_bundle',None)


def maintenance_override_changed(bundle,key):
    outlook=forecast_draft(bundle)
    value=st.session_state[key]
    if value is None:
        reset_maintenance_standard(bundle)
        return
    trial={**outlook,'maintenance_total_loss_override_mcm_d':value}
    try:
        forecast.monthly_review(bundle['production']['diagnostics'],bundle['production']['daily_comparison'],
            outlook['forecast_inputs'],maintenance_outlook(bundle)['new_unplanned'],trial,site_impact=bundle['maintenance'].get('site_impact'),workbook_calendar=bundle['maintenance'].get('workbook_calendar'))
    except (ValueError,TypeError) as exc:
        outlook['maintenance_override_error']=str(exc)
        st.session_state[key]=outlook.get('maintenance_total_loss_override_mcm_d')
        return
    outlook.update(maintenance_total_loss_override_mcm_d=value,maintenance_mode='override')
    outlook.pop('maintenance_override_error',None)
    st.session_state.pop('prepared_bundle',None)


def maintenance_impact_control(bundle, disclosure=True):
    """One daily gas-loss override; detailed legacy methods stay on Maintenance."""
    outlook,d,scope=maintenance_controls(bundle)
    capacity=maintenance_outlook(bundle)['new_unplanned']
    standard=forecast.standard_maintenance(bundle['maintenance'],d,capacity,operating_assumptions=outlook['forecast_inputs'])
    automatic=forecast.monthly_review(d,bundle['production']['daily_comparison'],outlook['forecast_inputs'],
        capacity,standard['controls'],site_impact=bundle['maintenance'].get('site_impact'),workbook_calendar=bundle['maintenance'].get('workbook_calendar'))
    with st.expander('Adjust maintenance impact',expanded=st.session_state.get('open_maintenance_adjustments',False)) if disclosure else st.container():
        st.caption(maintenance_case_summary(automatic['maintenance_cases']))
        st.caption(standard['provenance']['reason'])
        key='_impact_total_'+scope
        if key not in st.session_state:
            st.session_state[key]=outlook.get('maintenance_total_loss_override_mcm_d')
        st.number_input('Expected production loss (mcm/d over remaining days)',value=None,key=key,min_value=0.,step=.1,format='%.2f',
            placeholder='Use automatic estimate',disabled=not d['remaining_days'],on_change=maintenance_override_changed,args=(bundle,key),
            help='Remaining-days average rate, not a lost volume or full-month adjustment. Rate × remaining days = lost mcm; divide that volume by calendar-month days for the full-month mcm/d effect. Replaces automatic known/unplanned deductions; other operating changes remain separate.')
        if outlook.get('maintenance_override_error'):
            st.error(outlook['maintenance_override_error'])
        st.button('Reset to automatic',on_click=reset_maintenance_standard,args=(bundle,))


def number(label, model, name, key, **kwargs):
    # Separate durable draft values from widget keys that Streamlit removes on page changes.
    if key not in st.session_state:
        st.session_state[key] = float(model[name])
    return st.number_input(label, key=key, format='%.2f', on_change=remember,
                           args=(model, name, key), **kwargs)


def impact_method_changed(outlook,key):
    outlook['maintenance_impact_method'] = st.session_state[key]
    outlook['maintenance_mode']='override'
    if outlook['maintenance_impact_method'] == 'Capacity headroom':
        outlook['scheduled_loss_mcm_d'] = 0.  # The headroom screen replaces this input.
        for widget in list(st.session_state):
            if widget.startswith('_scheduled_loss_'):
                del st.session_state[widget]
    st.session_state.pop('prepared_bundle',None)


def optional_number(label,model,name,key,**kwargs):
    if key not in st.session_state:
        st.session_state[key] = model.get(name)
    return st.number_input(label,value=None,key=key,format='%.2f',on_change=remember,args=(model,name,key),**kwargs)


def headroom_editor(bundle,outlook,scope):
    current = outlook.get('maintenance_headroom') or {}
    with st.expander('Asset headroom inputs',expanded=not bool(current)):
        st.caption('Use one effective asset / shared bottleneck. Current sources do not pair effective capacity with recent asset throughput; inputs below are analyst-provided. Allow for alternative routing in the capacity definition.')
        with st.form('_impact_headroom_form_'+scope):
            asset = st.text_input('Asset / shared bottleneck',value=current.get('asset',''))
            values = {}
            columns = st.columns(2)
            for i,(key,label) in enumerate((('effective_capacity_mcm_d','Effective capacity (mcm/d)'),
                ('normal_throughput_mcm_d','Normal operating throughput (mcm/d)'),
                ('baseline_unavailability_mcm_d','Restrictions already in MTD baseline (mcm/d)'),
                ('future_known_unavailability_mcm_d','Known remaining restrictions (mcm/d)'),
                ('exposure_share_pct','Unplanned envelope assigned to this asset (%)'))):
                values[key] = columns[i%2].number_input(label,value=current.get(key),min_value=0.,
                    max_value=100. if key=='exposure_share_pct' else None,format='%.2f')
            basis = st.text_input('Input basis / operating and routing assumptions',value=current.get('basis',''))
            if st.form_submit_button('Use headroom inputs'):
                proposed = {'asset':asset,'basis':basis,**values}
                try:
                    forecast.maintenance_production_assumption(maintenance_outlook(bundle)['new_unplanned'],
                        method='Capacity headroom',headroom=proposed,
                        capacity_case=outlook.get('maintenance_capacity_case','Central'))
                    outlook['maintenance_headroom'] = proposed
                    outlook['maintenance_mode']='override'
                    st.session_state.pop('prepared_bundle',None)
                    st.rerun()
                except (ValueError,TypeError) as exc:
                    st.error(str(exc))


def maintenance_loss_control(bundle,detailed=False):
    """Practical approximate impact with an explicit no-selection state."""
    outlook,d,scope = maintenance_controls(bundle)
    supported = maintenance_outlook(bundle)['new_unplanned']['supported'] and bool(d['remaining_days'])
    key = '_impact_method_' + scope
    if key not in st.session_state:
        st.session_state[key] = outlook.get('maintenance_impact_method') or ('Effective loss share' if outlook.get('maintenance_loss_share_pct') is not None else 'No loss selected')
    method = st.selectbox('Forecast additional maintenance: gas-impact method',
        ['No loss selected','Effective loss share','Capacity headroom','Direct production loss'],key=key,
        disabled=not d['remaining_days'],on_change=impact_method_changed,args=(outlook,key))
    if method in ('Effective loss share','Capacity headroom'):
        if not supported:
            st.caption('No comparable capacity history. Use a direct loss estimate; no October estimate is reused for this horizon.')
            return
        casekey = '_impact_case_'+scope
        if casekey not in st.session_state:
            st.session_state[casekey] = outlook.get('maintenance_capacity_case','Central')
        st.selectbox('Forecast additional maintenance case',['Lower','Central','Higher'],key=casekey,
            on_change=remember,args=(outlook,'maintenance_capacity_case',casekey),
            help='Central uses the selected historical estimator; lower/higher use empirical 10th/90th percentiles. Higher replaces central exposure, not a second deduction.')
        if method == 'Effective loss share':
            optional_number('Assumed effective loss share (%)',outlook,'maintenance_loss_share_pct','_maintenance_share_'+scope,
                min_value=0.,max_value=100.,step=10.)
        elif detailed:
            headroom_editor(bundle,outlook,scope)
        elif outlook.get('maintenance_headroom') is None:
            st.caption('Enter comparable asset capacity and throughput on Maintenance, or select a direct production loss here.')
    elif method == 'Direct production loss':
        optional_number('Forecast additional maintenance gas loss (mcm/d)',outlook,'maintenance_direct_loss_mcm_d','_impact_direct_'+scope,
            min_value=0.,step=.5,help='Your approximate remaining-days gas loss, not unavailable capacity. Exclude scheduled losses and outages already in the baseline.')
    try:
        effect = maintenance_effect(bundle)
    except ValueError as exc:
        st.error(str(exc))
        return
    rate = effect['assumed_production_loss_remaining_mcm_d']
    st.caption(f'Forecast additional maintenance: {rate:.2f} mcm/d over remaining days; {rate*d["remaining_days"]:.2f} mcm total; {rate*d["remaining_days"]/d["days_in_month"]:.2f} mcm/d full-month average loss. Approximation, not a verified conversion.'
        if rate is not None else 'No additional unknown unplanned loss selected; this does not establish zero risk.')
    if effect['prudential_increment_mcm_d']:
        st.caption(f"Central loss {effect['central_production_loss_remaining_mcm_d']:.2f} + higher-case increment {effect['prudential_increment_mcm_d']:.2f} mcm/d remaining. The central exposure is not deducted twice.")
    if effect['headroom_screening']:
        screen = effect['headroom_screening']
        st.caption(f"{effect['headroom_inputs']['asset']}: known headroom {screen['operating_headroom_mcm_d']:.2f}; incremental unplanned loss {rate:.2f} mcm/d. Scheduled change {effect['scheduled_change_remaining_mcm_d']:+.2f}.")
        st.caption(effect['headroom_timing_basis'])
        if screen['over_capacity_exposure']:
            st.caption('Check overlapping restrictions: assigned exposure exceeds effective capacity. Available capacity is capped at zero in this screen.')


def table(rows, height=None, significant_figures=False, **kwargs):
    frame = rows if isinstance(rows, pd.DataFrame) else pd.DataFrame(rows)
    columns = {c: st.column_config.NumberColumn(format='%d' if c == 'Rank' else '%.3g' if significant_figures else '%.2f') for c in frame.select_dtypes(include='number').columns}
    return st.dataframe(frame.style.set_properties(**{'background-color':'#ffffff','color':NAVY}), hide_index=True, width='stretch', height=height or 'auto',
                        row_height=28, column_config=columns, **kwargs)


def chart_style(fig, height=360, unit='mcm/d'):
    fig.update_layout(height=height, margin=dict(l=12, r=18, t=16, b=68), template='plotly_white',
        yaxis_title=unit, hovermode='x unified', hoverlabel=dict(bgcolor='white', font_color=NAVY),
        legend=dict(orientation='h', y=-.12, x=0, yanchor='top', font=dict(size=12), tracegroupgap=4),
        font=dict(color=NAVY, size=12), xaxis=dict(type='date', tickformat='%d %b', nticks=6,
            showgrid=False, automargin=True), plot_bgcolor='white', paper_bgcolor='white')
    fig.update_yaxes(gridcolor='#e4eaf0', zerolinecolor='#cbd5df', automargin=True)
    return fig


def outlook_chart_style(fig, unit='mcm/d'):
    """Align the paired plots while allowing their legends to wrap below."""
    chart_style(fig,340,unit)
    fig.update_layout(margin=dict(l=56,r=16,t=16,b=76),
        legend=dict(y=-.15,font=dict(size=12)))
    return fig


@performance.timed('chart.render')
def plot(fig, alt):
    return st.plotly_chart(fig, width='stretch', alt=alt, theme=None, config={'displaylogo': False,
        'modeBarButtonsToRemove': ['zoom2d', 'pan2d', 'select2d', 'lasso2d', 'zoomIn2d', 'zoomOut2d', 'autoScale2d'],
        'scrollZoom': False})


def line_chart(rows, x, series, height=260):
    frame = pd.DataFrame(rows)
    fig = go.Figure()
    if not frame.empty and x in frame:
        frame[x] = pd.to_datetime(frame[x], errors='coerce')
        frame = frame.dropna(subset=[x]).sort_values(x)
        for column, label, color in series:
            if column in frame:
                values = pd.to_numeric(frame[column], errors='coerce')
                if values.notna().any():
                    fig.add_trace(go.Scatter(x=frame[x], y=values, name=label,
                        mode='lines+markers', line=dict(color=color, width=2.6),
                        marker=dict(size=5), connectgaps=False,
                        hovertemplate='%{x|%d %b %Y}: %{y:.2f} mcm/d<extra></extra>'))
    return chart_style(fig, height)


def as_of_boundary(fig, as_of, last_date):
    boundary = pd.Timestamp(as_of).to_pydatetime() + timedelta(days=1)
    end = pd.Timestamp(last_date).to_pydatetime() + timedelta(days=1)
    if boundary < end:
        fig.add_vrect(x0=boundary, x1=end, fillcolor='rgba(172,11,61,.035)', line_width=0, layer='below')
    fig.add_vline(x=boundary, line_color=NAVY, line_width=1.2, line_dash='dot')
    fig.add_annotation(x=boundary, y=1.02, yref='paper', text='As of ' + pd.Timestamp(as_of).strftime('%d %b'),
        showarrow=False, xanchor='left', xshift=4, font=dict(color=NAVY, size=11))


def production_history(daily, month, as_of):
    """One observation per calendar day, with gaps, using the KPI's valid-day mean."""
    observations = {}
    for row in daily:
        day = row['date']
        if not month+'-01' <= day <= as_of:
            continue
        if day in observations:
            raise ValueError('Duplicate daily observation dates')
        observations[day] = row['actual_mcm_d']
    rows, values = [], []
    for timestamp in pd.date_range(month+'-01', as_of):
        day = timestamp.date().isoformat()
        value = observations.get(day)
        valid = numeric(value)
        if valid:
            values.append(value)
        # The source KPI uses sum(valid observations) / count. Match its summation
        # exactly, including Python's compensated float summation, over at most 31 days.
        volume, count = sum(values), len(values)
        rows.append({'date':day, 'actual_mcm_d':value if valid else None,
            'mtd_average_mcm_d':volume/count if valid else None,
            'confirmed_volume_mcm':volume, 'confirmed_days':count})
    return rows


def production_required_rate(expectation, workbook_rate):
    """Original workbook accounting target, independent of all scenario assumptions."""
    remaining = len(expectation['inputs']['remaining_dates'])
    confirmed = expectation.get('confirmed_volume_mcm')
    return (workbook_rate*expectation['inputs']['calendar_days']-confirmed)/remaining if remaining and confirmed is not None else None


def forecast_overlays(workbook_rate, expectation, package=None, simulation=None):
    """Same unrounded joint totals for chart and exported scenario workspace."""
    gap = expectation.get('difference_from_workbook_mcm_d')
    if not numeric(gap):
        return []
    rows = []
    if package and package.get('independent_forecasts'):
        change = package['independent_total_mcm_d']
        rows.append({'label':'Recommended forecast', 'forecast_mcm_d':workbook_rate+change,
            'change_mcm_d':change, 'remaining_gap_mcm_d':gap-change, 'color':GREEN, 'dash':'dot'})
    if simulation and simulation.get('field_assumptions'):
        change = simulation['gassco_change_mcm_d']
        matching = next((r for r in rows if abs(r['change_mcm_d']-change)<1e-8), None)
        if matching:
            matching.update(label='Recommended / Your forecast', color=NAVY, dash='dashdot')
        else:
            rows.append({'label':'Your forecast', 'forecast_mcm_d':workbook_rate+change,
                'change_mcm_d':change, 'remaining_gap_mcm_d':gap-change, 'color':NAVY, 'dash':'dashdot'})
    return rows


def production_chart(daily, expectation, workbook_rate, independent_outlook=None, show_scenario=False, recommended_package=None, simulation=None, workbook_calendar=None, *, show_maintenance_outlook=False):
    """Reported actuals, monthly Excel reference and the rate required to hold it."""
    dates=expectation['inputs']['remaining_dates']
    daily=expectation['inputs']['daily_actuals']
    if not daily and not dates:
        raise ValueError('Production chart requires dated observations or remaining dates')
    month=(daily[0]['date'] if daily else dates[0])[:7]
    last=month+f"-{expectation['inputs']['calendar_days']:02}"
    as_of=(date.fromisoformat(dates[0])-timedelta(days=1)).isoformat() if dates else last
    rows=production_history(daily,month,as_of)
    x=pd.to_datetime([r['date'] for r in rows])
    fig=go.Figure()
    fig.add_trace(go.Scatter(x=x,y=[r['actual_mcm_d'] for r in rows],name='Daily production',
        mode='lines' if sum(numeric(row['actual_mcm_d']) for row in rows)>1 else 'markers',
        line=dict(color=NAVY,width=2.5),marker=dict(size=5),connectgaps=False,
        hovertemplate='%{x|%d %b}: %{y:.3~g} mcm/d<br>Observed daily production<extra></extra>'))
    fig.add_trace(go.Scatter(x=x,y=[r['mtd_average_mcm_d'] for r in rows],name='MTD average',
        mode='lines',line=dict(color=BLUE,width=2.5),connectgaps=False,
        customdata=[[r['confirmed_volume_mcm'],r['confirmed_days']] for r in rows],
        hovertemplate='%{x|%d %b}: %{y:.3~g} mcm/d realised MTD average<br>%{customdata[0]:.3~g} mcm over %{customdata[1]:.0f} reported days<extra></extra>'))
    coincident = simulation is not None and simulation['gassco_change_mcm_d'] == 0
    month_span = pd.to_datetime([month+'-01',last])
    fig.add_trace(go.Scatter(x=month_span,y=[workbook_rate]*2,name='Workbook forecast',
        mode='lines',line=dict(color=FORECAST_BASELINE,width=1.8,dash='dash'),
        hovertemplate='Workbook forecast: %{y:.2f} mcm/d full-month average<extra></extra>'))
    implied = expectation.get('expected_month_end_mcm_d') if show_maintenance_outlook else None
    if numeric(implied):
        fig.add_trace(go.Scatter(x=month_span,y=[implied]*2,name=MAINTENANCE_OUTLOOK_LABEL,
            mode='lines',line=dict(color=GREEN,width=2.5,dash='dot'),
            hovertemplate=MAINTENANCE_OUTLOOK_LABEL+': %{y:.2f} mcm/d full-month average<extra></extra>'))
    required=production_required_rate(expectation,workbook_rate)
    fig.add_trace(go.Scatter(x=pd.to_datetime(dates),y=[required]*len(dates),
        name='Required remaining rate',mode='lines',line=dict(color=NAVY,width=1.8,dash='dot'),
        hovertemplate='%{x|%d %b}: %{y:.3~g} mcm/d over remaining days to achieve original Excel monthly forecast<br>Requirement, not a prediction<extra></extra>'))
    adjusted = None
    if simulation is not None:
        adjusted = workbook_rate + simulation['gassco_change_mcm_d']
    if simulation is not None and not coincident:
        fig.add_trace(go.Scatter(x=month_span,y=[adjusted]*2,
            name=FIELD_SCENARIO_LABEL,mode='lines',line=dict(color=ADJUSTED,width=2.5,dash='dashdot'),
            hovertemplate=FIELD_SCENARIO_LABEL+': %{y:.2f} mcm/d full-month average<extra></extra>'))
    outlook_chart_style(fig)
    as_of_boundary(fig,as_of,last)
    fig.update_layout(meta={'required_remaining_rate_mcm_d':required,'adjusted_forecast_mcm_d':adjusted,
        'conditional_outlook_mcm_d':implied,
        'basis':'Full-month references; required rate covers remaining days only; no daily Excel expectations'})
    fig.update_xaxes(range=[pd.Timestamp(month+'-01'),pd.Timestamp(last)+timedelta(days=1)])
    visible=[value for trace in fig.data for value in trace.y if numeric(value)]
    fig.update_yaxes(rangemode='normal',tickformat='.3~g',dtick=max(1,round((max(visible)-min(visible))/5)) if visible else 1)
    return fig


def maintenance_chart(evidence, diagnostics, historical_context=True):
    daily = evidence['daily_unavailability']
    as_of = diagnostics['data_as_of']
    rows = [{'date': r['date'], 'reported': r['unavailability_mcm_d'] if r['date'] <= as_of else None,
             'scheduled': r['unavailability_mcm_d'] if r['date'] > as_of else None} for r in daily]
    fig = line_chart(rows, 'date', [('reported', 'Reported to date', NAVY), ('scheduled', 'Known schedule', RED)], height=360)
    for trace in fig.data:
        trace.line.shape = 'hv'
        trace.hovertemplate='%{x|%d %b}: %{y:.2f} mcm/d unavailable capacity<extra>'+trace.name+'</extra>'
        if trace.name == 'Known schedule':
            trace.line.dash = 'dash'
    revisions = evidence['historical_additions']
    remaining = [r for r in daily if r['date'] > as_of]
    schedule = evidence.get('remaining_scheduled_mean_mcm_d')
    matching_horizon=evidence.get('effective_as_of',as_of)==as_of
    if historical_context and matching_horizon and revisions.get('summary_supported') and remaining and schedule is not None:
        # The archive supports a remaining-MEAN comparison, not pointwise daily bounds.
        factor = diagnostics['days_in_month'] / len(remaining)
        low, high = [max(0, schedule + revisions[k] * factor) for k in ('p10', 'p90')]
        x = pd.to_datetime([remaining[0]['date'], remaining[-1]['date']])
        fig.add_trace(go.Scatter(x=x, y=[low] * 2, mode='lines', line=dict(width=0), showlegend=False, hoverinfo='skip'))
        fig.add_trace(go.Scatter(x=x, y=[high] * 2, mode='lines', line=dict(width=0), fill='tonexty',
            fillcolor='rgba(61,130,219,.12)', name='Historical mean range',
            hovertemplate='Historical mean comparison: %{y:.2f} mcm/d<extra></extra>'))
    event_data = evidence['events'].get('data') or {}
    if historical_context and event_data.get('metadata_vintage_verified') is True:
        by_day = {r['date']: r['unavailability_mcm_d'] for r in daily}
        for kind, color, symbol in [('planned', BLUE, 'circle-open'), ('unplanned', RED, 'x')]:
            events = [e for e in event_data.get('events', []) if e['classification'] == kind and by_day.get(e['start']) is not None]
            if events:
                fig.add_trace(go.Scatter(x=pd.to_datetime([e['start'] for e in events]), y=[by_day[e['start']] for e in events],
                    mode='markers', marker=dict(color=color, symbol=symbol, size=9), name=('Planned' if kind=='planned' else 'Announced unplanned') + ' event starts',
                    text=[e['asset'] for e in events], hovertemplate='%{text}: %{x|%d %b}<extra></extra>'))
    if daily:
        as_of_boundary(fig, as_of, daily[-1]['date'])
        fig.update_xaxes(range=[pd.Timestamp(daily[0]['date']).to_pydatetime(), pd.Timestamp(daily[-1]['date']).to_pydatetime() + timedelta(days=1)])
    fig.update_yaxes(rangemode='tozero', title='Unavailable capacity · mcm/d')
    if not any(r['unavailability_mcm_d'] is not None for r in daily):
        fig.add_annotation(x=.5, y=.5, xref='paper', yref='paper', text='Daily schedule unavailable', showarrow=False)
    return fig


def workflow_maintenance_chart(bundle, bridge):
    """Show the reconciled daily profile with a remaining-period allowance."""
    workflow=bundle['maintenance_workflow']
    account=workflow['accounting']
    complete=account['complete_known_adjustment']
    profile=account['daily_loss_mcm_d']
    if not account['selected_nodes'] and not complete:
        profile=dict.fromkeys(profile)
    fig=go.Figure()
    coverage='Estimated daily production loss' if complete else 'Quantified restrictions only'
    fig.add_scatter(x=list(profile),y=list(profile.values()),name=KNOWN_MAINTENANCE_LABEL,
        mode='lines',fill='tozeroy',fillcolor='rgba(61,130,219,0.22)',
        line=dict(color=BLUE,shape='hv',width=1.7),connectgaps=False,
        hovertemplate='%{x}<br>'+KNOWN_MAINTENANCE_LABEL+': %{y:.3~g} mcm/d<extra>'+coverage+'</extra>')
    cutoff=bundle['production']['diagnostics']['data_as_of']
    remaining=[d for d in profile if d>cutoff]
    loss=bridge.get('maintenance_production_assumption',{}).get('assumed_production_loss_remaining_mcm_d')
    allowance_label='Future unknown outage allowance'
    allowance_line=dict(color='#737D89',dash='dash',width=1.7,shape='hv')
    if remaining and numeric(loss):
        lower=[profile[day] for day in remaining]
        upper=[value+loss if numeric(value) else None for value in lower]
        fig.add_scatter(x=remaining,y=lower,mode='lines',line=allowance_line,
            legendgroup='future_unknown',name=allowance_label,showlegend=False,hoverinfo='skip')
        fig.add_scatter(x=remaining,y=upper,mode='lines',fill='tonexty',fillcolor='rgba(115,125,137,0.22)',
            legendgroup='future_unknown',name=allowance_label,line=allowance_line,
            customdata=[loss]*len(remaining),
            hovertemplate='%{x}<br>'+allowance_label+': %{customdata:.3~g} mcm/d<br>'
            'Shown losses plus allowance: %{y:.3~g} mcm/d<extra>Statistical period average</extra>')
    elif remaining:
        fig.add_scatter(x=[None],y=[None],mode='lines',name=allowance_label,line=allowance_line)
        fig.add_annotation(x=0,y=1,xref='paper',yref='paper',xanchor='left',showarrow=False,
            text=allowance_label+': unavailable',font=dict(size=12,color=NAVY))
    fig.add_vline(x=cutoff,line_dash='dot',line_color=NAVY)
    outlook_chart_style(fig,unit='Production loss (mcm/d)')
    fig.update_layout(hovermode='x unified',
        meta={'known_profile_mcm_d':profile,'actuals_cutoff':cutoff,
              'unknown_remaining_loss_mcm_d':loss,'known_complete':account['complete_known_adjustment']})
    fig.update_yaxes(rangemode='tozero')
    return fig


def maintenance_outlook_chart(bundle, estimate):
    """Add expected future capacity to the known schedule, never to gas losses."""
    d=bundle['production']['diagnostics']
    month=d['data_as_of'][:7]
    dates=[month+f'-{day:02}' for day in range(1,d['days_in_month']+1)]
    capacity={r['date']:r.get('unavailability_mcm_d')
        for r in bundle['maintenance'].get('daily_unavailability',[])}
    risk=estimate['new_unplanned']
    extra=risk.get('central_remaining_mcm_d') if risk.get('supported') else None
    combined={day:capacity[day]+extra for day in dates if day>d['data_as_of']
        and numeric(capacity.get(day)) and numeric(extra)}
    fig=go.Figure()
    for name,values,color,dash in (
            ('Known unavailable capacity',capacity,NAVY,'solid'),
            ('Known + unplanned capacity',combined,BLUE,'dash')):
        fig.add_trace(go.Scatter(x=pd.to_datetime(dates),y=[values.get(day) for day in dates],
            name=name,mode='lines',connectgaps=False,line=dict(color=color,width=2.2,dash=dash,shape='hv'),
            hovertemplate='%{x|%d %b}: %{y:.3~g} mcm/d unavailable capacity<extra>%{fullData.name}</extra>'))
    if not any(numeric(v) for v in capacity.values()):
        fig.add_annotation(x=.02,y=.95,xref='paper',yref='paper',showarrow=False,xanchor='left',
            text='Known capacity schedule unavailable')
    elif d['remaining_days'] and not numeric(extra):
        fig.add_annotation(x=.02,y=.95,xref='paper',yref='paper',showarrow=False,xanchor='left',
            text='Additional unplanned capacity unavailable')
    outlook_chart_style(fig,unit='Unavailable capacity, mcm/d')
    fig.update_yaxes(rangemode='tozero',tickformat='.3~g')
    fig.update_xaxes(range=[pd.Timestamp(dates[0]),pd.Timestamp(dates[-1])+timedelta(days=1)])
    as_of_boundary(fig,d['data_as_of'],dates[-1])
    return fig


def maintenance_history_chart(bundle, estimate):
    """Completed archive outcomes only, at a comparable remaining-month horizon."""
    d = bundle['production']['diagnostics']
    samples = [s for s in bundle['maintenance'].get('forecast_history',{}).get('samples',[])
        if s.get('complete') and s.get('outcome_cutoff','') < d['data_as_of']+'T23:59:59'
        and s.get('remaining_days') == d['remaining_days'] and numeric(s.get('new_unplanned_remaining_mcm_d'))]
    fig = go.Figure()
    months = sorted({int(s['month'][5:7]) for s in samples} | {int(d['data_as_of'][5:7])})
    for month in months:
        group = [s for s in samples if int(s['month'][5:7]) == month]
        if group:
            fig.add_trace(go.Box(x=[month]*len(group),y=[s['new_unplanned_remaining_mcm_d'] for s in group],
                name='Historical outcomes',legendgroup='history',showlegend=month==months[0],
                marker=dict(color=BLUE,size=7),line=dict(color=BLUE,width=2),fillcolor='rgba(61,130,219,.10)',
                boxpoints='all',jitter=.22,pointpos=0,
                customdata=[[s['month'],s['review_date']] for s in group],
                hovertemplate='%{customdata[0]} · review %{customdata[1]}<br>%{y:.2f} mcm/d remaining mean<extra>Observed new-event capacity envelope</extra>'))
    risk = estimate['new_unplanned']
    if risk['supported']:
        low,high = risk['observed_range_remaining_mcm_d']
        central = risk['central_remaining_mcm_d']
        fig.add_trace(go.Scatter(x=[int(d['data_as_of'][5:7])],y=[central],mode='markers',
            marker=dict(color=RED,size=13,symbol='diamond'),name='Selected forecast',
            error_y=dict(type='data',symmetric=False,array=[max(0,high-central)],arrayminus=[max(0,central-low)],color=RED),
            hovertemplate='Selected forecast: %{y:.2f} mcm/d remaining mean<extra>Whisker: observed sample range, not confidence interval</extra>'))
    chart_style(fig,360,unit='New unplanned capacity, mcm/d')
    fig.update_xaxes(type='linear',tickmode='array',tickvals=months,
        ticktext=[date(2000,m,1).strftime('%b') for m in months],title=None,range=[min(months)-.6,max(months)+.6])
    fig.update_yaxes(rangemode='tozero')
    if not samples:
        fig.add_annotation(x=.5,y=.5,xref='paper',yref='paper',text='No comparable completed historical months',showarrow=False)
    return fig


def bridge_steps(bridge):
    """Present the existing conditional calculation as a signed gap bridge."""
    if not bridge['complete']:return []
    scenario=bridge['scenario_outlook']
    days=scenario['inputs']['calendar_days']
    cases=bridge.get('maintenance_cases') or known_maintenance.maintenance_cases(bridge)
    initial=bridge.get('calendar_comparison',{}).get('observed_full_month_effect_mcm_d')
    comparison=bridge.get('calendar_comparison')
    if initial is None:
        return []
    known_extra=bridge.get('known_incremental_production_change_mcm_d')
    known_detail='Dated net gas change additional to embedded maintenance, monthly weighted.'
    if known_extra is None:
        known_extra=0.
        known_detail='Excluded unquantified known-event risk; no numerical impact estimated. This is not a verified zero.'
    unknown=cases['unknown_unplanned']['applied_full_month_change_mcm_d']
    target=bridge['remaining_difference_mcm_d']
    selected=bridge['proposed_field_revision_mcm_d']
    residual=target-selected
    calendar_detail=('Actual observed days plus the workbook-implied remaining-day net path, including embedded maintenance; '
        f"observed same-date difference {comparison['observed_full_month_effect_mcm_d']:+.6f} mcm/d full-month equivalent. "
        'Known includes planned and already-announced unplanned events; calendar alignment, not an extra physical production gain.'
        if comparison else 'Calendar mapping unavailable / explicit operating override active. Continuation accounting is conditional; unmatched known gas impact is not determined.')
    def row(label,value,detail,measure='relative',display=None):
        return {'label':label,'change_mcm_d':value,'measure':measure,
            'display_mcm_d':value if display is None else display,'detail':detail}
    rows=[row('Realised<br>days',initial,'Sum of actual minus pinned same-day baseline over complete observed days, divided by month length.'),
        row('Incremental<br>known maintenance',known_extra,known_detail),
        row('Unplanned<br>maintenance',unknown,f'Future unknown / not-yet-announced outages only; selected gas-loss assumption, excluding embedded known deductions.<br>{-unknown*days:.3f} mcm lost volume')]
    other=bridge['manual_full_month_change_mcm_d']+cases.get('unallocated_full_month_change_mcm_d',0.)
    if abs(other)>1e-10:
        rows.append(row('Other selected<br>assumptions',other,'Explicit operating or combined maintenance override; not independently attributed to known versus future unknown events.'))
    if abs(sum(r['change_mcm_d'] for r in rows)-target)>1e-8:
        raise ValueError('Monthly bridge components do not reconcile')
    rows.append(row('Required<br>adjustment',0.,'Realised-days contribution plus incremental known changes minus additional unknown gas loss.','total',target))
    return rows


def bridge_chart(bridge):
    if not bridge['complete']:return None
    steps=bridge_steps(bridge)
    if not steps:return None
    labels=[r['label'] for r in steps]
    fig=go.Figure(go.Waterfall(x=list(range(len(steps))),y=[r['change_mcm_d'] for r in steps],
        measure=[r['measure'] for r in steps],text=[f"{r['display_mcm_d']:+.3f}" for r in steps],
        textposition='outside',cliponaxis=False,
        increasing=dict(marker=dict(color=NAVY)),decreasing=dict(marker=dict(color=BLUE)),
        totals=dict(marker=dict(color=RED)),connector=dict(line=dict(color='#CDD4DB',width=1)),
        customdata=[r['detail'] for r in steps],hovertemplate='%{customdata}<br>%{text} mcm/d<extra>Full-month average</extra>'))
    chart_style(fig,310)
    fig.update_layout(showlegend=False,margin=dict(l=8,r=12,t=30,b=65),hovermode='closest',waterfallgap=.28)
    fig.update_xaxes(type='linear',tickmode='array',tickvals=list(range(len(labels))),ticktext=labels,
        tickfont=dict(size=12),tickangle=0,range=[-.6,len(labels)-.4])
    fig.update_yaxes(title='Full-month difference (mcm/d)',rangemode='tozero')
    return fig


def decision_bridge_chart(bridge, compact=False):
    """Three floating changes from MTD; the final gap is the engine's residual.

    Selected workbook changes are subtracted for reconciliation, while labels
    retain their analyst-entered sign. No rates are reweighted or recalculated.
    """
    if bridge.get('review_method') not in ('monthly-forecast-review-1','workbook-reference-maintenance-workflow-1'):
        return bridge_chart(bridge)
    steps=forecast.monthly_review_steps(bridge)
    workbook=bridge['scenario_outlook']['inputs']['workbook_forecast_mcm_d']
    target=bridge['remaining_difference_mcm_d']
    selected=bridge['proposed_field_revision_mcm_d']
    current=bridge['observed_mtd_mcm_d']
    conditional=workbook+target if target is not None else None
    adjusted=workbook+selected
    residual=bridge['unexplained_residual_mcm_d']
    label_size=12 if compact else 13
    changes=[steps[i]['change_mcm_d'] for i in (1,2,4)]
    displayed=[steps[i]['display_mcm_d'] for i in (1,2,4)]
    labels=[WATERFALL_DISPLAY_LABELS[i] for i in (1,2,4)]
    starts,ends=[],[]
    level=current
    for change in changes:
        starts.append(level)
        level=level+change if numeric(level) and numeric(change) else None
        ends.append(level)
    neutral='#CDD4DB'
    colors=[neutral if v==0 else CONTRIBUTION_NEGATIVE if numeric(v) and v<0 else CONTRIBUTION_POSITIVE for v in changes[:2]]+[PURPLE]
    # Floating bars allow a distinct selected-adjustment colour in either direction.
    fig=go.Figure(go.Bar(x=[0,1,2],y=[v if numeric(start) else None for v,start in zip(changes,starts)],base=starts,width=.48,
        marker=dict(color=colors),name='Forecast adjustments',showlegend=False,
        customdata=[[label,analytical_number(value,True),start,end,analytical_number(change,True)]
            for label,value,start,end,change in zip(labels,displayed,starts,ends,changes)],
        hovertemplate='%{customdata[0]}: %{customdata[1]} mcm/d<br>Bridge movement: %{customdata[4]} mcm/d<br>Level %{customdata[2]:.3~g} → %{customdata[3]:.3~g} mcm/d<extra>Full-month average</extra>'))
    for value,label,color,dash,extent in ((current,'Current MTD',NAVY,'solid',[-1.05,-.65]),
            (workbook,'Workbook forecast',BLUE,'dash',[-1.05,3.05])):
        fig.add_trace(go.Scatter(x=extent,y=[value]*2,
            name=label+' · '+analytical_number(value)+' mcm/d',mode='lines',
            line=dict(color=color,width=2.5 if label=='Current MTD' else 1.2,dash=dash),
            hovertemplate=label+': %{y:.3~g} mcm/d<extra></extra>'))
    fig.add_annotation(x=-.85,y=current,text='Current MTD<br><b>'+analytical_number(current)+' mcm/d</b>',
        showarrow=False,yshift=30,font=dict(color=NAVY,size=label_size))
    fig.add_annotation(x=3.22,y=workbook,text='Workbook forecast<br>'+analytical_number(workbook)+' mcm/d',
        showarrow=False,xanchor='left',align='left',yshift=(-1 if numeric(residual) and residual>0 else 1)*(52 if compact else 44),
        font=dict(color=BLUE,size=label_size))
    fig.add_shape(type='line',x0=-.65,x1=-.24,y0=current,y1=current,line=dict(color=neutral,width=1))
    for x,(start,end,change,value,color) in enumerate(zip(starts,ends,changes,displayed,colors)):
        if not numeric(end):
            fig.add_annotation(x=x,y=.5,yref='paper',text='Not<br>determined',showarrow=False,font=dict(size=13))
            continue
        if change==0:
            # A zero quantified contribution remains visible, without an empty bar.
            fig.add_shape(type='line',x0=x-.24,x1=x+.24,y0=start,y1=start,line=dict(color=color,width=3))
        text=analytical_number(value,True) if value else '0'
        if x==2:
            text+=' selected'+('<br>↓ subtract' if value>0 else '<br>↑ subtract' if value<0 else '')
        fig.add_annotation(x=x,y=max(start,end) if change>=0 else min(start,end),
            text=text,showarrow=False,yshift=(26 if x==2 and value else 16)*(1 if change>=0 else -1),
            font=dict(color=NAVY,size=label_size))
        fig.add_shape(type='line',x0=x+.24,x1=x+.76 if x<2 else 3.05,y0=end,y1=end,
            line=dict(color=neutral,width=1))
    final=ends[-1] if numeric(residual) else None
    gap_label = 'Gap after<br>field changes' if compact else RESIDUAL_LABEL
    if final is not None:
        # R = M + P + U - S - F. The bracket is a gap, not another contribution.
        fig.add_shape(type='line',x0=3.05,x1=3.05,y0=workbook,y1=final,line=dict(color=RED,width=3))
        for value in (workbook,final):
            fig.add_shape(type='line',x0=2.97,x1=3.13,y0=value,y1=value,line=dict(color=RED,width=3))
        fig.add_annotation(x=3.22,y=(final+workbook)/2,text='<b>'+gap_label+'<br>'+analytical_number(residual,True)+' mcm/d</b>',
            showarrow=False,xanchor='left',align='left',font=dict(color=RED,size=13 if compact else 14))
    else:
        fig.add_annotation(x=3.22,y=.5,yref='paper',text=gap_label+'<br>Unavailable',
            showarrow=False,xanchor='left',align='left',font=dict(color=RED,size=13 if compact else 14))
    levels=[v for v in [current,workbook,*ends] if numeric(v)]
    span=max(max(levels)-min(levels),2.)
    low,high=min(levels)-span*.4,max(levels)+span*.4
    chart_style(fig,400 if compact else 440,unit='Production rate (mcm/d)')
    fig.update_layout(showlegend=False,margin=dict(l=52,r=12,t=24,b=64) if compact else dict(l=62,r=20,t=30,b=74),hovermode='closest',
        font=dict(size=13),hoverlabel=dict(font_size=13),
        meta={'workbook_forecast_mcm_d':workbook,'conditional_outlook_mcm_d':conditional,
            'adjusted_forecast_mcm_d':adjusted,'target_mcm_d':target,
            'current_mtd_mcm_d':current,'bridge_final_mcm_d':final,
            'stage_starts_mcm_d':starts,'stage_ends_mcm_d':ends,
            'selected_mcm_d':selected,'residual_mcm_d':residual,'review_steps':steps})
    fig.update_xaxes(type='linear',tickmode='array',tickvals=[0,1,2],range=[-1.2,4.05 if compact else 4.4],
        ticktext=['Known maintenance<br>and outages','Future unknown<br>outages','Selected field<br>adjustments'],
        tickfont=dict(size=label_size),tickangle=0,automargin=False)
    fig.update_yaxes(range=[low,high],tickformat='.3~g',dtick=max(1.,round(span/2)),
        tickfont=dict(size=12),gridcolor=neutral,gridwidth=.5,automargin=False,zeroline=False)
    return fig


def calendar_bridge_chart(bridge):
    return bridge_chart(bridge)


@performance.timed('field.chart')
def field_chart(rows, month, proposed_value, evaluation=None, maintenance=None, history_months=24):
    """Current-month simulation; later forecast points explicitly held at workbook values."""
    end = pd.Timestamp(month)
    rows = [r for r in rows if end-pd.DateOffset(months=history_months-1) <= pd.Timestamp(r['month']) <= end+pd.DateOffset(months=3)]
    fig = line_chart(rows, 'month', [('observed_mcm_d', 'Confirmed actuals', NAVY),
        ('modelled_mcm_d', 'Workbook forecasts', BLUE)], height=310)
    horizon = sorted((r for r in rows if r['month'] >= month and numeric(r.get('modelled_mcm_d'))), key=lambda r: r['month'])
    if proposed_value is not None and len(horizon) >= 2:
        fig.add_trace(go.Scatter(x=pd.to_datetime([r['month'] for r in horizon]),
            y=[proposed_value if r['month'] == month else r['modelled_mcm_d'] for r in horizon],
            name='Proposed forecast', mode='lines', line=dict(color=RED, width=3, dash='dot'),
            hovertemplate='%{x|%b %Y}: %{y:.2f} mcm/d<extra>Current month changed; later workbook points held</extra>'))
    current = next((r for r in rows if r['month'] == month), {})
    original = current.get('cached_mcm_d')
    for value, label, color, symbol in ((original, 'Workbook', BLUE, 'circle'),
            (proposed_value, 'Selected assumption', RED, 'diamond')):
        if numeric(value):
            fig.add_trace(go.Scatter(x=[pd.Timestamp(month)], y=[value], mode='markers+text',
                marker=dict(color=color, size=10, symbol=symbol), name=label,
                text=[f'{label} {value:.2f}'], textposition='top right' if label == 'Workbook' else 'bottom right',
                hovertemplate='%{y:.2f} mcm/d<extra>'+label+'</extra>'))
    suggested = (evaluation or {}).get('proposed_output_mcm_d')
    if numeric(suggested) and suggested != proposed_value:
        fig.add_trace(go.Scatter(x=[pd.Timestamp(month)], y=[suggested], mode='markers',
            marker=dict(color=RED, symbol='diamond-open', size=10), name=f'Suggested {suggested:.2f} mcm/d'))
    metrics = (evaluation or {}).get('source_metrics', {})
    band = ([metrics['lower_mcm_d'], metrics['upper_mcm_d']] if
        all(numeric(metrics.get(k)) for k in ('lower_mcm_d','upper_mcm_d')) else metrics.get('screening_band_mcm_d'))
    if band and len(band) == 2 and all(numeric(v) for v in band):
        fig.add_hrect(y0=band[0], y1=band[1], fillcolor=BLUE, opacity=.07, line_width=0,
            annotation_text='Historical screening range · not technical capacity', annotation_position='bottom left')
    if maintenance and maintenance.get('verified') and numeric(maintenance.get('effective_deduction_mcm_d')):
        fig.add_annotation(x=pd.Timestamp(month), y=original, yshift=-50, showarrow=False,
            text=f"Workbook maintenance deduction {maintenance['effective_deduction_mcm_d']:.2f} mcm/d")
    fig.add_vline(x=pd.Timestamp(month).timestamp()*1000, line_dash='dot', line_color=NAVY)
    fig.add_annotation(x=pd.Timestamp(month), y=1, yref='paper', text='Reporting month', showarrow=False)
    fig.update_xaxes(tickformat='%b %Y', nticks=6)
    return fig


def manual_input_rows(scenario, fields, deductions):
    names = {f['cell']: f['field'].title() for f in fields}
    names.update({f['deduction_cell']: f['field'].title() for f in deductions})
    return [{'Field': names.get(c['cell'], 'Destination adjustment'), 'Excel cell': c['cell'],
        'Current manual input': c.get('before'), 'Proposed manual input': c['after']} for c in scenario.get('changes', [])]


def notify(message):
    st.session_state['review_notice'] = message


def close_settings():
    st.session_state['settings_open'] = False


@st.dialog('Settings', width='large', on_dismiss=close_settings)
def settings(state, bundle):
    month = bundle['reporting_month'] if bundle else ''
    as_of = date.fromisoformat(bundle['requested_as_of']) if bundle else None
    st.caption('Local snapshots and read-only external requests. Excel is never launched or changed.')
    packages=sorted([*(ROOT/'outputs/norway_review').glob('field-workbench_*/field-workbench-handoff.zip'),
        *(ROOT/'outputs/norway_review').glob('recovery_*/recovery-handoff.zip'),
        *(ROOT/'outputs/norway_review').glob('field-ranges_*/field-ranges-handoff.zip'),
        *(ROOT/'outputs/norway_review').glob('field-framework_*/field-framework-evidence.zip'),
        *(ROOT/'outputs/norway_review').glob('calendar-reconciliation_*/calendar-reconciliation-evidence.zip'),
        *(ROOT/'outputs/norway_review').glob('screen-review_*/screen-review-evidence.zip'),
        *(ROOT/'outputs/norway_review').glob('november-outlook_*/november-outlook-evidence.zip')],key=lambda p:p.stat().st_mtime_ns)
    matching=[]
    for path in packages:
        try:
            identity=json.loads((path.parent/'identity.json').read_text(encoding='utf-8'))
        except (OSError,ValueError):
            continue
        from . import review_methods
        method_keys=('id','version','configuration_identity','knowledge_identity','implementation_identity','maintenance_identity')
        method_matches=bundle and all(identity.get('method',{}).get(k)==review_methods.identity(bundle).get(k) for k in method_keys)
        if bundle and method_matches and (identity.get('registration_id'),identity.get('reporting_month'),identity.get('as_of'))==(
                bundle['registration_id'],bundle['reporting_month'],bundle['requested_as_of']):
            matching.append(path)
    packages=matching
    if packages:
        st.download_button('Download field-review handoff',packages[-1].read_bytes(),
            file_name=packages[-1].name,mime='application/zip',on_click='ignore')
    if bundle and st.button('Refresh field maintenance'):
        from . import maintenance_loading
        maintenance_loading.refresh_fields(state,bundle)
        st.session_state['review_bundle']=ui_session.calculate(state,bundle['reporting_month'],bundle['requested_as_of'],bundle['registration_id'])
        close_settings()
        st.rerun()
    if st.button('Reload forecast'):
        st.session_state['force_workbook_check'] = True
        close_settings()
        st.rerun()
    with st.form('period_settings'):
        left, right = st.columns(2)
        month = left.text_input('Reporting month', month)
        as_of = right.date_input('Review as-of date', as_of)
        apply_period = st.form_submit_button('Apply reporting period',disabled=bundle is None)
    if apply_period:
        try:
            st.session_state['review_bundle'] = ui_session.change_period(state, bundle, month, as_of.isoformat())
            notify('Reporting period updated using snapshots only.')
            close_settings()
            st.rerun()
        except (ValueError, OSError, TypeError) as exc:
            st.error(str(exc))
    if st.button('Reset to workbook dates',disabled=bundle is None):
        try:
            st.session_state['review_bundle'] = ui_session.reset_dates(state,bundle)
            st.session_state.pop('prepared_bundle',None)
            close_settings()
            st.rerun()
        except (ValueError,OSError,TypeError) as exc:
            st.error(str(exc))
    with st.expander('Workbook snapshots', expanded=bundle is None):
        with st.form('snapshot_settings'):
            production_path = st.text_input('Production workbook', str(reporting.DEFAULT_PRODUCTION))
            flows_path = st.text_input('Flows workbook', str(reporting.DEFAULT_FLOWS))
            register = st.form_submit_button('Register new workbook snapshot')
        if register:
            try:
                st.session_state['review_bundle'] = ui_session.register_inputs(state, Path(production_path), Path(flows_path))
                notify('Snapshot registered; original workbook hashes checked unchanged.')
                close_settings()
                st.rerun()
            except (ValueError, OSError, TypeError) as exc:
                st.error(str(exc))
        records=ui_session.registrations(state)
        identifiers=[r['id'] for r in records]
        if identifiers:
            selected=st.selectbox('Registered snapshot',identifiers,
                index=identifiers.index(bundle['registration_id']) if bundle and bundle['registration_id'] in identifiers else 0,
                format_func=lambda i:next(r['registered_at'][:16]+' / '+i[:12] for r in records if r['id']==i))
            if st.button('Use selected snapshot'):
                try:
                    st.session_state['review_bundle']=ui_session.select_snapshot(state,selected)
                    close_settings()
                    st.rerun()
                except (ValueError,OSError,TypeError) as exc:
                    st.error(str(exc))
    st.markdown('**External data**')
    st.caption('Shooju maintenance, historical as-of revisions, production publication, catalogue metadata and delivery-month forwards. All requests are reads; successful results are cached locally.')
    if st.button('Update external data', disabled=bundle is None):
        try:
            updated = ui_session.update_external(state, bundle)
            if 'maintenance_snapshot' in bundle:
                updated = {**updated, 'maintenance_snapshot': bundle['maintenance_snapshot']}
            st.session_state['review_bundle'] = updated
            st.session_state['refresh_maintenance_workflow'] = True
            notify('External read completed. Unavailable inputs remain flagged in the source diagnostics.')
            close_settings()
            st.rerun()
        except (ValueError, OSError, TypeError) as exc:
            st.error(str(exc))
    if bundle:
        st.caption('Analysis generated ' + datetime.fromisoformat(bundle['generated_at']).strftime('%d %b %Y %H:%M UTC'))
        with st.expander('Source and date checks'):
            if not bundle['validation']['production_flows_match']:
                st.caption('Flows use their own workbook supply baseline; the Production and Flows sources differ.')
            if ui_session.external_expired(bundle):
                st.caption('External evidence uses its saved source vintage; refresh explicitly to retrieve another capture.')
            if bundle.get('reporting_context',{}).get('manual_override'):
                st.caption('Manual observation cutoff selected; reset to workbook dates in Settings.')
            st.caption('Selected cutoff '+bundle['requested_as_of']+'; source snapshot '+bundle['registration_id'][:12]+'. Observation overrides do not rewind workbook forecasts.')
            st.caption('Reporting month: Production mcm_d!E18, Forecasts!B3 and Cover!A1. '
                'Default as-of: latest consecutive reconciled Tracking observation. '
                'No explicit model publication date is verified; registration time is the local capture time. '
                'Maintenance information uses the selected as-of cutoff, with retrieval vintages retained in the evidence.')
            table([{'Workbook':role.title(),'File':source['name'],
                    'File last saved':source.get('workbook_last_saved_at') or 'Unknown',
                    'Registered':source['registered_at'],
                    'Hash':source['sha256'][:12]} for role,source in bundle['sources'].items()])
            if snapshot:=bundle.get('actuals_snapshot'):
                st.json({k:snapshot.get(k) for k in ('source','request','retrieved_at','source_publication_at',
                    'observation_cutoff','missing_dates','cutoff_policy','revisions','content_sha256','snapshot_id')},expanded=False)
            reconciliation=bundle['production'].get('mtd_reconciliation')
            if reconciliation:
                table([{'Calculation':'Production workbook','MTD (mcm/d)':reconciliation['workbook_cached_mcm_d'],
                        'Included dates':reconciliation.get('workbook_implied_days'),'Matched-window MTD':reconciliation.get('matched_workbook_mcm_d')},
                       {'Calculation':'Loaded daily observations','MTD (mcm/d)':reconciliation['dashboard_mcm_d'],
                        'Included dates':reconciliation['dashboard_days'],'Matched-window MTD':reconciliation['matched_dashboard_mcm_d']}])
                st.json(reconciliation,expanded=False)
            for warning in bundle['warnings']:
                st.caption(warning)
        with st.expander('Supplementary volume equivalents'):
            d = bundle['production']['diagnostics']
            st.write(f"Actual minus forecast: {d['full_month_equivalent_deviation_bcm']:+.4f} bcm for this month; {d['annualised_deviation_bcm']:+.4f} bcm/year at a constant rate.")

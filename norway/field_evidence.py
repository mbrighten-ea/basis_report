"""Read-only charts for the shared field evidence and active session scenario."""
import pandas as pd
import plotly.graph_objects as go
from . import production, ui


def monthly_chart(field, month, evaluation=None, analyst_value=None, months=24, package_value=None, package_role='Suggested scenario · optional balancing'):
    record=evaluation or field.get('case_review')
    decision=(record or {}).get('decision',{})
    independent=decision.get('suggested_forecast_mcm_d')
    start=pd.Timestamp(month)-pd.DateOffset(months=months-1)
    stop=pd.Timestamp(month)+pd.DateOffset(months=3)
    rows=[r for r in field.get('profile_diagnostics',{}).get('history',[]) if start<=pd.Timestamp(r['month'])<=stop]
    fig=go.Figure()
    source=(record or {}).get('generated_evidence',{}).get('source',{})
    reported=source.get('history',[{'month':r['month'],'mcm_d':r['observed_mcm_d']} for r in rows
        if production.numeric(r.get('observed_mcm_d'))])
    estimates=source.get('estimated_history',[])
    for points,name,color,dash in ((reported,'Reported actuals',ui.NAVY,'solid'),
            (estimates,'Workbook estimates',ui.PURPLE,'dash')):
        pts=[r for r in points if start<=pd.Timestamp(r['month'])<pd.Timestamp(month)]
        if not pts: continue
        pts=sorted(pts,key=lambda p:p['month'])
        if name=='Workbook estimates':
            preceding=[p for p in reported if p['month']<pts[0]['month']]
            if preceding: pts=[max(preceding,key=lambda p:p['month']),*pts]
        estimated=[p.get('source_type')=='Estimated actuals' or p in estimates for p in pts]
        labels=[('Estimated | Based on workbook formula' if 'formula' in p.get('estimate_origin','').lower() or p.get('original_formula')
            else 'Estimated | '+p.get('estimate_origin','Workbook estimate'))+'; workbook forecast/estimate, not reported' if est else
            'Reported actuals'+(' | '+p['observation_source'] if p.get('observation_source') else '')
            for p,est in zip(pts,estimated)]
        fig.add_trace(go.Scatter(x=pd.to_datetime([r['month'] for r in pts]),y=[r['mcm_d'] for r in pts],
            name=name,mode='lines+markers' if name=='Workbook estimates' or len(pts)==1 else 'lines',line=dict(color=color,width=2,dash=dash),
            marker=dict(size=[7 if est else 0 for est in estimated] if name=='Workbook estimates' else 6,
                symbol='circle-open' if name=='Workbook estimates' else 'circle',line=dict(width=2)),
            customdata=labels,
            hovertemplate='%{x|%B %Y} | %{customdata} | %{y:.3~g} mcm/d<extra></extra>'))
    horizon=sorted((r for r in rows if r['month']>=month
        and production.numeric(r.get('cached_mcm_d'))),key=lambda r:r['month'])
    if not any(r['month']==month for r in horizon) and production.numeric(field['cached_mcm_d']):
        horizon.append({'month':month,'cached_mcm_d':field['cached_mcm_d']})
        horizon.sort(key=lambda r:r['month'])
    completed=sorted([p for p in reported+estimates if p['month']<month and production.numeric(p.get('mcm_d'))],key=lambda p:p['month'])
    if completed and horizon:
        # The join is a forecast transition, never another reported observation.
        fig.add_trace(go.Scatter(x=pd.to_datetime([completed[-1]['month'],horizon[0]['month']]),
            y=[completed[-1]['mcm_d'],horizon[0]['cached_mcm_d']],mode='lines',
            line=dict(color=ui.BLUE,width=2,dash='dash'),showlegend=False,name='Transition to forecast',
            hovertemplate='%{x|%B %Y}: %{y:.3~g} mcm/d<extra>Historical estimate to workbook forecast</extra>'))
    # Compact review-month intervals, never a historical uncertainty ribbon.
    ranges=decision.get('adjustment_ranges',{})
    current=field['cached_mcm_d']
    controls=ranges.get('executable_control_range')
    lower=ranges.get('down',{}).get('scenario_endpoint_mcm_d'); upper=ranges.get('up',{}).get('scenario_endpoint_mcm_d')
    _range_marker(fig,month,current,lower,upper,'Conditional scenario range','rgba(61,130,219,0.40)',9,
        'Down: '+(ranges.get('down',{}).get('binding_reason') or 'Not established')+
        ' | Up: '+(ranges.get('up',{}).get('binding_reason') or 'Not established'))
    if not controls:
        _range_marker(fig,month,current,ranges.get('down',{}).get('investigative_endpoint_mcm_d'),
            ranges.get('up',{}).get('investigative_endpoint_mcm_d'),'Inspect-only evidence range',ui.PURPLE,7,
            'Named evidence scenarios; net field scope unresolved')
    physical=decision.get('physical_limit') or {}
    _range_marker(fig,month,current,physical.get('minimum_mcm_d'),physical.get('maximum_mcm_d'),
        'Verified operating limits',ui.GREEN,3,'Scope-matched operating limits; output is not guaranteed')
    coincident=['Workbook forecast']
    if production.numeric(independent) and abs(independent-current)<1e-8: coincident.append('Independent field view')
    if production.numeric(package_value) and abs(package_value-current)<1e-8: coincident.append(package_role)
    if production.numeric(analyst_value) and abs(analyst_value-current)<1e-8: coincident.append('Selected adjustment +0 mcm/d (coincident)')
    fig.add_trace(go.Scatter(x=pd.to_datetime([r['month'] for r in horizon]),y=[r['cached_mcm_d'] for r in horizon],
        name='Workbook forecast',mode='lines+markers',line=dict(color=ui.BLUE,width=3),marker=dict(size=6),
        customdata=[' / '.join(coincident) if r['month']==month else 'Workbook forecast · unchanged' for r in horizon],
        hovertemplate='%{x|%B %Y} | %{y:.3~g} mcm/d<br>%{customdata}<extra></extra>'))
    scenarios=[]
    for value,name,color,dash,symbol in ((independent,'Suggested scenario · independent field view',ui.GREEN,'dash','circle-open'),
            (package_value,package_role,ui.GREEN,'dash','square-open'),
            (analyst_value,'Selected adjusted forecast',ui.RED,'dot','diamond')):
        if not production.numeric(value) or abs(value-current)<1e-8: continue
        # Consolidate equivalent suggestions, but keep an active selection red
        # even when it coincides with the green recommendation.
        same=next((p for p in scenarios if p['color']==color and abs(p['value']-value)<1e-8),None)
        if same: same['name']=name
        else: scenarios.append(dict(value=value,name=name,color=color,dash=dash,symbol=symbol))
    for point in scenarios:
        dates=[pd.Timestamp(r['month']) for r in horizon]
        values=[point['value'] if r['month']==month else r['cached_mcm_d'] for r in horizon]
        labels=[('Review month only · change '+ui.analytical_number(point['value']-current,True)+' mcm/d')
            if r['month']==month else 'Workbook forecast · unchanged' for r in horizon]
        if len(dates)==1:
            # A sparse workbook still gets a genuine one-month rate segment,
            # never an isolated point or an invented later monthly forecast.
            dates.append(pd.Timestamp(month)+pd.offsets.MonthEnd())
            values.append(values[0]); labels.append(labels[0])
        fig.add_trace(go.Scatter(x=dates,y=values,name=point['name'],mode='lines+markers',
            line=dict(color=point['color'],width=2,dash=point['dash']),
            marker=dict(color=point['color'],size=[10 if d.strftime('%Y-%m')==month else 0 for d in dates],symbol=point['symbol']),
            customdata=labels,
            hovertemplate='%{x|%B %Y}: %{y:.3~g} mcm/d<br>%{customdata}<extra>'+point['name']+'</extra>'))
    fig.add_vline(x=pd.Timestamp(month).timestamp()*1000,line_dash='dot',line_color='#CDD4DB')
    fig.update_layout(template='plotly_white',font=dict(color=ui.NAVY,size=12),
        height=420,margin=dict(l=8,r=12,t=15,b=72),yaxis_title='mcm/d',
        legend=dict(orientation='h',y=-.15,font=dict(size=12)),hovermode='x unified',
        meta=dict(review_month=month,selected_forecast_mcm_d=analyst_value,
            suggested_forecast_mcm_d=package_value,workbook_forecast_mcm_d=current))
    fig.update_xaxes(tickformat='%b %Y',nticks=7,range=[start,stop])
    fig.update_yaxes(tickformat='.3~g',nticks=6,gridcolor='#CDD4DB',gridwidth=.5)
    return fig


def _range_marker(fig,month,current,lower,upper,name,color,width,explanation):
    if not production.numeric(current) or not any(production.numeric(v) for v in (lower,upper)): return
    down=max(0.,current-lower) if production.numeric(lower) else 0.
    up=max(0.,upper-current) if production.numeric(upper) else 0.
    if down+up<1e-10: return
    low_text=ui.analytical_number(lower) if production.numeric(lower) else 'Not established'
    high_text=ui.analytical_number(upper) if production.numeric(upper) else 'Not established'
    fig.add_trace(go.Scatter(x=[pd.Timestamp(month)],y=[current],mode='markers',name=name,
        marker=dict(size=3,color=color),error_y=dict(type='data',symmetric=False,array=[up],arrayminus=[down],
            thickness=width,width=8,color=color),
        hovertemplate=name+'<br>Lower '+low_text+' | Upper '+high_text+' mcm/d<br>'+explanation+'<extra></extra>'))


def adjustment_chart(field,record,row,selected):
    current=field['cached_mcm_d']; fig=go.Figure()
    if not production.numeric(current): return fig
    decision=record['decision']; ranges=decision.get('adjustment_ranges',{})
    endpoints=[r.get('scenario_endpoint_mcm_d') for r in (ranges.get('down',{}),ranges.get('up',{}))]
    established=[v for v in endpoints if production.numeric(v)]
    if established:
        fig.add_trace(go.Scatter(x=[min(current,*established)-current,max(current,*established)-current],y=['Possible forecast scenarios']*2,
            mode='lines+markers',line=dict(color='#8095A8',width=7),name='Possible forecast scenarios'))
    for value,label,color,symbol in ((0.,'Original forecast',ui.BLUE,'circle'),
            ((row or {}).get('maximum_scenario_change_mcm_d'),'Maximum scenario change',ui.PURPLE,'diamond-open'),
            ((row or {}).get('recommended_change_mcm_d'),'Recommended change',ui.GREEN,'square'),
            ((row or {}).get('directional_suggested_change_mcm_d'),'Directional alternative to test',ui.SLATE,'square-open'),
            (selected-current if production.numeric(selected) else None,'Your selected change',ui.RED,'diamond')):
        if production.numeric(value):
            fig.add_trace(go.Scatter(x=[value],y=[label],name=label,mode='markers+text',text=[f'{value:+.3f}'],
                textposition='top center',marker=dict(color=color,size=10,symbol=symbol),showlegend=False))
    fig.add_vline(x=0,line_dash='dot',line_color=ui.BLUE)
    fig.update_layout(height=255,margin=dict(l=5,r=20,t=25,b=35),xaxis_title='Change from workbook, full-month mcm/d',
        yaxis=dict(autorange='reversed'),showlegend=False)
    return fig


def supporting_chart(record,month=None):
    refs=record['generated_evidence']['operating']['references']
    def label(ref):
        identity=ref['id']
        return ('Latest completed month' if identity=='latest' else 'Recent 3-month median' if identity=='median-3'
            else identity.removeprefix('trend-')+'-month trend' if identity.startswith('trend-') else identity)
    provenance=['Includes estimates: '+', '.join(pd.Timestamp(m).strftime('%B %Y') for m in r['estimated_months'])
        if r.get('estimated_months') else 'Reported production only' for r in refs]
    fig=go.Figure(go.Bar(x=[label(r) for r in refs],y=[r['value_mcm_d'] for r in refs],customdata=provenance,
        text=[ui.analytical_number(r['value_mcm_d']) for r in refs],textposition='outside',textfont=dict(color=ui.NAVY),cliponaxis=False,
        hovertemplate='%{x} | %{y:.3~g} mcm/d<br>%{customdata}<extra></extra>',
        name='Historical net references',marker_color=ui.BLUE))
    construction=record['generated_evidence']['construction']
    baseline=next(c['forecast_mcm_d'] for c in record['decision']['cases'] if c['id']=='workbook')
    if production.numeric(baseline): fig.add_hline(y=baseline,line_color=ui.NAVY,annotation_text='Workbook net forecast',annotation_font_color=ui.NAVY)
    deduction=construction.get('explicit_deduction')
    if deduction: fig.add_hline(y=deduction['gross_mcm_d'],line_dash='dot',line_color=ui.NAVY,annotation_text='Workbook underlying rate')
    fig.update_layout(height=250,margin=dict(l=10,r=10,t=35,b=35),yaxis_title='mcm/d',showlegend=False,
        font=dict(color=ui.NAVY),template='plotly_white')
    fig.update_yaxes(tickformat='.3~g')
    return fig


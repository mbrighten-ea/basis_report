from copy import deepcopy
from unittest.mock import patch

import pytest

from norway import field_actuals, review_methods
from norway.tests.test_workbench_state import workspace


def capture(name='Alpha', value=.31):
    return {'retrieved_at':'2026-11-26T10:00:00+00:00','records':[{
        'sid':r'NPD\monthly_by_field\marketed_production\alpha\gas-saleable',
        'fields':{'unit':'bcm','frequency':'monthly','energy_product':'natural_gas','country':'Norway',
            'lifecycle_stage':'actual','source_obj':{'discovery_field_name':name}},
        'points':{'2026-10-01':value,'2026-11-01':.32,'2026-12-01':.33}}]}


def source():
    return {'scope':['Alpha'],'history':[{'month':'2026-09','mcm_d':8.,'source_type':'Reported actuals'}],
        'estimated_history':[{'month':'2026-10','mcm_d':9.,'source_type':'Estimated actuals',
            'independent_observation':False}],'effective_history':[]}


def test_completed_shooju_actual_replaces_workbook_estimate_not_the_forecast():
    data=field_actuals.normalize(capture(),'2026-11','2026-11-26T10:00:00+00:00')
    book={'sheets':{'Production mcm_d':{'J42':{'value':9.,'formula':'=J41*.9'}}}}
    original=deepcopy(book)
    result=field_actuals.merge(source(),{'available':True,'data':data},book,'J',{'2026-10':42})
    assert result['history'][-1]['mcm_d']==10.
    assert result['history'][-1]['month']=='2026-10'
    assert result['history'][-1]['observation_source']=='NPD via Shooju'
    assert result['history'][-1]['model_value']==9.
    assert result['history'][-1]['model_is_actual'] is False
    assert not result['estimated_history']
    assert book==original


@pytest.mark.parametrize('changes',[{'lifecycle_stage':'forecast'},{'frequency':'daily'},{'unit':'mcm'},
    {'country':'UK'},{'energy_product':'oil'}])
def test_incompatible_or_forecast_metadata_is_not_reported_actuals(changes):
    response=capture(); response['records'][0]['fields'].update(changes)
    with pytest.raises(ValueError):
        field_actuals.normalize(response,'2026-11','2026-11-26')


def test_forecast_boundary_and_review_month_do_not_become_actuals():
    response=capture()
    response['records'][0]['fields']['forecast_start_date']='2026-10-01'
    response['records'][0]['points']['2026-09-01']=.3
    data=field_actuals.normalize(response,'2026-11','2026-11-26')
    assert data['sources']['ALPHA']['points_bcm']=={'2026-09':.3}
    data=field_actuals.normalize(capture(),'2026-12','2026-11-26')
    assert data['sources']['ALPHA']['points_bcm']=={'2026-10':.31}


def test_missing_group_member_does_not_create_partial_or_zero_actuals():
    data=field_actuals.normalize(capture(),'2026-11','2026-11-26')
    original=source(); original['scope'].append('Beta')
    result=field_actuals.merge(original,{'available':True,'data':data},{},'J',{})
    assert result['history']==original['history']
    assert result['estimated_history']==original['estimated_history']


def test_later_capture_does_not_leak_into_earlier_review():
    data=field_actuals.normalize(capture(),'2026-11','2026-11-26')
    result=field_actuals.merge(source(),{'available':True,'data':data},{},'J',{'2026-09':41})
    assert [point['month'] for point in result['history']]==['2026-09']
    assert result['estimated_history']==source()['estimated_history']


def test_failed_read_discloses_workbook_fallback_and_keeps_estimates():
    original=source()
    result=field_actuals.merge(original,{'available':False,'data':None},{},'J',{})
    assert result['history']==original['history']
    assert result['estimated_history']==original['estimated_history']
    assert 'unavailable' in result['actuals_source_status']


def test_failed_refresh_with_previous_capture_discloses_retained_shooju_observations():
    data=field_actuals.normalize(capture(),'2026-11','2026-11-26')
    book={'sheets':{'Production mcm_d':{}}}
    result=field_actuals.merge(source(),{'available':False,'fallback':True,'data':data},book,'J',{'2026-10':42})
    assert result['history'][-1]['observation_source']=='NPD via Shooju'
    assert 'previous dated Shooju capture retained' in result['actuals_source_status']


def test_session_fetches_once_refreshes_explicitly_and_never_fetches_in_replay():
    bundle={'registration_id':'fixture','reporting_month':'2026-11'}
    session={}
    with patch('norway.field_actuals.sources.cached_read',return_value={'available':False,'data':None}) as fetch:
        first=field_actuals.context(session,None,bundle)
        field_actuals.context(session,None,first)
        assert fetch.call_count==1
        field_actuals.context(session,None,first,force=True)
        assert fetch.call_count==2
        replay={**first,'actuals_replay':True}
        assert field_actuals.context(session,None,replay,force=True)==replay
        assert fetch.call_count==2


def test_field_request_does_not_depend_on_successful_national_actuals():
    from norway import ui_session
    bundle={'registration_id':'fixture','reporting_month':'2026-11','production':{}}
    with patch('norway.production_actuals.session_actuals',return_value={'snapshot':None}), \
            patch('norway.field_actuals.context',return_value=bundle) as request:
        ui_session.actuals_context({},None,bundle)
    request.assert_called_once()


def test_zero_is_reported_but_negative_missing_and_duplicate_months_are_not_invented():
    response=capture(value=0.)
    data=field_actuals.normalize(response,'2026-11','2026-11-26')
    assert data['sources']['ALPHA']['points_bcm']=={'2026-10':0.}
    for value in (None,-.1,float('nan')):
        with pytest.raises(ValueError):
            field_actuals.normalize(capture(value=value),'2026-11','2026-11-26')
    response['records'][0]['points']['2026-10-01T00:00:00']=.1
    with pytest.raises(ValueError):
        field_actuals.normalize(response,'2026-11','2026-11-26')


def test_field_capture_invalidates_cached_method_but_not_workbook_baseline():
    _,bundle,books,_,_=workspace()
    original=deepcopy(bundle['production']['diagnostics'])
    changed={**bundle,'field_actuals':{'available':True,'data':{
        'sources':{'ALPHA':{'points_bcm':{'2026-09':.3}}},'retrieved_at':'2026-11-26','as_of':'2026-11-26'}}}
    assert review_methods.maintenance_identity(changed)!=review_methods.maintenance_identity(bundle)
    activated=review_methods.activate(changed,books)
    assert activated['production']['diagnostics']==original


def test_adapter_and_chart_use_shooju_actual_and_keep_later_workbook_estimate():
    from norway import case_ui, field_evidence
    _,bundle,books,_,_=workspace()
    response=capture('Synthetic field 0',.27)
    response['records'][0]['points']={'2026-08-01':.27}
    data=field_actuals.normalize(response,'2026-10','2026-10-15')
    activated=review_methods.activate({**bundle,'field_actuals':{'available':True,'data':data}},books)
    record=next(record for record in activated['production']['field_reviews'] if record['column']=='J')
    field=next(field for field in activated['production']['field_registry'] if field['column']=='J')
    history=record['generated_evidence']['source']
    assert history['history'][-1]['month']=='2026-08'
    assert history['history'][-1]['observation_source']=='NPD via Shooju'
    assert history['estimated_history'][-1]['month']=='2026-09'
    assert history['estimated_history'][-1]['independent_observation'] is False
    chart=field_evidence.monthly_chart(field,'2026-10',record)
    actual=next(trace for trace in chart.data if trace.name=='Reported actuals')
    assert any(trace.name=='Workbook estimates' for trace in chart.data)
    assert not any(trace.name=='Estimated actuals' for trace in chart.data)
    assert actual.y[-1]==pytest.approx(.27*1000/31)
    assert 'NPD via Shooju' in actual.customdata[-1]
    text='\n'.join(case_ui.recommendation_points(field,record,{}))
    assert 'NPD via Shooju' in text and 'last forecast; not reported' in text

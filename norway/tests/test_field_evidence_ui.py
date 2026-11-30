"""Field evidence stays concise on screen and complete in technical details."""
from copy import deepcopy
import json

import pytest
from streamlit.testing.v1 import AppTest

from norway import case_ui, field_evidence
from norway.tests.test_recovery_ranges import recovery_example, with_controls


@pytest.mark.parametrize('role',[None,'independent forecast correction','optional balancing'])
def test_field_bullets_preserve_decision_ranges_and_exclusion_meaning(role):
    example=recovery_example(); field=example[0]; record,_=with_controls(example)
    row={'excluded_reasons':['Shared scope unresolved'],'adjustment_ranges':record['decision']['adjustment_ranges']}
    allocation={'role':role,'change_mcm_d':-.123456789} if role else None
    before=deepcopy((field,record,row,allocation))
    text='\n'.join(case_ui.recommendation_points(field,record,row,allocation))
    assert '**History:**' in text and 'workbook estimate' in text
    assert 'do not independently confirm' in text
    assert '**Conditional changes:**' in text
    assert 'not verified physical limits' in text
    assert 'headroom' in text
    if role:
        assert '-0.123 mcm/d' in text and '-0.123456789' not in text
        assert ('indivisible' in text)==(role=='independent forecast correction')
        assert ('Optional balancing assumption' in text)==(role=='optional balancing')
    else:
        assert 'not included' in text and 'Shared scope unresolved' in text
    assert (field,record,row,allocation)==before


def show_evidence(field,record,row):
    from norway import case_ui
    case_ui.details(field,record,{'reporting_month':'2026-10'},package={'inventory':[row]})


def test_technical_details_retain_full_field_inventory_and_unrounded_evidence():
    example=recovery_example(); field=example[0]; record,_=with_controls(example)
    row={'column':field['column'],'rank':7,'priority':2,'maximum_scenario_change_mcm_d':-.123456789,
        'case_options':[{'ranking_reason':'Specific operating evidence'}],
        'excluded_reasons':['Scope unresolved'],'adjustment_ranges':record['decision']['adjustment_ranges']}
    app=AppTest.from_function(show_evidence,args=(field,record,row)).run()
    assert not app.exception,list(app.exception)
    assert [e.label for e in app.expander]==['Evidence & technical details']
    # Technical details render lazily; open the expander as the analyst would.
    assert not app.json
    app.session_state['field_evidence']=True
    app.run()
    assert not app.exception,list(app.exception)
    assert any(m.value=='**Recommendation evidence**' for m in app.markdown)
    audit=json.loads(app.json[0].value)
    assert audit['record']==record
    assert audit['recommendation']==row
    assert audit['explanation']==case_ui.explanation_sections(field,record,'2026-10')
    assert 'indivisible' in audit['selection_policy']
    # Only the existing two-direction technical table; no all-field inventory.
    assert len(app.dataframe)==1
    assert list(app.dataframe[0].value['Direction'])==['Down','Up']
    chart=field_evidence.monthly_chart(field,'2026-10',record)
    original=[p['mcm_d'] for p in record['generated_evidence']['source']['history'][-23:]]
    reported=next(t for t in chart.data if t.name=='Reported actuals')
    assert all(value in original for value in reported.y)


def test_inspect_only_bounds_are_not_presented_as_executable_or_zero():
    example=recovery_example(); field=example[0]; record,_=with_controls(example)
    ranges=record['decision']['adjustment_ranges']
    ranges['executable_control_range']=None
    ranges['down']['investigative_endpoint_mcm_d']=None
    ranges['up']['investigative_endpoint_mcm_d']=12.345678
    text='\n'.join(case_ui.recommendation_points(field,record,{}))
    assert 'Inspect-only range' in text
    assert 'Unavailable to 12.3 mcm/d' in text
    assert 'not executable changes' in text
    assert '**Conditional changes:**' not in text


@pytest.mark.parametrize('role',[None,'independent forecast correction','optional balancing'])
def test_primary_evidence_has_three_or_four_bullets_and_full_details_remain(role):
    example=recovery_example(); field=example[0]; record,_=with_controls(example)
    row={'column':field['column'],'excluded_reasons':['Shared scope unresolved'],
        'directional_suggested_change_mcm_d':-.123456789,
        'directional_suggestion_reason':'Exploratory only'}
    allocation={'role':role,'change_mcm_d':-.123456789} if role else None
    def render(field,record,row,allocation):
        from norway import case_ui
        package={'inventory':[row],'allocations':{field['column']:allocation} if allocation else {}}
        case_ui.recommendations(field,record,package)
        case_ui.technical_details(field,record,{'reporting_month':'2026-10'},package=package)
    app=AppTest.from_function(render,args=(field,record,row,allocation)).run()
    assert not app.exception,list(app.exception)
    assert not app.json  # technical details render only once opened
    app.session_state['field_evidence']=True
    app.run()
    assert not app.exception,list(app.exception)
    primary=app.markdown[1].value
    assert 3<=len(primary.splitlines())<=4
    assert '**History:**' in primary and '**Limits:**' in primary
    # Optional balancing is labelled as an optional allocation, not a recommendation.
    assert ('**Optional allocation:**' if role=='optional balancing' else '**Recommendation:**') in primary
    assert '**Conditional changes:**' not in primary
    detail=app.expander[0]
    assert any('**Conditional changes:**' in m.value for m in detail.markdown)
    assert any('Exploratory directional change: -0.123 mcm/d' in c.value for c in detail.caption)
    assert json.loads(app.json[0].value)['record']==record

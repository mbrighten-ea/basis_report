"""Independent saved-output identities, offline replay and preservation checks.

This verifies the consolidated workflow; it does not estimate maintenance.
Run after the focused tests and documentation updates with the mandated Python.
"""
from collections import defaultdict
import csv
from datetime import date, timedelta
import hashlib
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import socket
import statistics
from unittest.mock import patch
import xml.etree.ElementTree as ET

from .maintenance_workflow_run import ROOT, OUTPUT, digest, save

TASK_FILES = {
    'norway/analysis/maintenance_shadow_inputs.py',
    'norway/analysis/maintenance_workflow_run.py',
    'norway/maintenance_references.py', 'norway/maintenance_forecast.py',
    'norway/maintenance_loading.py', 'norway/maintenance_waterfall.py',
    'norway/production_actuals.py', 'norway/dashboard.py', 'norway/ui.py',
    'norway/production_page.py', 'docs/norwegian-review.md',
    'docs/maintenance-shadow-contract.md', 'docs/maintenance-network-reconciliation.md',
}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def close(actual, expected):
    if not math.isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-9):
        raise ValueError(f'Accounting mismatch: {actual} != {expected}')


def verify_calculations(result, snapshot):
    maintenance = result['maintenance']
    account = maintenance['accounting']
    bridge = result['waterfall']
    diagnostics = result['diagnostics']
    profile = account['daily_loss_mcm_d']
    actuals = result['actuals_snapshot']
    observed = [row['date'] for row in actuals['observations']]
    calendar = sorted(profile)
    expected_dates = [(date.fromisoformat(calendar[0])+timedelta(days=i)).isoformat() for i in range(len(calendar))]
    assert calendar == expected_dates and observed == calendar[:len(observed)]
    remaining = calendar[len(observed):]
    assert diagnostics['data_as_of'] == observed[-1] == actuals['observation_cutoff']
    assert (len(observed), len(remaining), len(calendar)) == (17, 13, 30)
    raw_points = actuals['original_response']['points']
    for row in actuals['observations']:
        close(row['actual_mcm_d'], raw_points[row['date']+'T00:00:00'])
    close(diagnostics['actual_mtd_mcm_d'], statistics.mean(row['actual_mcm_d'] for row in actuals['observations']))

    streams = {stream['node']: stream for stream in account['streams']}
    fields = [field for stream in streams.values() if stream['effect_basis']=='standalone_upstream'
              for field in stream['connected_fields']]
    assert len(fields) == len(set(fields)) and len(streams) == 9
    interval_count = 0
    for node, effect in maintenance['physical_effects'].items():
        daily, fractions = defaultdict(float), defaultdict(float)
        for row in effect['intervals']:
            q, c, a = (row[key] for key in ('normal_throughput_mcm_d','technical_capacity_mcm_d','available_capacity_mcm_d'))
            assert min(q,c,a) >= 0 and a <= c
            without, with_restriction = min(q,c), min(q,a)
            close(row['production_without_maintenance_mcm_d'], without)
            close(row['production_with_maintenance_mcm_d'], with_restriction)
            close(row['loss_mcm_d'], max(0.,without-with_restriction))
            close(row['fraction_of_day'], row['hours']/24.)  # November capture has no DST transition.
            close(row['marketed_equivalent_loss_mcm_d'], row['loss_mcm_d'])  # Central alpha=1.
            daily[row['date']] += row['fraction_of_day']*row['marketed_equivalent_loss_mcm_d']
            fractions[row['date']] += row['fraction_of_day']
            interval_count += 1
        assert set(daily)==set(calendar)
        for day in calendar:
            close(fractions[day],1.)
            close(daily[day],streams[node]['daily_loss_mcm_d'][day])
        close(statistics.mean(daily.values()),effect['marketed_equivalent_loss_mcm_d'])

    plant_daily = defaultdict(float)
    for row in maintenance['network']['intervals']:
        incremental = max(0.,row['surviving_upstream_feed_mcm_d']-row['available_processing_capacity_mcm_d'])
        close(row['marketed_equivalent_loss_mcm_d'],incremental)
        plant_daily[row['date']] += row['fraction_of_day']*incremental
    assert not maintenance['network']['standalone_plant_added']
    assert streams['Nyhamna']['effect_basis']=='incremental_downstream'
    for day in calendar:
        close(plant_daily[day],streams['Nyhamna']['daily_loss_mcm_d'][day])
        close(profile[day],sum(stream['daily_loss_mcm_d'][day] for stream in streams.values()))
        close(profile[day],sum(values[day] for values in account['category_profiles'].values()))
        for stream in streams.values():
            close(stream['daily_loss_mcm_d'][day],sum(values[day] for values in stream['notice_profiles'].values()))
            close(stream['daily_loss_mcm_d'][day],sum(values[day] for values in stream['category_profiles'].values()))
    for stream in streams.values():
        close(stream['monthly_loss_mcm_d'],statistics.mean(stream['daily_loss_mcm_d'].values()))
    close(account['timing']['monthly_loss_mcm_d'],statistics.mean(profile.values()))
    observed_loss = statistics.mean(profile[day] for day in observed)
    remaining_loss = statistics.mean(profile[day] for day in remaining)
    known = len(remaining)/len(calendar)*(observed_loss-remaining_loss)
    close(bridge['planned_maintenance_effect_mcm_d'],known)
    close(known,sum(stream['timing']['delta_known_mcm_d'] for stream in streams.values()))

    future = bridge['future_unknown_forecast']
    rates = []
    for sample in future['samples']:
        assert sample['complete'] and sample['remaining_days']==len(remaining) and sample['month']<'2026'
        assert sample['outcome_cutoff'] < result['analysis_as_of']
        envelope = sample['classification']['daily_envelope_mcm_d']
        assert len(envelope)==len(remaining) and all(value>=0 for value in envelope.values())
        rate = statistics.mean(envelope.values())
        close(rate,sample['new_unplanned_remaining_mcm_d'])
        rates.append(rate)
    assert future['method']=='Mean' and future['sample_scope']=='Same month' and not future.get('fallback')
    close(future['central_remaining_mcm_d'],statistics.mean(rates))
    conversion = bridge['maintenance_production_assumption']
    close(conversion['assumed_effective_loss_share_pct'],50.)
    loss = future['central_remaining_mcm_d']*.5
    close(conversion['assumed_production_loss_remaining_mcm_d'],loss)
    unknown = -len(remaining)/len(calendar)*loss
    close(bridge['extra_unplanned_risk_full_month_change_mcm_d'],unknown)
    target = diagnostics['actual_mtd_mcm_d']-diagnostics['forecast_mcm_d']+known+unknown
    close(bridge['remaining_difference_mcm_d'],target)
    close(bridge['unexplained_residual_mcm_d'],target-bridge['proposed_field_revision_mcm_d'])
    close(bridge['scenario_outlook']['expected_month_end_mcm_d'],diagnostics['forecast_mcm_d']+target)
    for scenario in result['rich_sensitivity_accounting']:
        varied=dict(profile)
        for effect in maintenance['rich_sensitivities']:
            if effect['alpha']!=scenario['alpha']:continue
            for row in effect['daily']:
                day=row['date']
                varied[day]+=row['marketed_equivalent_loss_mcm_d']-streams[effect['node']]['daily_loss_mcm_d'][day]
        close(scenario['monthly_loss_mcm_d'],statistics.mean(varied.values()))
        changed_known=len(remaining)/len(calendar)*(statistics.mean(varied[day] for day in observed)-statistics.mean(varied[day] for day in remaining))
        close(scenario['known_change_mcm_d'],changed_known)
        close(scenario['outlook_mcm_d'],diagnostics['actual_mtd_mcm_d']+changed_known+unknown)
    assert not bridge['legacy_known_adjustment_added'] and not bridge['full_month_substitution_applied']
    assert maintenance['national_validated_loss_mcm_d'] is None
    assert all(r['contribution_mcm_d'] is None for r in maintenance['route_risks'])
    assert not result['applied_to_workbook'] and not result['published']

    production = snapshot['production']
    for source in production:
        attempt = source['source_attempt']
        encoded = json.dumps(source['records'],sort_keys=True,ensure_ascii=False,allow_nan=False).encode()
        assert attempt['outcome']=='success' and not source['fallback']
        assert hashlib.sha256(encoded).hexdigest()==attempt['response']['records_sha256']
        assert source['observation_comparison']['returned_points_change']=='unchanged'
    assert len(production)==21
    assert all(s['latest_observation_month']=='2026-08' and s['missing_completed_months']==['2026-09','2026-10']
               for s in maintenance['source_status'])
    assert not snapshot['events']['fallback']
    ids = {row['event_id'] for row in maintenance['notices']}
    assert len(ids)==26 and '2026-136' in ids
    assert ids <= {row['event_id'] for row in maintenance['notice_history']}
    assert any(row['status']=='Dismissed' for row in maintenance['notice_history'])
    assert next(row for row in maintenance['notices'] if row['event_id']=='2026-136')['production_role']=='separate_routing_risk'
    assert maintenance['coverage']['inventoried_points']==33
    from .maintenance_shadow import capacity_events
    previous=read(ROOT/'outputs/norway_review/maintenance-backend_20261118-v11/raw-snapshot.json')
    def notice_states(capture):
        return {event['event_id']:{key:event[key] for key in
                ('asset','revision','publication_at','technical','available','unavailable','absolute_reference_ceiling')}
                for event in capacity_events(capture)[0]}
    assert notice_states(previous)==notice_states(snapshot)
    regression = result['v10_v11_regression']
    close(regression['compatible_substitution_mcm_d'],.11652685244922001)
    close(regression['three_node_mtd_change_mcm_d'],-1.7922277771804063)
    close(regression['v11_subset_change_mcm_d'],.8766323770694658)
    assert regression['actuals_cutoff']=='2026-11-15' and regression['v11_exact_excluding_created_at']
    return {'physical_intervals':interval_count,'network_intervals':len(maintenance['network']['intervals']),
            'source_response_hashes':len(production),'current_notices':len(ids),'calendar_days':len(calendar),
            'v11_notice_capacity_states_unchanged':True,
            'known_change_mcm_d':known,'unknown_change_mcm_d':unknown,'adjustment_target_mcm_d':target}


def verify_csvs(folder, result):
    """Check every cell of the saved tables against its result-record boundary."""
    m=result['maintenance']
    expected={
        'nodes':[{k:v for k,v in node.items() if k not in ('daily','p90_diagnostic')} for node in m['nodes']],
        'node-daily':[{'node':node['node'],**row} for node in m['nodes'] for row in node['daily']],
        'notices':m['notices'],'notice-history':m['notice_history'],'notice-benchmarks':m['notice_benchmarks'],
        'physical-intervals':[{'node':name,**row} for name,effect in m['physical_effects'].items() for row in effect['intervals']],
        'stream-daily':[{'node':s['node'],'date':day,'loss_mcm_d':value,'effect_basis':s['effect_basis']}
            for s in m['accounting']['streams'] for day,value in s['daily_loss_mcm_d'].items()],
        'stream-accounting':[{k:v for k,v in s.items() if k not in ('daily_loss_mcm_d','category_profiles','notice_profiles')}
            for s in m['accounting']['streams']],
        'daily-accounting':[{'date':day,'known_loss_mcm_d':value,**{k:p[day] for k,p in m['accounting']['category_profiles'].items()}}
            for day,value in m['accounting']['daily_loss_mcm_d'].items()],
        'notice-daily':[{'node':s['node'],'notice_id':notice,'date':day,'loss_mcm_d':value}
            for s in m['accounting']['streams'] for notice,profile in s['notice_profiles'].items() for day,value in profile.items()],
        'network-intervals':m['network']['intervals'],
        'rich-sensitivity-accounting':result['rich_sensitivity_accounting'],
        'v11-comparison':result['matched_v11_reference_comparison'],
        'source-status':m['source_status'],'waterfall':result['waterfall']['waterfall_steps']}
    assert {path.stem for path in folder.glob('*.csv')}==set(expected)
    counts={}
    for name, rows in expected.items():
        with (folder/(name+'.csv')).open(encoding='utf-8-sig',newline='') as stream:
            saved=list(csv.DictReader(stream))
        assert len(saved)==len(rows),name
        for actual, record in zip(saved,rows):
            for key,value in actual.items():
                reference=record.get(key)
                if isinstance(reference,(list,dict)):
                    assert json.loads(value)==reference,(name,key)
                else:
                    assert value==('' if reference is None else str(reference)),(name,key)
        counts[name]=len(rows)
    return counts


class ReportParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links=[]
        self.ids=[]
        self.chart_text=''
        self.in_chart=False
        self.visible=[]
        self.script_depth=0

    def handle_starttag(self,tag,attrs):
        values=dict(attrs)
        if values.get('id'):self.ids.append(values['id'])
        if tag=='a':self.links.append(values['href'])
        if tag=='script':
            self.script_depth+=1
            assert not values.get('src'),'Report must be standalone'
            self.in_chart=values.get('id')=='chart-data'

    def handle_endtag(self,tag):
        if tag=='script':
            self.script_depth-=1
            self.in_chart=False

    def handle_data(self,data):
        if self.in_chart:self.chart_text+=data
        if not self.script_depth:self.visible.append(data)


def verify_report(folder,result):
    parser=ReportParser()
    text=(folder/'report.html').read_text(encoding='utf-8')
    parser.feed(text)
    assert text.startswith('<!doctype html>') and text.endswith('</html>')
    assert parser.script_depth==0 and 'Plotly.newPlot' in text
    charts=read(folder/'chart-data.json')
    assert json.loads(parser.chart_text)==charts
    assert set(charts)=={'waterfall','daily','drivers','sensitivity'}
    assert all(parser.ids.count(key)==1 for key in charts)
    for link in parser.links:
        assert not link.startswith(('http:','https:')) and (folder/link).is_file(),link
    bridge=result['waterfall'];m=result['maintenance'];d=result['diagnostics']
    meta=charts['waterfall']['layout']['meta']
    close(meta['current_mtd_mcm_d'],d['actual_mtd_mcm_d'])
    close(meta['target_mcm_d'],bridge['remaining_difference_mcm_d'])
    close(meta['conditional_outlook_mcm_d'],bridge['scenario_outlook']['expected_month_end_mcm_d'])
    assert meta['review_steps']==bridge['waterfall_steps']
    assert charts['daily']['layout']['meta']['known_profile_mcm_d']==m['accounting']['daily_loss_mcm_d']
    assert list(charts['drivers']['data'][0]['y'])==[s['timing']['delta_known_mcm_d'] for s in m['accounting']['streams']]
    assert list(charts['sensitivity']['data'][0]['y'])==[s['outlook_mcm_d'] for s in result['rich_sensitivity_accounting']]
    visible=' '.join(parser.visible)
    review=(folder/'review.md').read_text(encoding='utf-8')
    for value in (d['actual_mtd_mcm_d'],d['forecast_mcm_d'],bridge['remaining_difference_mcm_d'],
                  bridge['scenario_outlook']['expected_month_end_mcm_d']):
        assert f'{value:.3f}' in visible and f'{value:.3f}' in review
    for node in m['nodes']:
        assert node['node'] in visible
    for term in ('Conditional central scenario','gas-lift','Oseberg','2026-08','2026-09','2026-10'):
        assert term in visible,term
    return {'interactive_charts':len(charts),'verified_relative_links':parser.links,'browser_used':False}


def verify_protection(folder):
    before=read(folder/'safety-before.json')
    changed=[path for path,sha in before.items() if not (ROOT/path).is_file() or digest(ROOT/path)!=sha]
    unexpected=sorted(set(changed)-TASK_FILES)
    if unexpected:raise ValueError('Unexpected protected changes: '+', '.join(unexpected))
    return {'pre_existing_files':len(before),'unchanged_files':len(before)-len(changed),
            'intended_task_changes':changed,'unexpected_changes':unexpected,
            'head_unchanged':'.git/HEAD' not in changed,'index_unchanged':'.git/index' not in changed}


def verify_offline(folder):
    from report_outputs import temporary_directory
    from .maintenance_tiers_research import blocked_connection
    from .maintenance_workflow_run import replay
    names=['results.json','review.md','report.html','chart-data.json']+[path.name for path in folder.glob('*.csv')]
    with temporary_directory('norway') as temporary, patch.object(socket.socket,'connect',blocked_connection), \
            patch.object(socket,'create_connection',blocked_connection):
        replay(Path(temporary))
        for name in names:
            assert (folder/name).read_bytes()==(Path(temporary)/name).read_bytes(),name
    receipt={'status':'Passed','network':'Socket connections blocked for the full replay',
        'identical_files':sorted(names),'v11_exact_reproduction':True,'temporary_data_removed':True}
    save(folder/'offline-replay.json',receipt)
    return receipt


def verify_tests(folder):
    root=ET.parse(folder/'tests.xml').getroot()
    suites=list(root.iter('testsuite'))
    counts={key:sum(int(suite.get(key,0)) for suite in suites)
            for key in ('tests','errors','failures','skipped')}
    assert not any(counts[key] for key in ('errors','failures','skipped'))
    cases=list(root.iter('testcase'))
    modules=sorted({case.get('classname') for case in cases})
    assert 'norway.tests.test_maintenance_workflow' in modules
    assert any('apptest_refresh' in case.get('name','') for case in cases)
    assert any('dashboard_chart_values_controls' in case.get('name','') for case in cases)
    receipt={'status':'Passed','junit':counts,'modules':modules,
        'command':'../.envs/env1.0/python.exe -X utf8 -B report_outputs.py norway -m pytest <listed modules> -q --disable-warnings --junitxml=outputs/norway_review/maintenance-workflow_20261118/tests.xml',
        'warnings':'Existing pandas/timedelta deprecations; no dependency changes'}
    save(folder/'test-results.json',receipt)
    return receipt


def main():
    folder=OUTPUT
    result=read(folder/'results.json')
    # Create the receipt before checking the report's relative verification link.
    save(folder/'verification.json',{'status':'In progress'})
    verification={
        'status':'Passed',
        'independent_accounting':verify_calculations(result,read(folder/'raw-snapshot.json')),
        'csv_rows_checked':verify_csvs(folder,result),
        'reports':verify_report(folder,result),
        'offline_replay':verify_offline(folder),
        'preservation':verify_protection(folder),
        'focused_tests':verify_tests(folder),
        'visual_acceptance':'AppTest and Plotly specifications inspected; final rendered presentation remains with user',
        'limits':['Conditional rich-gas alpha and gas-lift response','Separate unallocated exit/routing risk',
                  'Oseberg-only incomplete historical reference','August capability observations despite fresh retrieval']}
    save(folder/'verification.json',verification)
    code=sorted(TASK_FILES|{'norway/maintenance_workflow.py','norway/tests/test_maintenance_workflow.py',
        'norway/analysis/maintenance_workflow_report.py','norway/analysis/verify_maintenance_workflow.py'})
    save(folder/'manifest.json',{'code_sha256':{path:digest(ROOT/path) for path in code},
        'evidence_sha256':{path.name:digest(path) for path in sorted(folder.iterdir()) if path.is_file() and path.name!='manifest.json'},
        'branch':'feature/norway-maintenance-waterfall-20261118','head':'c1416a14fceeee9944411be3be2ab0f9afaa4f60',
        'committed':False,'pushed':False})
    print(json.dumps(verification,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()

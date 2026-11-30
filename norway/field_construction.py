"""Read cached workbook evidence; no ingestion, source calls or formula repairs.

Only the current field/helper path is evaluated with the existing expression
interpreter. Historical helpers and external sheets remain named cached boundaries.
"""
import calendar
import re
from collections import Counter

from openpyxl.utils import get_column_letter

from . import maintenance, production, profiles
from .formulas import ExcelNA, addresses, evaluate, references, tree
from .workbooks import cell

SHEET = production.SHEET
VERSION = 'field-construction-1'


def month_index(month):
    return int(month[:4])*12 + int(month[5:7])


def component_columns(book, row):
    """Include LNG/inactive components in the actual H aggregate, not a fixed list."""
    formula = cell(book,SHEET,f'H{row}',True)
    if not formula:
        return production.field_columns(book,row)
    found = set(production.field_columns(book,row))
    for ref in references(tree(formula)):
        sheet, rows = addresses(ref,SHEET)
        if sheet == SHEET:
            for line in rows:
                for address in line:
                    col = re.sub(r'\d+','',address)
                    if address == col+str(row) and col not in production.aggregate_columns(book):
                        found.add(col)
    return sorted(found,key=lambda x:(len(x),x))


def components(book, row, fields):
    known = {f['column']:f for f in fields}
    result = []
    for col in component_columns(book,row):
        if col in known:
            result.append(dict(known[col]))
        else:
            result.append({'column':col,'field':cell(book,SHEET,col+'23') or col,
                'cell':f'{SHEET}!{col}{row}','cached_mcm_d':cell(book,SHEET,col+str(row)),
                'formula':cell(book,SHEET,col+str(row),True), 'manual_component_mcm_d':None,
                'eligible_for_sensitivity':False,'independent_accounting':True,
                'exclusions':['Outside existing pipeline-control registry']})
    return result


def aggregate_coefficients(book, row, columns):
    """Signed inclusion before literal aggregate caps, retaining duplicates.

    A MIN/MAX cap makes marginal response nonlinear. These coefficients identify
    scope only; all aggregate magnitudes still come from the exact simulator.
    """
    terminals = {c+str(row):c for c in columns}
    def visit(node,stack):
        kind=node[0]
        if kind=='reference':
            sn,rows=addresses(node[1],SHEET)
            terms=Counter()
            if sn!=SHEET: raise ValueError('External aggregate boundary')
            for line in rows:
                for address in line:
                    if address in terminals: terms[terminals[address]]+=1
                    else:
                        if address in stack: raise ValueError('Aggregate cycle')
                        f=cell(book,SHEET,address,True)
                        if f: terms.update(expand(tree(f),stack+(address,)))
            return dict(terms)
        return expand(node,stack)
    def expand(node,stack):
        if node[0]=='reference': return visit(node,stack)
        if node[0]=='literal' and node[1]==0: return {}
        if node[0]=='call' and node[1]=='SUM':
            output={}
            for arg in node[2]:
                for col,v in expand(arg,stack).items(): output[col]=output.get(col,0)+v
            return output
        if node[0]=='call' and node[1] in ('MIN','MAX'):
            expressions=[arg for arg in node[2] if arg[0]!='literal']
            if len(expressions)==1: return expand(expressions[0],stack)
        if node[0]=='binary' and node[1] in ('+','-'):
            output=expand(node[2],stack)
            for col,v in expand(node[3],stack).items(): output[col]=output.get(col,0)+(v if node[1]=='+' else -v)
            return output
        if node[0]=='binary' and node[1] in ('*','/') and node[3][0]=='literal':
            factor=node[3][1] if node[1]=='*' else 1/node[3][1]
            return {c:v*factor for c,v in expand(node[2],stack).items()}
        raise ValueError('Unsupported aggregate coefficient construction')
    address=production.forecast_address(book,row)
    return expand(tree(cell(book,SHEET,address,True)),(address,))


def reproduce(book, row, field, boundary_overrides=None):
    trace={}; visiting=set()
    def selected_indexes(node,sheet):
        """Trace selected INDEX boundaries, excluding scanned MATCH arrays."""
        if node[0]=='call':
            name,args=node[1:]
            if name in ('IFERROR','IFNA'):
                try:
                    evaluate(args[0],lambda sn,a:cell(book,sn,a),sheet)
                except ExcelNA:
                    selected_indexes(args[1],sheet)
                    return
                selected_indexes(args[0],sheet)
                return
            if name=='IF':
                condition=evaluate(args[0],lambda sn,a:cell(book,sn,a),sheet)
                selected_indexes(args[1] if condition else args[2],sheet)
                return
            if name=='INDEX' and args[0][0]=='reference':
                sn,rows=addresses(args[0][1],sheet)
                r=int(evaluate(args[1],lambda s,a:cell(book,s,a),sheet))
                c=int(evaluate(args[2],lambda s,a:cell(book,s,a),sheet)) if len(args)>2 else 1
                if r<1 or c<1: raise ValueError('Invalid INDEX boundary')
                address=rows[r-1][c-1]
                if sn!=SHEET:
                    trace[f'{sn}!{address}']={'cached':cell(book,sn,address),
                        'formula':cell(book,sn,address,True),'boundary':True,'selection':'Active INDEX target; cached external boundary'}
                return
            for arg in args: selected_indexes(arg,sheet)
        elif node[0]=='binary':
            selected_indexes(node[2],sheet); selected_indexes(node[3],sheet)
        elif node[0]=='unary': selected_indexes(node[2],sheet)
    def resolve(sn,address):
        value=cell(book,sn,address); formula=cell(book,sn,address,True)
        current=sn==SHEET and bool(re.fullmatch(r'[A-Z]+'+str(row),address))
        name=f'{sn}!{address}'
        if name in (boundary_overrides or {}):
            value=boundary_overrides[name]
            trace[name]={'cached':cell(book,sn,address),'replacement':value,'formula':formula,'boundary':True}
            return value
        if current and formula:
            if name in visiting: raise ValueError('Cyclic current field/helper path')
            visiting.add(name)
            selected_indexes(tree(formula),sn)
            value=evaluate(tree(formula),resolve,sn)
            visiting.remove(name)
            trace[name]={'formula':formula,'recalculated':value,'cached':cell(book,sn,address),'boundary':False}
        elif sn==SHEET or (sn=='maintenance' and production.numeric(value)):
            trace[name]={'formula':formula,'cached':value,'boundary':True}
        return value
    try:
        value=resolve(SHEET,field['column']+str(row))
        verified=production.numeric(value) and production.numeric(field['cached_mcm_d']) and abs(value-field['cached_mcm_d'])<1e-8
        return {'verified':verified,'recalculated_mcm_d':value,'trace':trace,
            'scope':'Current active formulas; historical helpers and external inputs cached',
            'limitation':None if verified else 'Missing or unreconciled baseline'}
    except (ValueError,TypeError,IndexError,ZeroDivisionError,AttributeError,KeyError) as exc:
        return {'verified':False,'recalculated_mcm_d':None,'trace':trace,'limitation':str(exc)}


def raw_scope(book, col, model_rows, source_columns):
    """Follow workbook source/group formulas in actual rows, never fuzzy names."""
    def collect(address,seen):
        if address in seen: return set()
        f=cell(book,SHEET,address,True) or ''
        found=set()
        if 'NPD_raw!' in f:
            for ref in re.findall(r'MATCH\((\$?[A-Z]+\$?23),',f):
                name=cell(book,SHEET,ref.replace('$',''))
                if name in source_columns: found.add(name)
        elif f:
            try:
                for ref in references(tree(f)):
                    sn,rows=addresses(ref,SHEET)
                    if sn==SHEET:
                        for line in rows:
                            for a in line:
                                if re.search(r'\d+$',a)[0]==re.search(r'\d+$',address)[0]:
                                    found.update(collect(a,seen|{address}))
            except ValueError:
                pass
        return found
    for r in reversed(model_rows):
        found=collect(col+str(r),set())
        if found: return sorted(found)
    name=cell(book,SHEET,col+'23')
    return [name] if name in source_columns else []


def source_evidence(book, month, as_of, fields, knowledge, shooju=None):
    columns,dates=profiles.monthly_source_index(book)
    model_rows={cell(book,SHEET,f'E{r}')[:7]:r for r in range(24,650)
        if isinstance(cell(book,SHEET,f'E{r}'),str) and re.match(r'^\d{4}-\d{2}-\d{2}',cell(book,SHEET,f'E{r}'))
        and cell(book,SHEET,f'E{r}')[:7]<month}
    past=sorted(model_rows.values())
    inventory={}; reverse={}
    for field in fields:
        col=field['column']
        scope=raw_scope(book,col,past,columns)
        mapping_basis='Workbook source/name references'
        # Curated membership is identity evidence, not an additional rate.
        normalized={maintenance.key(name):name for name in columns}
        members=[normalized.get(maintenance.key(m),m) for f in knowledge.get(col,[]) for m in f.get('members',[])]
        if not scope and members and all(m in columns for m in members):
            scope=sorted(set(members)); mapping_basis='Curated group membership; commissioning and national scope still require reconciliation'
        history=[]; missing=[]
        for date,rr in sorted(dates.items()):
            if not isinstance(date,str) or date[:7]>=month or date[:10]>as_of or not scope: continue
            addresses_=[f'{columns[name]}{rr}' for name in scope]
            values=[cell(book,'NPD_raw',a) for a in addresses_]
            stamps=[book.get('observation_publications',{}).get('NPD_raw!'+a) for a in addresses_]
            if any(s and s[:10]>as_of for s in stamps): continue
            if not all(production.numeric(v) for v in values):
                missing.append({'month':date[:7],'source_cells':addresses_,'state':'missing'})
                continue
            days=calendar.monthrange(int(date[:4]),int(date[5:7]))[1]
            rate=sum(values)*1000/days
            mr=model_rows.get(date[:7]); cached=cell(book,SHEET,col+str(mr)) if mr else None
            history.append({'month':date[:7],'mcm_d':rate,'volume_bcm':sum(values),
                'source_type':'Reported actuals','independent_observation':True,'observation_source':'Workbook NPD_raw cache',
                'source_cells':['NPD_raw!'+a for a in addresses_], 'quality':'unverified',
                'publication_verified':all(stamps),'model_cell':f'{SHEET}!{col}{mr}' if mr else None,
                'model_value':cached,'model_state':'missing' if cached is None else 'numeric',
                'model_is_actual':bool(mr and 'NPD_raw!' in (cell(book,SHEET,col+str(mr),True) or ''))})
        estimates=completed_estimates(book,col,model_rows,month,history)
        inventory[col]={'scope':scope,'mapping_basis':mapping_basis,'history':history,'missing':missing,
            'estimated_history':estimates,'effective_history':sorted(history+estimates,key=lambda p:p['month']),
            'definition':'Licence-field marketed gas; monthly bcm / calendar days * 1000. Revised data, not original release vintages.'}
        for name in scope: reverse.setdefault(name,[]).append(col)
    latest=max((p['month'] for item in inventory.values() for p in item['history']),default=None)
    rr=next((r for d,r in dates.items() if isinstance(d,str) and d[:7]==latest),None)
    unmatched=[]; duplicates=[]; raw_total=0.; differences=[]
    if latest and rr:
        days=calendar.monthrange(int(latest[:4]),int(latest[5:7]))[1]
        for name,col in columns.items():
            value=cell(book,'NPD_raw',col+str(rr))
            if production.numeric(value): raw_total+=value*1000/days
            if production.numeric(value) and value>0 and name not in reverse:
                unmatched.append({'field':name,'month':latest,'mcm_d':value*1000/days,
                    'source_cell':f'NPD_raw!{col}{rr}','status':'Scope investigation; no automatic national addition'})
        duplicates=[{'field':name,'components':cols} for name,cols in reverse.items() if len(cols)>1]
        for field in fields:
            point=next((p for p in inventory[field['column']]['history'] if p['month']==latest),None)
            if point:
                # Excel SUM ignores blanks only for this accounting bridge; no
                # missing historical input is filled or converted into an actual.
                contribution=point['model_value'] if production.numeric(point['model_value']) else 0.
                if abs(contribution-point['mcm_d'])>1e-8:
                    differences.append({'field':field['field'],'column':field['column'],'cached_value':point['model_value'],
                        'model_state':point['model_state'],'raw_mcm_d':point['mcm_d'],'model_minus_raw_mcm_d':contribution-point['mcm_d']})
    total=cell(book,SHEET,'H'+str(model_rows[latest])) if latest in model_rows else None
    coverage={'month':latest,'unmapped_positive_sources':unmatched,'duplicate_source_mappings':duplicates,
        'raw_sum_mcm_d':raw_total,'workbook_H_mcm_d':total,'workbook_minus_raw_mcm_d':total-raw_total if production.numeric(total) else None,
        'mapped_component_differences':differences,
        'source_to_components':reverse,'component_to_sources':{c:v['scope'] for c,v in inventory.items()}}
    if shooju is not None:
        from . import field_actuals
        inventory={column:field_actuals.merge(source,shooju,book,column,model_rows) for column,source in inventory.items()}
    return inventory,coverage


def completed_estimates(book, col, model_rows, month, reported):
    """Original workbook estimates only; a reported month always takes precedence.

    Two completed calendar months is a context window, not two extra independent
    observations. Annual recurrence and stored profile formulas are model-dependent.
    No scenario, simulator output or active draft is accepted by this function.
    """
    known={p['month'] for p in reported}; estimates=[]
    for period,row in sorted(model_rows.items()):
        if period in known or not 1<=month_index(month)-month_index(period)<=2: continue
        address=col+str(row); value=cell(book,SHEET,address); formula=cell(book,SHEET,address,True)
        if not production.numeric(value) or value<0: continue
        # An IF(blank,0,raw) source branch with missing raw data is missing,
        # not a genuine analyst estimate and not evidence of zero production.
        if formula and 'NPD_raw' in formula: continue
        manual,_=maintenance.manual_component(formula or '')
        recurrence=bool(formula and ('YEAR(' in formula or 'AVERAGE(' in formula))
        origin=('Analyst estimate; revision time unavailable' if not formula else
            'Carried-forward formula; prior-year net output' if recurrence else
            'Model estimate; profile and maintenance assumptions')
        estimates.append({'month':period,'mcm_d':value,
            'volume_bcm':value*calendar.monthrange(int(period[:4]),int(period[5:]))[1]/1000,
            'source_type':'Estimated actuals','original_value':value,'original_formula':formula,
            'estimate_origin':origin,'independent_observation':False,'quality':'estimated',
            'source_cells':[SHEET+'!'+address],'model_cell':SHEET+'!'+address,
            'model_value':value,'model_state':'numeric','model_is_actual':False,
            'existing_manual_mcm_d':manual,'publication_verified':False,
            'dependency':'Workbook assessment; does not independently confirm an interruption or restart'})
    return estimates


def construction(book,row,field,deduction,reproduction):
    col=field['column']; formula=field.get('formula') or ''
    family=('specialised model' if 'regression_' in formula else 'generic production-age profile' if 'Depletion Profiles' in formula
        else 'explicit underlying production minus maintenance' if deduction else 'annual net recurrence' if 'YEAR(' in formula
        else 'historical seasonal average' if 'AVERAGE(' in formula else 'manual or bespoke growth assumption'
        if production.numeric(field['cached_mcm_d']) and (not formula or '%' in formula or re.search(r'\+\d+/\d+',formula)) else 'unresolved custom construction')
    gross_formula=cell(book,SHEET,deduction['gross_cell'].split('!')[1],True) if deduction and deduction.get('gross_cell') else formula
    refs=[]
    for name,item in reproduction['trace'].items():
        if name.startswith(SHEET+'!') and item['boundary'] and re.search(r'\d+$',name):
            r=int(re.search(r'\d+$',name)[0])
            if r>23 and r!=row: refs.append({'cell':name,'month':str(cell(book,SHEET,'E'+str(r)))[:7],
                'value':item['cached'],'formula':item['formula'],
                'lifecycle':'modelled helper' if item['formula'] and 'NPD_raw!' not in item['formula'] else 'cached historical boundary'})
    mechanism='unresolved treatment'; active=None
    if deduction:
        trace=deduction.get('evidence',{})
        active='current source' if any(k.startswith('maintenance!') and production.numeric(v.get('cached')) for k,v in trace.items()) else 'historical fallback'
        additions=any('maintenance_additions!' in k or 'maintenance_additions' in str(v.get('formula')) for k,v in trace.items())
        mechanism=('current schedule plus historical additions and manual offsets' if additions else
            'current explicit deduction' if active=='current source' else 'historical fallback')
    elif family=='generic production-age profile': mechanism='generic-template irregularity'
    elif family in ('annual net recurrence','historical seasonal average'): mechanism='implicit interruption in a net historical reference'
    parameters={str(i):{'cell':f'{SHEET}!{col}{i}','value':cell(book,SHEET,col+str(i))} for i in (5,6,7,8,9,10,11,12)}
    start=parameters['6']['value']; period=str(cell(book,SHEET,'E'+str(row)))[:7]
    age=month_index(period)-month_index(start[:7])+1 if isinstance(start,str) and re.match(r'^\d{4}-\d{2}',start) else None
    active_parameters=[{**parameters[str(i)],'parameter_row':i} for i in (7,8,9,10,11,12)
                       if parameters[str(i)]['cell'] in reproduction['trace']]
    return {'forecast_construction':family,'maintenance_mechanism':mechanism,'active_maintenance_branch':active,
        'formula':formula,'underlying_formula':gross_formula,'historical_references':refs,
        'parameters':parameters,'production_age_months':age,'active_parameters':active_parameters,
        'existing_manual_mcm_d':maintenance.manual_component(gross_formula)[0],
        'explicit_deduction':deduction,'reproduction':reproduction}


def annual_diagnostics(book,row,field):
    """Inspect active annual consumers; retain original helper and day weighting."""
    result=[]; col=field['column']
    for address,data in book['sheets'][SHEET].items():
        f=data.get('formula') or ''
        if not re.fullmatch(r'[A-Z]+'+str(row),address) or not f.startswith('=AVERAGE('): continue
        try:
            first=tree(f)
            refs=[ref for ref in references(first) if re.fullmatch(r'\$?'+col+r'\$?\d+:\$?'+col+r'\$?\d+',ref)]
            if len(refs)!=1: continue
            _,rows=addresses(refs[0],SHEET)
            points=[]
            for line in rows:
                a=line[0]; r=int(re.search(r'\d+$',a)[0]); month=str(cell(book,SHEET,'E'+str(r)))[:7]
                rate=cell(book,SHEET,a)
                if not production.numeric(rate): raise ValueError('Missing annual rate')
                days=calendar.monthrange(int(month[:4]),int(month[5:7]))[1]
                points.append({'month':month,'rate_mcm_d':rate,'days':days})
            if len(points)!=12: continue
            recomputed=evaluate(first,lambda sn,a:cell(book,sn,a),SHEET)
            weighted=sum(p['rate_mcm_d']*p['days'] for p in points)/1000
            result.append({'cell':f'{SHEET}!{address}','source_formula':f,'source_cached_bcm':data['value'],
                'source_recomputed_bcm':recomputed,'day_weighted_bcm':weighted,
                'difference_bcm':weighted-recomputed,'points':points,'source_repaired':False})
        except (ValueError,TypeError,IndexError,AttributeError,ZeroDivisionError):
            continue
    return result

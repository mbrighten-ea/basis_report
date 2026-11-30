"""Formula-preserving production simulator. Recommendation sizing lives in field_allocation."""
from . import maintenance, production, performance
from .formulas import evaluate, tree, Unverified
from .workbooks import cell


def generate(book,row,diagnostics,fields,evidence,outlook=None,config=None,snapshot_available_at=None):
    """Low-level API for the sole field engine; residual never sizes field cases.

    Retains the established workbook/registry adapter interface for offline tools.
    Legacy scoring, package construction and sizing are removed, not dispatched.
    """
    from . import field_case_adapter
    result=field_case_adapter.analyse(book,row,diagnostics,fields,evidence,
        {'month':diagnostics['data_as_of'][:7],'as_of':diagnostics.get('review_as_of',diagnostics['data_as_of'])},config)
    fields[:]=result['fields']
    return result['candidates']


@performance.timed('production.simulate')
def simulate(book, row, changes, fields=None, deductions=None):
    fields = fields if fields is not None else production.registry(book, row)
    deductions = deductions if deductions is not None else []
    baseline = production.aggregate_check(book, row)
    if not baseline['verified']:
        raise Unverified('Production baseline aggregate path does not reconcile')
    overrides, inputs, predicted = {}, [], {}
    for change in changes:
        reference, value = change['cell'], change['after']
        if reference in {x['cell'] for x in inputs} or not production.numeric(value):
            raise ValueError('Duplicate or invalid scenario driver')
        field = next((f for f in fields if f['cell'] == reference), None)
        deduction = next((f for f in deductions if f['deduction_cell'] == reference), None)
        if field and 'sensitivity_mcm_d_per_unit' in field:
            one = production.simulate(book, row, field['column'], value, fields)
            address = f'{field["column"]}{row}'
            if address in overrides:
                raise ValueError('Overlapping field and maintenance changes')
            overrides[address] = one['field_mcm_d']
            inputs.extend(one['changes'])
        elif deduction and deduction['verified'] and deduction['manual_driver_supported']:
            if sum(d['deduction_cell'] == reference for d in deductions) != 1:
                raise Unverified('Shared maintenance driver requires a verified joint field mapping')
            address = reference.rsplit('!', 1)[1]
            old = deduction['deduction_formula']
            before, suffix = maintenance.manual_component(old)
            formula = old[:suffix.start()] + f'{value:+.15g}'
            effective, _ = maintenance.model_value(book, address, row, formula)
            if effective < 0:
                raise ValueError('Negative maintenance deduction')
            net_address = deduction['net_cell'].rsplit('!', 1)[1]
            if net_address in overrides:
                raise ValueError('Overlapping field and maintenance changes')
            overrides[net_address] = evaluate(tree(deduction['net_formula']),
                lambda sn, a: effective if sn == production.SHEET and a == address else cell(book, sn, a), production.SHEET)
            predicted[reference] = effective
            inputs.append({'cell': reference, 'before': before, 'after': value,
                           'before_formula': old, 'after_formula': formula})
        else:
            raise Unverified('Unsupported production driver; investigate before quantification')
    after = production.downstream(book, row, overrides)
    forecast_cell = production.forecast_address(book, row)
    predicted.update({f'{production.SHEET}!{a}': v for a, v in {**after, **overrides}.items()})
    return {'kind': 'production', 'changes': inputs, 'predicted_cells': predicted,
        'gassco_mcm_d': after[forecast_cell], 'gassco_change_mcm_d': after[forecast_cell] - baseline['recalculated'][forecast_cell],
        'verification': 'conditional current-month driver, field and downstream arithmetic verified; source/calibration caches frozen',
        'operational_feasibility': 'requires analyst investigation; no independently confirmed remaining-month deliverability',
        'status': 'proposed', 'applied': False, 'published': False}


"""Verify a single executable field input through the existing simulator."""
from copy import deepcopy
from . import candidate_rules as rules


def solve_output(driver,field_cell,target,lower,upper,calculate,initial=None):
    """Invert one bounded monotone control using the verified joint calculator."""
    def value(control):
        result=calculate([{'cell':driver,'after':control}])
        return result['predicted_cells'][field_cell]
    if initial is not None and lower-1e-8<=initial<=upper+1e-8 and abs(value(initial)-target)<1e-8:
        return initial
    a,b=value(lower),value(upper)
    if not min(a,b)-1e-8<=target<=max(a,b)+1e-8:
        raise ValueError('Requested net field rate is outside the executable nonlinear control range')
    increasing=b>=a
    for _ in range(48):
        middle=(lower+upper)/2; rate=value(middle)
        if abs(rate-target)<1e-10: return middle
        if not min(a,b)-1e-8<=rate<=max(a,b)+1e-8:
            raise ValueError('Non-monotone control requires a separately verified inverse')
        if (rate<target)==increasing: lower,a=middle,rate
        else: upper,b=middle,rate
    raise ValueError('Requested net field change cannot be reproduced within the executable bound')


def at_input(option, after, calculate, fields, diagnostics):
    """Re-evaluate a point inside a discovered range, including field actuals."""
    evaluation = option['field_evaluations'][0]
    bounds = evaluation['adjustment_range']
    if not bounds['minimum_manual_input'] - 1e-8 <= after <= bounds['maximum_manual_input'] + 1e-8:
        return None
    calculated = calculate([{'cell': option['changes'][0]['cell'], 'after': after}])
    field = next(f for f in fields if f['column'] == evaluation['column'])
    value = calculated['predicted_cells'][field['cell']]
    assessment = evaluation['feasibility']
    if value < assessment['minimum_forecast_mcm_d'] - 1e-8 or (
            assessment['maximum_forecast_mcm_d'] is not None and value > assessment['maximum_forecast_mcm_d'] + 1e-8):
        return None
    remainder = rules.remaining(field, diagnostics, value)
    required = remainder['field_remaining_days_rate_mcm_d']
    limits = assessment['verified_operating_limits'] or {}
    if required is not None and (required < 0 or (limits.get('evidence') and not rules.within_limits(required,limits))):
        return None
    result = deepcopy(option)
    result.update(calculated)
    result['field_evaluations'][0].update(proposed_output_mcm_d=value,
        field_change_mcm_d=value-field['cached_mcm_d'], manual_adjustment=calculated['changes'][0], **remainder)
    return result


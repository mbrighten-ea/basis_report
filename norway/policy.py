"""Decision rates are mcm/d; bcm is supplementary volume information only."""
VERSION = 'production-conditional-month-end-3'
DEFAULT = {'method': 'conditional remaining-days production outlook', 'unit': 'mcm/d',
           'policy_version': VERSION, 'approved': False}

# Review configuration, separate from the volume-accounting and selection logic.
MAINTENANCE_IMPACT = {'version':'maintenance-standard-1', 'heuristic_effective_loss_share_pct':50.,
    'classification':'provisional heuristic working assumption', 'empirically_calibrated':False,
    'approved_ea_forecast':False}
MAINTENANCE_CONTROLS = {'maintenance_method':'Rolling validation choice','maintenance_scope':'Rolling validation choice',
    'additional_loss_mcm_d':0.,'scheduled_loss_mcm_d':0.,'maintenance_loss_share_pct':None,
    'maintenance_impact_method':None,'maintenance_capacity_case':'Central','maintenance_headroom':None,
    'maintenance_direct_loss_mcm_d':None,'maintenance_total_loss_override_mcm_d':None,
    'known_maintenance_change':None,'maintenance_prior_sensitivity':None}


def valid(configuration):
    return configuration.get('policy_version') == VERSION and configuration.get('unit') == 'mcm/d'

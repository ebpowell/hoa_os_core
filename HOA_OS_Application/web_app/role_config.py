"""
HOA_OS Role-Tier Configuration, Navigation Domain Definitions, & Exception Telemetry Service.

Centralized role definitions and two-tier domain routing for HOA_OS.
"""

from typing import Dict, Any, List, Optional

# Flat Role Tier Identifiers
SYSADMIN = 'SYSADMIN'
BOARD = 'BOARD'
CLUBHOUSE_LEAD = 'CLUBHOUSE_LEAD'
PROP_MANAGER = 'PROP_MANAGER'
HOMEOWNER = 'HOMEOWNER'

# Centralized Role Tier Configurations
ROLE_CONFIG: Dict[str, Dict[str, Any]] = {
    SYSADMIN: {
        'defaultRoute': 'calendar_view',
        'allowedDomains': ['clubhouse', 'access', 'admin'],
        'canScheduleHoaEvents': True,
        'showSystemTelemetry': True,
        'canAccessMetrics': True,
        'defaultBookingTab': 'hoa'  # preferred tab on merged reservations form
    },
    BOARD: {
        'defaultRoute': 'calendar_view',
        'allowedDomains': ['clubhouse', 'admin'],
        'canScheduleHoaEvents': True,
        'showSystemTelemetry': False,
        'canAccessMetrics': False,  # Hide Observability Metrics from subtabs for BOARD
        'defaultBookingTab': 'hoa'
    },
    CLUBHOUSE_LEAD: {
        'defaultRoute': 'calendar_view',
        'allowedDomains': ['clubhouse'],
        'canScheduleHoaEvents': False,
        'showSystemTelemetry': False,
        'canAccessMetrics': False,
        'defaultBookingTab': 'private'
    },
    PROP_MANAGER: {
        'defaultRoute': 'calendar_view',
        'allowedDomains': ['clubhouse', 'access', 'admin'],
        'canScheduleHoaEvents': True,
        'showSystemTelemetry': True,
        'canAccessMetrics': False,
        'defaultBookingTab': 'private'
    },
    HOMEOWNER: {
        'defaultRoute': 'calendar_view',
        'allowedDomains': ['clubhouse'],
        'canScheduleHoaEvents': False,
        'showSystemTelemetry': False,
        'canAccessMetrics': False,
        'defaultBookingTab': 'private'
    }
}

# Mapping of database/session role strings to canonical flat role tiers
ROLE_ALIAS_MAP: Dict[str, str] = {
    'sysadmin': SYSADMIN,
    'administrator': SYSADMIN,
    'admin': SYSADMIN,
    'secretary': BOARD,
    'board': BOARD,
    'director': BOARD,
    'clubhouse_lead': CLUBHOUSE_LEAD,
    'clubhouselead': CLUBHOUSE_LEAD,
    'clubhouse': CLUBHOUSE_LEAD,
    'managementco': PROP_MANAGER,
    'management': PROP_MANAGER,
    'prop_manager': PROP_MANAGER,
    'property_manager': PROP_MANAGER,
    'operator': PROP_MANAGER,
    'operator1': PROP_MANAGER,
    'homeowner': HOMEOWNER,
    'resident': HOMEOWNER,
    'owner': HOMEOWNER
}

# Two-Tier Domain Specification (9 total views across 3 primary domains)
PRIMARY_DOMAINS: List[Dict[str, Any]] = [
    {
        'id': 'clubhouse',
        'name': 'Clubhouse & Events',
        'default_route': 'calendar_view',
        'subtabs': [
            {'id': 'calendar_view', 'name': 'Calendar View', 'route': 'calendar_view'},
            {'id': 'reservations', 'name': 'Reservations & Events', 'route': 'reservations'},
            {'id': 'deposits', 'name': 'Clubhouse Deposits', 'route': 'deposits'}
        ]
    },
    {
        'id': 'access',
        'name': 'Access & Security',
        'default_route': 'doors',
        'subtabs': [
            {'id': 'doors', 'name': 'Remote Door Unlock', 'route': 'doors'},
            {'id': 'fobs', 'name': 'Fob Management', 'route': 'fobs'},
            {'id': 'groups', 'name': 'Group Access Control', 'route': 'groups'},
            {'id': 'access_rules', 'name': 'Access Rules', 'route': 'access_rules'},
            {'id': 'key_swipes', 'name': 'Key Swipes', 'route': 'key_swipes'}
        ]
    },
    {
        'id': 'admin',
        'name': 'Administration',
        'default_route': 'ownership',
        'subtabs': [
            {'id': 'ownership', 'name': 'Ownership Management', 'route': 'ownership'},
            {'id': 'metrics', 'name': 'Observability Metrics', 'route': 'metrics'}
        ]
    }
]

# Route to Domain Mapping
ROUTE_DOMAIN_MAP: Dict[str, str] = {
    'calendar_view': 'clubhouse',
    'reservations': 'clubhouse',
    'hoa_reservations': 'clubhouse',
    'deposits': 'clubhouse',
    'doors': 'access',
    'fobs': 'access',
    'groups': 'access',
    'access_rules': 'access',
    'key_swipes': 'access',
    'ownership': 'admin',
    'metrics': 'admin'
}


def normalize_role(raw_role: Optional[str]) -> str:
    """
    Normalizes a role string to one of the canonical flat role tiers.
    Defaults safely to SYSADMIN if unrecognized or None.
    """
    if not raw_role:
        return SYSADMIN
    clean = str(raw_role).strip().lower()
    return ROLE_ALIAS_MAP.get(clean, SYSADMIN)


def get_role_config(raw_role: Optional[str]) -> Dict[str, Any]:
    """Retrieves the configuration dictionary for the given role."""
    tier = normalize_role(raw_role)
    return ROLE_CONFIG.get(tier, ROLE_CONFIG[SYSADMIN])


def get_domain_for_route(endpoint: Optional[str]) -> str:
    """Returns the primary domain id corresponding to a Flask endpoint."""
    if not endpoint:
        return 'clubhouse'
    return ROUTE_DOMAIN_MAP.get(endpoint, 'clubhouse')


def build_nav_context(raw_role: Optional[str], active_endpoint: Optional[str], telemetry: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Constructs the navigation structure for template rendering based on the user's role.
    Filters primary domains and sub-tabs per role-tier permissions.
    """
    cfg = get_role_config(raw_role)
    tier = normalize_role(raw_role)
    allowed_domains = cfg.get('allowedDomains', ['clubhouse'])
    active_domain = get_domain_for_route(active_endpoint)
    
    # If the active endpoint's domain is not allowed, fallback to default domain
    if active_domain not in allowed_domains:
        active_domain = allowed_domains[0] if allowed_domains else 'clubhouse'

    telemetry_data = telemetry or {}
    pending_deposits = telemetry_data.get('pending_deposits', 0)
    offline_controllers = telemetry_data.get('offline_controllers', 0)

    filtered_domains = []
    active_subtabs = []

    for dom in PRIMARY_DOMAINS:
        if dom['id'] not in allowed_domains:
            continue
        
        # Exception badge for Primary Domain pills
        domain_badge = None
        if dom['id'] == 'access' and offline_controllers > 0:
            domain_badge = f"{offline_controllers} offline"
        elif dom['id'] == 'clubhouse' and pending_deposits > 0:
            domain_badge = str(pending_deposits)

        filtered_domains.append({
            'id': dom['id'],
            'name': dom['name'],
            'default_route': dom['default_route'],
            'badge': domain_badge,
            'is_active': (dom['id'] == active_domain)
        })

        if dom['id'] == active_domain:
            for sub in dom['subtabs']:
                # Observability metrics filtering
                if sub['id'] == 'metrics' and not cfg.get('canAccessMetrics', False):
                    continue

                # Secretary / SysAdmin only subtabs (Group Access Control, Access Rules)
                if sub['id'] in ['groups', 'access_rules'] and str(raw_role).lower() not in ['secretary', 'sysadmin']:
                    continue
                
                # Exception badge on subtab pills
                sub_badge = None
                if sub['id'] == 'deposits' and pending_deposits > 0:
                    sub_badge = str(pending_deposits)
                elif sub['id'] == 'doors' and offline_controllers > 0:
                    sub_badge = f"{offline_controllers} offline"

                active_subtabs.append({
                    'id': sub['id'],
                    'name': sub['name'],
                    'route': sub['route'],
                    'badge': sub_badge,
                    'is_active': (sub['route'] == active_endpoint or 
                                  (active_endpoint == 'hoa_reservations' and sub['id'] == 'reservations') or
                                  (active_endpoint == 'index' and sub['id'] == cfg.get('defaultRoute', 'calendar_view')))
                })

    return {
        'role_tier': tier,
        'role_cfg': cfg,
        'allowed_domains': allowed_domains,
        'active_domain': active_domain,
        'primary_domains': filtered_domains,
        'contextual_subtabs': active_subtabs,
        'default_route': cfg.get('defaultRoute', 'calendar_view'),
        'can_schedule_hoa': cfg.get('canScheduleHoaEvents', False),
        'show_system_telemetry': cfg.get('showSystemTelemetry', False),
        'can_access_metrics': cfg.get('canAccessMetrics', False),
        'telemetry': telemetry_data
    }


def get_exception_telemetry(db_mgr) -> Dict[str, Any]:
    """
    Lightweight telemetry hook:
    Fetches actionable exception counts:
    - Pending deposits count (clubhouse_deposits)
    - Offline door controller count
    Returns zero counts when healthy or when database is unreachable.
    """
    telemetry = {
        'pending_deposits': 0,
        'offline_controllers': 0,
        'database_connected': True
    }
    
    if not db_mgr:
        telemetry['database_connected'] = False
        return telemetry

    # 1. Check pending/actionable clubhouse deposits
    try:
        if hasattr(db_mgr, 'list_deposits'):
            deposits = db_mgr.list_deposits()
            # Actionable deposits: status is pending or not yet returned/forfeited
            pending_count = sum(1 for d in deposits if str(d.get('status', '')).lower() in ['pending', 'received', 'held'])
            telemetry['pending_deposits'] = pending_count
    except Exception:
        # Fallback cleanly without breaking UI
        telemetry['pending_deposits'] = 0

    # 2. Check offline door controllers
    try:
        # // TODO: Connect live heartbeat / edge API ping to dynamically query controller network status
        if hasattr(db_mgr, 'get_metrics_summary'):
            summary = db_mgr.get_metrics_summary()
            controllers = summary.get('controllers', []) if isinstance(summary, dict) else []
            offline_count = sum(1 for c in controllers if not c.get('online', True))
            telemetry['offline_controllers'] = offline_count
    except Exception:
        # Fallback cleanly without breaking UI
        telemetry['offline_controllers'] = 0

    return telemetry

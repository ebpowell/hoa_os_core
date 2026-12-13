"""
Unit tests for HOA_OS Two-Tier Domain Navigation Shell, Flat Role-Tier Access Control,
Exception Telemetry, and Unified Reservations & Events View.
"""

import unittest
from unittest.mock import MagicMock, patch

from HOA_OS_Application.web_app.app import app
from HOA_OS_Application.web_app.role_config import (
    SYSADMIN,
    BOARD,
    CLUBHOUSE_LEAD,
    PROP_MANAGER,
    HOMEOWNER,
    normalize_role,
    get_role_config,
    build_nav_context,
    get_exception_telemetry,
    PRIMARY_DOMAINS
)


class TestNavigationTwoTier(unittest.TestCase):

    def setUp(self):
        app.config['TESTING'] = True
        app.config['WTF_CSRF_ENABLED'] = False
        app.secret_key = 'test_secret_key_nav'
        self.client = app.test_client()

    def set_logged_in(self, username='test_user', role='SysAdmin'):
        with self.client.session_transaction() as sess:
            sess['username'] = username
            sess['role'] = role

    # ---------------------------------------------------------
    # 1. Role Normalization and Role Configuration
    # ---------------------------------------------------------
    def test_role_normalization(self):
        self.assertEqual(normalize_role('SysAdmin'), SYSADMIN)
        self.assertEqual(normalize_role('sysadmin'), SYSADMIN)
        self.assertEqual(normalize_role('Secretary'), BOARD)
        self.assertEqual(normalize_role('Board'), BOARD)
        self.assertEqual(normalize_role('ManagementCo'), PROP_MANAGER)
        self.assertEqual(normalize_role('operator1'), PROP_MANAGER)
        self.assertEqual(normalize_role('ClubhouseLead'), CLUBHOUSE_LEAD)
        self.assertEqual(normalize_role('Resident'), HOMEOWNER)
        self.assertEqual(normalize_role(None), SYSADMIN)

    def test_role_tier_configs(self):
        sysadmin_cfg = get_role_config('SysAdmin')
        self.assertEqual(sysadmin_cfg['allowedDomains'], ['clubhouse', 'access', 'admin'])
        self.assertTrue(sysadmin_cfg['canAccessMetrics'])
        self.assertTrue(sysadmin_cfg['canScheduleHoaEvents'])

        board_cfg = get_role_config('Secretary')
        self.assertEqual(board_cfg['allowedDomains'], ['clubhouse', 'admin'])
        self.assertFalse(board_cfg['canAccessMetrics'])
        self.assertTrue(board_cfg['canScheduleHoaEvents'])

        prop_cfg = get_role_config('ManagementCo')
        self.assertEqual(prop_cfg['allowedDomains'], ['clubhouse', 'access', 'admin'])
        self.assertFalse(prop_cfg['canAccessMetrics'])
        self.assertTrue(prop_cfg['canScheduleHoaEvents'])

        resident_cfg = get_role_config('Resident')
        self.assertEqual(resident_cfg['allowedDomains'], ['clubhouse'])
        self.assertFalse(resident_cfg['canAccessMetrics'])
        self.assertFalse(resident_cfg['canScheduleHoaEvents'])

    # ---------------------------------------------------------
    # 2. Navigation Context Generation & Sub-Tab Ordering
    # ---------------------------------------------------------
    def test_nav_context_sysadmin(self):
        ctx = build_nav_context('SysAdmin', 'calendar_view')
        domains = [d['id'] for d in ctx['primary_domains']]
        self.assertEqual(domains, ['clubhouse', 'access', 'admin'])

        # Active domain is clubhouse
        subtabs = [s['name'] for s in ctx['contextual_subtabs']]
        self.assertEqual(subtabs, ['Calendar View', 'Reservations & Events', 'Clubhouse Deposits'])

    def test_nav_context_access_domain_subtab_filtering(self):
        # Sysadmin sees all 5 subtabs in Access & Security
        ctx_admin = build_nav_context('SysAdmin', 'doors')
        subtabs_admin = [s['id'] for s in ctx_admin['contextual_subtabs']]
        self.assertEqual(subtabs_admin, ['doors', 'fobs', 'groups', 'access_rules', 'key_swipes'])

        # ManagementCo (PROP_MANAGER) should only see doors, fobs, and key_swipes
        ctx_mgr = build_nav_context('ManagementCo', 'doors')
        subtabs_mgr = [s['id'] for s in ctx_mgr['contextual_subtabs']]
        self.assertEqual(subtabs_mgr, ['doors', 'fobs', 'key_swipes'])
        self.assertNotIn('groups', subtabs_mgr)
        self.assertNotIn('access_rules', subtabs_mgr)

    def test_nav_context_admin_domain_metrics_filtering(self):
        # SysAdmin has canAccessMetrics = True -> metrics subtab included
        ctx_admin = build_nav_context('SysAdmin', 'ownership')
        subtabs_admin = [s['id'] for s in ctx_admin['contextual_subtabs']]
        self.assertIn('metrics', subtabs_admin)

        # Secretary (BOARD) has canAccessMetrics = False -> metrics subtab excluded
        ctx_sec = build_nav_context('Secretary', 'ownership')
        subtabs_sec = [s['id'] for s in ctx_sec['contextual_subtabs']]
        self.assertNotIn('metrics', subtabs_sec)
        self.assertEqual(subtabs_sec, ['ownership'])

        # ManagementCo (PROP_MANAGER) has admin access for ownership only (metrics excluded)
        ctx_mgr = build_nav_context('ManagementCo', 'ownership')
        subtabs_mgr = [s['id'] for s in ctx_mgr['contextual_subtabs']]
        self.assertNotIn('metrics', subtabs_mgr)
        self.assertEqual(subtabs_mgr, ['ownership'])

    # ---------------------------------------------------------
    # 3. Exception Badges Telemetry
    # ---------------------------------------------------------
    def test_exception_badges_rendered_when_nonzero(self):
        telemetry = {'pending_deposits': 3, 'offline_controllers': 1}
        ctx = build_nav_context('SysAdmin', 'calendar_view', telemetry=telemetry)

        clubhouse_domain = next(d for d in ctx['primary_domains'] if d['id'] == 'clubhouse')
        access_domain = next(d for d in ctx['primary_domains'] if d['id'] == 'access')
        self.assertEqual(clubhouse_domain['badge'], '3')
        self.assertEqual(access_domain['badge'], '1 offline')

        # Deposits subtab badge
        deposits_sub = next(s for s in ctx['contextual_subtabs'] if s['id'] == 'deposits')
        self.assertEqual(deposits_sub['badge'], '3')

    def test_exception_badges_hidden_when_zero(self):
        telemetry = {'pending_deposits': 0, 'offline_controllers': 0}
        ctx = build_nav_context('SysAdmin', 'calendar_view', telemetry=telemetry)

        clubhouse_domain = next(d for d in ctx['primary_domains'] if d['id'] == 'clubhouse')
        access_domain = next(d for d in ctx['primary_domains'] if d['id'] == 'access')
        self.assertIsNone(clubhouse_domain['badge'])
        self.assertIsNone(access_domain['badge'])

        deposits_sub = next(s for s in ctx['contextual_subtabs'] if s['id'] == 'deposits')
        self.assertIsNone(deposits_sub['badge'])

    # ---------------------------------------------------------
    # 4. Route Redirects and Domain Guards
    # ---------------------------------------------------------
    def test_root_redirects_to_default_route(self):
        self.set_logged_in(username='prop_mgr', role='ManagementCo')
        response = self.client.get('/')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith('/calendar'))

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_domain_guard_redirects_unauthorized_user(self, mock_get_db_mgr):
        # Resident / HOMEOWNER is only allowed 'clubhouse'
        self.set_logged_in(username='res1', role='Resident')

        response = self.client.get('/doors', follow_redirects=False)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith('/calendar'))

        response_admin = self.client.get('/ownership', follow_redirects=False)
        self.assertEqual(response_admin.status_code, 302)
        self.assertTrue(response_admin.location.endswith('/calendar'))

    # ---------------------------------------------------------
    # 5. UI Elements & Clickable Status Pill
    # ---------------------------------------------------------
    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_status_pill_clickable_for_sysadmin_only(self, mock_get_db_mgr):
        # SysAdmin has access to metrics -> link rendered
        self.set_logged_in(username='admin', role='SysAdmin')
        mock_db = MagicMock()
        mock_db.list_reservations.return_value = []
        mock_get_db_mgr.return_value = mock_db

        resp = self.client.get('/calendar')
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b'class="status-badge status-badge-link"', resp.data)
        self.assertIn(b'href="/metrics"', resp.data)

        # ManagementCo does NOT have access to metrics -> plain badge without link
        self.set_logged_in(username='operator1', role='ManagementCo')
        resp_mgr = self.client.get('/calendar')
        self.assertEqual(resp_mgr.status_code, 200)
        self.assertNotIn(b'status-badge status-badge-link', resp_mgr.data)
        self.assertIn(b'class="status-badge"', resp_mgr.data)

    # ---------------------------------------------------------
    # 6. Unified Reservations & Events View
    # ---------------------------------------------------------
    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_reservations_page_unified_form_and_registry(self, mock_get_db_mgr):
        self.set_logged_in(username='admin', role='SysAdmin')
        mock_db = MagicMock()
        mock_db.list_properties.return_value = [{'property_id': 10001, 'address': '101 Main St', 'owner_name': 'John Doe'}]
        mock_db.list_reservations.return_value = [
            {'reservation_id': 1, 'property_id': 10001, 'address': '101 Main St', 'owner_name': 'John Doe',
             'reservation_date': '2026-09-01', 'event_type': 'Private Event', 'total_fee': 50.0},
            {'reservation_id': 2, 'property_id': 10001, 'address': '101 Main St', 'owner_name': 'HOA',
             'reservation_date': '2026-09-05', 'event_type': 'Association Business', 'total_fee': 0.0, 'event_name': 'Annual Meeting'},
            {'reservation_id': 3, 'property_id': 10001, 'address': '101 Main St', 'owner_name': 'HOA',
             'reservation_date': '2026-09-10', 'event_type': 'Board of Directors', 'total_fee': 0.0, 'event_name': 'Executive Session'},
            {'reservation_id': 4, 'property_id': 10001, 'address': '101 Main St', 'owner_name': 'HOA',
             'reservation_date': '2026-09-15', 'event_type': 'Social Event', 'total_fee': 0.0, 'event_name': 'Fall BBQ'},
            {'reservation_id': 5, 'property_id': 10001, 'address': '101 Main St', 'owner_name': 'HOA',
             'reservation_date': '2026-09-20', 'event_type': 'Maintenance', 'total_fee': 0.0, 'event_name': 'Pool Maintenance'}
        ]
        mock_db.list_reservation_blocks.return_value = []
        mock_db.list_clubhouse_deposits.return_value = []
        mock_db.get_door_details.return_value = [{'door_id': 3, 'door_desc': 'Clubhouse Front Door'}]
        mock_db.get_clubhouse_door_id.return_value = 3
        mock_get_db_mgr.return_value = mock_db

        resp = self.client.get('/reservations')
        self.assertEqual(resp.status_code, 200)

        # Segmented toggle
        self.assertIn(b'Private Reservation', resp.data)
        self.assertIn(b'HOA / Community Event', resp.data)

        # 4 HOA event types in selector
        self.assertIn(b'Association Business', resp.data)
        self.assertIn(b'Board of Directors', resp.data)
        self.assertIn(b'Social Event', resp.data)
        self.assertIn(b'Maintenance', resp.data)

        # Filter control
        self.assertIn(b'id="filterEventType"', resp.data)

        # Table rows with category badges
        self.assertIn(b'Annual Meeting', resp.data)
        self.assertIn(b'Executive Session', resp.data)
        self.assertIn(b'Fall BBQ', resp.data)
        self.assertIn(b'Pool Maintenance', resp.data)

        # Private Reservation picklist consists of 'Private Event' or 'Community Event'
        self.assertIn(b'id="privateEventTypeGroup"', resp.data)
        self.assertIn(b'<option value="Private Event" selected>Private Event</option>', resp.data)
        self.assertIn(b'<option value="Community Event">Community Event</option>', resp.data)
        self.assertNotIn(b'<option value="Community Organization">', resp.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_add_private_community_event_post(self, mock_get_db_mgr):
        self.set_logged_in(username='resident1', role='Resident')
        mock_db = MagicMock()
        mock_db.add_reservation.return_value = (15, [])
        mock_get_db_mgr.return_value = mock_db

        resp = self.client.post('/reservations', data={
            'booking_type': 'private',
            'property_id': '10001',
            'reservation_date': '2026-07-20',
            'event_type': 'Community Event',
            'blocks': ['block1'],
            'payment_made': 'on'
        }, follow_redirects=True)

        self.assertEqual(resp.status_code, 200)
        mock_db.add_reservation.assert_called_once()
        call_kwargs = mock_db.add_reservation.call_args[1]
        self.assertEqual(call_kwargs['event_type'], 'Community Event')
        self.assertIn(b'Calculated Fee: $7.50', resp.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_add_hoa_event_subtypes_post(self, mock_get_db_mgr):
        self.set_logged_in(username='admin', role='SysAdmin')
        mock_db = MagicMock()
        mock_db.list_properties.return_value = [{'property_id': 10001}]
        mock_db.list_reservations.return_value = []
        mock_db.list_reservation_blocks.return_value = []
        mock_db.list_clubhouse_deposits.return_value = []
        mock_db.get_door_details.return_value = []
        mock_db.get_clubhouse_door_id.return_value = 3
        mock_db.add_reservation.return_value = (10, [])
        mock_get_db_mgr.return_value = mock_db

        subtypes = ['Association Business', 'Board of Directors', 'Social Event', 'Maintenance']
        for st in subtypes:
            resp = self.client.post('/reservations', data={
                'booking_type': 'hoa',
                'event_type': st,
                'reservation_date': '2026-10-10',
                'event_name': f'Test {st}',
                'event_description': f'Notes for {st}',
                'blocks': ['block1', 'block2']
            }, follow_redirects=True)
            self.assertEqual(resp.status_code, 200)
            mock_db.add_reservation.assert_called()

    # ---------------------------------------------------------
    # 7. Calendar View Legend Taxonomy
    # ---------------------------------------------------------
    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_calendar_legend_includes_hoa_subtypes(self, mock_get_db_mgr):
        self.set_logged_in(username='admin', role='SysAdmin')
        mock_db = MagicMock()
        mock_db.list_reservations.return_value = []
        mock_get_db_mgr.return_value = mock_db

        resp = self.client.get('/calendar')
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b'Association Business', resp.data)
        self.assertIn(b'Board of Directors', resp.data)
        self.assertIn(b'Social Event', resp.data)
        self.assertIn(b'Maintenance', resp.data)
        self.assertIn(b'Private', resp.data)

    # ---------------------------------------------------------
    # 8. Logo & Favicon Integration
    # ---------------------------------------------------------
    def test_favicon_endpoint(self):
        resp = self.client.get('/favicon.ico')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.mimetype, 'image/jpeg')

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_logo_and_favicon_in_templates(self, mock_get_db_mgr):
        # Unauthenticated login page
        resp_login = self.client.get('/login')
        self.assertEqual(resp_login.status_code, 200)
        self.assertIn(b'favicon.jpeg', resp_login.data)
        self.assertIn(b'hoa_os_logo_dark.jpeg', resp_login.data)

        # Authenticated base template page
        self.set_logged_in(username='admin', role='SysAdmin')
        mock_db = MagicMock()
        mock_db.list_reservations.return_value = []
        mock_get_db_mgr.return_value = mock_db

        resp_cal = self.client.get('/calendar')
        self.assertEqual(resp_cal.status_code, 200)
        # Favicon present
        self.assertIn(b'favicon.jpeg', resp_cal.data)
        # Brand logo replacing upper left corner text
        self.assertIn(b'hoa_os_logo_dark.jpeg', resp_cal.data)
        self.assertIn(b'class="brand-logo brand-logo-dark"', resp_cal.data)
        self.assertIn(b'class="brand-logo brand-logo-light"', resp_cal.data)

    # ---------------------------------------------------------
    # 9. List Pagination (20 items per page with navigation buttons)
    # ---------------------------------------------------------
    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_fobs_list_pagination(self, mock_get_db_mgr):
        self.set_logged_in(username='admin', role='SysAdmin')
        mock_db = MagicMock()
        mock_db.list_fobs.return_value = [
            {'fob_id': i, 'property_id': 1000 + i, 'address': f'{i} Elm St', 'owner_name': f'Owner {i}'}
            for i in range(1, 45)
        ]
        mock_db.list_properties.return_value = []
        mock_db.list_fob_replacement_logs.return_value = []
        mock_db.list_audit_logs.return_value = []
        mock_get_db_mgr.return_value = mock_db

        resp = self.client.get('/fobs')
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b'id="fobPagination"', resp.data)
        self.assertIn(b'id="fobPrevBtn"', resp.data)
        self.assertIn(b'id="fobNextBtn"', resp.data)
        self.assertIn(b'id="fobPageIndicator"', resp.data)
        self.assertIn(b'FOB_PAGE_SIZE = 20', resp.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_ownership_properties_pagination(self, mock_get_db_mgr):
        self.set_logged_in(username='admin', role='SysAdmin')
        mock_db = MagicMock()
        mock_db.list_properties.return_value = [
            {'property_id': i, 'address': f'{i} Oak St', 'owner_name': f'Resident {i}'}
            for i in range(1, 35)
        ]
        mock_db.list_audit_logs.return_value = []
        mock_get_db_mgr.return_value = mock_db

        resp = self.client.get('/ownership')
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b'id="propertiesPagination"', resp.data)
        self.assertIn(b'id="propPrevBtn"', resp.data)
        self.assertIn(b'id="propNextBtn"', resp.data)
        self.assertIn(b'id="propPageIndicator"', resp.data)
        self.assertIn(b'PROP_PAGE_SIZE = 20', resp.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_reservations_list_pagination(self, mock_get_db_mgr):
        self.set_logged_in(username='admin', role='SysAdmin')
        mock_db = MagicMock()
        mock_db.list_reservations.return_value = []
        mock_db.list_properties.return_value = []
        mock_get_db_mgr.return_value = mock_db

        resp = self.client.get('/reservations')
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b'id="resPagination"', resp.data)
        self.assertIn(b'id="resPrevBtn"', resp.data)
        self.assertIn(b'id="resNextBtn"', resp.data)
        self.assertIn(b'id="resPageIndicator"', resp.data)
        self.assertIn(b'RES_PAGE_SIZE = 20', resp.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_key_swipes_page_get(self, mock_get_db_mgr):
        self.set_logged_in(username='admin', role='SysAdmin')
        mock_db = MagicMock()
        mock_db.list_key_swipes.return_value = [
            {
                'record_id': i,
                'fob_id': 1000 + i,
                'status': 'Allow' if i % 2 == 0 else 'Denied',
                'door': 1,
                'door_desc': 'Clubhouse Front Door',
                'swipe_time': '2026-11-18 15:30:00',
                'last_name': f'Smith{i}',
                'address': f'{i} Main St',
                'controller_ip': '192.168.1.100'
            }
            for i in range(1, 31)
        ]
        mock_get_db_mgr.return_value = mock_db

        resp = self.client.get('/key_swipes')
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b'Recent Key Swipes', resp.data)
        self.assertIn(b'door_controller.v_keyswipes', resp.data)
        self.assertIn(b'Clubhouse Front Door', resp.data)
        self.assertIn(b'Smith1', resp.data)
        self.assertIn(b'id="swipesTable"', resp.data)
        self.assertIn(b'id="swipePagination"', resp.data)
        mock_db.list_key_swipes.assert_called_once_with(limit=30)


if __name__ == '__main__':
    unittest.main()

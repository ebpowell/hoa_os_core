import os
import sys
import unittest
from unittest.mock import MagicMock, patch

try:
    import psycopg2
except ImportError:
    sys.modules['psycopg2'] = MagicMock()
    sys.modules['psycopg2.extras'] = MagicMock()

from HOA_OS_Application.web_app.app import app
from HOA_OS_Application.web_app.db_manager import FobDatabaseManager

class TestReservations(unittest.TestCase):

    def setUp(self):
        # Configure application for testing
        app.config['TESTING'] = True
        app.config['WTF_CSRF_ENABLED'] = False
        app.secret_key = 'test_secret_key'
        self.client = app.test_client()

    def set_logged_in(self, username='test_user', role='ManagementCo'):
        with self.client.session_transaction() as sess:
            sess['username'] = username
            sess['role'] = role

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_reservations_route_renders(self, mock_get_db_mgr):
        self.set_logged_in()
        mock_db = MagicMock()
        mock_db.list_reservations.return_value = [
            {
                'reservation_id': 1,
                'property_id': 10001,
                'reservation_date': '2026-07-04',
                'from_time': '12:00:00',
                'to_time': '18:00:00',
                'payment_made': True,
                'deposit_on_file': False,
                'agreement_received': False,
                'address': '101 Main St',
                'owner_name': 'John Doe'
            }
        ]
        mock_db.list_properties.return_value = [
            {'property_id': 10001, 'address': '101 Main St', 'owner_name': 'John Doe'}
        ]
        mock_db.list_reservation_blocks.return_value = [
            {'block_key': 'block1', 'block_name': 'Block 1: Morning', 'start_time': '08:00:00', 'end_time': '12:00:00', 'display_order': 1}
        ]
        mock_db.get_reservation_fee_config.return_value = {'single_block_fee': 15.0, 'multi_block_fee': 30.0}
        mock_get_db_mgr.return_value = mock_db

        response = self.client.get('/reservations')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Clubhouse Reservations Registry', response.data)
        self.assertIn(b'101 Main St', response.data)
        self.assertIn(b'John Doe', response.data)
        mock_db.list_reservations.assert_called_once()
        mock_db.list_properties.assert_called_once()
        mock_db.list_reservation_blocks.assert_called_once()
        mock_db.get_reservation_fee_config.assert_called_once()

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_add_reservation_post_blocks(self, mock_get_db_mgr):
        self.set_logged_in(username='operator1')
        mock_db = MagicMock()
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations', data={
            'property_id': '10001',
            'reservation_date': '2026-07-04',
            'event_type': 'Private Event',
            'blocks': ['block1', 'block2'],
            'early_setup': 'on',
            'payment_made': 'on',
            'deposit_on_file': 'on',
            'agreement_received': 'on',
            'fobids_validated': 'true',
            'fob_1_acknowledged': 'true',
            'fob_2_acknowledged': 'true',
            'acknowledged_fob_1': '1001',
            'acknowledged_fob_2': '1002'
        })
        
        self.assertEqual(response.status_code, 302)
        mock_db.add_reservation.assert_called_once()
        call_kwargs = mock_db.add_reservation.call_args.kwargs
        self.assertEqual(call_kwargs['property_id'], 10001)
        self.assertEqual(call_kwargs['reservation_date'], '2026-07-04')
        self.assertEqual(call_kwargs['blocks'], ['block1', 'block2'])
        self.assertTrue(call_kwargs['early_setup'])
        self.assertTrue(call_kwargs['payment_made'])
        self.assertTrue(call_kwargs['deposit_on_file'])
        self.assertTrue(call_kwargs['agreement_received'])
        self.assertEqual(call_kwargs['event_type'], 'Private Event')
        self.assertEqual(call_kwargs['user_role'], 'ManagementCo')
        self.assertEqual(call_kwargs['username'], 'operator1')
        self.assertTrue(call_kwargs['fobids_validated'])
        self.assertFalse(call_kwargs['fob_validation_refused'])
        self.assertEqual(call_kwargs['fob_acknowledgement']['keyfobids'], [1001, 1002])

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_add_reservation_private_event_early_setup_surcharge(self, mock_get_db_mgr):
        self.set_logged_in(username='operator1')
        mock_db = MagicMock()
        mock_db.add_reservation.return_value = (1, [])
        mock_db.get_reservation_fee_config.return_value = {'single_block_fee': 15.0, 'multi_block_fee': 30.0, 'early_setup_fee': 15.0}
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations', data={
            'property_id': '10001',
            'reservation_date': '2026-07-04',
            'event_type': 'Private Event',
            'blocks': ['block1', 'block2'],
            'early_setup': 'on',
            'fobids_validated': 'true',
            'fob_1_acknowledged': 'true',
            'fob_2_acknowledged': 'true',
            'acknowledged_fob_1': '1001',
            'acknowledged_fob_2': '1002'
        }, follow_redirects=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Calculated Fee: $45.00', response.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_add_reservation_post_community_organization(self, mock_get_db_mgr):
        self.set_logged_in(username='operator1')
        mock_db = MagicMock()
        mock_db.add_reservation.return_value = (1, [])
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations', data={
            'property_id': '10001',
            'reservation_date': '2026-07-04',
            'event_type': 'Community Organization',
            'blocks': ['block1'],
            'payment_made': 'on'
        }, follow_redirects=True)
        
        self.assertEqual(response.status_code, 200)
        mock_db.add_reservation.assert_called_once_with(
            property_id=10001,
            reservation_date='2026-07-04',
            from_time=None,
            to_time=None,
            blocks=['block1'],
            early_setup=False,
            payment_made=True,
            deposit_on_file=False,
            agreement_received=False,
            event_type='Community Organization',
            user_role='ManagementCo',
            username='operator1'
        )
        self.assertIn(b'Calculated Fee: $7.50', response.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_add_reservation_hoa_event_success(self, mock_get_db_mgr):
        self.set_logged_in(username='admin1', role='SysAdmin')
        mock_db = MagicMock()
        mock_db.add_reservation.return_value = (1, [])
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations', data={
            'property_id': '10001',
            'reservation_date': '2026-08-01',
            'event_type': 'HOA Event'
        }, follow_redirects=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Official Board of Directors (HOA) Event added successfully!', response.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_add_reservation_hoa_event_displacement_warning(self, mock_get_db_mgr):
        self.set_logged_in(username='admin1', role='SysAdmin')
        mock_db = MagicMock()
        displaced_item = [{'reservation_id': 88, 'address': '101 Main St', 'fee': 30.0, 'owner_name': 'Jane Doe'}]
        mock_db.add_reservation.return_value = (1, displaced_item)
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations', data={
            'property_id': '10001',
            'reservation_date': '2026-08-01',
            'event_type': 'HOA Event'
        }, follow_redirects=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'CONFLICT DETECTED: Reservation #88', response.data)
        self.assertIn(b'marked for rescheduling', response.data)
        self.assertIn(b'Issue fee refund of $30.00', response.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_add_reservation_hoa_event_unauthorized_role(self, mock_get_db_mgr):
        self.set_logged_in(username='user1', role='Resident')
        mock_db = MagicMock()
        mock_db.add_reservation.side_effect = ValueError("Unauthorized: HOA Events can only be created by administrative roles (Management Company, SysAdmin, Secretary).")
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations', data={
            'property_id': '10001',
            'reservation_date': '2026-08-01',
            'event_type': 'HOA Event'
        }, follow_redirects=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Unauthorized: HOA Events can only be created by administrative roles', response.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_add_reservation_conflict_with_existing_hoa_event(self, mock_get_db_mgr):
        self.set_logged_in(username='operator1')
        mock_db = MagicMock()
        mock_db.add_reservation.side_effect = ValueError("Cannot reserve clubhouse on 2026-08-01: An official Board of Directors HOA Event is scheduled and takes precedence.")
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations', data={
            'property_id': '10001',
            'reservation_date': '2026-08-01',
            'event_type': 'Private Event',
            'blocks': ['block1'],
            'fobids_validated': 'true',
            'fob_1_acknowledged': 'true',
            'fob_2_acknowledged': 'true',
            'acknowledged_fob_1': '1001',
            'acknowledged_fob_2': '1002'
        }, follow_redirects=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'An official Board of Directors HOA Event is scheduled and takes precedence.', response.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_hoa_reservations_page_get_admin(self, mock_get_db_mgr):
        self.set_logged_in(username='admin1', role='SysAdmin')
        mock_db = MagicMock()
        mock_db.list_reservations.return_value = [{'reservation_id': 1, 'event_type': 'HOA Event', 'event_name': 'Board Meeting', 'event_description': 'Discussion', 'reservation_date': '2026-09-01'}]
        mock_db.list_reservation_blocks.return_value = []
        mock_db.get_door_details.return_value = [{'door_id': 3, 'door_no': 1, 'door_desc': 'Clubhouse Door, Front'}]
        mock_db.get_clubhouse_door_id.return_value = 3
        mock_get_db_mgr.return_value = mock_db

        response = self.client.get('/reservations/hoa')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Schedule HOA / Community Event', response.data)
        self.assertIn(b'Board Meeting', response.data)
        # Verify event type listbox is restricted to HOA Event and Maintenance
        self.assertIn(b'id="event_type"', response.data)
        self.assertIn(b'<option value="HOA Event"', response.data)
        self.assertIn(b'<option value="Maintenance">Maintenance</option>', response.data)
        self.assertNotIn(b'<option value="Community Organization">Community Organization</option>', response.data)
        self.assertNotIn(b'<option value="Private Event">Private Event</option>', response.data)
        # Verify Door and Vendor fields
        self.assertIn(b'id="door_id"', response.data)
        self.assertIn(b'id="vendor_name"', response.data)
        # Verify table filter dropdown
        self.assertIn(b'id="filterEventType"', response.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_hoa_reservations_page_get_unauthorized(self, mock_get_db_mgr):
        self.set_logged_in(username='resident1', role='Resident')

        response = self.client.get('/reservations/hoa', follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Unauthorized: HOA Board Events management requires administrative privileges.', response.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_hoa_reservations_post_success(self, mock_get_db_mgr):
        self.set_logged_in(username='admin1', role='SysAdmin')
        mock_db = MagicMock()
        mock_db.list_properties.return_value = [{'property_id': 10001}]
        mock_db.list_reservations.return_value = []
        mock_db.add_reservation.return_value = (1, [])
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations/hoa', data={
            'reservation_date': '2026-09-15',
            'event_name': 'Annual General Meeting',
            'event_description': 'Community election & budget review'
        }, follow_redirects=True)

        self.assertEqual(response.status_code, 200)
        mock_db.add_reservation.assert_called_once_with(
            property_id=10001,
            reservation_date='2026-09-15',
            blocks=None,
            event_type='HOA Event',
            event_name='Annual General Meeting',
            event_description='Community election & budget review',
            user_role='SysAdmin',
            username='admin1'
        )
        self.assertIn(b"scheduled successfully", response.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_hoa_reservations_post_maintenance_type(self, mock_get_db_mgr):
        self.set_logged_in(username='admin1', role='SysAdmin')
        mock_db = MagicMock()
        mock_db.list_properties.return_value = [{'property_id': 10001}]
        mock_db.list_reservations.return_value = []
        mock_db.add_reservation.return_value = (2, [])
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations/hoa', data={
            'event_type': 'Maintenance',
            'door_id': '2',
            'vendor_name': 'Cool Air Tech',
            'reservation_date': '2026-10-01',
            'event_name': 'AC Maintenance',
            'event_description': 'Routine filter changes'
        }, follow_redirects=True)

        self.assertEqual(response.status_code, 200)
        mock_db.add_reservation.assert_called_once_with(
            property_id=10001,
            reservation_date='2026-10-01',
            blocks=None,
            event_type='Maintenance',
            event_name='AC Maintenance',
            event_description='Routine filter changes',
            user_role='SysAdmin',
            username='admin1',
            fee=0.00,
            door_id=2,
            vendor_name='Cool Air Tech'
        )
        self.assertIn(b"scheduled successfully", response.data)
        self.assertIn(b"AC Maintenance", response.data)

    @patch('HOA_OS_Application.web_app.db_manager.FobDatabaseManager._get_connection')
    def test_add_early_setup_previous_day_reservation(self, mock_get_conn):
        from HOA_OS_Application.web_app.db_manager import FobDatabaseManager
        db_mgr = FobDatabaseManager('postgresql://db')
        
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_get_conn.return_value.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        with patch.object(db_mgr, 'has_reservations_in_previous_24h', return_value=False), \
             patch.object(db_mgr, 'has_deposit_on_file', return_value=True), \
             patch.object(db_mgr, 'list_reservation_blocks', return_value=[
                 {'block_key': 'block3', 'start_time': '18:00:00', 'end_time': '23:00:00'}
             ]):
            mock_cur.fetchone.side_effect = [
                ('101 Main St',), # Property address
                (999,)            # Inserted reservation ID
            ]
            
            res_id = db_mgr.add_early_setup_previous_day_reservation(
                property_id=10001,
                reservation_date='2026-08-15',
                event_name='Birthday Party'
            )

            self.assertEqual(res_id, 999)
            # Verify insert query targeted previous day '2026-08-14' with Block 3 times 18:00 to 23:00
            insert_call_args = mock_cur.execute.call_args_list[1][0][1]
            self.assertEqual(insert_call_args[0], 10001)
            self.assertEqual(str(insert_call_args[1]), '2026-08-14')
            self.assertEqual(insert_call_args[2], '18:00:00')
            self.assertEqual(insert_call_args[3], '23:00:00')

    @patch('HOA_OS_Application.web_app.db_manager.FobDatabaseManager._get_connection')
    def test_add_reservation_rejects_duplicate_owner_block_on_date(self, mock_get_conn):
        import datetime
        from HOA_OS_Application.web_app.db_manager import FobDatabaseManager
        db_mgr = FobDatabaseManager('postgresql://db')

        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_get_conn.return_value.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_cur.fetchone.side_effect = [
            {'cnt': 0},
            ('101 Main St',)
        ]
        mock_cur.fetchall.return_value = [('block1', 'Jane Doe')]

        with patch.object(db_mgr, 'has_deposit_on_file', return_value=True), \
             patch.object(db_mgr, 'list_reservation_blocks', return_value=[
                 {
                     'block_id': 1,
                     'block_key': 'block1',
                     'block_name': 'Block 1: Morning',
                     'start_time': '08:00:00',
                     'end_time': '12:00:00'
                 }
             ]), \
             patch.object(db_mgr, 'get_reservation_fee_config', return_value={
                 'single_block_fee': 15.0,
                 'multi_block_fee': 30.0
             }):
            with self.assertRaisesRegex(ValueError, "Jane Doe already has a reservation"):
                db_mgr.add_reservation(
                    property_id=10001,
                    reservation_date='2026-07-04',
                    blocks=['block1', 'block1']
                )

        duplicate_check = next(
            call for call in mock_cur.execute.call_args_list
            if 'existing_block.block_id = ANY(%s)' in call.args[0]
        )
        self.assertEqual(duplicate_check.args[1], (10001, datetime.date(2026, 7, 4), [1]))
        self.assertFalse(any(
            'INSERT INTO key_fobs.clubhouse_reservations' in call.args[0]
            for call in mock_cur.execute.call_args_list
        ))

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_calendar_view_get_success(self, mock_get_db_mgr):
        import datetime
        self.set_logged_in(username='user1', role='Resident')
        mock_db = MagicMock()
        mock_db.list_reservations.return_value = [
            {
                'reservation_id': 1,
                'property_id': 10001,
                'reservation_date': datetime.date(2026, 8, 15),
                'from_time': datetime.time(8, 0),
                'to_time': datetime.time(12, 0),
                'created_at': datetime.datetime(2026, 8, 1, 10, 0),
                'event_type': 'Private Event',
                'address': '101 Main St',
                'owner_name': 'Jane Doe',
                'fee': 15.0,
                'early_setup': False,
                'reschedule_required': False
            }
        ]
        mock_get_db_mgr.return_value = mock_db

        response = self.client.get('/calendar?year=2026&month=8')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'August 2026', response.data)
        self.assertIn(b'101 Main St', response.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_calendar_view_month_navigation(self, mock_get_db_mgr):
        self.set_logged_in(username='user1', role='Resident')
        mock_db = MagicMock()
        mock_db.list_reservations.return_value = []
        mock_get_db_mgr.return_value = mock_db

        response = self.client.get('/calendar?year=2026&month=12')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'December 2026', response.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_calendar_embed_public_access(self, mock_get_db_mgr):
        mock_db = MagicMock()
        mock_db.list_reservations.return_value = []
        mock_get_db_mgr.return_value = mock_db

        # Public access without login
        response = self.client.get('/calendar/embed?year=2026&month=8')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Clubhouse Schedule', response.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_calendar_embed_light_theme(self, mock_get_db_mgr):
        mock_db = MagicMock()
        mock_db.list_reservations.return_value = []
        mock_get_db_mgr.return_value = mock_db

        response = self.client.get('/calendar/embed?year=2026&month=8&theme=light')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'data-theme="light"', response.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_add_reservation_community_organization_early_setup_rejected(self, mock_get_db_mgr):
        self.set_logged_in(username='operator1')
        mock_db = MagicMock()
        mock_db.add_reservation.side_effect = ValueError("Early set-up is not allowed for Community Organization events.")
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations', data={
            'property_id': '10001',
            'reservation_date': '2026-07-04',
            'event_type': 'Community Organization',
            'blocks': ['block1'],
            'early_setup': 'on'
        }, follow_redirects=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Early set-up is not allowed for Community Organization events.', response.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_add_reservation_early_setup_rejected_when_prior_reservation_exists(self, mock_get_db_mgr):
        self.set_logged_in(username='operator1')
        mock_db = MagicMock()
        mock_db.add_reservation.side_effect = ValueError("Early set-up is not allowed because another reservation exists in the previous 24 hours.")
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations', data={
            'property_id': '10001',
            'reservation_date': '2026-07-04',
            'blocks': ['block1'],
            'early_setup': 'on',
            'fobids_validated': 'true',
            'fob_1_acknowledged': 'true',
            'fob_2_acknowledged': 'true',
            'acknowledged_fob_1': '1001',
            'acknowledged_fob_2': '1002'
        }, follow_redirects=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Early set-up is not allowed because another reservation exists in the previous 24 hours.', response.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_delete_reservation_post(self, mock_get_db_mgr):
        self.set_logged_in(username='operator1')
        mock_db = MagicMock()
        mock_db.delete_reservation.return_value = True
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations/delete/1')
        self.assertEqual(response.status_code, 302)
        mock_db.delete_reservation.assert_called_once_with(1, username='operator1')

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_toggle_payment_post(self, mock_get_db_mgr):
        self.set_logged_in(username='operator1')
        mock_db = MagicMock()
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations/toggle_payment/1', data={
            'current_value': 'false'
        })
        self.assertEqual(response.status_code, 302)
        mock_db.update_reservation_status.assert_called_once_with(1, 'payment_made', True, username='operator1')

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_toggle_deposit_post(self, mock_get_db_mgr):
        self.set_logged_in(username='operator1')
        mock_db = MagicMock()
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations/toggle_deposit/1', data={
            'current_value': 'true'
        })
        self.assertEqual(response.status_code, 302)
        mock_db.update_reservation_status.assert_called_once_with(1, 'deposit_on_file', False, username='operator1')

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_toggle_agreement_post(self, mock_get_db_mgr):
        self.set_logged_in(username='operator1')
        mock_db = MagicMock()
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations/toggle_agreement/1', data={
            'current_value': 'false'
        })
        self.assertEqual(response.status_code, 302)
        mock_db.update_reservation_status.assert_called_once_with(1, 'agreement_received', True, username='operator1')

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_api_search_properties(self, mock_get_db_mgr):
        self.set_logged_in()
        mock_db = MagicMock()
        mock_db.search_properties.return_value = [
            {'property_id': 10001, 'address': '101 Main St', 'owner_name': 'John Doe'}
        ]
        mock_get_db_mgr.return_value = mock_db

        response = self.client.get('/api/properties/search?q=John')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, [{'property_id': 10001, 'address': '101 Main St', 'owner_name': 'John Doe'}])
        mock_db.search_properties.assert_called_once_with('John')


class TestClubhouseDoorIdConfiguration(unittest.TestCase):
    def setUp(self):
        self.mock_conn = MagicMock()
        self.mock_cursor = MagicMock()
        self.mock_conn.__enter__.return_value = self.mock_conn
        self.mock_conn.cursor.return_value.__enter__.return_value = self.mock_cursor

    @patch.dict(os.environ, {'CLUBHOUSE_DOOR_ID': '42'}, clear=False)
    def test_get_clubhouse_door_id_from_env(self):
        mgr = FobDatabaseManager.__new__(FobDatabaseManager)
        mgr.config = {'clubhouse': {'door_id': 10}}
        door_id = mgr.get_clubhouse_door_id()
        self.assertEqual(door_id, 42)

    @patch.dict(os.environ, {}, clear=True)
    def test_get_clubhouse_door_id_from_config_clubhouse_door_id(self):
        mgr = FobDatabaseManager.__new__(FobDatabaseManager)
        mgr.config = {'clubhouse': {'door_id': 7}}
        door_id = mgr.get_clubhouse_door_id()
        self.assertEqual(door_id, 7)

    @patch.dict(os.environ, {}, clear=True)
    def test_get_clubhouse_door_id_from_config_settings_clubhouse_door_id(self):
        mgr = FobDatabaseManager.__new__(FobDatabaseManager)
        mgr.config = {'settings': {'clubhouse_door_id': 9}}
        door_id = mgr.get_clubhouse_door_id()
        self.assertEqual(door_id, 9)

    @patch.dict(os.environ, {}, clear=True)
    def test_get_clubhouse_door_id_from_database_fee_config(self):
        mgr = FobDatabaseManager.__new__(FobDatabaseManager)
        mgr.config = {}
        mgr._get_connection = MagicMock(return_value=self.mock_conn)
        self.mock_cursor.fetchone.return_value = (5,)

        door_id = mgr.get_clubhouse_door_id()
        self.assertEqual(door_id, 5)
        self.mock_cursor.execute.assert_called_with(
            "SELECT fee_amount FROM key_fobs.reservation_fee_config WHERE config_key = 'clubhouse_door_id';"
        )

    @patch.dict(os.environ, {}, clear=True)
    def test_get_clubhouse_door_id_from_database_door_table(self):
        mgr = FobDatabaseManager.__new__(FobDatabaseManager)
        mgr.config = {}
        mgr._get_connection = MagicMock(return_value=self.mock_conn)
        # First query (fee_config) returns None, second query (door) returns row (3,)
        self.mock_cursor.fetchone.side_effect = [None, (3,)]

        door_id = mgr.get_clubhouse_door_id()
        self.assertEqual(door_id, 3)

    @patch.dict(os.environ, {}, clear=True)
    def test_get_clubhouse_door_id_fallback_default(self):
        mgr = FobDatabaseManager.__new__(FobDatabaseManager)
        mgr.config = {}
        mgr._get_connection = MagicMock(return_value=self.mock_conn)
        self.mock_cursor.fetchone.return_value = None

        door_id = mgr.get_clubhouse_door_id(default=12)
        self.assertEqual(door_id, 12)

    @patch.dict(os.environ, {}, clear=True)
    def test_add_reservation_uses_resolved_door_id(self):
        mgr = FobDatabaseManager.__new__(FobDatabaseManager)
        mgr.config = {'clubhouse': {'door_id': 8}}
        mgr._get_connection = MagicMock(return_value=self.mock_conn)
        mgr.has_deposit_on_file = MagicMock(return_value=True)
        mgr.list_reservation_blocks = MagicMock(return_value=[
            {'block_key': 'block1', 'block_id': 1, 'block_name': 'Block 1', 'start_time': '08:00:00', 'end_time': '12:00:00'}
        ])
        mgr.get_reservation_fee_config = MagicMock(return_value={'single_block_fee': 15.0})
        mgr.log_audit_action = MagicMock()

        self.mock_cursor.fetchall.return_value = []
        self.mock_cursor.fetchone.side_effect = [
            {'cnt': 0},  # HOA event check
            ('101 Main St',),  # property address
            (101,),  # RETURNING reservation_id
        ]

        res_id, displaced = mgr.add_reservation(
            property_id=10001,
            reservation_date='2026-08-01',
            blocks=['block1'],
            event_type='Private Event',
            door_id=None
        )

        self.assertEqual(res_id, 101)
        # Check that executed INSERT query received door_id=8
        executed_calls = self.mock_cursor.execute.call_args_list
        insert_call = [call for call in executed_calls if "INSERT INTO key_fobs.clubhouse_reservations" in str(call)]
        self.assertTrue(len(insert_call) > 0)
        insert_params = insert_call[0][0][1]
        self.assertIn(8, insert_params)


class TestMaintenanceActivity(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        app.config['WTF_CSRF_ENABLED'] = False
        app.secret_key = 'test_secret_key'
        self.client = app.test_client()
        self.mock_conn = MagicMock()
        self.mock_cursor = MagicMock()
        self.mock_conn.__enter__.return_value = self.mock_conn
        self.mock_conn.cursor.return_value.__enter__.return_value = self.mock_cursor

    def set_logged_in(self, username='operator1', role='ManagementCo'):
        with self.client.session_transaction() as sess:
            sess['username'] = username
            sess['role'] = role

    def test_add_maintenance_reservation_db(self):
        mgr = FobDatabaseManager.__new__(FobDatabaseManager)
        mgr.config = {'clubhouse': {'door_id': 3}}
        mgr._get_connection = MagicMock(return_value=self.mock_conn)
        mgr.has_deposit_on_file = MagicMock(return_value=False)
        mgr.list_reservation_blocks = MagicMock(return_value=[])
        mgr.log_audit_action = MagicMock()

        self.mock_cursor.fetchall.return_value = []
        self.mock_cursor.fetchone.side_effect = [
            {'cnt': 0},  # HOA event check
            ('101 Main St',),  # address
            (205,),  # RETURNING reservation_id
        ]

        res_id, displaced = mgr.add_reservation(
            property_id=10001,
            reservation_date='2026-08-15',
            from_time='08:30:00',
            to_time='11:30:00',
            event_type='Maintenance',
            event_description='Fix clubhouse door hinge',
            door_id=2,
            vendor_name='Fast Hardware Repair'
        )

        self.assertEqual(res_id, 205)
        self.assertEqual(displaced, [])

        executed_calls = self.mock_cursor.execute.call_args_list
        insert_call = [call for call in executed_calls if "INSERT INTO key_fobs.clubhouse_reservations" in str(call)]
        self.assertTrue(len(insert_call) > 0)
        params = insert_call[0][0][1]

        # Verify: fee is 0.00, early_setup is False, payment_made is False, deposit is False, agreement is False
        # params: (property_id, reservation_date, from_time_val, to_time_val, payment_made, deposit_on_file, agreement_received, fee_per_block, early_setup, event_type, event_name, event_description, door_id, vendor_name)
        self.assertEqual(params[4], False)  # payment_made
        self.assertEqual(params[5], False)  # deposit_on_file
        self.assertEqual(params[6], False)  # agreement_received
        self.assertEqual(params[7], 0.00)   # fee_per_block
        self.assertEqual(params[8], False)  # early_setup
        self.assertEqual(params[9], 'Maintenance')  # event_type
        self.assertEqual(params[10], 'Maintenance: Fast Hardware Repair')  # event_name
        self.assertEqual(params[11], 'Fix clubhouse door hinge')  # event_description
        self.assertEqual(params[12], 2)  # door_id
        self.assertEqual(params[13], 'Fast Hardware Repair')  # vendor_name

    @patch('HOA_OS_Application.web_app.app.trigger_gcal_sync')
    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_post_maintenance_reservation_route(self, mock_get_db_mgr, mock_gcal):
        self.set_logged_in(username='admin', role='ManagementCo')
        mock_db = MagicMock()
        mock_db.list_properties.return_value = [{'property_id': 10001, 'address': '101 Main St'}]
        mock_db.add_reservation.return_value = (501, [])
        mock_db.get_door_details.return_value = [
            {'door_id': 2, 'door_no': 2, 'door_desc': 'Clubhouse Front'}
        ]
        mock_get_db_mgr.return_value = mock_db

        response = self.client.post('/reservations', data={
            'event_type': 'Maintenance',
            'reservation_date': '2026-09-12',
            'door_id': '2',
            'vendor_name': 'Cool Air HVAC',
            'from_time': '09:00',
            'to_time': '13:00',
            'event_description': 'Seasonal AC inspection',
            'payment_made': 'on',  # even if sent, should be ignored/set to False
            'early_setup': 'on'
        })

        self.assertEqual(response.status_code, 302)
        mock_db.add_reservation.assert_called_once_with(
            property_id=10001,
            reservation_date='2026-09-12',
            from_time='09:00',
            to_time='13:00',
            blocks=None,
            early_setup=False,
            fee=0.00,
            payment_made=False,
            deposit_on_file=False,
            agreement_received=False,
            event_type='Maintenance',
            user_role='ManagementCo',
            event_name='Maintenance: Cool Air HVAC',
            event_description='Seasonal AC inspection',
            door_id=2,
            username='admin',
            vendor_name='Cool Air HVAC'
        )

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_reservations_page_displays_maintenance(self, mock_get_db_mgr):
        self.set_logged_in()
        mock_db = MagicMock()
        mock_db.list_reservations.return_value = [
            {
                'reservation_id': 10,
                'property_id': 10001,
                'reservation_date': '2026-09-20',
                'from_time': '08:00:00',
                'to_time': '12:00:00',
                'payment_made': False,
                'deposit_on_file': False,
                'agreement_received': False,
                'fee': 0.00,
                'early_setup': False,
                'event_type': 'Maintenance',
                'event_name': 'Maintenance: Pool Tech',
                'event_description': 'Annual pool pump maintenance',
                'vendor_name': 'Pool Tech',
                'door_id': 1,
                'door_desc': 'Pool Gate',
                'address': 'Clubhouse Facility',
                'owner_name': 'Pool Tech'
            }
        ]
        mock_db.list_properties.return_value = [{'property_id': 10001, 'address': '101 Main St', 'owner_name': 'John Doe'}]
        mock_db.list_reservation_blocks.return_value = []
        mock_db.get_reservation_fee_config.return_value = {'single_block_fee': 15.0, 'multi_block_fee': 30.0}
        mock_db.get_door_details.return_value = [
            {'door_id': 1, 'door_no': 1, 'door_desc': 'Pool Gate'},
            {'door_id': 3, 'door_no': 1, 'door_desc': 'Clubhouse Door, Front'}
        ]
        mock_db.get_clubhouse_door_id.return_value = 3
        mock_get_db_mgr.return_value = mock_db

        response = self.client.get('/reservations')
        self.assertEqual(response.status_code, 200)
        # Verify Maintenance option in select
        self.assertIn(b'<option value="Maintenance">Maintenance</option>', response.data)
        # Verify Door selection exists
        self.assertIn(b'Door Selection', response.data)
        self.assertIn(b'Pool Gate', response.data)
        # Verify Vendor Name field exists
        self.assertIn(b'Vendor Name', response.data)
        # Verify Maintenance badge and vendor name in table
        self.assertIn(b'Maintenance', response.data)
        self.assertIn(b'Pool Tech', response.data)
        # Verify payment, deposit, agreement show N/A for maintenance
        self.assertIn(b'N/A', response.data)

    @patch('HOA_OS_Application.web_app.db_manager.FobDatabaseManager._get_connection')
    def test_list_audit_logs_limit_15(self, mock_get_conn):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_cur.fetchall.return_value = [{'log_id': 1, 'username': 'admin', 'action': 'Login'}]
        mock_get_conn.return_value = mock_conn

        db = FobDatabaseManager(conn_str="fake_conn")
        logs = db.list_audit_logs()
        self.assertEqual(len(logs), 1)

        # Verify SQL executed with limit 15 by default
        executed_query, params = mock_cur.execute.call_args[0]
        self.assertIn('LIMIT %s', executed_query)
        self.assertEqual(params, (15,))

    @patch('HOA_OS_Application.web_app.db_manager.FobDatabaseManager._get_connection')
    def test_list_reservations_future_only_by_default(self, mock_get_conn):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_cur.fetchall.return_value = []
        mock_get_conn.return_value = mock_conn

        db = FobDatabaseManager(conn_str="fake_conn")
        db.list_reservations()

        executed_query = mock_cur.execute.call_args[0][0]
        self.assertIn('WHERE r.reservation_date >= CURRENT_DATE', executed_query)

    @patch('HOA_OS_Application.web_app.db_manager.FobDatabaseManager._get_connection')
    def test_list_reservations_all_when_future_only_false(self, mock_get_conn):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_cur.fetchall.return_value = []
        mock_get_conn.return_value = mock_conn

        db = FobDatabaseManager(conn_str="fake_conn")
        db.list_reservations(future_only=False)

        executed_query = mock_cur.execute.call_args[0][0]
        self.assertNotIn('WHERE r.reservation_date >= CURRENT_DATE', executed_query)


if __name__ == '__main__':
    unittest.main()

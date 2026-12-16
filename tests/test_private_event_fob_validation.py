"""
Unit tests for Private Event Keyfob ID Validation Modal, Refusal Warning,
Status Switch, and PostgreSQL Audit Logging.
"""
import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

try:
    import psycopg2
except ImportError:
    sys.modules['psycopg2'] = MagicMock()
    sys.modules['psycopg2.extras'] = MagicMock()

try:
    import werkzeug
except ImportError:
    mock_wz = MagicMock()
    sys.modules['werkzeug'] = mock_wz
    sys.modules['werkzeug.security'] = mock_wz

from HOA_OS_Application.web_app.db_manager import FobDatabaseManager

try:
    from HOA_OS_Application.web_app.app import (
        app,
        _validate_private_event_fob_state,
    )
    FLASK_AVAILABLE = True
except ImportError:
    FLASK_AVAILABLE = False

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
EXACT_REFUSAL_TEXT = (
    "By not verifying the FobIDs, the scheduler assumes responsibility "
    "for a lock-out resulting from data errors on the event date"
)


class TestDatabaseFobValidationAndAudit(unittest.TestCase):
    def _make_manager(self):
        return FobDatabaseManager(conn_str="postgresql://test/test", config={})

    def test_get_property_keyfobs_returns_sorted_fobs(self):
        mgr = self._make_manager()
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_cur.fetchone.return_value = {
            'property_id': 10001,
            'address': '101 Main St',
            'owner_name': 'Jane Doe',
        }
        mock_cur.fetchall.return_value = [{'fob_id': 111111}, {'fob_id': 222222}]

        with patch.object(mgr, '_get_connection', return_value=mock_conn):
            result = mgr.get_property_keyfobs(10001)

        self.assertEqual(result['property_id'], 10001)
        self.assertEqual(result['address'], '101 Main St')
        self.assertEqual(result['keyfobids'], [111111, 222222])

    def test_get_property_keyfobs_not_found(self):
        mgr = self._make_manager()
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_cur.fetchone.return_value = None

        with patch.object(mgr, '_get_connection', return_value=mock_conn):
            result = mgr.get_property_keyfobs(99999)

        self.assertIsNone(result)

    def _run_add_reservation(self, event_type='Private Event', fobids_validated=False,
                             fob_acknowledgement=None, fob_validation_refused=False):
        mgr = self._make_manager()
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        # Cursor fetch sequence inside add_reservation:
        # - For non-HOA-board events (Private Event, Maintenance):
        #   1. HOA conflict count (RealDictCursor) -> {'cnt': 0}
        #   2. address lookup -> ('101 Main St',)
        #   3. INSERT ... RETURNING reservation_id -> (42,)
        # - For HOA board events (Association Business, Board of Directors, Social Event):
        #   1. address lookup -> ('101 Main St',)
        #   2. INSERT ... RETURNING reservation_id -> (42,)
        if event_type in ('HOA Event', 'Association Business', 'Board of Directors', 'Social Event'):
            mock_cur.fetchone.side_effect = [('101 Main St',), (42,)]
        else:
            mock_cur.fetchone.side_effect = [{'cnt': 0}, ('101 Main St',), (42,)]
        mock_cur.fetchall.return_value = []

        with patch.object(mgr, '_get_connection', return_value=mock_conn), \
             patch.object(mgr, 'get_clubhouse_door_id', return_value=3), \
             patch.object(mgr, 'has_deposit_on_file', return_value=True), \
             patch.object(mgr, 'list_reservation_blocks', return_value=[
                 {'block_id': 1, 'block_key': 'block1', 'block_name': 'Block 1: Morning',
                  'start_time': '08:00:00', 'end_time': '12:00:00'}
             ]), \
             patch.object(mgr, 'get_reservation_fee_config', return_value={
                 'single_block_fee': 15.0, 'multi_block_fee': 30.0, 'early_setup_fee': 15.0
             }):
            res_id, displaced = mgr.add_reservation(
                property_id=10001,
                reservation_date='2026-08-15',
                blocks=['block1'],
                event_type=event_type,
                username='scheduler_alice',
                fobids_validated=fobids_validated,
                fob_acknowledgement=fob_acknowledgement,
                fob_validation_refused=fob_validation_refused,
            )
        return res_id, displaced, mock_conn, mock_cur

    def test_private_event_validated_commits_reservation_and_audit_atomically(self):
        ack = {
            'fob_1_acknowledged': True,
            'fob_2_acknowledged': True,
            'keyfobids': [123456, 654321],
            'acknowledged_by': 'scheduler_alice',
            'acknowledged_at_utc': '2026-08-01T14:00:00+00:00',
        }
        res_id, _displaced, mock_conn, mock_cur = self._run_add_reservation(
            event_type='Private Event',
            fobids_validated=True,
            fob_acknowledgement=ack,
            fob_validation_refused=False,
        )

        self.assertEqual(res_id, 42)
        mock_conn.commit.assert_called_once()

        # Verify reservation insert persisted fobids_validated=True
        res_inserts = [
            call for call in mock_cur.execute.call_args_list
            if 'INSERT INTO key_fobs.clubhouse_reservations' in call[0][0]
        ]
        self.assertEqual(len(res_inserts), 1)
        self.assertIn('fobids_validated', res_inserts[0][0][0])
        self.assertTrue(res_inserts[0][0][1][-1])

        # Verify PRIVATE_EVENT_FOB_ACKNOWLEDGED audit row executed in same transaction
        audit_inserts = [
            call for call in mock_cur.execute.call_args_list
            if 'INSERT INTO key_fobs.audit_logs' in call[0][0]
            and len(call[0][1]) >= 2
            and call[0][1][1] == 'PRIVATE_EVENT_FOB_ACKNOWLEDGED'
        ]
        self.assertEqual(len(audit_inserts), 1)
        params = audit_inserts[0][0][1]
        self.assertEqual(params[0], 'scheduler_alice')
        self.assertEqual(params[1], 'PRIVATE_EVENT_FOB_ACKNOWLEDGED')
        self.assertEqual(params[3], 42)
        self.assertEqual(params[4], 10001)
        meta = json.loads(params[5])
        self.assertTrue(meta['fobids_validated'])
        self.assertTrue(meta['fob_1_acknowledged'])
        self.assertTrue(meta['fob_2_acknowledged'])
        self.assertEqual(meta['keyfobids'], [123456, 654321])
        self.assertEqual(meta['acknowledged_by'], 'scheduler_alice')
        self.assertIn('acknowledged_at_utc', meta)

    def test_private_event_refused_commits_reservation_and_refusal_audit_atomically(self):
        res_id, _displaced, mock_conn, mock_cur = self._run_add_reservation(
            event_type='Private Event',
            fobids_validated=False,
            fob_acknowledgement=None,
            fob_validation_refused=True,
        )

        self.assertEqual(res_id, 42)
        mock_conn.commit.assert_called_once()

        # Reservation persisted with fobids_validated=False
        res_inserts = [
            call for call in mock_cur.execute.call_args_list
            if 'INSERT INTO key_fobs.clubhouse_reservations' in call[0][0]
        ]
        self.assertEqual(len(res_inserts), 1)
        self.assertFalse(res_inserts[0][0][1][-1])

        # Refusal audit row written in same transaction
        audit_inserts = [
            call for call in mock_cur.execute.call_args_list
            if 'INSERT INTO key_fobs.audit_logs' in call[0][0]
            and len(call[0][1]) >= 2
            and call[0][1][1] == 'PRIVATE_EVENT_FOB_VALIDATION_REFUSED'
        ]
        self.assertEqual(len(audit_inserts), 1)
        params = audit_inserts[0][0][1]
        self.assertEqual(params[0], 'scheduler_alice')
        self.assertEqual(params[1], 'PRIVATE_EVENT_FOB_VALIDATION_REFUSED')
        self.assertEqual(params[3], 42)
        self.assertEqual(params[4], 10001)
        meta = json.loads(params[5])
        self.assertFalse(meta['fobids_validated'])
        self.assertTrue(meta['fob_validation_refused'])
        self.assertTrue(meta['lockout_responsibility_accepted'])
        self.assertEqual(meta['refused_by'], 'scheduler_alice')
        self.assertEqual(meta['disclaimer_text'], EXACT_REFUSAL_TEXT)

    def test_non_private_event_skips_fob_audit_rows(self):
        for event_type in ('Association Business', 'Board of Directors', 'Social Event', 'Maintenance'):
            res_id, _displaced, _conn, mock_cur = self._run_add_reservation(
                event_type=event_type,
                fobids_validated=False,
                fob_acknowledgement=None,
                fob_validation_refused=False,
            )
            self.assertEqual(res_id, 42)
            fob_audits = [
                call for call in mock_cur.execute.call_args_list
                if 'INSERT INTO key_fobs.audit_logs' in call[0][0]
                and len(call[0][1]) >= 2
                and str(call[0][1][1]).startswith('PRIVATE_EVENT_FOB_')
            ]
            self.assertEqual(fob_audits, [], f"Unexpected fob audit row for {event_type}")

    def test_update_reservation_fob_validation_writes_audit_atomically(self):
        mgr = self._make_manager()
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.__enter__.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_cur.fetchone.return_value = (10001, '101 Main St', 'Private Event')

        ack = {
            'fob_1_acknowledged': True,
            'fob_2_acknowledged': True,
            'keyfobids': [7001, 7002],
            'acknowledged_by': 'manager_bob',
            'acknowledged_at_utc': '2026-08-01T15:00:00+00:00',
        }
        with patch.object(mgr, '_get_connection', return_value=mock_conn):
            updated = mgr.update_reservation_fob_validation(
                reservation_id=55,
                fobids_validated=True,
                username='manager_bob',
                fob_acknowledgement=ack,
            )

        self.assertTrue(updated)
        mock_conn.commit.assert_called_once()
        audit_inserts = [
            call for call in mock_cur.execute.call_args_list
            if 'INSERT INTO key_fobs.audit_logs' in call[0][0]
            and call[0][1][1] == 'PRIVATE_EVENT_FOB_ACKNOWLEDGED'
        ]
        self.assertEqual(len(audit_inserts), 1)
        meta = json.loads(audit_inserts[0][0][1][5])
        self.assertEqual(meta['keyfobids'], [7001, 7002])
        self.assertEqual(meta['reservation_id'], 55)


@unittest.skipUnless(FLASK_AVAILABLE, "Flask not installed in bare test environment")
class TestFlaskPrivateEventFobRoutes(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        app.secret_key = 'test_secret'
        self.client = app.test_client()
        with self.client.session_transaction() as sess:
            sess['username'] = 'scheduler_alice'
            sess['role'] = 'ManagementCo'

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_keyfob_lookup_endpoints(self, mock_get_db_mgr):
        mock_db = MagicMock()
        mock_db.get_property_keyfobs.return_value = {
            'property_id': 10001,
            'address': '101 Main St',
            'owner_name': 'Jane Doe',
            'keyfobids': [111111, 222222],
        }
        mock_get_db_mgr.return_value = mock_db

        for url in ('/api/properties/10001/keyfobs', '/api/addresses/10001/keyfobs'):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body['keyfobids'], [111111, 222222])
            self.assertTrue(body['has_required_keyfobs'])

    @patch('HOA_OS_Application.web_app.app.trigger_gcal_sync')
    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_api_reservations_rejects_unvalidated_non_refused_private_event(self, mock_get_db_mgr, _mock_gcal):
        mock_db = MagicMock()
        mock_get_db_mgr.return_value = mock_db

        resp = self.client.post('/api/reservations', json={
            'property_id': 10001,
            'reservation_date': '2026-08-15',
            'event_type': 'Private Event',
            'blocks': ['block1'],
        })
        self.assertEqual(resp.status_code, 400)
        mock_db.add_reservation.assert_not_called()

    @patch('HOA_OS_Application.web_app.app.trigger_gcal_sync')
    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_api_reservations_accepts_validated_private_event(self, mock_get_db_mgr, _mock_gcal):
        mock_db = MagicMock()
        mock_db.add_reservation.return_value = (101, [])
        mock_get_db_mgr.return_value = mock_db

        resp = self.client.post('/api/reservations', json={
            'property_id': 10001,
            'reservation_date': '2026-08-15',
            'event_type': 'Private Event',
            'blocks': ['block1'],
            'fobids_validated': True,
            'fob_1_acknowledged': True,
            'fob_2_acknowledged': True,
            'keyfobids': [111111, 222222],
        })
        self.assertEqual(resp.status_code, 201)
        body = resp.get_json()
        self.assertTrue(body['fobids_validated'])
        self.assertFalse(body['fob_validation_refused'])
        kwargs = mock_db.add_reservation.call_args.kwargs
        self.assertTrue(kwargs['fobids_validated'])
        self.assertFalse(kwargs['fob_validation_refused'])
        self.assertEqual(kwargs['fob_acknowledgement']['keyfobids'], [111111, 222222])

    @patch('HOA_OS_Application.web_app.app.trigger_gcal_sync')
    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_api_reservations_accepts_refused_private_event(self, mock_get_db_mgr, _mock_gcal):
        mock_db = MagicMock()
        mock_db.add_reservation.return_value = (102, [])
        mock_get_db_mgr.return_value = mock_db

        resp = self.client.post('/api/reservations', json={
            'property_id': 10001,
            'reservation_date': '2026-08-15',
            'event_type': 'Private Event',
            'blocks': ['block1'],
            'fobids_validated': False,
            'fob_validation_refused': True,
        })
        self.assertEqual(resp.status_code, 201)
        body = resp.get_json()
        self.assertFalse(body['fobids_validated'])
        self.assertTrue(body['fob_validation_refused'])
        kwargs = mock_db.add_reservation.call_args.kwargs
        self.assertFalse(kwargs['fobids_validated'])
        self.assertTrue(kwargs['fob_validation_refused'])

    @patch('HOA_OS_Application.web_app.app.trigger_gcal_sync')
    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_api_reservations_bypasses_check_for_non_private_events(self, mock_get_db_mgr, _mock_gcal):
        mock_db = MagicMock()
        mock_db.add_reservation.return_value = (103, [])
        mock_get_db_mgr.return_value = mock_db

        resp = self.client.post('/api/reservations', json={
            'property_id': 10001,
            'reservation_date': '2026-08-15',
            'event_type': 'Board of Directors',
            'event_name': 'Monthly Board Meeting',
            'blocks': ['block1'],
        })
        self.assertEqual(resp.status_code, 201)
        mock_db.add_reservation.assert_called_once()


class TestMigrationAndTemplateContracts(unittest.TestCase):
    def test_migration_adds_fobids_validated_and_audit_metadata(self):
        mig_path = os.path.join(REPO_ROOT, 'init', '13_audit_logs_metadata.sql')
        with open(mig_path, 'r', encoding='utf-8') as fh:
            sql = fh.read()
        self.assertIn('fobids_validated BOOLEAN NOT NULL DEFAULT FALSE', sql)
        self.assertIn('reservation_id INT', sql)
        self.assertIn('property_id INT', sql)
        self.assertIn('metadata JSONB', sql)

    def test_uhppoted_views_and_triggers_unaffected_by_fobcheck(self):
        for rel in ('init/10_uhppoted.sql', 'SQL/uhppoted.sql'):
            with open(os.path.join(REPO_ROOT, rel), 'r', encoding='utf-8') as fh:
                sql = fh.read()
            self.assertNotIn('fobids_validated', sql, f"{rel} should not depend on fobids_validated")

        for rel in ('init/11_uhppoted_updates_triggers.sql', 'SQL/uhppoted_updates_triggers.sql'):
            with open(os.path.join(REPO_ROOT, rel), 'r', encoding='utf-8') as fh:
                sql = fh.read()
            self.assertIn('AFTER INSERT OR UPDATE OF', sql)
            self.assertNotIn('fobids_validated', sql, f"{rel} should not fire uhppoted_updates on fobids_validated")

    def test_reservations_template_has_switch_modals_and_exact_refusal_warning(self):
        tpl_path = os.path.join(
            REPO_ROOT, 'HOA_OS_Application', 'web_app', 'templates', 'reservations.html'
        )
        with open(tpl_path, 'r', encoding='utf-8') as fh:
            html = fh.read()
        self.assertIn('id="fobIdsValidatedSwitch"', html)
        self.assertIn('id="privateEventFobModal"', html)
        self.assertIn('id="fobRefusalWarningModal"', html)
        self.assertIn('id="fobCheck1"', html)
        self.assertIn('id="fobCheck2"', html)
        self.assertIn('Confirm &amp; Continue', html)
        self.assertIn('Proceed &amp; Schedule', html)
        self.assertIn(EXACT_REFUSAL_TEXT, html)


if __name__ == '__main__':
    unittest.main()

import unittest
from unittest.mock import MagicMock, patch
from datetime import datetime, time as dt_time

from HOA_OS_Application.archive.update_access_v2 import (
    AccessSynchronizer,
    start_thread_safe_scheduler,
    main
)
from HOA_OS_Application.archive.api_client import ApiClient


@unittest.skip("Archived legacy BeSeen/ApiClient update_access_v2 module; superseded by native UHPPOTE watcher.py")
class TestAccessSynchronizerV2(unittest.TestCase):

    def setUp(self):
        self.username = 'admin'
        self.password = 'password'
        self.db_config = 'postgresql://db'
        
        self.patcher = patch('HOA_OS_Application.archive.update_access_v2.FobDatabaseManager')
        self.mock_db_mgr_class = self.patcher.start()
        self.mock_db_mgr = self.mock_db_mgr_class.return_value
        self.sync = AccessSynchronizer(self.username, self.password, self.db_config)
        self.sync.db_mgr = self.mock_db_mgr

    def tearDown(self):
        self.patcher.stop()

    def test_extract_cidr(self):
        self.assertEqual(self.sync.extract_cidr("http://69.21.119.147"), "69.21.119.147/32")
        self.assertEqual(self.sync.extract_cidr("https://192.168.1.10:8080"), "192.168.1.10/32")

    def test_parse_door_name(self):
        self.assertEqual(self.sync.parse_door_name("Door 01"), 1)
        self.assertEqual(self.sync.parse_door_name("Door 12"), 12)
        self.assertEqual(self.sync.parse_door_name("Door A"), None)
        self.assertEqual(self.sync.parse_door_name(""), None)
        self.assertEqual(self.sync.parse_door_name(None), None)

    @patch('HOA_OS_Application.archive.update_access_v2.time.sleep')
    @patch.object(AccessSynchronizer, 'get_expected_permissions', return_value={1: True, 2: False})
    def test_new_fob_permissions_use_fob_id(self, _mock_expected_perms, _mock_sleep):
        controller_url = 'http://69.21.119.147'
        self.mock_db_mgr.list_fobs.return_value = [{'fob_id': 2001}]
        self.mock_db_mgr.get_owner_for_fobid.return_value = 'Alice Owner'

        api_client = MagicMock()
        api_client.get_fob_record_id.return_value = None
        api_client.add_fob.return_value = {'record_id': 31}
        api_client.update_fob_permissions.return_value = {'status': 'success'}
        self.sync.api_client = api_client

        self.sync.synchronize_access(controller_url, throttle_delay=0)

        api_client.update_fob_permissions.assert_called_once_with(
            2001,
            [(1, True), (2, False), (3, False), (4, False)],
            controller_url=controller_url
        )

    @patch.object(AccessSynchronizer, 'get_expected_permissions')
    @patch('HOA_OS_Application.archive.update_access_v2.time.sleep')
    def test_synchronize_access_thread_safe(self, _mock_sleep, mock_get_expected_perms):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        self.mock_db_mgr._get_connection.return_value.__enter__.return_value = mock_conn

        self.mock_db_mgr.list_fobs.return_value = [
            {'fob_id': 1001},
            {'fob_id': 1002}
        ]
        self.mock_db_mgr.get_owner_for_fobid.return_value = "Bob Owner"

        api_client = MagicMock(spec=ApiClient)
        api_client.get_fob_record_id.side_effect = [21, None]
        api_client.get_permissions_record.return_value = [
            ["21", "1001", "Door 01", "Allow", "url"],
            ["21", "1001", "Door 02", "Allow", "url"]
        ]
        api_client.add_fob.return_value = {'record_id': 22}
        api_client.update_fob_permissions.return_value = {'status': 'success'}
        self.sync.api_client = api_client

        mock_get_expected_perms.side_effect = [
            {1: True, 2: False},
            {1: True, 2: True}
        ]

        res = self.sync.synchronize_access('http://69.21.119.147', throttle_delay=0)
        
        self.assertEqual(res, 2)
        self.assertEqual(api_client.update_fob_permissions.call_count, 2)

    @patch.object(AccessSynchronizer, 'get_expected_permissions')
    @patch('HOA_OS_Application.archive.update_access_v2.time.sleep')
    def test_synchronize_access_with_custom_api_client(self, _mock_sleep, mock_get_expected_perms):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        self.mock_db_mgr._get_connection.return_value.__enter__.return_value = mock_conn

        self.mock_db_mgr.list_fobs.return_value = [{'fob_id': 2001}]

        mock_api_client = MagicMock(spec=ApiClient)
        mock_api_client.get_fob_record_id.return_value = 31
        mock_api_client.get_permissions_record.return_value = [
            ["31", "2001", "Door 01", "Allow", "url"]
        ]
        mock_api_client.update_fob_permissions.return_value = {'status': 'success'}

        mock_get_expected_perms.return_value = {1: False}

        sync_api = AccessSynchronizer(self.username, self.password, self.db_config, api_client=mock_api_client)
        sync_api.db_mgr = self.mock_db_mgr

        res = sync_api.synchronize_access('http://69.21.119.147', throttle_delay=0)

        self.assertEqual(res, 1)
        mock_api_client.get_fob_record_id.assert_called_once_with(
            2001,
            controller_url='http://69.21.119.147'
        )
        mock_api_client.update_fob_permissions.assert_called_once_with(
            2001,
            [(1, False)],
            controller_url='http://69.21.119.147'
        )

    @patch.object(AccessSynchronizer, 'run_controller_sync_loop')
    def test_start_scheduler_threads_creates_isolated_threads(self, mock_loop):
        urls = ['http://69.21.119.147', 'http://69.21.119.148']
        threads = self.sync.start_scheduler_threads(urls, limit_changes=5)
        
        self.assertEqual(len(threads), 2)
        for t in threads:
            self.assertTrue(t.daemon)
            self.assertTrue(t.name.startswith("SyncThread-"))

    @patch.object(AccessSynchronizer, 'run_controller_sync_loop')
    def test_start_thread_safe_scheduler_function(self, mock_loop):
        urls = ['http://69.21.119.147', 'http://69.21.119.148']
        threads = start_thread_safe_scheduler(urls, {'settings': {'postgres_connect_string': 'postgresql://db'}}, 'admin', 'password', limit_changes=5)
        
        self.assertEqual(len(threads), 2)
        for t in threads:
            self.assertTrue(t.daemon)
            self.assertTrue(t.name.startswith("Sync-"))

    @patch('HOA_OS_Application.archive.update_access_v2.time.sleep')
    @patch('HOA_OS_Application.archive.update_access_v2.collect_metrics_stats')
    @patch('HOA_OS_Application.archive.update_access_v2.load_config')
    @patch.object(AccessSynchronizer, 'execute_action')
    def test_main_run_once_threads(self, mock_sync_access, mock_load_config, mock_collect_metrics, mock_sleep):
        mock_load_config.return_value = {
            'settings': {
                'postgres_connect_string': 'postgresql://db',
                'username': 'admin',
                'password': 'password',
                'controller_urls': ['http://69.21.119.147', 'http://69.21.119.148']
            }
        }
        
        main(argv=[])
        
        self.assertEqual(mock_sync_access.call_count, 2)
        mock_sync_access.assert_any_call('http://69.21.119.147', limit_changes=None)
        mock_sync_access.assert_any_call('http://69.21.119.148', limit_changes=None)


if __name__ == '__main__':
    unittest.main()

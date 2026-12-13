"""
Contract tests for HOA_OS_Application.archive.api_client.ApiClient.

Verifies each method calls the correct BeSeen REST endpoint (URL, verb, payload)
and handles failures gracefully. No network access is performed.
"""
import unittest
from unittest.mock import MagicMock, patch

from HOA_OS_Application.archive.api_client import ApiClient
from HOA_OS_Application.archive.exceptions import ExternalSystemError

BASE = 'http://beseen-api.test:5000'
CTRL = 'http://10.0.0.5'


def _resp(status=200, payload=None, text=''):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = payload or {}
    r.text = text
    return r


class TestApiClient(unittest.TestCase):
    def setUp(self):
        self.client = ApiClient(api_url=BASE + '/', timeout=3, config={})

    def test_base_url_resolution(self):
        self.assertEqual(self.client.api_url, BASE)
        with patch.dict('os.environ', {'BESEEN_API_URL': 'http://env:1'}, clear=True):
            self.assertEqual(ApiClient(config={}).api_url, 'http://env:1')
        with patch.dict('os.environ', {}, clear=True):
            self.assertEqual(ApiClient(config={'settings': {'api_url': 'http://cfg:2'}}).api_url, 'http://cfg:2')
            self.assertEqual(
                ApiClient(config={'settings': {'api_server': {'host': 'api-host', 'port': 5001}}}).api_url,
                'http://api-host:5001'
            )
            self.assertEqual(ApiClient(config={}).api_url, 'http://beseen-api:5000')

    @patch('HOA_OS_Application.archive.api_client.requests.get')
    def test_get_fob_record_id(self, mock_get):
        mock_get.return_value = _resp(200, {'status': 'success', 'record_id': 42})
        self.assertEqual(self.client.get_fob_record_id(1234, controller_url=CTRL), 42)
        mock_get.assert_called_once_with(f"{BASE}/api/fob/record_id",
                                         params={'controller_url': CTRL, 'fob_id': 1234}, timeout=3)

    @patch('HOA_OS_Application.archive.api_client.requests.get')
    def test_get_fob_record_id_not_found(self, mock_get):
        mock_get.return_value = _resp(404, {'status': 'error'})
        self.assertIsNone(self.client.get_fob_record_id(1234))

    @patch('HOA_OS_Application.archive.api_client.requests.get', side_effect=ConnectionError('down'))
    def test_get_fob_record_id_network_error(self, _):
        self.assertIsNone(self.client.get_fob_record_id(1234))

    @patch('HOA_OS_Application.archive.api_client.requests.post')
    def test_add_fob(self, mock_post):
        mock_post.return_value = _resp(201, {'status': 'success', 'record_id': 7})
        res = self.client.add_fob(55, 'Jane Doe', controller_url=CTRL)
        self.assertEqual(res['record_id'], 7)
        mock_post.assert_called_once_with(f"{BASE}/api/fob/add",
                                          json={'fob_id': 55, 'owner_name': 'Jane Doe', 'controller_url': CTRL},
                                          timeout=3)

    @patch('HOA_OS_Application.archive.api_client.requests.post')
    def test_add_fob_failure(self, mock_post):
        mock_post.return_value = _resp(500, text='boom')
        self.assertIsNone(self.client.add_fob(55))

    @patch('HOA_OS_Application.archive.api_client.requests.delete')
    def test_delete_fob(self, mock_del):
        mock_del.return_value = _resp(200, {'status': 'success', 'deleted': True})
        self.assertEqual(self.client.delete_fob(55, controller_url=CTRL)['status'], 'success')
        mock_del.assert_called_once_with(
            f"{BASE}/api/fob/delete",
            json={'fob_id': 55, 'controller_url': CTRL},
            timeout=3
        )

    @patch('HOA_OS_Application.archive.api_client.requests.put')
    def test_update_fob_permissions_normalizes(self, mock_put):
        mock_put.return_value = _resp(200, {'status': 'success'})
        self.client.update_fob_permissions(9, [(1, True), (2, False)], controller_url=CTRL)
        payload = mock_put.call_args.kwargs['json']
        self.assertEqual(mock_put.call_args.args[0], f"{BASE}/api/fob/permissions")
        self.assertEqual(payload, {'fob_id': 9, 'permissions': [[1, True], [2, False]], 'controller_url': CTRL})

        self.client.update_fob_permissions(9, {'3': 1})
        self.assertEqual(mock_put.call_args.kwargs['json']['permissions'], [[3, True]])

    @patch('HOA_OS_Application.archive.api_client.requests.get')
    def test_get_permissions_record(self, mock_get):
        rows = [[9, 55, 'Door 01', 'Allow']]
        mock_get.return_value = _resp(200, {'status': 'success', 'live_permissions': rows})
        self.assertEqual(self.client.get_permissions_record(55, controller_url=CTRL), rows)
        mock_get.assert_called_once_with(f"{BASE}/api/fob/permissions",
                                         params={'controller_url': CTRL, 'fob_id': 55}, timeout=3)

    @patch('HOA_OS_Application.archive.api_client.requests.get')
    def test_get_permissions_record_error_returns_none(self, mock_get):
        mock_get.return_value = _resp(500)
        self.assertIsNone(self.client.get_permissions_record(55))

    @patch('HOA_OS_Application.archive.api_client.requests.get')
    def test_get_controller_fobs_paginates(self, mock_get):
        mock_get.side_effect = [
            _resp(200, {'fobs': [{'record_id': 1, 'fob_id': 10}], 'has_more': True, 'next_cursor': 2}),
            _resp(200, {'fobs': [{'record_id': 2, 'fob_id': 20}], 'has_more': False, 'next_cursor': None}),
        ]
        fobs = self.client.get_controller_fobs(controller_url=CTRL)
        self.assertEqual([f['fob_id'] for f in fobs], [10, 20])
        self.assertEqual(mock_get.call_args_list[1].kwargs['params'], {'controller_url': CTRL, 'cursor': 2})

    @patch('HOA_OS_Application.archive.api_client.requests.get')
    def test_get_controller_fobs_error_raises(self, mock_get):
        mock_get.return_value = _resp(502, text='bad gateway')
        with self.assertRaises(ExternalSystemError):
            self.client.get_controller_fobs(controller_url=CTRL)

    @patch('HOA_OS_Application.archive.api_client.requests.post')
    def test_unlock_door(self, mock_post):
        mock_post.return_value = _resp(200, {'status': 'success'})
        self.assertTrue(self.client.unlock_door(2, door_desc='Pool Gate', controller_url=CTRL))
        mock_post.assert_called_once_with(f"{BASE}/api/controller/unlock_door",
                                          json={'door_num': 2, 'door_desc': 'Pool Gate', 'controller_url': CTRL},
                                          timeout=3)

    @patch('HOA_OS_Application.archive.api_client.requests.post')
    def test_unlock_door_failure(self, mock_post):
        mock_post.return_value = _resp(404, {'status': 'error'})
        self.assertFalse(self.client.unlock_door(2, controller_url=CTRL))


if __name__ == '__main__':
    unittest.main()

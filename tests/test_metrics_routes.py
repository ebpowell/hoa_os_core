import unittest
from unittest.mock import MagicMock, patch
from HOA_OS_Application.web_app.app import app

class TestMetricsRoutes(unittest.TestCase):

    def setUp(self):
        self.app = app
        self.app.config['TESTING'] = True
        self.client = self.app.test_client()

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_metrics_dashboard_unauthenticated(self, mock_get_db):
        res = self.client.get('/metrics')
        self.assertEqual(res.status_code, 302)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_metrics_dashboard_authenticated(self, mock_get_db):
        mock_db = MagicMock()
        mock_db.get_metrics_summary.return_value = {
            'latest_time': '2026-09-18T22:00:00',
            'controllers': [
                {
                    'ip': '192.168.1.100',
                    'online': 1,
                    'integrity_score': 100.0,
                    'mismatched_count': 0,
                    'missing_fobs_count': 0,
                    'audited_count': 20,
                    'missing_assigned_count': 0,
                    'unassigned_count': 0,
                    'last_updated': '2026-09-18T22:00:00'
                }
            ],
            'overall_integrity_score': 100.0,
            'recent_logs': []
        }
        mock_get_db.return_value = mock_db

        with self.client.session_transaction() as sess:
            sess['username'] = 'admin'
            sess['role'] = 'SysAdmin'

        res = self.client.get('/metrics')
        self.assertEqual(res.status_code, 200)
        self.assertIn(b'Observability Dashboard', res.data)
        self.assertIn(b'192.168.1.100', res.data)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_api_metrics_summary(self, mock_get_db):
        mock_db = MagicMock()
        mock_db.get_metrics_summary.return_value = {
            'latest_time': '2026-09-18T22:00:00',
            'controllers': [],
            'overall_integrity_score': 100.0,
            'recent_logs': []
        }
        mock_get_db.return_value = mock_db

        with self.client.session_transaction() as sess:
            sess['username'] = 'admin'
            sess['role'] = 'SysAdmin'

        res = self.client.get('/api/metrics/summary')
        self.assertEqual(res.status_code, 200)
        json_data = res.get_json()
        self.assertEqual(json_data['status'], 'success')
        self.assertEqual(json_data['data']['overall_integrity_score'], 100.0)

    @patch('HOA_OS_Application.web_app.app.get_db_mgr')
    def test_api_metrics_timeseries(self, mock_get_db):
        mock_db = MagicMock()
        mock_db.get_metrics_timeseries.return_value = {
            'labels': ['2026-09-18 20:00', '2026-09-18 21:00'],
            'series': {
                'integrity_score': [1.0, 1.0]
            }
        }
        mock_get_db.return_value = mock_db

        with self.client.session_transaction() as sess:
            sess['username'] = 'admin'
            sess['role'] = 'SysAdmin'

        res = self.client.get('/api/metrics/timeseries?days=7')
        self.assertEqual(res.status_code, 200)
        json_data = res.get_json()
        self.assertEqual(json_data['status'], 'success')
        self.assertIn('integrity_score', json_data['data']['series'])

if __name__ == '__main__':
    unittest.main()

import os
import unittest
from unittest.mock import MagicMock, patch

from HOA_OS_Application.edge.edge_api import app as edge_app
from HOA_OS_Application.web_app.edge_client import unlock_door


class TestEdgeUnlockApi(unittest.TestCase):
    def setUp(self):
        edge_app.config["TESTING"] = True
        self.client = edge_app.test_client()

    @patch("HOA_OS_Application.edge.edge_api.uhppoted_unlock", return_value=True)
    @patch("HOA_OS_Application.edge.edge_api.load_config")
    @patch("HOA_OS_Application.edge.edge_api.connect")
    def test_authenticated_unlock_validates_door_then_calls_uhppoted(
        self, mock_connect, mock_load_config, mock_unlock
    ):
        mock_load_config.return_value = {
            "settings": {"postgres_connect_string": "postgresql://db"}
        }
        connection = mock_connect.return_value.__enter__.return_value
        connection.cursor.return_value.__enter__.return_value.fetchone.return_value = (1,)

        with patch.dict(os.environ, {"EDGE_UNLOCK_TOKEN": "site-secret"}):
            response = self.client.post(
                "/api/unlock",
                json={"controller_id": 405419896, "door_no": 2},
                headers={"Authorization": "Bearer site-secret"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"opened": True})
        mock_unlock.assert_called_once_with(405419896, 2)

    @patch("HOA_OS_Application.edge.edge_api.uhppoted_unlock", return_value=True)
    @patch("HOA_OS_Application.edge.edge_api.load_config")
    @patch("HOA_OS_Application.edge.edge_api.connect")
    def test_unlock_resolves_serial_and_ip_from_door_table(
        self, mock_connect, mock_load_config, mock_unlock
    ):
        mock_load_config.return_value = {
            "settings": {"postgres_connect_string": "postgresql://db"}
        }
        connection = mock_connect.return_value.__enter__.return_value
        connection.cursor.return_value.__enter__.return_value.fetchone.return_value = (405419896, "192.168.1.5/32")

        with patch.dict(os.environ, {"EDGE_UNLOCK_TOKEN": ""}):
            response = self.client.post(
                "/api/unlock",
                json={"controller_id": 2, "door_no": 1},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"opened": True})
        mock_unlock.assert_called_once_with(405419896, 1, controller_ip="192.168.1.5:60000")

    @patch("HOA_OS_Application.edge.edge_api.uhppoted_unlock", return_value=True)
    @patch("HOA_OS_Application.edge.edge_api.load_config")
    @patch("HOA_OS_Application.edge.edge_api.connect")
    def test_unauthenticated_unlock_when_token_not_configured(
        self, mock_connect, mock_load_config, mock_unlock
    ):
        mock_load_config.return_value = {
            "settings": {"postgres_connect_string": "postgresql://db"}
        }
        connection = mock_connect.return_value.__enter__.return_value
        connection.cursor.return_value.__enter__.return_value.fetchone.return_value = (1,)

        with patch.dict(os.environ, {"EDGE_UNLOCK_TOKEN": ""}):
            response = self.client.post(
                "/api/unlock",
                json={"controller_id": 405419896, "door_no": 2},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"opened": True})
        mock_unlock.assert_called_once_with(405419896, 2)

    @patch("HOA_OS_Application.edge.edge_api.connect")
    @patch("HOA_OS_Application.edge.edge_api.uhppoted_unlock")
    def test_invalid_token_is_rejected_before_database_or_hardware(self, mock_unlock, mock_connect):
        with patch.dict(os.environ, {"EDGE_UNLOCK_TOKEN": "site-secret"}):
            response = self.client.post(
                "/api/unlock",
                json={"controller_id": 405419896, "door_no": 2},
                headers={"Authorization": "Bearer incorrect"},
            )

        self.assertEqual(response.status_code, 401)
        mock_connect.assert_not_called()
        mock_unlock.assert_not_called()

    @patch("HOA_OS_Application.edge.edge_api.uhppoted_unlock")
    @patch("HOA_OS_Application.edge.edge_api.load_config")
    @patch("HOA_OS_Application.edge.edge_api.connect")
    def test_unknown_controller_door_pair_is_rejected(self, mock_connect, mock_load_config, mock_unlock):
        mock_load_config.return_value = {
            "settings": {"postgres_connect_string": "postgresql://db"}
        }
        connection = mock_connect.return_value.__enter__.return_value
        connection.cursor.return_value.__enter__.return_value.fetchone.return_value = None

        with patch.dict(os.environ, {"EDGE_UNLOCK_TOKEN": "site-secret"}):
            response = self.client.post(
                "/api/unlock",
                json={"controller_id": 405419896, "door_no": 2},
                headers={"Authorization": "Bearer site-secret"},
            )

        self.assertEqual(response.status_code, 404)
        mock_unlock.assert_not_called()

    @patch("HOA_OS_Application.edge.edge_api.uhppoted_unlock")
    def test_invalid_door_number_is_rejected(self, mock_unlock):
        with patch.dict(os.environ, {"EDGE_UNLOCK_TOKEN": "site-secret"}):
            response = self.client.post(
                "/api/unlock",
                json={"controller_id": 405419896, "door_no": 0},
                headers={"Authorization": "Bearer site-secret"},
            )

        self.assertEqual(response.status_code, 400)
        mock_unlock.assert_not_called()


class TestEdgeUnlockClient(unittest.TestCase):
    @patch("HOA_OS_Application.web_app.edge_client.requests.post")
    def test_client_posts_to_edge_endpoint_with_bearer_token(self, mock_post):
        mock_response = MagicMock(status_code=200)
        mock_response.json.return_value = {"opened": True}
        mock_post.return_value = mock_response

        with patch.dict(os.environ, {
            "EDGE_UNLOCK_URL": "http://10.8.0.4:5001/",
            "EDGE_UNLOCK_TOKEN": "site-secret",
        }):
            self.assertTrue(unlock_door(405419896, 2))

        mock_post.assert_called_once_with(
            "http://10.8.0.4:5001/api/unlock",
            json={"controller_id": 405419896, "door_no": 2},
            headers={"Authorization": "Bearer site-secret"},
            timeout=5.0,
        )

    @patch("HOA_OS_Application.web_app.edge_client.requests.post")
    def test_client_posts_without_auth_header_when_token_not_set(self, mock_post):
        mock_response = MagicMock(status_code=200)
        mock_response.json.return_value = {"opened": True}
        mock_post.return_value = mock_response

        with patch.dict(os.environ, {"EDGE_UNLOCK_URL": "http://10.8.0.4:5001/", "EDGE_UNLOCK_TOKEN": ""}):
            self.assertTrue(unlock_door(405419896, 2))

        mock_post.assert_called_once_with(
            "http://10.8.0.4:5001/api/unlock",
            json={"controller_id": 405419896, "door_no": 2},
            headers={},
            timeout=5.0,
        )

    def test_client_fails_closed_when_endpoint_or_token_missing(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                unlock_door(405419896, 2)


if __name__ == "__main__":
    unittest.main()
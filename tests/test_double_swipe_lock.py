import os
import time
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch, call

from HOA_OS_Application.edge.double_swipe_lock import DoubleSwipeLock
from HOA_OS_Application.edge.realtime_swipe_listener import SwipeListener


class TestDoubleSwipeLock(unittest.TestCase):
    def setUp(self):
        self.mock_uhppote = MagicMock()
        self.mock_uhppote.set_door_control.return_value = MagicMock(control_mode=3, delay=3)
        self.handler = DoubleSwipeLock(
            uhppote_client=self.mock_uhppote,
            connect_string="postgresql://test:test@localhost:5432/testdb",
            controller_ips={405419896: "192.168.1.5"},
            window_seconds=3.0,
            cooldown_seconds=4.0,
            manager_cards={999999},
            default_delay=3,
            enabled=True,
        )

    def test_manager_card_triggers_immediate_lock_on_single_swipe(self):
        with patch.object(self.handler, "record_audit") as mock_audit:
            res = self.handler.handle_swipe(
                controller_sn=405419896,
                door_no=1,
                card_no=999999,
            )

        self.assertIsNotNone(res)
        self.assertEqual(res["action"], "lock")
        self.assertEqual(res["reason"], "manager_card")
        self.assertTrue(res["success"])

        # Verifies set_door_control was called with mode=3 (CONTROLLED)
        self.mock_uhppote.set_door_control.assert_called_once_with(
            controller=(405419896, "192.168.1.5:60000", "udp"),
            door=1,
            mode=3,
            delay=3,
        )
        mock_audit.assert_called_once_with(999999, 405419896, 1, "manager_card")

    def test_single_regular_swipe_does_not_trigger_lock(self):
        with patch.object(self.handler, "is_authorized_card", return_value=True):
            res = self.handler.handle_swipe(
                controller_sn=405419896,
                door_no=1,
                card_no=12345,
            )

        self.assertIsNone(res)
        self.mock_uhppote.set_door_control.assert_not_called()

    def test_double_swipe_within_window_triggers_lock(self):
        with patch.object(self.handler, "is_authorized_card", return_value=True):
            with patch.object(self.handler, "record_audit") as mock_audit:
                # First swipe
                t0 = 1000.0
                with patch("time.time", return_value=t0):
                    res1 = self.handler.handle_swipe(405419896, 1, 12345)
                self.assertIsNone(res1)
                self.mock_uhppote.set_door_control.assert_not_called()

                # Second swipe 1.5 seconds later (within 3.0s window)
                with patch("time.time", return_value=t0 + 1.5):
                    res2 = self.handler.handle_swipe(405419896, 1, 12345)

                self.assertIsNotNone(res2)
                self.assertEqual(res2["action"], "lock")
                self.assertEqual(res2["reason"], "double_swipe")
                self.assertTrue(res2["success"])

                self.mock_uhppote.set_door_control.assert_called_once_with(
                    controller=(405419896, "192.168.1.5:60000", "udp"),
                    door=1,
                    mode=3,
                    delay=3,
                )
                mock_audit.assert_called_once_with(12345, 405419896, 1, "double_swipe")

    def test_double_swipe_outside_window_does_not_trigger_lock(self):
        with patch.object(self.handler, "is_authorized_card", return_value=True):
            t0 = 1000.0
            with patch("time.time", return_value=t0):
                res1 = self.handler.handle_swipe(405419896, 1, 12345)
            self.assertIsNone(res1)

            # Second swipe 5.0 seconds later (outside 3.0s window)
            with patch("time.time", return_value=t0 + 5.0):
                res2 = self.handler.handle_swipe(405419896, 1, 12345)

            self.assertIsNone(res2)
            self.mock_uhppote.set_door_control.assert_not_called()

    def test_duplicate_packet_echo_under_250ms_is_ignored(self):
        with patch.object(self.handler, "is_authorized_card", return_value=True):
            t0 = 1000.0
            with patch("time.time", return_value=t0):
                res1 = self.handler.handle_swipe(405419896, 1, 12345)
            self.assertIsNone(res1)

            # Packet arrival 100ms later (network duplicate / debounce)
            with patch("time.time", return_value=t0 + 0.10):
                res2 = self.handler.handle_swipe(405419896, 1, 12345)

            self.assertIsNone(res2)
            self.mock_uhppote.set_door_control.assert_not_called()

    def test_cooldown_prevents_duplicate_locking(self):
        with patch.object(self.handler, "is_authorized_card", return_value=True):
            with patch.object(self.handler, "record_audit"):
                t0 = 1000.0
                # Trigger first lock via manager card
                with patch("time.time", return_value=t0):
                    res1 = self.handler.handle_swipe(405419896, 1, 999999)
                self.assertIsNotNone(res1)
                self.assertEqual(self.mock_uhppote.set_door_control.call_count, 1)

                # Another swipe on the same door 2.0s later (within 4.0s cooldown)
                with patch("time.time", return_value=t0 + 2.0):
                    res2 = self.handler.handle_swipe(405419896, 1, 999999)
                self.assertIsNone(res2)
                # Ensure no second call was made
                self.assertEqual(self.mock_uhppote.set_door_control.call_count, 1)

    def test_unauthorized_card_double_swipe_is_rejected(self):
        with patch.object(self.handler, "is_authorized_card", return_value=False):
            t0 = 1000.0
            with patch("time.time", return_value=t0):
                self.handler.handle_swipe(405419896, 1, 55555)

            with patch("time.time", return_value=t0 + 1.0):
                res = self.handler.handle_swipe(405419896, 1, 55555)

            self.assertIsNone(res)
            self.mock_uhppote.set_door_control.assert_not_called()

    def test_broadcast_used_when_controller_ip_unknown(self):
        handler = DoubleSwipeLock(
            uhppote_client=self.mock_uhppote,
            controller_ips={},
            manager_cards={999999},
        )
        with patch.object(handler, "record_audit"):
            handler.handle_swipe(987654321, 2, 999999)

        self.mock_uhppote.set_door_control.assert_called_once_with(
            controller=987654321,
            door=2,
            mode=3,
            delay=3,
        )

    @patch("HOA_OS_Application.edge.double_swipe_lock.connect")
    def test_record_audit_inserts_row_in_audit_logs(self, mock_connect):
        conn = mock_connect.return_value.__enter__.return_value
        cursor = conn.cursor.return_value.__enter__.return_value

        self.handler.record_audit(
            card_no=999999,
            controller_sn=405419896,
            door_no=1,
            reason="manager_card",
        )

        cursor.execute.assert_called()
        insert_args = cursor.execute.call_args[0][1]
        self.assertIn("Card 999999", insert_args[0])
        self.assertEqual("Manager Early Close Lock", insert_args[1])
        self.assertIn("Reset door 1 on controller 405419896", insert_args[2])

    @patch("HOA_OS_Application.edge.realtime_swipe_listener.connect")
    def test_integration_swipe_listener_triggers_double_swipe_lock(self, mock_connect):
        listener = SwipeListener()
        listener.double_swipe_lock = self.handler

        mock_event = MagicMock()
        mock_event.controller = 405419896
        mock_event.event_card = 999999
        mock_event.event_door = 1
        mock_event.event_access_granted = True
        mock_event.event_timestamp = datetime(2026, 11, 14, 18, 0, 0)

        with patch.object(listener, "record_swipe"):
            with patch.object(self.handler, "handle_swipe") as mock_handle:
                listener.on_event(mock_event)

        mock_handle.assert_called_once_with(
            controller_sn=405419896,
            door_no=1,
            card_no=999999,
            timestamp=datetime(2026, 11, 14, 18, 0, 0),
        )

    @patch("HOA_OS_Application.edge.double_swipe_lock.connect")
    def test_is_authorized_card_queries_valid_sql_and_escapes_percent(self, mock_connect):
        conn = mock_connect.return_value.__enter__.return_value
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.fetchone.side_effect = [None, None, None]

        result = self.handler.is_authorized_card(6938348, 423170127, 1)

        self.assertFalse(result)
        self.assertEqual(cursor.execute.call_count, 3)
        for call_args in cursor.execute.call_args_list:
            query, params = call_args[0]
            # Verify psycopg2-style % formatting succeeds without tuple index out of range
            formatted = query % params
            self.assertNotIn("kf.active", formatted)
            self.assertNotIn("g.group_name", formatted)

    @patch("HOA_OS_Application.edge.double_swipe_lock.connect")
    def test_is_authorized_card_fails_closed_on_db_error(self, mock_connect):
        mock_connect.side_effect = RuntimeError("DB unreachable")

        result = self.handler.is_authorized_card(6938348, 423170127, 1)

        self.assertFalse(result)


if __name__ == "__main__":
    unittest.main()

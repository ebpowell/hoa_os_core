import os
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from HOA_OS_Application.edge.realtime_swipe_listener import SwipeListener


class TestSwipeListenerTimezone(unittest.TestCase):
    @patch("HOA_OS_Application.edge.realtime_swipe_listener.connect")
    def setUp(self, mock_connect):
        self.mock_db = MagicMock()
        mock_connect.return_value = self.mock_db
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CONTROLLER_TIMEZONE", None)
            self.listener = SwipeListener()

    def test_default_eastern_event_timestamp_preserved(self):
        # Controller RTC synced to America/New_York: naive 19:05:00 stays 19:05:00 EST
        event = MagicMock()
        event.controller = 423170127
        event.event_card = 1864896
        event.event_door = 1
        event.event_access_granted = True
        event.event_timestamp = datetime(2026, 11, 29, 19, 5, 0)

        with patch.object(self.listener, "record_swipe") as mock_record:
            self.listener.on_event(event)

        mock_record.assert_called_once()
        call_kwargs = mock_record.call_args[1]
        self.assertEqual(call_kwargs["swipe_timestamp"], "2026-11-29 19:05:00")
        self.assertEqual(call_kwargs["fob_id"], 1864896)
        self.assertEqual(call_kwargs["status"], "Allow")

    @patch("HOA_OS_Application.edge.realtime_swipe_listener.connect")
    def test_utc_event_timestamp_converted_to_eastern_time(self, mock_connect):
        mock_connect.return_value = MagicMock()
        with patch.dict(os.environ, {"CONTROLLER_TIMEZONE": "UTC"}):
            utc_listener = SwipeListener()

        # 2026-11-19 20:39:17 UTC in November is EST (UTC-5) -> 2026-11-19 15:39:17 EST
        event = MagicMock()
        event.controller = 405419896
        event.event_card = 12345
        event.event_door = 1
        event.event_access_granted = True
        event.event_timestamp = datetime(2026, 11, 19, 20, 39, 17)  # Naive UTC from controller

        with patch.object(utc_listener, "record_swipe") as mock_record:
            utc_listener.on_event(event)

        mock_record.assert_called_once()
        call_kwargs = mock_record.call_args[1]
        # Verify the swipe_timestamp is in EST (15:39:17, not 20:39:17)
        self.assertEqual(call_kwargs["swipe_timestamp"], "2026-11-19 15:39:17")
        self.assertEqual(call_kwargs["fob_id"], 12345)
        self.assertEqual(call_kwargs["status"], "Allow")

    @patch("HOA_OS_Application.edge.realtime_swipe_listener.connect")
    def test_summer_utc_event_timestamp_converted_to_edt(self, mock_connect):
        mock_connect.return_value = MagicMock()
        with patch.dict(os.environ, {"CONTROLLER_TIMEZONE": "UTC"}):
            utc_listener = SwipeListener()

        # 2026-07-15 18:00:00 UTC in July is EDT (UTC-4) -> 2026-07-15 14:00:00 EDT
        event = MagicMock()
        event.controller = 405419896
        event.event_card = 67890
        event.event_door = 2
        event.event_access_granted = True
        event.event_timestamp = datetime(2026, 7, 15, 18, 0, 0)

        with patch.object(utc_listener, "record_swipe") as mock_record:
            utc_listener.on_event(event)

        mock_record.assert_called_once()
        call_kwargs = mock_record.call_args[1]
        self.assertEqual(call_kwargs["swipe_timestamp"], "2026-07-15 14:00:00")

    def test_none_timestamp_fallback_uses_local_timezone(self):
        event = MagicMock()
        event.controller = 405419896
        event.event_card = 11111
        event.event_door = 1
        event.event_access_granted = False
        event.event_timestamp = None  # Missing timestamp

        with patch.object(self.listener, "record_swipe") as mock_record:
            self.listener.on_event(event)

        mock_record.assert_called_once()
        call_kwargs = mock_record.call_args[1]
        self.assertIsNotNone(call_kwargs["swipe_timestamp"])
        self.assertEqual(call_kwargs["status"], "Forbid")


if __name__ == "__main__":
    unittest.main()

import asyncio
import sys
import types
import unittest
from unittest.mock import AsyncMock, MagicMock

# Provide a lightweight stub if psycopg (v3) is not installed in the unit-test venv
if "psycopg" not in sys.modules:
    psycopg_stub = types.ModuleType("psycopg")
    psycopg_stub.AsyncConnection = MagicMock
    sys.modules["psycopg"] = psycopg_stub

from HOA_OS_Application.edge.async_card_sync_listener import process_outbox_queue


class TestAsyncCardSyncListener(unittest.TestCase):
    def test_upsert_preserves_card_number_and_filters_by_controller(self):
        mock_cur = AsyncMock()
        mock_cur.fetchall.return_value = [(1, 423170127, 1864896, "UPSERT")]
        mock_cur.fetchone.return_value = (
            [
                {
                    "card_number": 1864896,
                    "start_date": "2026-01-01",
                    "end_date": "2026-12-31",
                    "doors": {"door1": 0, "door2": 0, "door3": 0, "door4": 0},
                    "pin": 0,
                    "firstcard": {"1": False, "2": False, "3": False, "4": False},
                }
            ],
        )

        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__aenter__ = AsyncMock(return_value=mock_cur)
        mock_conn.cursor.return_value.__aexit__ = AsyncMock(return_value=None)

        provider = MagicMock()
        provider.sync_card_from_json = AsyncMock(return_value=True)
        provider.verify_card_state = AsyncMock(return_value=True)

        asyncio.run(process_outbox_queue(mock_conn, provider))

        # Verify query filtered by both card_number and controller_id and kept card_number
        select_call = mock_cur.execute.call_args_list[1]
        self.assertIn("WHERE t.card_number = %s", select_call.args[0])
        self.assertIn("AND t.controller_id = %s", select_call.args[0])
        self.assertEqual(select_call.args[1], (1864896, 423170127))

        provider.sync_card_from_json.assert_awaited_once()
        pushed_ctrl, pushed_payload = provider.sync_card_from_json.call_args.args
        self.assertEqual(pushed_ctrl, 423170127)
        self.assertEqual(pushed_payload["card_number"], 1864896)
        provider.verify_card_state.assert_awaited_once_with(423170127, pushed_payload)

    def test_delete_calls_uhppote_client_delete_card(self):
        mock_cur = AsyncMock()
        mock_cur.fetchall.return_value = [(2, 423170127, 1864896, "DELETE")]

        mock_conn = MagicMock()
        mock_conn.cursor.return_value.__aenter__ = AsyncMock(return_value=mock_cur)
        mock_conn.cursor.return_value.__aexit__ = AsyncMock(return_value=None)

        provider = MagicMock()
        provider.uhppote_client = MagicMock()

        asyncio.run(process_outbox_queue(mock_conn, provider))

        provider.uhppote_client.delete_card.assert_called_once_with(423170127, 1864896)


if __name__ == "__main__":
    unittest.main()

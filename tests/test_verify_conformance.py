import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from HOA_OS_Application.edge.verify_conformance import (
    ConformanceVerifier,
    EXPECTED_TRIGGERS,
)


class TestConformanceVerifier(unittest.TestCase):
    @patch("HOA_OS_Application.edge.verify_conformance.connect")
    def test_enables_autocommit_on_connection(self, mock_connect):
        conn = MagicMock()
        mock_connect.return_value = conn

        with ConformanceVerifier("postgresql://db") as verifier:
            self.assertTrue(verifier.conn.autocommit)

    @patch("HOA_OS_Application.edge.verify_conformance.connect")
    def test_check_triggers_pass_and_fail(self, mock_connect):
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        mock_connect.return_value = conn

        cur.fetchall.return_value = [(t, "O") for t in EXPECTED_TRIGGERS]
        with ConformanceVerifier("postgresql://db") as verifier:
            res = verifier.check_triggers()
            self.assertEqual(res.status, "PASS")

        # Missing one trigger + one disabled
        cur.fetchall.return_value = [
            ("trg_keyfobs_uhppoted_updates", "D"),
            ("trg_group_permissions_uhppoted_updates", "O"),
        ]
        with ConformanceVerifier("postgresql://db") as verifier:
            res = verifier.check_triggers()
            self.assertEqual(res.status, "FAIL")
            self.assertIn("missing=", res.detail)
            self.assertIn("not_enabled=", res.detail)

    @patch("HOA_OS_Application.edge.verify_conformance.connect")
    def test_check_update_columns_pass_and_fail(self, mock_connect):
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        mock_connect.return_value = conn

        cur.fetchall.return_value = [
            ("created_timestamp", "timestamp with time zone"),
            ("pushed_timestamp", "timestamp with time zone"),
        ]
        with ConformanceVerifier("postgresql://db") as verifier:
            res = verifier.check_update_columns()
            self.assertEqual(res.status, "PASS")

        cur.fetchall.return_value = [("created_timestamp", "timestamp with time zone")]
        with ConformanceVerifier("postgresql://db") as verifier:
            res = verifier.check_update_columns()
            self.assertEqual(res.status, "FAIL")
            self.assertIn("pushed_timestamp", res.detail)

    @patch("HOA_OS_Application.edge.verify_conformance.connect")
    def test_check_idle_in_transaction_detects_stuck_sessions(self, mock_connect):
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        mock_connect.return_value = conn

        cur.fetchall.return_value = []
        with ConformanceVerifier("postgresql://db") as verifier:
            self.assertEqual(verifier.check_idle_in_transaction().status, "PASS")

        cur.fetchall.return_value = [(1234, "wentworth_user", "idle in transaction", "2026-11-27 17:01:00", "SELECT 1")]
        with ConformanceVerifier("postgresql://db") as verifier:
            res = verifier.check_idle_in_transaction()
            self.assertEqual(res.status, "FAIL")
            self.assertIn("pid=1234", res.detail)

    @patch("HOA_OS_Application.edge.verify_conformance.connect")
    def test_verify_live_controllers_filters_fob_and_reports_mismatch(self, mock_connect):
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        mock_connect.return_value = conn

        cur.fetchall.return_value = [(423170127,)]
        cur.fetchone.side_effect = [
            ([{"profile_id": 101}],),
            ([{"door_id": 1}],),
            ([{"card_number": 2883905, "doors": {"door1": 101}}, {"card_number": 9999999, "doors": {"door1": 0}}],),
        ]

        provider = MagicMock()
        provider.verify_time_profile_state = AsyncMock(return_value=True)
        provider.verify_door_firstcard_state = AsyncMock(return_value=True)
        provider.verify_card_state = AsyncMock(return_value=False)

        with ConformanceVerifier("postgresql://db", provider=provider) as verifier:
            results = asyncio.run(verifier.verify_live_controllers(fob_id=2883905))

        statuses = {r.name: r.status for r in results}
        self.assertEqual(statuses["L3: Controller 423170127 event_time_profile"], "PASS")
        self.assertEqual(statuses["L3: Controller 423170127 door_firstcard"], "PASS")
        self.assertEqual(statuses["L3: Controller 423170127 card"], "FAIL")
        provider.verify_card_state.assert_awaited_once_with(
            423170127, {"card_number": 2883905, "doors": {"door1": 101}}
        )


if __name__ == "__main__":
    unittest.main()

import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from HOA_OS_Application.web_app.db_migrations import (
    apply_migrations,
    compute_sha256,
    list_migration_files,
    run_startup_migrations,
)


class TestDbMigrations(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.init_dir = self.tmpdir.name
        with open(os.path.join(self.init_dir, "01_init_db.sql"), "w") as f:
            f.write("CREATE TABLE bootstrap ();")
        with open(os.path.join(self.init_dir, "09_create_reservation_tables.sql"), "w") as f:
            f.write("CREATE TABLE IF NOT EXISTS res ();")
        with open(os.path.join(self.init_dir, "10_uhppoted.sql"), "w") as f:
            f.write("CREATE OR REPLACE VIEW uhppoted.v_card_consolidated AS SELECT 1;")
        with open(os.path.join(self.init_dir, "11_uhppoted_updates_triggers.sql"), "w") as f:
            f.write("CREATE OR REPLACE FUNCTION uhppoted.f_trg() RETURNS TRIGGER AS $$ BEGIN RETURN NULL; END; $$ LANGUAGE plpgsql;")

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_list_migration_files_skips_bootstrap(self):
        files = [os.path.basename(p) for p in list_migration_files(self.init_dir)]
        self.assertEqual(
            files,
            [
                "09_create_reservation_tables.sql",
                "10_uhppoted.sql",
                "11_uhppoted_updates_triggers.sql",
            ],
        )

    @patch("HOA_OS_Application.web_app.db_migrations.psycopg2")
    def test_apply_migrations_applies_new_and_queues_uhppote_resync(self, mock_psycopg2):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_psycopg2.connect.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_cur.fetchall.return_value = []
        mock_cur.rowcount = 8

        summary = apply_migrations(
            conn_str="postgresql://user:pass@localhost/db",
            init_dir=self.init_dir,
        )

        self.assertEqual(
            summary["applied"],
            [
                "09_create_reservation_tables.sql",
                "10_uhppoted.sql",
                "11_uhppoted_updates_triggers.sql",
            ],
        )
        self.assertEqual(summary["skipped"], [])
        self.assertEqual(summary["warned"], [])

        executed_sql = [call.args[0] for call in mock_cur.execute.call_args_list]
        self.assertTrue(any("pg_advisory_lock" in s for s in executed_sql))
        self.assertTrue(any("CREATE TABLE IF NOT EXISTS public.schema_migrations" in s for s in executed_sql))
        self.assertTrue(any("INSERT INTO uhppoted.uhppoted_updates" in s for s in executed_sql))
        self.assertTrue(any("pg_advisory_unlock" in s for s in executed_sql))
        mock_conn.close.assert_called_once()

    @patch("HOA_OS_Application.web_app.db_migrations.psycopg2")
    def test_apply_migrations_skips_unchanged_and_reapplies_modified(self, mock_psycopg2):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_psycopg2.connect.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur

        # Pretend 09 and 11 match current checksums, while 10 has an older checksum
        sha_09 = compute_sha256("CREATE TABLE IF NOT EXISTS res ();")
        sha_11 = compute_sha256(
            "CREATE OR REPLACE FUNCTION uhppoted.f_trg() RETURNS TRIGGER AS $$ BEGIN RETURN NULL; END; $$ LANGUAGE plpgsql;"
        )
        mock_cur.fetchall.return_value = [
            ("09_create_reservation_tables.sql", sha_09),
            ("10_uhppoted.sql", "old_checksum_value"),
            ("11_uhppoted_updates_triggers.sql", sha_11),
        ]
        mock_cur.rowcount = 8

        summary = apply_migrations(
            conn_str="postgresql://user:pass@localhost/db",
            init_dir=self.init_dir,
        )

        self.assertEqual(summary["applied"], ["10_uhppoted.sql"])
        self.assertEqual(
            summary["skipped"],
            ["09_create_reservation_tables.sql", "11_uhppoted_updates_triggers.sql"],
        )

    @patch("HOA_OS_Application.web_app.db_migrations.psycopg2")
    def test_apply_migrations_rolls_back_on_error(self, mock_psycopg2):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_psycopg2.connect.return_value = mock_conn
        mock_conn.cursor.return_value.__enter__.return_value = mock_cur
        mock_cur.fetchall.return_value = []

        def execute_side_effect(query, *args, **kwargs):
            if "CREATE OR REPLACE VIEW uhppoted.v_card_consolidated" in query:
                raise RuntimeError("SQL syntax error")

        mock_cur.execute.side_effect = execute_side_effect

        with self.assertRaises(RuntimeError):
            apply_migrations(
                conn_str="postgresql://user:pass@localhost/db",
                init_dir=self.init_dir,
            )

        mock_conn.rollback.assert_called()
        mock_conn.close.assert_called_once()

    @patch("HOA_OS_Application.web_app.db_migrations.apply_migrations")
    def test_run_startup_migrations_respects_disable_env(self, mock_apply):
        with patch.dict(os.environ, {"AUTO_APPLY_MIGRATIONS": "false"}):
            result = run_startup_migrations()
        self.assertEqual(result, {"applied": [], "skipped": [], "warned": []})
        mock_apply.assert_not_called()


if __name__ == "__main__":
    unittest.main()

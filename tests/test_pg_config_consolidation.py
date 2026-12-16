"""
Tests for consolidated PostgreSQL configuration via .env (PGHOST, PGPORT,
PGDATABASE, PGUSER, PGPASSFILE) and .pgpass authentication.
"""
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from HOA_OS_Application.shared.utils import (
    build_postgres_dsn,
    ensure_pgpass_ready,
    load_config,
    load_dotenv_file,
)
from HOA_OS_Application.web_app.db_migrations import resolve_connect_string

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))


class TestPostgresConfigConsolidation(unittest.TestCase):
    def test_build_postgres_dsn_from_pg_env_vars_without_password(self):
        with patch.dict(os.environ, {
            'PGHOST': '192.168.51.250',
            'PGPORT': '5432',
            'PGDATABASE': 'wntworth_db',
            'PGUSER': 'wentworth_user',
        }, clear=True):
            dsn = build_postgres_dsn()
        self.assertEqual(
            dsn,
            'host=192.168.51.250 port=5432 dbname=wntworth_db user=wentworth_user',
        )
        self.assertNotIn('password=', dsn)

    def test_build_postgres_dsn_ignores_unexpanded_yaml_placeholder(self):
        with patch.dict(os.environ, {}, clear=True):
            dsn = build_postgres_dsn(
                config={'settings': {'postgres_connect_string': '{$POSTGRES_CONNECT_STRING}'}}
            )
            dsn_dict = build_postgres_dsn(
                config={'settings': {'postgres_connect_string': {'$POSTGRES_CONNECT_STRING': None}}}
            )
            dsn_arg_dict = build_postgres_dsn(conn_str={'$POSTGRES_CONNECT_STRING': None})
        self.assertIsNone(dsn)
        self.assertIsNone(dsn_dict)
        self.assertIsNone(dsn_arg_dict)

    def test_database_url_still_supported_as_override(self):
        with patch.dict(os.environ, {
            'DATABASE_URL': 'postgresql://remote/db',
            'PGHOST': 'localhost',
            'PGDATABASE': 'local_db',
        }, clear=True):
            self.assertEqual(build_postgres_dsn(), 'postgresql://remote/db')

    def test_load_dotenv_file_resolves_relative_pgpassfile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            env_file = Path(tmpdir, '.env')
            env_file.write_text(
                "PGHOST=db.internal\n"
                "PGPORT=5432\n"
                "PGDATABASE=hoa_db\n"
                "PGUSER=hoa_user\n"
                "PGPASSFILE=.pgpass\n",
                encoding='utf-8',
            )
            with patch.dict(os.environ, {}, clear=True):
                loaded = load_dotenv_file(str(env_file))
                self.assertEqual(loaded, str(env_file))
                self.assertEqual(os.environ['PGHOST'], 'db.internal')
                self.assertEqual(os.environ['PGDATABASE'], 'hoa_db')
                self.assertEqual(os.environ['PGUSER'], 'hoa_user')
                self.assertEqual(
                    os.environ['PGPASSFILE'],
                    os.path.abspath(os.path.join(tmpdir, '.pgpass')),
                )
                self.assertEqual(
                    resolve_connect_string(),
                    'host=db.internal port=5432 dbname=hoa_db user=hoa_user',
                )

    def test_load_config_populates_dsn_from_dotenv_and_pg_vars(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_dir = Path(tmpdir, 'config')
            cfg_dir.mkdir()
            Path(tmpdir, '.env').write_text(
                "PGHOST=pg.local\nPGPORT=5432\nPGDATABASE=testdb\nPGUSER=testuser\n",
                encoding='utf-8',
            )
            Path(cfg_dir, 'webapp.yaml').write_text(
                "app_name: HOA_OS\nsettings:\n  log_level: INFO\n",
                encoding='utf-8',
            )
            with patch.dict(os.environ, {
                'APP_CONFIG_DIR': str(cfg_dir),
                'HOA_OS_MODE': 'webapp',
            }, clear=True):
                cfg = load_config()
            self.assertEqual(
                cfg['settings']['postgres_connect_string'],
                'host=pg.local port=5432 dbname=testdb user=testuser',
            )

    def test_ensure_pgpass_ready_stages_0600_copy_when_group_readable(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = Path(tmpdir, '.pgpass')
            src.write_text("192.168.51.250:5432:wntworth_db:wentworth_user:secret\n", encoding='utf-8')
            os.chmod(src, 0o644)
            with patch.dict(os.environ, {'PGPASSFILE': str(src)}, clear=True):
                staged = ensure_pgpass_ready()
                self.assertIsNotNone(staged)
                self.assertNotEqual(staged, str(src))
                self.assertEqual(os.environ['PGPASSFILE'], staged)
                self.assertEqual(stat.S_IMODE(os.stat(staged).st_mode), 0o600)
                self.assertEqual(
                    Path(staged).read_text(encoding='utf-8'),
                    "192.168.51.250:5432:wntworth_db:wentworth_user:secret\n",
                )

    def test_repo_configs_and_ignores_have_no_hardcoded_db_passwords(self):
        for rel in ('.gitignore', '.dockerignore'):
            content = Path(REPO_ROOT, rel).read_text(encoding='utf-8')
            self.assertIn('.env', content)
            self.assertIn('.pgpass', content)

        for rel in ('config/webapp.yaml', 'config/edge.yaml'):
            content = Path(REPO_ROOT, rel).read_text(encoding='utf-8')
            self.assertNotIn('postgres_connect_string:', content)
            self.assertNotIn('POSTGRES_CONNECT_STRING', content)

        env_example = Path(REPO_ROOT, '.env.example').read_text(encoding='utf-8')
        for key in ('PGHOST=', 'PGPORT=', 'PGDATABASE=', 'PGUSER=', 'PGPASSFILE='):
            self.assertIn(key, env_example)
        self.assertNotIn('POSTGRES_PASSWORD', env_example)

        pgpass_example = Path(REPO_ROOT, '.pgpass.example').read_text(encoding='utf-8')
        self.assertIn('hostname:port:database:username:password', pgpass_example)


if __name__ == '__main__':
    unittest.main()

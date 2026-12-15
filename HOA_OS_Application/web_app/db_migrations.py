"""
Checksum-tracked, advisory-locked SQL schema migration runner for HOA_OS.

Designed for registry/Watchtower deployments:
- Runs automatically on hoa_os_web startup (controlled by AUTO_APPLY_MIGRATIONS=true).
- Tracks SHA-256 checksums of idempotent SQL scripts in public.schema_migrations.
- Re-applies a script whenever its contents change in a newer container image.
- Automatically queues a UHPPOTE controller re-sync in uhppoted.uhppoted_updates
  whenever 10_uhppoted.sql is applied or updated.
"""

import hashlib
import os
from typing import Dict, List, Optional

try:
    import psycopg2
except ImportError:
    psycopg2 = None

from HOA_OS_Application.shared.utils import (
    build_postgres_dsn,
    load_config,
    log_error,
    log_info,
    log_warning,
)

# Scripts skipped during live incremental migrations:
# 01_init_db.sql is the initial bootstrap DDL for empty databases only.
SKIP_BOOTSTRAP_FILES = {"01_init_db.sql"}

# Deprecated scripts that require optional Postgres extensions (e.g. plpython3u)
# and should warn instead of failing startup if the extension is unavailable.
OPTIONAL_DEPRECATED_FILES = {"06_gcal_sync_trigger.sql"}

# When any of these files are applied/updated, queue a full UHPPOTE controller re-sync.
UHPPOTE_RESYNC_TRIGGER_FILES = {"10_uhppoted.sql"}

MIGRATION_ADVISORY_LOCK_KEY = "hoa_os_schema_migrations"


def find_migrations_dir() -> Optional[str]:
    """Locate the init/ SQL directory, preferring the image-baked /app/init."""
    candidate_paths = [
        os.getenv("HOA_OS_INIT_DIR"),
        "/app/init",
        "init",
        "../init",
        os.path.abspath(
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "init")
        ),
    ]
    for path in candidate_paths:
        if path and os.path.isdir(path):
            return path
    return None


def compute_sha256(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def list_migration_files(init_dir: str) -> List[str]:
    """Return sorted absolute paths of incremental .sql migration files."""
    if not init_dir or not os.path.isdir(init_dir):
        return []
    files = sorted(
        f
        for f in os.listdir(init_dir)
        if f.endswith(".sql") and f not in SKIP_BOOTSTRAP_FILES
    )
    return [os.path.join(init_dir, f) for f in files]


def resolve_connect_string(conn_str: Optional[str] = None) -> Optional[str]:
    """Resolve PostgreSQL DSN from explicit arg, DATABASE_URL, PG* env vars (.env + .pgpass), or config."""
    dsn = build_postgres_dsn(config=None, conn_str=conn_str)
    if dsn:
        return dsn
    config = load_config() or {}
    return build_postgres_dsn(config=config)


def _queue_uhppote_resync(cur) -> int:
    """Queue a full UHPPOTE controller sync after uhppoted SQL views/functions change."""
    cur.execute(
        """
        INSERT INTO uhppoted.uhppoted_updates (record_date, table_change, synched, controller_serial_no)
        SELECT (NOW() AT TIME ZONE 'America/New_York')::DATE, t.tc, FALSE, c.serial_number
        FROM (
            SELECT DISTINCT serial_number
            FROM door_controller.controller
            WHERE serial_number IS NOT NULL
        ) c
        CROSS JOIN (
            VALUES ('static_time_profile'), ('event_time_profile'), ('door_firstcard'), ('card')
        ) AS t(tc);
        """
    )
    return cur.rowcount


def apply_migrations(
    conn_str: Optional[str] = None,
    init_dir: Optional[str] = None,
) -> Dict[str, List[str]]:
    """
    Apply all new or modified incremental SQL scripts in init_dir.

    Returns a summary dict: {"applied": [...], "skipped": [...], "warned": [...]}.
    """
    summary: Dict[str, List[str]] = {"applied": [], "skipped": [], "warned": []}

    if psycopg2 is None:
        log_warning("Migrations: psycopg2 is not installed; skipping automatic schema migrations.")
        return summary

    dsn = resolve_connect_string(conn_str)
    if not dsn:
        log_warning("Migrations: No PostgreSQL connection string configured; skipping migrations.")
        return summary

    migrations_dir = init_dir or find_migrations_dir()
    if not migrations_dir:
        log_warning("Migrations: Could not locate 'init' SQL directory; skipping migrations.")
        return summary

    sql_files = list_migration_files(migrations_dir)
    if not sql_files:
        log_info(f"Migrations: No incremental SQL files found in {migrations_dir}.")
        return summary

    conn = psycopg2.connect(dsn)
    conn.autocommit = False
    try:
        with conn.cursor() as cur:
            # Serialize concurrent container startups with a session-level advisory lock
            cur.execute("SELECT pg_advisory_lock(hashtext(%s));", (MIGRATION_ADVISORY_LOCK_KEY,))
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS public.schema_migrations (
                    filename TEXT PRIMARY KEY,
                    checksum TEXT NOT NULL,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            conn.commit()

            cur.execute("SELECT filename, checksum FROM public.schema_migrations;")
            existing: Dict[str, str] = {row[0]: row[1] for row in cur.fetchall()}

            uhppote_views_updated = False

            for file_path in sql_files:
                filename = os.path.basename(file_path)
                with open(file_path, "r", encoding="utf-8") as fh:
                    sql_content = fh.read()

                checksum = compute_sha256(sql_content)
                if existing.get(filename) == checksum:
                    summary["skipped"].append(filename)
                    continue

                log_info(f"Migrations: Applying {filename} (sha256={checksum[:12]})...")
                try:
                    cur.execute(sql_content)
                    cur.execute(
                        """
                        INSERT INTO public.schema_migrations (filename, checksum, applied_at)
                        VALUES (%s, %s, CURRENT_TIMESTAMP)
                        ON CONFLICT (filename)
                        DO UPDATE SET checksum = EXCLUDED.checksum,
                                      applied_at = CURRENT_TIMESTAMP;
                        """,
                        (filename, checksum),
                    )
                    conn.commit()
                    summary["applied"].append(filename)
                    if filename in UHPPOTE_RESYNC_TRIGGER_FILES:
                        uhppote_views_updated = True
                except Exception as exc:
                    conn.rollback()
                    if filename in OPTIONAL_DEPRECATED_FILES:
                        log_warning(
                            f"Migrations: Optional deprecated script {filename} skipped due to error: {exc}"
                        )
                        summary["warned"].append(filename)
                    else:
                        log_error(f"Migrations: Failed to apply {filename}: {exc}")
                        raise

            if uhppote_views_updated:
                try:
                    queued = _queue_uhppote_resync(cur)
                    conn.commit()
                    log_info(
                        f"Migrations: Queued {queued} UHPPOTE sync row(s) after updating uhppoted views."
                    )
                except Exception as exc:
                    conn.rollback()
                    log_warning(
                        f"Migrations: Could not auto-queue UHPPOTE resync after view update: {exc}"
                    )
    finally:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT pg_advisory_unlock(hashtext(%s));",
                    (MIGRATION_ADVISORY_LOCK_KEY,),
                )
            conn.commit()
        except Exception:
            pass
        conn.close()

    if summary["applied"]:
        log_info(
            f"Migrations: Applied {len(summary['applied'])} file(s): {', '.join(summary['applied'])}"
        )
    else:
        log_info(
            f"Migrations: Database schema is up to date ({len(summary['skipped'])} file(s) verified)."
        )

    return summary


def run_startup_migrations(conn_str: Optional[str] = None) -> Dict[str, List[str]]:
    """
    Entry point called on application startup (e.g. hoa_os_web).
    Honors AUTO_APPLY_MIGRATIONS env var (enabled by default).
    """
    enabled = os.getenv("AUTO_APPLY_MIGRATIONS", "true").strip().lower()
    if enabled in {"0", "false", "no", "off"}:
        log_info("Migrations: AUTO_APPLY_MIGRATIONS is disabled; skipping startup migrations.")
        return {"applied": [], "skipped": [], "warned": []}

    return apply_migrations(conn_str=conn_str)

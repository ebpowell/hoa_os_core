"""
HOA_OS Physical Conformance & Deployment Verification CLI

Read-only verification tool supporting the Physical Acceptance & Conformance
Test Plan (documentation/physical_acceptance_and_conformance_test_plan.md).

Verifies:
  - preflight  : UHPPOTE triggers enabled ('O'), metadata timestamp columns,
                 zero 'idle in transaction' sessions, controller topology, and
                 pending outbox state.
  - reservation: Today's (America/New_York) reservations, event views
                 (v_event_timeprofile, v_door_firstcard, v_card_consolidated),
                 and recent uhppoted_updates latencies.
  - swipes     : Recent physical swipe telemetry (door_controller.t_keyswipes)
                 and audit_logs entries.
  - controller : Live UHPPOTE controller readback comparing hardware state
                 against database views (run from edge/LAN host).
  - all        : Runs preflight + reservation + swipes (plus controller when
                 --live-controller is supplied).

Usage:
    python -m HOA_OS_Application.edge.verify_conformance preflight
    python -m HOA_OS_Application.edge.verify_conformance reservation --fob 2883905
    python -m HOA_OS_Application.edge.verify_conformance swipes --fob 2883905 --minutes 30
    python -m HOA_OS_Application.edge.verify_conformance controller --fob 2883905
    python -m HOA_OS_Application.edge.verify_conformance all --fob 2883905 --live-controller
"""

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

try:
    from psycopg2 import connect, sql
except ImportError:
    connect = None
    sql = None

from HOA_OS_Application.shared.utils import load_config


EXPECTED_TRIGGERS = {
    "trg_keyfobs_uhppoted_updates",
    "trg_group_permissions_uhppoted_updates",
    "trg_clubhouse_reservations_uhppoted_updates",
    "trg_property_group_permissions_uhppoted_updates",
    "trg_uhppoted_updates_timestamps",
}

EXPECTED_UPDATE_COLUMNS = {
    "created_timestamp",
    "pushed_timestamp",
}


@dataclass
class CheckResult:
    name: str
    status: str  # "PASS", "FAIL", "WARN"
    detail: str


class ConformanceVerifier:
    def __init__(self, conn_str: str, provider=None):
        if connect is None:
            raise RuntimeError("psycopg2 is required to run verify_conformance.")
        self.conn_str = conn_str
        self.conn = connect(conn_str)
        self.conn.autocommit = True
        self._provider = provider

    def close(self):
        if self.conn and not self.conn.closed:
            self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def check_triggers(self) -> CheckResult:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT tgname, tgenabled
                FROM pg_trigger
                WHERE tgname LIKE '%uhppoted%'
                  AND NOT tgisinternal;
                """
            )
            found = {row[0]: row[1] for row in cur.fetchall()}

        missing = sorted(EXPECTED_TRIGGERS - set(found.keys()))
        disabled = sorted(
            name for name in EXPECTED_TRIGGERS if name in found and found[name] != "O"
        )

        if missing or disabled:
            parts = []
            if missing:
                parts.append(f"missing={missing}")
            if disabled:
                parts.append(f"not_enabled={[(n, found[n]) for n in disabled]}")
            return CheckResult("A1: UHPPOTE DB Triggers", "FAIL", "; ".join(parts))

        return CheckResult(
            "A1: UHPPOTE DB Triggers",
            "PASS",
            f"All {len(EXPECTED_TRIGGERS)} expected triggers installed and enabled ('O').",
        )

    def check_update_columns(self) -> CheckResult:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = 'uhppoted'
                  AND table_name = 'uhppoted_updates';
                """
            )
            cols = {row[0]: row[1] for row in cur.fetchall()}

        missing = sorted(EXPECTED_UPDATE_COLUMNS - set(cols.keys()))
        if missing:
            return CheckResult(
                "A2: uhppoted_updates Metadata Columns",
                "FAIL",
                f"Missing columns: {missing}",
            )

        return CheckResult(
            "A2: uhppoted_updates Metadata Columns",
            "PASS",
            f"created_timestamp ({cols['created_timestamp']}), "
            f"pushed_timestamp ({cols['pushed_timestamp']}) present.",
        )

    def check_idle_in_transaction(self) -> CheckResult:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT pid, usename, state, xact_start, left(query, 80)
                FROM pg_stat_activity
                WHERE datname = current_database()
                  AND state = 'idle in transaction';
                """
            )
            rows = cur.fetchall()

        if rows:
            summary = ", ".join(
                f"pid={r[0]} user={r[1]} since={r[3]}" for r in rows
            )
            return CheckResult(
                "A3: Zero idle-in-transaction Sessions",
                "FAIL",
                f"Found {len(rows)} idle-in-transaction session(s): {summary}",
            )

        return CheckResult(
            "A3: Zero idle-in-transaction Sessions",
            "PASS",
            "No sessions stuck in 'idle in transaction'.",
        )

    def check_controllers(self) -> CheckResult:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT DISTINCT serial_number
                FROM door_controller.controller
                WHERE serial_number IS NOT NULL
                ORDER BY serial_number;
                """
            )
            serials = [int(r[0]) for r in cur.fetchall()]

        if not serials:
            return CheckResult(
                "A4: Controller Topology",
                "FAIL",
                "No controllers with non-null serial_number found in door_controller.controller.",
            )

        return CheckResult(
            "A4: Controller Topology",
            "PASS",
            f"Found {len(serials)} controller(s): {serials}",
        )

    def check_pending_outbox(self) -> CheckResult:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT controller_serial_no, table_change, COUNT(*), MIN(created_timestamp)
                FROM uhppoted.uhppoted_updates
                WHERE synched = FALSE
                GROUP BY controller_serial_no, table_change
                ORDER BY controller_serial_no, table_change;
                """
            )
            rows = cur.fetchall()

        if rows:
            summary = "; ".join(
                f"ctrl={r[0]} {r[1]} (x{r[2]}, oldest={r[3]})" for r in rows
            )
            return CheckResult(
                "A5: Pending uhppoted_updates Outbox",
                "WARN",
                f"Pending unsynched rows waiting for watcher: {summary}",
            )

        return CheckResult(
            "A5: Pending uhppoted_updates Outbox",
            "PASS",
            "All uhppoted_updates rows are synched = TRUE.",
        )

    def run_preflight(self) -> List[CheckResult]:
        return [
            self.check_triggers(),
            self.check_update_columns(),
            self.check_idle_in_transaction(),
            self.check_controllers(),
            self.check_pending_outbox(),
        ]

    def inspect_reservations(
        self, fob_id: Optional[int] = None, target_date: Optional[str] = None
    ) -> Dict[str, Any]:
        with self.conn.cursor() as cur:
            if target_date:
                cur.execute(
                    """
                    SELECT reservation_id, property_id, reservation_date, from_time, to_time,
                           payment_made, deposit_on_file, agreement_received, event_type, door_id
                    FROM key_fobs.clubhouse_reservations
                    WHERE reservation_date = %s::date
                    ORDER BY from_time, reservation_id;
                    """,
                    (target_date,),
                )
            else:
                cur.execute(
                    """
                    SELECT reservation_id, property_id, reservation_date, from_time, to_time,
                           payment_made, deposit_on_file, agreement_received, event_type, door_id
                    FROM key_fobs.clubhouse_reservations
                    WHERE reservation_date = (NOW() AT TIME ZONE 'America/New_York')::DATE
                    ORDER BY from_time, reservation_id;
                    """
                )
            reservations = cur.fetchall()

            cur.execute("SELECT * FROM uhppoted.v_event_timeprofile;")
            event_profiles = cur.fetchall()

            cur.execute("SELECT * FROM uhppoted.v_door_firstcard;")
            door_firstcards = cur.fetchall()

            card_rows = []
            if fob_id is not None:
                cur.execute(
                    """
                    SELECT card_number, start_date, end_date, doors, firstcard, controller_id
                    FROM uhppoted.v_card_consolidated
                    WHERE card_number = %s
                    ORDER BY controller_id;
                    """,
                    (fob_id,),
                )
                card_rows = cur.fetchall()

            cur.execute(
                """
                SELECT rowid, record_date, table_change, controller_serial_no,
                       synched, created_timestamp, pushed_timestamp
                FROM uhppoted.uhppoted_updates
                ORDER BY rowid DESC
                LIMIT 10;
                """
            )
            recent_updates = cur.fetchall()

        return {
            "reservations": reservations,
            "event_profiles": event_profiles,
            "door_firstcards": door_firstcards,
            "card_rows": card_rows,
            "recent_updates": recent_updates,
        }

    def inspect_swipes(
        self, fob_id: Optional[int] = None, minutes: int = 30
    ) -> Dict[str, Any]:
        with self.conn.cursor() as cur:
            if fob_id is not None:
                cur.execute(
                    """
                    SELECT *
                    FROM door_controller.t_keyswipes
                    WHERE fob_id = %s
                    ORDER BY 1 DESC
                    LIMIT 15;
                    """,
                    (fob_id,),
                )
            else:
                cur.execute(
                    """
                    SELECT *
                    FROM door_controller.t_keyswipes
                    ORDER BY 1 DESC
                    LIMIT 15;
                    """
                )
            swipes = cur.fetchall()

            cur.execute(
                """
                SELECT log_id, username, action, details, created_at
                FROM key_fobs.audit_logs
                WHERE created_at >= NOW() - (%s * INTERVAL '1 minute')
                ORDER BY log_id DESC
                LIMIT 15;
                """,
                (minutes,),
            )
            audits = cur.fetchall()

        return {"swipes": swipes, "audits": audits}

    async def verify_live_controllers(
        self, fob_id: Optional[int] = None
    ) -> List[CheckResult]:
        if self._provider is None:
            from HOA_OS_Application.edge.DoorControllerAdapter import (
                UhppoteRestProvider,
            )

            self._provider = UhppoteRestProvider()

        results: List[CheckResult] = []
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT DISTINCT serial_number FROM door_controller.controller WHERE serial_number IS NOT NULL ORDER BY serial_number;"
            )
            controllers = [int(r[0]) for r in cur.fetchall()]

        for ctrl_id in controllers:
            for label, view_name, verify_fn in [
                ("event_time_profile", "uhppoted.v_event_timeprofile", self._provider.verify_time_profile_state),
                ("door_firstcard", "uhppoted.v_door_firstcard", self._provider.verify_door_firstcard_state),
                ("card", "uhppoted.v_card_consolidated", self._provider.verify_card_state),
            ]:
                with self.conn.cursor() as cur:
                    cur.execute(
                        "SELECT uhppoted.v_view_to_json_filtered(%s::regclass, %s, %s);",
                        (view_name, "controller_id", ctrl_id),
                    )
                    raw = cur.fetchone()
                    payloads = raw[0] if raw else []
                if isinstance(payloads, str):
                    payloads = json.loads(payloads)
                if not payloads:
                    results.append(
                        CheckResult(
                            f"L3: Controller {ctrl_id} {label}",
                            "PASS",
                            "No active payloads in DB view for today.",
                        )
                    )
                    continue

                if label == "card" and fob_id is not None:
                    payloads = [
                        p for p in payloads if int(p.get("card_number", -1)) == int(fob_id)
                    ]
                    if not payloads:
                        results.append(
                            CheckResult(
                                f"L3: Controller {ctrl_id} card ({fob_id})",
                                "WARN",
                                f"Fob {fob_id} not present in v_card_consolidated for controller {ctrl_id}.",
                            )
                        )
                        continue

                mismatches = 0
                for payload in payloads:
                    ok = await verify_fn(ctrl_id, payload)
                    if not ok:
                        mismatches += 1

                if mismatches:
                    results.append(
                        CheckResult(
                            f"L3: Controller {ctrl_id} {label}",
                            "FAIL",
                            f"{mismatches}/{len(payloads)} payload(s) did not match live controller state.",
                        )
                    )
                else:
                    results.append(
                        CheckResult(
                            f"L3: Controller {ctrl_id} {label}",
                            "PASS",
                            f"All {len(payloads)} payload(s) verified on live controller.",
                        )
                    )

        return results


def _print_results(results: Sequence[CheckResult]) -> bool:
    has_failure = False
    for r in results:
        print(f"[{r.status}] {r.name}: {r.detail}")
        if r.status == "FAIL":
            has_failure = True
    return not has_failure


def _resolve_dsn(args) -> str:
    if args.dsn:
        return args.dsn
    cfg = load_config(args.config) if args.config else load_config()
    dsn = (cfg or {}).get("settings", {}).get("postgres_connect_string")
    if not dsn:
        print("Error: postgres_connect_string not found. Pass --dsn or --config.", file=sys.stderr)
        sys.exit(2)
    return dsn


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="HOA_OS Physical Conformance & Deployment Verification CLI"
    )
    parser.add_argument(
        "command",
        choices=["preflight", "reservation", "swipes", "controller", "all"],
        help="Verification suite to run.",
    )
    parser.add_argument("--dsn", type=str, default=None, help="PostgreSQL connection string override.")
    parser.add_argument("--config", type=str, default=None, help="Path to YAML config file.")
    parser.add_argument("--fob", type=int, default=None, help="Test fob/card number to inspect.")
    parser.add_argument("--date", type=str, default=None, help="Reservation date (YYYY-MM-DD), defaults to today ET.")
    parser.add_argument("--minutes", type=int, default=30, help="Lookback window (minutes) for audit logs.")
    parser.add_argument(
        "--live-controller",
        action="store_true",
        help="Include live UHPPOTE controller readback when running 'all'.",
    )

    args = parser.parse_args(argv)
    dsn = _resolve_dsn(args)
    all_ok = True

    with ConformanceVerifier(dsn) as verifier:
        if args.command in ("preflight", "all"):
            print("=== Pre-Flight Infrastructure Conformance ===")
            all_ok &= _print_results(verifier.run_preflight())

        if args.command in ("reservation", "all"):
            print("\n=== Reservation & Outbox State ===")
            info = verifier.inspect_reservations(fob_id=args.fob, target_date=args.date)
            print(f"Reservations ({len(info['reservations'])}):")
            for r in info["reservations"]:
                print(f"  {r}")
            print(f"v_event_timeprofile ({len(info['event_profiles'])}):")
            for r in info["event_profiles"]:
                print(f"  {r}")
            print(f"v_door_firstcard ({len(info['door_firstcards'])}):")
            for r in info["door_firstcards"]:
                print(f"  {r}")
            if args.fob is not None:
                print(f"v_card_consolidated for fob {args.fob} ({len(info['card_rows'])}):")
                for r in info["card_rows"]:
                    print(f"  {r}")
            print(f"Recent uhppoted_updates ({len(info['recent_updates'])}):")
            for r in info["recent_updates"]:
                print(f"  {r}")

        if args.command in ("swipes", "all"):
            print("\n=== Recent Swipes & Audit Logs ===")
            info = verifier.inspect_swipes(fob_id=args.fob, minutes=args.minutes)
            print(f"Recent swipes ({len(info['swipes'])}):")
            for r in info["swipes"]:
                print(f"  {r}")
            print(f"Audit logs (last {args.minutes}m, {len(info['audits'])}):")
            for r in info["audits"]:
                print(f"  {r}")

        if args.command == "controller" or (args.command == "all" and args.live_controller):
            print("\n=== Live Controller Readback Conformance ===")
            ctrl_results = asyncio.run(verifier.verify_live_controllers(fob_id=args.fob))
            all_ok &= _print_results(ctrl_results)

    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())

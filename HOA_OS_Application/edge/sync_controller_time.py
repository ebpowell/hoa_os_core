"""
Utility script to query and synchronize date/time across UHPPOTE door controllers.

Ensures hardware real-time clocks (RTC) on access controllers match local Eastern Time
(America/New_York) so that hardware-evaluated time profiles and event datagrams
are aligned with facility schedules.

Usage:
    # Query current time on all controllers:
    python3 -m HOA_OS_Application.edge.sync_controller_time

    # Synchronize all controller clocks to current America/New_York time:
    python3 -m HOA_OS_Application.edge.sync_controller_time --set

    # Synchronize a specific controller:
    python3 -m HOA_OS_Application.edge.sync_controller_time --controller 405419896 --set
"""

import sys
import argparse
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import List, Tuple

try:
    from psycopg2 import connect
except ImportError:
    connect = None

from uhppoted import uhppote
from HOA_OS_Application.shared.utils import load_config, log_info, log_error, log_warning


def get_controllers_from_db(connect_string: str) -> List[Tuple[int, str]]:
    """Loads controller serial numbers and IP addresses from the database."""
    if not connect:
        return []
    try:
        with connect(connect_string) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT serial_number, ip_address FROM door_controller.controller WHERE serial_number IS NOT NULL;"
                )
                rows = cur.fetchall()
                controllers = []
                for sn, ip in rows:
                    if sn:
                        clean_ip = str(ip).replace("/32", "") if ip else ""
                        controllers.append((int(sn), clean_ip))
                return controllers
    except Exception as e:
        log_warning(f"Could not load controllers from database: {e}")
        return []


def main():
    parser = argparse.ArgumentParser(
        description="Query or synchronize UHPPOTE door controller hardware clocks."
    )
    parser.add_argument(
        "--set",
        dest="set_clock",
        action="store_true",
        help="Synchronize controller hardware RTC to local time.",
    )
    parser.add_argument(
        "--controller",
        type=int,
        default=None,
        help="Target a specific controller serial number (default: all configured controllers).",
    )
    parser.add_argument(
        "--timezone",
        default="America/New_York",
        help="Target timezone name (default: America/New_York).",
    )
    args = parser.parse_args()

    config = load_config()
    uhppoted_cfg = config.get("uhppoted", {})
    bind = uhppoted_cfg.get("bind", "0.0.0.0")
    broadcast = uhppoted_cfg.get("broadcast", "255.255.255.255:60000")
    connect_str = config.get("settings", {}).get("postgres_connect_string")

    try:
        local_tz = ZoneInfo(args.timezone)
    except Exception as e:
        print(f"Error: Invalid timezone '{args.timezone}': {e}", file=sys.stderr)
        sys.exit(1)

    u = uhppote.Uhppote(bind=bind, broadcast=broadcast)

    controllers = []
    if connect_str:
        controllers = get_controllers_from_db(connect_str)

    if args.controller:
        controllers = [(args.controller, "")]

    if not controllers:
        # Fallback to configured URLs or controller discovery
        ctrl_urls = config.get("settings", {}).get("controller_urls", [])
        print(f"No controllers found in database query. Configured controller URLs: {ctrl_urls}")
        return

    print("=" * 75)
    print(f"UHPPOTE Controller Clock Synchronizer")
    print(f"Target Timezone : {args.timezone}")
    print(f"Action          : {'SET CLOCK' if args.set_clock else 'QUERY ONLY'}")
    print("=" * 75)

    for sn, ip in controllers:
        now_local = datetime.now(local_tz)
        target_time_naive = now_local.replace(tzinfo=None)

        print(f"\n[Controller: {sn}] (IP: {ip or 'broadcast'})")
        try:
            # Query current time on controller
            resp = u.get_time(sn)
            if resp and getattr(resp, "datetime", None):
                ctrl_time = resp.datetime
                diff_sec = (ctrl_time - target_time_naive).total_seconds()
                print(f"  Current Controller RTC : {ctrl_time.strftime('%Y-%m-%d %H:%M:%S')}")
                print(f"  Local Reference Time   : {target_time_naive.strftime('%Y-%m-%d %H:%M:%S')} ({args.timezone})")
                print(f"  Offset from Local      : {diff_sec:+.1f} seconds")
            else:
                print(f"  Warning: No response to get_time from controller {sn}")

            if args.set_clock:
                print(f"  -> Setting controller clock to: {target_time_naive.strftime('%Y-%m-%d %H:%M:%S')}...")
                set_resp = u.set_time(sn, target_time_naive)
                if set_resp and getattr(set_resp, "datetime", None):
                    print(f"  [SUCCESS] Controller time successfully updated to: {set_resp.datetime}")
                else:
                    print(f"  [FAILED] Controller did not confirm time update.")
        except Exception as ex:
            print(f"  Error communicating with controller {sn}: {ex}")

    print("\n" + "=" * 75)


if __name__ == "__main__":
    main()

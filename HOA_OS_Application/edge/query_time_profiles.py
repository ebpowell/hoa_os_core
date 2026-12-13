"""
Utility script to query and display Time Profiles from a UHPPOTE controller.
Can query a specific time profile ID (2-254) or scan and dump all active profiles.
"""

import sys
import argparse
from datetime import date
from uhppoted import uhppote
from uhppoted.errors import TimeProfileNotFound

from HOA_OS_Application.shared.utils import load_config


def format_segment(seg):
    if not seg or (seg.start == "00:00" and seg.end == "00:00"):
        return "-"
    return f"{seg.start}-{seg.end}"


def format_weekdays(w):
    days = []
    if getattr(w, "monday", False): days.append("Mon")
    if getattr(w, "tuesday", False): days.append("Tue")
    if getattr(w, "wednesday", False): days.append("Wed")
    if getattr(w, "thursday", False): days.append("Thu")
    if getattr(w, "friday", False): days.append("Fri")
    if getattr(w, "saturday", False): days.append("Sat")
    if getattr(w, "sunday", False): days.append("Sun")
    return ",".join(days) if days else "None"


def query_profiles(controller_sn: int, specific_profile: int = None, min_id: int = 2, max_id: int = 254):
    config = load_config()
    uhppoted_cfg = config.get("uhppoted", {})
    bind = uhppoted_cfg.get("bind", "0.0.0.0")
    broadcast = uhppoted_cfg.get("broadcast", "255.255.255.255:60000")

    u = uhppote.Uhppote(bind=bind, broadcast=broadcast)

    print(f"\n--- Querying Time Profiles on Controller: {controller_sn} ---")

    # If querying a specific profile ID
    if specific_profile:
        print(f"Fetching Time Profile ID: {specific_profile}...")
        try:
            resp = u.get_time_profile_record(controller_sn, specific_profile)
            if resp:
                print(f"  Profile ID     : {resp.id}")
                print(f"  Valid Dates    : {resp.start_date} to {resp.end_date}")
                print(f"  Active Days    : {format_weekdays(resp.weekdays)}")
                print(f"  Segment 1      : {format_segment(resp.segments.get(1))}")
                print(f"  Segment 2      : {format_segment(resp.segments.get(2))}")
                print(f"  Segment 3      : {format_segment(resp.segments.get(3))}")
                print(f"  Linked Profile : {resp.linked_profile}")
            else:
                print(f"  Profile {specific_profile} is empty or not defined on controller.")
        except TimeProfileNotFound:
            print(f"  Profile {specific_profile} is not defined on controller.")
        except Exception as e:
            print(f"  Error fetching profile {specific_profile}: {e}")
        return

    # Scanning range of profiles
    print(f"Scanning Time Profile range [{min_id}..{max_id}] on controller {controller_sn}...")
    print(f"{'ID':<5} | {'Valid From':<10} | {'Valid To':<10} | {'Weekdays':<25} | {'Seg 1':<12} | {'Seg 2':<12} | {'Seg 3':<12} | {'Linked'}")
    print("-" * 105)

    found_count = 0
    today = date.today()

    for pid in range(min_id, max_id + 1):
        try:
            resp = u.get_time_profile_record(controller_sn, pid)
            if not resp or resp.id == 0:
                continue

            # Check if profile has any active segments or dates
            has_dates = bool(resp.start_date and resp.end_date)
            seg1 = format_segment(resp.segments.get(1))
            seg2 = format_segment(resp.segments.get(2))
            seg3 = format_segment(resp.segments.get(3))
            
            # Skip unconfigured blank profiles (0000-00-00 or no weekdays/segments)
            if not has_dates and seg1 == "-" and seg2 == "-" and seg3 == "-":
                continue

            found_count += 1
            weekdays_str = format_weekdays(resp.weekdays)
            linked_str = str(resp.linked_profile) if resp.linked_profile else "0"

            print(
                f"{resp.id:<5} | {str(resp.start_date):<10} | {str(resp.end_date):<10} | "
                f"{weekdays_str:<25} | {seg1:<12} | {seg2:<12} | {seg3:<12} | {linked_str}"
            )
        except TimeProfileNotFound:
            continue
        except Exception:
            continue

    print("-" * 105)
    print(f"Total Configured Time Profiles Found: {found_count}\n")


def main():
    parser = argparse.ArgumentParser(description="Query Time Profiles from a UHPPOTE controller.")
    parser.add_argument("controller", type=int, help="Controller hardware serial number (e.g. 423170127)")
    parser.add_argument("--profile", type=int, help="Specific Time Profile ID [2..254] to retrieve")
    parser.add_argument("--min", type=int, default=2, help="Starting Profile ID to scan (default: 2)")
    parser.add_argument("--max", type=int, default=120, help="Ending Profile ID to scan (default: 120)")
    args = parser.parse_args()

    query_profiles(
        controller_sn=args.controller,
        specific_profile=args.profile,
        min_id=args.min,
        max_id=args.max,
    )


if __name__ == "__main__":
    main()

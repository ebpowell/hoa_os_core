"""
Utility script to query and display cards stored on a UHPPOTE controller.
Can query by controller serial number, fetch card counts, check specific cards,
or dump all active card records directly from hardware.
"""

import sys
import argparse
from datetime import date
from uhppoted import uhppote
from uhppoted.errors import CardNotFound

from HOA_OS_Application.lib.utils import load_config


def query_controller(controller_sn: int, specific_card: int = None, dump_all: bool = False):
    config = load_config()
    uhppoted_cfg = config.get("uhppoted", {})
    bind = uhppoted_cfg.get("bind", "0.0.0.0")
    broadcast = uhppoted_cfg.get("broadcast", "255.255.255.255:60000")

    u = uhppote.Uhppote(bind=bind, broadcast=broadcast)

    print(f"\n--- Querying UHPPOTE Controller: {controller_sn} ---")
    
    # 1. Get total number of cards stored in the controller
    try:
        cards_resp = u.get_cards(controller_sn)
        if not cards_resp:
            print(f"Error: Controller {controller_sn} did not respond to get_cards request.")
            return
        total_cards = cards_resp.cards
        print(f"Total cards stored in controller memory: {total_cards}")
    except Exception as e:
        print(f"Failed to query card count from controller {controller_sn}: {e}")
        return

    # 2. Query a specific card if requested
    if specific_card:
        print(f"\nChecking card number: {specific_card}...")
        try:
            card = u.get_card(controller_sn, specific_card)
            if card:
                print(f"  Card Number  : {card.card_number}")
                print(f"  Valid Range  : {card.start_date} to {card.end_date}")
                print(f"  Doors (1-4)  : Door 1={card.doors[1]}, Door 2={card.doors[2]}, Door 3={card.doors[3]}, Door 4={card.doors[4]}")
                print(f"  PIN Code     : {card.pin}")
                print(f"  FirstCard    : {card.firstcard}")
            else:
                print(f"  Card {specific_card} not found on controller {controller_sn}.")
        except CardNotFound:
            print(f"  Card {specific_card} not found on controller {controller_sn}.")
        except Exception as e:
            print(f"  Error fetching card {specific_card}: {e}")

    # 3. Dump all cards stored on controller
    if dump_all:
        if total_cards == 0:
            print("No cards stored on controller.")
            return

        print(f"\nDumping all {total_cards} card records from controller {controller_sn} (1 to {total_cards}):")
        print(f"{'Index':<7} | {'Card Number':<12} | {'Valid From':<12} | {'Valid Until':<12} | {'Doors (1-4)':<20} | {'Status'}")
        print("-" * 80)

        active_count = 0
        today = date.today()

        for idx in range(1, total_cards + 1):
            try:
                card_record = u.get_card_by_index(controller_sn, idx)
                if not card_record or card_record.card_number in (0, 0xFFFFFFFF):
                    continue

                doors_str = f"[{card_record.door_1},{card_record.door_2},{card_record.door_3},{card_record.door_4}]"
                is_active = (card_record.start_date <= today <= card_record.end_date) and any(
                    [card_record.door_1, card_record.door_2, card_record.door_3, card_record.door_4]
                )
                status_str = "ACTIVE" if is_active else "EXPIRED/INACTIVE"
                if is_active:
                    active_count += 1

                print(
                    f"{idx:<7} | {card_record.card_number:<12} | "
                    f"{str(card_record.start_date):<12} | {str(card_record.end_date):<12} | "
                    f"{doors_str:<20} | {status_str}"
                )
            except Exception as e:
                print(f"{idx:<7} | Error reading record: {e}")

        print("-" * 80)
        print(f"Total Active Cards matching today's date ({today}): {active_count} of {total_cards}\n")


def main():
    parser = argparse.ArgumentParser(description="Query cards active on a UHPPOTE controller.")
    parser.add_argument("controller", type=int, help="Controller hardware serial number (e.g. 423170127)")
    parser.add_argument("--card", type=int, help="Specific card number to look up")
    parser.add_argument("--dump", action="store_true", help="Dump all card records stored on the controller")
    args = parser.parse_args()

    # If neither --card nor --dump was provided, default to --dump if total < 50, otherwise prompt
    query_controller(controller_sn=args.controller, specific_card=args.card, dump_all=args.dump or not args.card)


if __name__ == "__main__":
    main()

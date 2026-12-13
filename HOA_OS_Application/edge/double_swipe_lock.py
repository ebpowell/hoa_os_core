"""
Double Swipe & Early Close Door Lock Handler for HOA_OS

Monitors real-time swipe events for:
  1. Designated Manager Card Swipes:
     Immediately forces door mode back to CONTROLLED (mode=3), ending an event/normally-open mode early.
  2. Double Swipes:
     Two consecutive swipes from the same authorized card on the same door within a configurable
     time window (default 5.0 seconds) triggers an immediate door lock by resetting door mode
     to CONTROLLED (mode=3).

Logs all lock events to application logger and key_fobs.audit_logs in PostgreSQL.
"""

import os
import sys
import time
import argparse
from datetime import datetime
from typing import Dict, Optional, Set, Tuple

try:
    from psycopg2 import connect, sql
except ImportError:
    connect = None
    sql = None

from uhppoted import uhppote

from HOA_OS_Application.shared.utils import load_config, log_error, log_info, log_warning


def create_uhppote_client(config=None):
    config = config if config is not None else load_config() or {}
    uhppoted_config = config.get("uhppoted", {})
    bind = os.getenv("UHPPOTE_BIND") or uhppoted_config.get("bind", "0.0.0.0")
    broadcast = os.getenv("UHPPOTE_BROADCAST") or uhppoted_config.get(
        "broadcast", "255.255.255.255:60000"
    )
    listen = os.getenv("UHPPOTE_LISTEN") or uhppoted_config.get(
        "listen", "0.0.0.0:60001"
    )
    return uhppote.Uhppote(bind=bind, broadcast=broadcast, listen=listen)


class DoubleSwipeLock:
    """
    Handles double-swipe detection and manager card early-close locking.
    """

    def __init__(
        self,
        uhppote_client=None,
        connect_string: Optional[str] = None,
        controller_ips: Optional[Dict[int, str]] = None,
        window_seconds: float = 5.0,
        cooldown_seconds: float = 5.0,
        manager_cards: Optional[Set[int]] = None,
        default_delay: int = 3,
        enabled: bool = True,
    ):
        self.config = load_config() or {}
        ds_cfg = self.config.get("double_swipe", {})

        self.enabled = (
            enabled
            and os.getenv("DOUBLE_SWIPE_ENABLED", "true").lower() in ("true", "1", "yes")
            and ds_cfg.get("enabled", True)
        )

        # Time window (seconds) to detect a double swipe
        self.window_seconds = float(
            os.getenv("DOUBLE_SWIPE_WINDOW")
            or ds_cfg.get("window_seconds")
            or window_seconds
        )

        # Minimum time between lock executions on the same door
        self.cooldown_seconds = float(
            os.getenv("DOUBLE_SWIPE_COOLDOWN")
            or ds_cfg.get("cooldown_seconds")
            or cooldown_seconds
        )

        # Door unlock latch delay (seconds) when returning to controlled mode
        self.default_delay = int(
            os.getenv("DOUBLE_SWIPE_DEFAULT_DELAY")
            or ds_cfg.get("default_delay")
            or default_delay
        )

        # Designated manager card IDs
        self.manager_cards: Set[int] = set()
        if manager_cards:
            self.manager_cards.update(manager_cards)

        # Load from config / environment
        cfg_manager_cards = ds_cfg.get("manager_cards", [])
        if isinstance(cfg_manager_cards, list):
            self.manager_cards.update(int(c) for c in cfg_manager_cards if c)

        env_manager_cards = os.getenv("DOUBLE_SWIPE_MANAGER_CARDS", "")
        if env_manager_cards:
            for c in env_manager_cards.split(","):
                c_clean = c.strip()
                if c_clean.isdigit():
                    self.manager_cards.add(int(c_clean))

        self.connect_string = (
            connect_string
            or self.config.get("settings", {}).get("postgres_connect_string")
        )

        self.u = uhppote_client or create_uhppote_client(self.config)
        self.controller_ips: Dict[int, str] = controller_ips or {}

        # In-memory tracking: (controller_sn, door_no, card_no) -> timestamp (float)
        self.recent_swipes: Dict[Tuple[int, int, int], float] = {}

        # Cooldown tracking: (controller_sn, door_no) -> last_lock_timestamp (float)
        self.last_lock_time: Dict[Tuple[int, int], float] = {}

        if self.enabled:
            log_info(
                f"DoubleSwipeLock initialized: window={self.window_seconds}s, "
                f"cooldown={self.cooldown_seconds}s, manager_cards={list(self.manager_cards)}"
            )

    def is_manager_card(self, card_no: int) -> bool:
        """Checks if a card is an explicitly configured manager card."""
        return card_no in self.manager_cards

    def is_authorized_card(self, card_no: int, controller_sn: int, door_no: int) -> bool:
        """
        Validates whether a card is an active fob in PostgreSQL authorized for this door
        or has manager/board permissions.
        """
        if not self.connect_string:
            return True

        try:
            with connect(self.connect_string) as conn:
                with conn.cursor() as cur:
                    # 1. Check if card belongs to a manager/board group
                    cur.execute(
                        """
                        SELECT 1
                        FROM key_fobs.keyfobs kf
                        JOIN key_fobs.property_group_permissions pgp ON pgp.property_id = kf.property_id
                        JOIN key_fobs.groups g ON g.group_id = pgp.group_id
                        WHERE kf.fob_id = %s
                          AND (g.name ILIKE '%%board%%'
                               OR g.name ILIKE '%%admin%%'
                               OR g.name ILIKE '%%manager%%')
                        LIMIT 1;
                        """,
                        (card_no,),
                    )
                    if cur.fetchone():
                        return True

                    # 2. Check if card has active permission for this door
                    cur.execute(
                        """
                        SELECT 1
                        FROM key_fobs.keyfobs kf
                        JOIN key_fobs.property_group_permissions pgp ON pgp.property_id = kf.property_id
                        JOIN key_fobs.group_permissions gp ON gp.group_id = pgp.group_id
                        JOIN door_controller.door d ON d.door_id = gp.door_id
                        WHERE kf.fob_id = %s
                          AND (d.controller_serial_no = %s OR d.controller = %s)
                          AND d.door_no = %s
                        LIMIT 1;
                        """,
                        (card_no, controller_sn, controller_sn, door_no),
                    )
                    if cur.fetchone():
                        return True

                    # 3. Check if card belongs to an approved reservation for this door today
                    cur.execute(
                        """
                        SELECT 1
                        FROM key_fobs.keyfobs kf
                        JOIN key_fobs.clubhouse_reservations chr ON chr.property_id = kf.property_id
                        JOIN door_controller.door d ON d.door_id = chr.door_id
                        WHERE kf.fob_id = %s
                          AND chr.reservation_date = (NOW() AT TIME ZONE 'America/New_York')::DATE
                          AND chr.payment_made = TRUE
                          AND chr.deposit_on_file = TRUE
                          AND chr.agreement_received = TRUE
                          AND (d.controller_serial_no = %s OR d.controller = %s)
                          AND d.door_no = %s
                        LIMIT 1;
                        """,
                        (card_no, controller_sn, controller_sn, door_no),
                    )
                    return cur.fetchone() is not None

        except Exception as e:
            log_warning(f"Error checking card authorization in database: {e}")
            # Fail closed on DB lookup error so unauthorized cards cannot lock doors
            return False

    def get_cardholder_description(self, card_no: int) -> str:
        """Retrieves user/cardholder details for audit logging."""
        if not self.connect_string:
            return f"Card {card_no}"

        try:
            with connect(self.connect_string) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT o.first_name, o.last_name, p.property_id
                        FROM key_fobs.keyfobs kf
                        JOIN key_fobs.properties p ON p.property_id = kf.property_id
                        LEFT JOIN key_fobs.owners o ON o.property_id = p.property_id
                        WHERE kf.fob_id = %s
                        LIMIT 1;
                        """,
                        (card_no,),
                    )
                    row = cur.fetchone()
                    if row and (row[0] or row[1]):
                        name = f"{row[0] or ''} {row[1] or ''}".strip()
                        return f"Card {card_no} ({name}, Unit {row[2]})"
        except Exception:
            pass

        return f"Card {card_no}"

    def record_audit(self, card_no: int, controller_sn: int, door_no: int, reason: str):
        """Records door lock event in key_fobs.audit_logs."""
        if not self.connect_string:
            return

        username = self.get_cardholder_description(card_no)
        action = "Double Swipe Door Lock" if reason == "double_swipe" else "Manager Early Close Lock"
        details = (
            f"Reset door {door_no} on controller {controller_sn} to CONTROLLED mode (mode 3) "
            f"triggered by {reason}."
        )

        try:
            with connect(self.connect_string) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO key_fobs.audit_logs (username, action, details)
                        VALUES (%s, %s, %s);
                        """,
                        (username, action, details),
                    )
                    conn.commit()
            log_info(f"Audit log recorded for {action} on door {door_no}.")
        except Exception as e:
            log_error(f"Failed to record audit log for double swipe: {e}")

    def execute_lock(self, controller_sn: int, door_no: int, card_no: int, reason: str) -> bool:
        """
        Sends set_door_control command to the controller setting mode to 3 (CONTROLLED).
        """
        # Determine controller address for direct unicast if available
        controller_ip = self.controller_ips.get(int(controller_sn))
        if controller_ip:
            ip_str = controller_ip.replace("/32", "").strip()
            if ":" not in ip_str:
                ip_str = f"{ip_str}:60000"
            target = (int(controller_sn), ip_str, "udp")
        else:
            target = int(controller_sn)

        log_info(
            f"Executing door lock: Resetting Controller {controller_sn}, Door {door_no} "
            f"to CONTROLLED mode (mode 3, delay={self.default_delay}s, reason={reason})..."
        )

        try:
            # Mode 3 = CONTROLLED (Standard card-access mode; door is locked)
            res = self.u.set_door_control(
                controller=target,
                door=door_no,
                mode=3,
                delay=self.default_delay,
            )

            if res is not None:
                log_info(
                    f"Door {door_no} on Controller {controller_sn} successfully reset "
                    f"to CONTROLLED mode (mode 3)."
                )
                self.last_lock_time[(int(controller_sn), int(door_no))] = time.time()
                self.record_audit(card_no, controller_sn, door_no, reason)
                return True
            else:
                log_warning(
                    f"Controller {controller_sn} returned no response for set_door_control."
                )
                return False

        except Exception as e:
            log_error(f"Error executing set_door_control on controller {controller_sn}, door {door_no}: {e}")
            return False

    def handle_swipe(
        self,
        controller_sn: int,
        door_no: int,
        card_no: int,
        timestamp: Optional[datetime] = None,
    ) -> Optional[dict]:
        """
        Evaluates a swipe event for double-swipe or manager early-close triggers.
        Returns a dict with action details if a lock was executed, None otherwise.
        """
        if not self.enabled or not card_no or card_no <= 0:
            return None

        now = time.time()
        door_key = (int(controller_sn), int(door_no))
        swipe_key = (int(controller_sn), int(door_no), int(card_no))

        # Check cooldown to prevent duplicate executions from bouncing or rapid triple swipes
        last_lock = self.last_lock_time.get(door_key, 0.0)
        if (now - last_lock) < self.cooldown_seconds:
            return None

        # 1. Manager Card: Immediate lock on single swipe
        if self.is_manager_card(card_no):
            log_info(
                f"[EARLY-CLOSE] Manager card {card_no} swiped on Controller {controller_sn}, Door {door_no}."
            )
            success = self.execute_lock(controller_sn, door_no, card_no, reason="manager_card")
            # Clear previous swipe history for this card
            self.recent_swipes.pop(swipe_key, None)
            return {"action": "lock", "reason": "manager_card", "success": success}

        # 2. Double Swipe Detection: Same card on same door within window_seconds
        prev_time = self.recent_swipes.get(swipe_key)
        self.recent_swipes[swipe_key] = now

        # Prune older entries to keep memory footprint bounded
        self._prune_recent_swipes(now)

        if prev_time is not None:
            elapsed = now - prev_time
            # Ignore duplicate packet echoes (under 250ms), check if within window
            if 0.25 <= elapsed <= self.window_seconds:
                log_info(
                    f"[DOUBLE-SWIPE] Detected double swipe from Card {card_no} on "
                    f"Controller {controller_sn}, Door {door_no} ({elapsed:.2f}s interval)."
                )

                # Verify card authorization
                if self.is_authorized_card(card_no, controller_sn, door_no):
                    success = self.execute_lock(controller_sn, door_no, card_no, reason="double_swipe")
                    self.recent_swipes.pop(swipe_key, None)
                    return {"action": "lock", "reason": "double_swipe", "success": success}
                else:
                    log_warning(
                        f"[DOUBLE-SWIPE] Card {card_no} is not authorized to lock door {door_no}."
                    )

        return None

    def _prune_recent_swipes(self, now: float):
        """Removes entries older than 2x the swipe window."""
        if len(self.recent_swipes) > 50:
            cutoff = now - (self.window_seconds * 2)
            stale_keys = [k for k, ts in self.recent_swipes.items() if ts < cutoff]
            for k in stale_keys:
                self.recent_swipes.pop(k, None)


def main():
    """Standalone CLI entry point for testing or running double swipe lock service."""
    parser = argparse.ArgumentParser(description="Double Swipe & Early Close Door Lock Utility")
    parser.add_argument("--controller", type=int, help="Target Controller Serial Number")
    parser.add_argument("--door", type=int, default=1, help="Target Door Number [1..4]")
    parser.add_argument("--manager-card", type=int, help="Authorized manager card ID")
    parser.add_argument("--lock", action="store_true", help="Immediately force target door to CONTROLLED mode (mode 3)")
    parser.add_argument("--listen", action="store_true", help="Run standalone event listener for double swipes")

    args = parser.parse_args()

    manager_cards = {args.manager_card} if args.manager_card else None
    handler = DoubleSwipeLock(manager_cards=manager_cards)

    if args.lock:
        if not args.controller:
            print("Error: --controller is required with --lock", file=sys.stderr)
            sys.exit(1)
        print(f"Forcing Controller {args.controller}, Door {args.door} to CONTROLLED mode...")
        card = args.manager_card or 999999
        ok = handler.execute_lock(args.controller, args.door, card, reason="cli_manual")
        print("Success!" if ok else "Failed.")
        sys.exit(0 if ok else 1)

    if args.listen:
        from HOA_OS_Application.edge.realtime_swipe_listener import SwipeListener
        print("Starting SwipeListener with DoubleSwipeLock enabled...")
        listener = SwipeListener()
        listener.run()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()

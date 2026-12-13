"""
Real-time UHPPOTE Event Listener & Swipe Recorder for HOA_OS

Listens for live UHPPOTE controller event packets (UDP port 60001 by default),
decodes card swipe and door events, and writes them directly into PostgreSQL
(door_controller.t_keyswipes table).

Also periodically checks and configures controllers to ensure event notifications
are directed to this listener host.
"""

import os
import signal
import sys
import threading
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from ipaddress import IPv4Address
from typing import Dict, Optional

try:
    from psycopg2 import connect, sql
except ImportError:
    connect = None
    sql = None
from uhppoted import uhppote

from HOA_OS_Application.shared.utils import load_config, log_error, log_info, log_warning
from HOA_OS_Application.edge.double_swipe_lock import DoubleSwipeLock


class SwipeListener:
    def __init__(self):
        self.config = load_config()
        self.connect_string = self.config.get("settings", {}).get("postgres_connect_string")
        if not self.connect_string:
            raise ValueError("settings.postgres_connect_string not found in configuration.")

        uhppoted_config = self.config.get("uhppoted", {})
        self.bind_addr = os.getenv("UHPPOTE_BIND") or uhppoted_config.get("bind", "0.0.0.0")
        self.broadcast_addr = os.getenv("UHPPOTE_BROADCAST") or uhppoted_config.get(
            "broadcast", "255.255.255.255:60000"
        )
        self.listen_addr = os.getenv("UHPPOTE_LISTEN") or uhppoted_config.get("listen", "0.0.0.0:60001")

        self.u = uhppote.Uhppote(
            bind=self.bind_addr,
            broadcast=self.broadcast_addr,
            listen=self.listen_addr,
        )

        self.running = True
        self.controller_ips: Dict[int, str] = {}
        self.db_conn = None
        self._init_db()

        # Timezone configuration: Controller RTCs are synced to Eastern Time (America/New_York);
        # can be overridden via CONTROLLER_TIMEZONE if a controller runs in UTC.
        settings_cfg = self.config.get("settings", {})
        target_tz_name = (
            os.getenv("TARGET_TIMEZONE")
            or os.getenv("TZ")
            or settings_cfg.get("timezone")
            or "America/New_York"
        )
        try:
            self.target_tz = ZoneInfo(target_tz_name)
        except Exception:
            self.target_tz = ZoneInfo("America/New_York")

        ctrl_tz_name = (
            os.getenv("CONTROLLER_TIMEZONE")
            or settings_cfg.get("controller_timezone")
            or target_tz_name
        )
        try:
            self.controller_tz = ZoneInfo(ctrl_tz_name)
        except Exception:
            self.controller_tz = self.target_tz

        # Initialize double-swipe and early-close lock handler
        self.double_swipe_lock = DoubleSwipeLock(
            uhppote_client=self.u,
            connect_string=self.connect_string,
            controller_ips=self.controller_ips,
        )

    def _init_db(self):
        """Initializes database connection and loads controller details."""
        try:
            self.db_conn = connect(self.connect_string)
            self.db_conn.autocommit = True
            self.load_controller_mappings()
        except Exception as e:
            log_error(f"Error initializing database connection: {e}")
            raise

    def ensure_db_connection(self):
        """Re-establishes database connection if dropped."""
        try:
            if self.db_conn is None or self.db_conn.closed:
                self.db_conn = connect(self.connect_string)
                self.db_conn.autocommit = True
            else:
                with self.db_conn.cursor() as cur:
                    cur.execute("SELECT 1")
        except Exception:
            log_warning("Database connection lost; reconnecting...")
            try:
                if self.db_conn and not self.db_conn.closed:
                    self.db_conn.close()
            except Exception:
                pass
            self.db_conn = connect(self.connect_string)
            self.db_conn.autocommit = True

    def load_controller_mappings(self):
        """Loads controller IP addresses mapped by controller_serial_no."""
        self.ensure_db_connection()
        try:
            with self.db_conn.cursor() as cur:
                # Query controller table for serial number and IP address
                cur.execute(
                    "SELECT serial_number, ip_address FROM door_controller.controller "
                    "WHERE serial_number IS NOT NULL;"
                )
                rows = cur.fetchall()
                for serial, ip in rows:
                    if serial:
                        self.controller_ips[int(serial)] = str(ip).replace("/32", "")
            if hasattr(self, 'double_swipe_lock') and self.double_swipe_lock:
                self.double_swipe_lock.controller_ips = self.controller_ips
            log_info(f"Loaded {len(self.controller_ips)} controller IP mappings from database.")
        except Exception as e:
            log_warning(f"Could not load controller IP mappings from database: {e}")

    def configure_controller_listeners(self, listener_ip: Optional[str] = None, listener_port: int = 60001):
        """
        Sends set_listener command to all controllers to ensure they forward
        live events to this listener's IP and port.
        """
        if not listener_ip:
            # If not explicitly specified, skip auto-configuration or rely on broadcast
            return

        try:
            ip_obj = IPv4Address(listener_ip)
            for serial in self.controller_ips.keys():
                try:
                    res = self.u.set_listener(serial, ip_obj, listener_port)
                    if res and res.ok:
                        log_info(f"Configured controller {serial} event listener -> {listener_ip}:{listener_port}")
                    else:
                        log_warning(f"Controller {serial} rejected set_listener command")
                except Exception as e:
                    log_warning(f"Failed to configure event listener on controller {serial}: {e}")
        except Exception as e:
            log_error(f"Error in configure_controller_listeners: {e}")

    def on_event(self, event):
        """
        Callback invoked by uhppote for each received 64-byte event UDP packet.
        """
        try:
            if not event:
                return

            controller_sn = getattr(event, "controller", None)
            card_no = getattr(event, "event_card", None)
            door_no = getattr(event, "event_door", None)
            access_granted = getattr(event, "event_access_granted", None)
            timestamp = getattr(event, "event_timestamp", None)
            event_type = getattr(event, "event_type", None)

            # If there's no card number or it's a non-swipe event (e.g. system heartbeat/door sensor),
            # we can still log or record it. For door swipes, card_no > 0.
            if not card_no or card_no == 0:
                # Non-card event (door sensor, button press, system event)
                return

            # Determine Allow vs Forbid status matching system conventions
            status = "Allow" if access_granted else "Forbid"

            # Format timestamp string (YYYY-MM-DD HH:MM:SS) in local target timezone (America/New_York / EST)
            if isinstance(timestamp, datetime):
                # When controller transmits naive UTC timestamp, convert to target local timezone
                if timestamp.tzinfo is None:
                    src_dt = timestamp.replace(tzinfo=self.controller_tz)
                else:
                    src_dt = timestamp.astimezone(self.controller_tz)
                local_dt = src_dt.astimezone(self.target_tz)
                swipe_ts_str = local_dt.strftime("%Y-%m-%d %H:%M:%S")
            else:
                local_dt = datetime.now(self.target_tz)
                swipe_ts_str = local_dt.strftime("%Y-%m-%d %H:%M:%S")

            # Resolve controller IP URL
            controller_ip = self.controller_ips.get(int(controller_sn), "0.0.0.0")
            if not controller_ip.startswith("http"):
                door_controller_url = f"http://{controller_ip}"
            else:
                door_controller_url = controller_ip

            log_info(
                f"[SWIPE] Controller: {controller_sn} | Door: {door_no} | "
                f"Card: {card_no} | Status: {status} | Time: {swipe_ts_str}"
            )

            # Insert into database
            self.record_swipe(
                fob_id=int(card_no),
                status=status,
                door=int(door_no) if door_no else 1,
                swipe_timestamp=swipe_ts_str,
                door_controller_ip=door_controller_url,
            )

            # Evaluate swipe for double-swipe lock or manager early close
            if getattr(self, "double_swipe_lock", None) and self.double_swipe_lock.enabled:
                try:
                    self.double_swipe_lock.handle_swipe(
                        controller_sn=int(controller_sn),
                        door_no=int(door_no) if door_no else 1,
                        card_no=int(card_no),
                        timestamp=timestamp if isinstance(timestamp, datetime) else None,
                    )
                except Exception as ex:
                    log_error(f"Error handling double-swipe lock: {ex}")

        except Exception as e:
            log_error(f"Error processing received event: {e}")

    def record_swipe(self, fob_id: int, status: str, door: int, swipe_timestamp: str, door_controller_ip: str):
        """Writes swipe record into door_controller.t_keyswipes table."""
        self.ensure_db_connection()
        try:
            with self.db_conn.cursor() as cur:
                # Query next record_id safely
                cur.execute("SELECT COALESCE(MAX(record_id), 0) + 1 FROM door_controller.t_keyswipes;")
                next_record_id = cur.fetchone()[0]

                insert_sql = sql.SQL(
                    "INSERT INTO door_controller.t_keyswipes "
                    "(record_id, fob_id, status, door, swipe_timestamp, door_controller_ip) "
                    "VALUES (%s, %s, %s, %s, %s, %s);"
                )
                cur.execute(
                    insert_sql,
                    (next_record_id, fob_id, status, door, swipe_timestamp, door_controller_ip),
                )
                self.db_conn.commit()
        except Exception as e:
            if self.db_conn:
                self.db_conn.rollback()
            log_error(f"Failed to record swipe in database: {e}")

    def run(self):
        """Starts the real-time event listener loop."""
        log_info(f"Starting UHPPOTE Real-Time Swipe Listener on {self.listen_addr}...")

        # Optional listener configuration from env var
        listener_host = os.getenv("LISTEN_HOST")
        if listener_host:
            self.configure_controller_listeners(listener_ip=listener_host)

        try:
            # u.listen blocks and calls self.on_event on each received packet
            self.u.listen(self.on_event)
        except Exception as e:
            if self.running:
                log_error(f"Error in UHPPOTE listener: {e}")
        finally:
            self.close()

    def close(self):
        self.running = False
        if self.db_conn and not self.db_conn.closed:
            self.db_conn.close()
            log_info("Closed database connection.")


def main():
    listener = SwipeListener()

    def signal_handler(sig, frame):
        log_info("Shutdown signal received. Stopping listener...")
        listener.close()
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    listener.run()


if __name__ == "__main__":
    main()

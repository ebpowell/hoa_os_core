import asyncio
import json
import os
from typing import Dict, List, Optional, Tuple
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
try:
    from psycopg2 import connect, sql
except (ImportError, Exception):
    connect = None
    class _MockSql:
        @staticmethod
        def SQL(s):
            return s
        @staticmethod
        def Identifier(s):
            return s
    sql = _MockSql()
from HOA_OS_Application.edge.DoorControllerAdapter import UhppoteRestProvider
from HOA_OS_Application.edge.base import DoorAccessCard, u as uhppote_client
from HOA_OS_Application.shared.utils import load_config, log_info, log_error, log_warning


def unlock_door(controller_id: int, door_no: int, controller_ip: Optional[str] = None) -> bool:
    """Send a door-open command through the UHPPOTED controller client."""
    target = (controller_id, controller_ip, "udp") if controller_ip else controller_id
    response = uhppote_client.open_door(target, door_no)
    return response is not None and bool(response.opened)


class Watcher:
    def __init__(self, poll_interval: int = 3600):
        self.u = UhppoteRestProvider()
        # self.CONTROLLER_ID = controller_id
        self.poll_interval = poll_interval
        self.last_sync_time: Optional[datetime] = None
        self.connect_string = None
        self.db_con = None
        self.timezone_name = os.getenv("CONTROLLER_TIMEZONE") or os.getenv("TZ") or "America/New_York"
        self._last_clock_sync_key: Dict[int, Tuple[date, Optional[timedelta]]] = {}
        self._init_db()

    def _init_db(self):
        config = load_config()
        self.connect_string = config.get("settings", {}).get("postgres_connect_string")
        if not self.connect_string:
            raise ValueError("settings.postgres_connect_string not found in configuration.")
        self.db_con = connect(self.connect_string)
        self.db_con.autocommit = True
        self.controllers = self.get_controllers_from_db()

    def ensure_connection(self):
        """Re-establish database connection if closed or broken."""
        try:
            if self.db_con is None or self.db_con.closed:
                self.db_con = connect(self.connect_string)
                self.db_con.autocommit = True
            else:
                with self.db_con.cursor() as cur:
                    cur.execute("SELECT 1")
        except Exception:
            log_warning("Database connection dropped; reconnecting...")
            try:
                if self.db_con and not self.db_con.closed:
                    self.db_con.close()
            except Exception:
                pass
            self.db_con = connect(self.connect_string)
            self.db_con.autocommit = True

    def __del__(self):
        if hasattr(self, 'db_con') and self.db_con and not self.db_con.closed:
            self.db_con.close()

    async def sync_controller_clock_if_needed(self, controller_id: int) -> bool:
        """Syncs controller hardware RTC on startup, daily rollover, and DST transitions."""
        if not hasattr(self.u, "sync_controller_time"):
            return False
        now_local = datetime.now(ZoneInfo(self.timezone_name))
        sync_key = (now_local.date(), now_local.utcoffset())
        if self._last_clock_sync_key.get(controller_id) == sync_key:
            return False
        try:
            ok = await self.u.sync_controller_time(controller_id, self.timezone_name)
            if ok:
                self._last_clock_sync_key[controller_id] = sync_key
                log_info(
                    f"Synchronized RTC for controller {controller_id} to "
                    f"{now_local.strftime('%Y-%m-%d %H:%M:%S')} ({self.timezone_name})"
                )
            else:
                log_warning(f"Controller {controller_id} rejected RTC clock synchronization.")
            return bool(ok)
        except Exception as e:
            log_warning(f"Failed to synchronize RTC for controller {controller_id}: {e}")
            return False

    async def sync_controllers(self):
        self.ensure_connection()
        # Refresh controller list on each cycle in case topology changed
        db_controllers = self.get_controllers_from_db()
        if db_controllers:
            self.controllers = db_controllers
        for controller_id in self.controllers:
            log_info(f"Synchronizing controller {controller_id}")
            try:
                await self.sync_controller_clock_if_needed(controller_id=controller_id)
                await self.get_changes_since_last_sync(controller_id=controller_id)
            except Exception as e:
                log_error(f"Error synchronizing controller {controller_id}: {e}")


    async def get_changes_since_last_sync(self, controller_id: int) -> List[DoorAccessCard]:
        # Tier 1: Check uhppoted.uhppoted_updates table for pending changes
        pending_changes = self.get_pending_tier1_changes(controller_id)
        for table_change in pending_changes:
            log_info(f"Controller {controller_id} has pending updates for table: {table_change}")
            await self.sync_table_change(controller_id, table_change)
            self.update_synch_record(controller_id, table_change)

        # Tier 2: Examine uhppoted.v_event_timeprofile for upcoming events for the current date
        if not self.is_tier2_synced_today(controller_id):
            if self.has_upcoming_events_today(controller_id):
                log_info(
                    f"Controller {controller_id} has upcoming Tier 2 events for current date; "
                    "syncing event_time_profile, door_firstcard, and card"
                )
                await self.sync_table_change(controller_id, "event_time_profile")
                await self.sync_table_change(controller_id, "door_firstcard")
                await self.sync_table_change(controller_id, "card")
                self.log_tier2_event_sync(controller_id)

        return []

    _TIER1_SYNC_ORDER = {
        "static_time_profile": 0,
        "event_time_profile": 1,
        "door_firstcard": 2,
        "card": 3,
    }

    def get_pending_tier1_changes(self, controller_id: int) -> List[str]:
        cur = self.db_con.cursor()
        try:
            cur.execute(
                sql.SQL("SELECT DISTINCT table_change FROM uhppoted.uhppoted_updates WHERE synched = False and controller_serial_no = %s"),
                (controller_id,),
            )
            rows = cur.fetchall()
            changes = [row[0] for row in rows]
            changes.sort(key=lambda tc: self._TIER1_SYNC_ORDER.get(tc, 99))
            return changes
        except Exception as e:
            log_error(f"Error fetching pending Tier 1 updates for controller {controller_id}: {e}")
            raise
        finally:
            cur.close()

    async def sync_table_change(self, controller_id: int, table_change: str) -> bool:
        if table_change == "card":
            view_name = "uhppoted.v_card_consolidated"
        elif table_change == "static_time_profile":
            view_name = "uhppoted.v_static_timeprofile"
        elif table_change == "event_time_profile":
            view_name = "uhppoted.v_event_timeprofile"
        elif table_change == "door_firstcard":
            view_name = "uhppoted.v_door_firstcard"
        else:
            log_warning(f"Unknown table_change type: {table_change}")
            return False

        cur = self.db_con.cursor()
        try:
            cur.execute(
                sql.SQL(
                    "SELECT uhppoted.v_view_to_json_filtered(%s::regclass, %s, %s)"
                ),
                (view_name, "controller_id", controller_id),
            )
            raw = cur.fetchone()
            payloads = raw[0] if raw else None
        except Exception as e:
            log_error(f"Error executing view {view_name} for controller {controller_id}: {e}")
            raise e
        finally:
            cur.close()

        if isinstance(payloads, str):
            payloads = json.loads(payloads)
            log_info(f"Fetched {len(payloads)} payloads for controller {controller_id} / table_change {table_change}")

        if not payloads:
            log_info(f"No {table_change} payloads found for controller {controller_id}; marking update as synchronized.")
            return True

        for payload in payloads:
            if table_change == "card":
                succeeded = await self.u.sync_card_from_json(controller_id, payload)
                verified = await self.u.verify_card_state(controller_id, payload)
            elif table_change in {"static_time_profile", "event_time_profile"}:
                succeeded = await self.u.sync_time_profile_from_json(controller_id, payload)
                verified = await self.u.verify_time_profile_state(controller_id, payload)
            elif table_change == "door_firstcard":
                succeeded = await self.u.sync_door_firstcard_from_json(controller_id, payload)
                verified = await self.u.verify_door_firstcard_state(controller_id, payload)
            else:
                log_warning(f"Unknown table_change type: {table_change}")
                continue

            if succeeded is None or getattr(
                succeeded, "stored", getattr(succeeded, "ok", True)
            ) is False:
                raise RuntimeError(f"Controller {controller_id} rejected {table_change} update")
            if not verified:
                raise RuntimeError(
                    f"Controller {controller_id} did not match expected state after {table_change} update"
                )

        if table_change == "card" and hasattr(self.u, "prune_unlisted_cards"):
            expected_cards = {
                int(p["card_number"])
                for p in payloads
                if isinstance(p, dict) and p.get("card_number") is not None
            }
            if expected_cards:
                try:
                    pruned = await self.u.prune_unlisted_cards(controller_id, expected_cards)
                    if pruned:
                        log_info(
                            f"Pruned {len(pruned)} removed/unlisted card(s) from controller {controller_id}: {pruned}"
                        )
                except Exception as prune_err:
                    log_warning(f"Error pruning unlisted cards on controller {controller_id}: {prune_err}")

        return True

    def is_tier2_synced_today(self, controller_id: int) -> bool:
        cur = self.db_con.cursor()
        try:
            cur.execute(
                sql.SQL(
                    "SELECT 1 FROM uhppoted.uhppoted_updates "
                    "WHERE controller_serial_no = %s AND record_date = CURRENT_DATE "
                    "AND table_change = 'event_time_profile' AND synched = TRUE LIMIT 1"
                ),
                (controller_id,),
            )
            row = cur.fetchone()
            return bool(row and row[0])
        except Exception as e:
            log_error(f"Error checking Tier 2 sync status for controller {controller_id}: {e}")
            return False
        finally:
            cur.close()

    def has_upcoming_events_today(self, controller_id: int) -> bool:
        cur = self.db_con.cursor()
        try:
            cur.execute(
                sql.SQL(
                    "SELECT 1 FROM uhppoted.v_event_timeprofile "
                    "WHERE controller_id = %s LIMIT 1"
                ),
                (controller_id,),
            )
            row = cur.fetchone()
            return bool(row and row[0])
        except Exception as e:
            log_error(f"Error checking upcoming events in v_event_timeprofile for controller {controller_id}: {e}")
            return False
        finally:
            cur.close()

    def log_tier2_event_sync(self, controller_id: int):
        cur = self.db_con.cursor()
        try:
            query = sql.SQL(
                "INSERT INTO uhppoted.uhppoted_updates (record_date, table_change, synched, controller_serial_no, pushed_timestamp) "
                "VALUES (CURRENT_DATE, %s, TRUE, %s, CURRENT_TIMESTAMP)"
            )
            cur.execute(query, ("event_time_profile", controller_id))
            self.db_con.commit()
            log_info(f"Recorded Tier 2 event synchronization in uhppoted.uhppoted_updates for controller {controller_id}")
        except Exception as e:
            self.db_con.rollback()
            log_error(f"Error logging Tier 2 event synchronization for controller {controller_id}: {e}")
            raise
        finally:
            cur.close()

    def update_synch_record(self, controller_id: int, table_change: str):
        cur = self.db_con.cursor()
        try:
            query = sql.SQL(
                "UPDATE uhppoted.uhppoted_updates SET synched = TRUE, pushed_timestamp = CURRENT_TIMESTAMP "
                "WHERE controller_serial_no = %s AND table_change = %s AND synched = FALSE"
            )
            cur.execute(query, (controller_id, table_change))
            self.db_con.commit()
        except Exception as e:  
            self.db_con.rollback()
            log_error(f"Error updating synch record for controller {controller_id} / {table_change}: {e}")      
        finally:
            cur.close()

    def get_controllers_from_db(self) -> List[int]:
        cur = self.db_con.cursor()
        try:
            cur.execute("SELECT DISTINCT serial_number FROM door_controller.controller WHERE serial_number IS NOT NULL")
            rows = cur.fetchall()
            return [int(row[0]) for row in rows]
        except Exception as e:
            log_error(f"Error fetching controllers from database: {e}")
            return []
        finally:
            cur.close()

    def get_serial_number(self, controller_id: int) -> Optional[str]:
        cur = self.db_con.cursor()
        try:
            cur.execute(
                sql.SQL("SELECT DISTINCT serial_number " \
                "FROM door_controller.controller WHERE controller_id = %s"),
                (controller_id,)
            )
            row = cur.fetchone()
            if row:
                return str(row[0])
            else:
                log_warning(f"No serial number found for controller {controller_id}")
                return None
        except Exception as e:
            log_error(f"Error fetching serial number for controller {controller_id}: {e}")
            return None
        finally:
            cur.close()



if __name__ == "__main__":
    import os

    async def run_watcher():
        # Default to 3600s (1 hour), allow override via WATCHER_POLL_INTERVAL env var
        poll_interval = int(os.getenv("WATCHER_POLL_INTERVAL", "3600"))
        log_info(f"Starting HOA_OS Watcher service with {poll_interval}s ({poll_interval / 3600:.2f}h) interval.")
        watcher = Watcher(poll_interval=poll_interval)
        try:
            while True:
                try:
                    await watcher.sync_controllers()
                except Exception as e:
                    log_error(f"Unexpected error during controller sync cycle: {e}")

                log_info(f"Sync cycle complete. Sleeping for {watcher.poll_interval}s until next cycle.")
                await asyncio.sleep(watcher.poll_interval)
        finally:
            await watcher.u.client.aclose()

    try:
        asyncio.run(run_watcher())
    except (KeyboardInterrupt, SystemExit):
        log_info("Watcher service stopped by signal.")

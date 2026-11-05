import asyncio
import json
from typing import List, Optional
from datetime import datetime
from psycopg2 import connect, sql
from HOA_OS_Application.lib.DoorControllerAdapter import UhppoteRestProvider
from HOA_OS_Application.lib.base import DoorAccessCard
from HOA_OS_Application.lib.utils import load_config, log_info, log_error, log_warning

class Watcher:
    def __init__(self, poll_interval: int = 1200):
        self.u = UhppoteRestProvider()
        # self.CONTROLLER_ID = controller_id
        self.poll_interval = poll_interval
        self.last_sync_time: Optional[datetime] = None
        config = load_config()
        connect_string = config.settings.get("database", {}).get("connect_string")
        if not connect_string:
            log_warning("Database connection string not found in configuration.")   
        self.db_con = connect(connect_string)
        # Get the contollers from the database
        self.controllers = self.get_controllers_from_db()

    def __del__(self):
        if hasattr(self, 'db_con') and self.db_con:
            self.db_con.close()

    async def sync_controllers(self):
        for controller_id in self.controllers:
            serial_number = self.get_serial_number(controller_id)
            log_info(f"Synchronizing controller {serial_number} (ID: {controller_id})")
            try:
                await self.get_changes_since_last_sync(serial_number=serial_number)
                # self.U.sync_controller(controller_id, serial_number=serial_number, force_sync=True)
            except Exception as e:
                log_error(f"Error synchronizing controller {controller_id}: {e}")


    async def get_changes_since_last_sync(self, serial_number: str) -> List[DoorAccessCard]:
        cur = self.db_con.cursor()
        try:
            cur.execute(sql.SQL("SELECT DISTINCT table_change FROM uhppoted.v_synch_changes"))
            rows = cur.fetchall()
            for row in rows:
                table_change = row[0]
                if table_change in {"card", "static_time_profile", "event_time_profile"}:
                    if table_change == "card":
                        view_name = "uhppoted.v_card_consolidated"
                        filter_column = "controller_id"
                    elif table_change == "static_time_profile":
                        view_name = "uhppoted.v_static_timeprofile"
                        filter_column = "controller_id"
                    elif table_change == "event_time_profile":
                        view_name = "uhppoted.v_event_timeprofile"
                        filter_column = "controller_id"
                    elif table_change == "door_firstcard":
                        view_name = "uhppoted.v_door_firstcard"
                        filter_column = "controller_id"
                    else:
                        log_warning(f"Unknown table_change type: {table_change}")
                        continue

                    cur.execute(
                        sql.SQL(
                            "SELECT uhppoted.v_view_to_json_filtered(%s::regclass, %s, %s)"
                        ),
                        (view_name, filter_column, serial_number),
                    )
                    payloads = cur.fetchone()[0]
                    if isinstance(payloads, str):
                        payloads = json.loads(payloads)

                    if not payloads:
                        log_warning(f"No {table_change} payloads found; update remains pending.")
                        continue

                    for payload in payloads:
                        if table_change == "card":
                            succeeded = await self.u.sync_card_from_json(serial_number, payload)
                        elif table_change == "static_time_profile" or table_change == "event_time_profile":
                            succeeded = await self.u.sync_time_profile_from_json(serial_number, payload)
                        elif table_change == "door_firstcard":
                            succeeded = await self.u.sync_door_firstcard_from_json(serial_number, payload)
                        else:
                            log_warning(f"Unknown table_change type: {table_change}")
                            continue
                        if succeeded is None or getattr(
                            succeeded, "stored", getattr(succeeded, "ok", True)
                        ) is False:
                            raise RuntimeError(f"Controller rejected {table_change} update")
                    self.update_synch_record(table_change)
                elif table_change == "door_firstcard":
                    log_warning(
                        "Door FirstCard update remains pending: no SQL schedule view is defined."
                    )
                else:
                    log_warning(f"Unknown table_change type: {table_change}")
        except Exception as e:
            log_error(f"Error fetching changes since last sync: {e}")
        finally:
            cur.close()
        return []

    def update_synch_record(self, table_change: str):
        cur = self.db_con.cursor()
        try:
            query = sql.SQL(
                "UPDATE uhppoted.uhppoted_updates SET synched = TRUE "
                "WHERE table_change = %s AND record_date = CURRENT_DATE AND synched = FALSE"
            )
            cur.execute(query, (table_change,))
            self.db_con.commit()
        except Exception as e:  
            self.db_con.rollback()
            log_error(f"Error updating synch record for table_change {table_change}: {e}")      
        finally:
            cur.close()

    def get_controllers_from_db(self) -> List[int]:
        cur = self.db_con.cursor()
        try:
            cur.execute("SELECT controller_id FROM door_controller.controllers")
            rows = cur.fetchall()
            return [row[0] for row in rows]
        except Exception as e:
            log_error(f"Error fetching controllers from database: {e}")
            return []
        finally:
            cur.close()

    def get_serial_number(self, controller_id: int) -> Optional[str]:
        cur = self.db_con.cursor()
        try:
            cur.execute(
                sql.SQL("SELECT serial_number " \
                "FROM door_controller.controllers WHERE controller_id = %s"),
                (controller_id,)
            )
            row = cur.fetchone()
            if row:
                return row[0]
            else:
                log_warning(f"No serial number found for controller {controller_id}")
                return None
        except Exception as e:
            log_error(f"Error fetching serial number for controller {controller_id}: {e}")
            return None
        finally:
            cur.close()



if __name__ == "__main__":
    async def run_watcher():
        watcher = Watcher()
        try:
            await watcher.sync_controllers()
        finally:
            await watcher.u.client.aclose()

    asyncio.run(run_watcher())

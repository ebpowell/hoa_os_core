import asyncio
import json
from typing import List, Optional
from datetime import datetime
from psycopg2 import connect, sql
from HOA_OS_Application.lib.DoorControllerAdapter import UhppoteRestProvider
from HOA_OS_Application.lib.base import DoorAccessCard, u as uhppote_client
from HOA_OS_Application.lib.utils import load_config, log_info, log_error, log_warning


def unlock_door(controller_id: int, door_no: int) -> bool:
    """Send a door-open command through the UHPPOTED controller client."""
    response = uhppote_client.open_door(controller_id, door_no)
    return response is not None and bool(response.opened)


class Watcher:
    def __init__(self, poll_interval: int = 1200):
        self.u = UhppoteRestProvider()
        # self.CONTROLLER_ID = controller_id
        self.poll_interval = poll_interval
        self.last_sync_time: Optional[datetime] = None
        config = load_config()
        connect_string = config.get("settings", {}).get("postgres_connect_string")
        if not connect_string:
            raise ValueError("settings.postgres_connect_string not found in configuration.")
        self.db_con = connect(connect_string)
        # Get the contollers from the database
        self.controllers = self.get_controllers_from_db()

    def __del__(self):
        if hasattr(self, 'db_con') and self.db_con:
            self.db_con.close()

    async def sync_controllers(self):
        for controller_id in self.controllers:
            log_info(f"Synchronizing controller {controller_id}")
            try:
                await self.get_changes_since_last_sync(controller_id=controller_id)
            except Exception as e:
                log_error(f"Error synchronizing controller {controller_id}: {e}")


    async def get_changes_since_last_sync(self, controller_id: int) -> List[DoorAccessCard]:
        cur = self.db_con.cursor()
        try:
            cur.execute(
                sql.SQL("SELECT DISTINCT table_change FROM uhppoted.v_synch_changes WHERE controller_id = %s"),
                (controller_id,),
            )
            rows = cur.fetchall()
            for row in rows:
                table_change = row[0]
                if table_change in {"card", "static_time_profile", "event_time_profile"}:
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
                        continue

                    cur.execute(
                        sql.SQL(
                            "SELECT uhppoted.v_view_to_json_filtered(%s::regclass, %s, %s)"
                        ),
                        (view_name, "controller_id", controller_id),
                    )
                    payloads = cur.fetchone()[0]
                    if isinstance(payloads, str):
                        payloads = json.loads(payloads)

                    if not payloads:
                        log_warning(f"No {table_change} payloads found for controller {controller_id}; update remains pending.")
                        continue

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
                    self.update_synch_record(controller_id, table_change)
                elif table_change == "door_firstcard":
                    log_warning(
                        "Door FirstCard update remains pending: no SQL schedule view is defined for controller %s.",
                        controller_id,
                    )
                else:
                    log_warning(f"Unknown table_change type: {table_change} for controller {controller_id}")
        except Exception as e:
            log_error(f"Error fetching changes since last sync for controller {controller_id}: {e}")
            raise
        finally:
            cur.close()
        return []

    def update_synch_record(self, controller_id: int, table_change: str):
        cur = self.db_con.cursor()
        try:
            query = sql.SQL(
                "UPDATE uhppoted.uhppoted_updates SET synched = TRUE "
                "WHERE controller_id = %s AND table_change = %s AND synched = FALSE"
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
            cur.execute("SELECT DISTINCT controller FROM door_controller.door WHERE controller IS NOT NULL")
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
                sql.SQL("SELECT DISTINCT controller " \
                "FROM door_controller.door WHERE controller = %s"),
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
    async def run_watcher():
        watcher = Watcher()
        try:
            await watcher.sync_controllers()
        finally:
            await watcher.u.client.aclose()

    asyncio.run(run_watcher())

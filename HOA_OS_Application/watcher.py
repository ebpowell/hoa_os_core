from typing import List, Optional
from datetime import datetime
from psycopg2 import connect, sql
from HOA_OS_Application.DoorControllerAdapter import UhppoteRestProvider
from HOA_OS_Application.lib.base import DoorAccessCard
from HOA_OS_Application.lib.utils import load_config, log_info, log_error, log_warning

class Watcher:
    def __init__(self, poll_interval: int = 1200, controller_id: int = 405419896):
        self.u = UhppoteRestProvider()
        self.CONTROLLER_ID = controller_id
        self.poll_interval = poll_interval
        self.last_sync_time: Optional[datetime] = None
        config = load_config()
        connect_string = config.settings.get("database", {}).get("connect_string")
        if not connect_string:
            log_warning("Database connection string not found in configuration.")   
        self.db_con = connect(connect_string)


    def get_changes_since_last_sync(self) -> List[DoorAccessCard]:
        # Placeholder for actual implementation to fetch changes from a database or other source
        cur = self.db_con.cursor()
        objuhppoted = UhppoteRestProvider()
        try:
            query = sql.SQL("SELECT table_change from uhppote.v_synch_chnages")
            cur.execute(query, (self.last_sync_time,))
        
            rows = cur.fetchall()
            u = UhppoteRestProvider(base_url="http://localhost:8080")
            for row in rows:
                #`` Call the appropriate method for the class to updat
                if row[0] == "card":
                        card_rows = cur.execute(sql.SQL("SELECT uhppoted.v_view_to_json_filtered('uhppoted.v_card_consolidated'::regclass, 'controller_id'::text,1)"
                        the_json = card_rows.fetchone()[0]  # Assuming the JSON data is in the first column
                        # Call the appropriate method for the class to update card
                        u.sync_card_from_json(self.CONTROLLER_ID, the_json)  # Assuming row[1] contains the JSON data for the card

                elif row[0] == "static_time_profile":
                    static_time_profile_rows = cur.execute(sql.SQL("SELECT uhppoted.v_view_to_json_filtered('uhppoted.v_static_timeprofile'::regclass, 'controller_id'::text,1)")
                    the_json = static_time_profile_rows.fetchone()[0]  # Assuming the JSON data is in the first column
                    # Call the appropriate method for the class to update time profile
                    u.sync_time_profile_from_json(self.CONTROLLER_ID, the_json)  # Assuming row[1] contains the JSON data for the time profile
                
                elif row[0] == "event_time_profile":
                    event_time_profile_rows = cur.execute(sql.SQL("SELECT uhppoted.v_view_to_json_filtered('uhppoted.v_event_timeprofile'::regclass, 'controller_id'::text,1)")
                    the_json = event_time_profile_rows.fetchone()[0]  # Assuming the JSON data is in the first column
                    # Call the appropriate method for the class to update time profile
                    u.sync_time_profile_from_json(self.CONTROLLER_ID, the_json)  # Assuming row[1] contains the JSON data for the time profile
                    pass

                elif row[0] == "door_firstcard":
                    u.sync_door_firstcard_from_json(self.CONTROLLER_ID, row[1])  # Assuming row[1] contains the JSON data for the door firstcard
                    # Call the appropriate method for the class to update door firstcard
                    pass
                else:
                    log_warning(f"Unknown table_change type: {row[0]}")

                # After processing the change, update the synched field in the database
                # Update the uhppoted.uhppoted_updates table synched field to true 
                self.update_synch_record(row[0])
        except Exception as e:
            log_error(f"Error fetching changes since last sync: {e}")
        finally:
            cur.close()
        return []

    def update_synch_record(self, table_change: str):
        cur = self.db_con.cursor()
        try:
            query = sql.SQL("UPDATE uhppoted.uhppoted_updates SET synched = TRUE WHERE table_change = %s and synched = TRUE")
            cur.execute(query, (table_change,))
            self.db_con.commit()
        except Exception as e:  
            log_error(f"Error updating synch record for table_change {table_change}: {e}")      



# Example execution:
if __name__ == "__main__":
    # Simulate DB JSON payloads
    tp_db_record = '{"profile_id": 2, "start_date": "2026-01-01", "end_date": "2026-12-31", "weekdays": {"tuesday": true}, "segment_1": {"start": "08:00", "end": "12:00"}, "segment_2": {"start": "13:00", "end": "17:00"}, "segment_3": {"start": "00:00", "end": "00:00"}, "linked_profile_id": 0}'
    door_db_record = '{"door_id": 1, "start_time": "11:00", "end_time": "16:00", "active_mode": 1, "inactive_mode": 3, "weekdays": {"tuesday": true}}'
    card_db_record = '{"card_number": 10001, "start_date": "2026-11-03", "end_date": "2026-11-03", "doors": {"door1": 2, "door2": 0, "door3": 0, "door4": 0}, "pin": 0, "firstcard": {"1": true, "2": false, "3": false, "4": false}}'

    print("Syncing TimeProfile...")
    sync_time_profile_from_json(CONTROLLER_ID, tp_db_record)

    print("Syncing Door FirstCard Config...")
    sync_door_firstcard_from_json(CONTROLLER_ID, door_db_record)

    print("Syncing Card...")
    sync_card_from_json(CONTROLLER_ID, card_db_record)

    print("Controller synchronized successfully!")

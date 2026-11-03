from abc import ABC, abstractmethod
from typing import List, Optional
from datetime import datetime
from pydantic import BaseModel
from psycopg2 import connect, sql
import datetime
from uhppoted import uhppote
from uhppoted.uhppote import FirstCard, Weekdays
from lib.utils import load_config, log_info, log_error, log_warning



# Initialize UHPPOTE client
u = uhppote.Uhppote(bind='0.0.0.0', broadcast='255.255.255.255:60000')
CONTROLLER_ID = 405419896

class DoorAccessCard(BaseModel):
    card_number: int
    pin: Optional[int] = None
    valid_from: datetime
    valid_until: datetime
    doors: List[int]  # e.g. [1, 2] for Doors 1 and 2

class BaseDoorControllerProvider(ABC):
    
    @abstractmethod
    async def grant_access(self, door_id: int) -> bool:
        """Remotely unlocks a door."""
        pass

    @abstractmethod
    async def sync_card(self, card: DoorAccessCard) -> bool:
        """Pushes or updates a card credential on the controller."""
        pass

    @abstractmethod
    async def revoke_card(self, card_number: int) -> bool:
        """Deletes a card credential from the controller."""
        pass

    @abstractmethod
    async def sync_time_profile_from_json(self, controller: int, json_data: dict | str) -> bool:
        """Deletes a card credential from the controller."""
        pass

    @abstractmethod
    async def sync_door_firstcard_from_json(self, controller: int, json_data: dict | str) -> bool:
        """Deletes a card credential from the controller."""
        pass

    @abstractmethod
    async def sync_card_from_json(self, controller: int, json_data: dict | str) -> bool:
        """Deletes a card credential from the controller."""
        pass

class Watcher:
    def __init__(self, poll_interval: int = 1200):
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
            cards = []
            for row in rows:
                #`` Call the appropriate method for the class to updat
                if row[0] == "card":
                        
                        # Call the appropriate method for the class to update card
                        pass

                elif row[0] == "time_profile":
                    # Call the appropriate method for the class to update time profile
                    pass

                elif row[0] == "door_firstcard":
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

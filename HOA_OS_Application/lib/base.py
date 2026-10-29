from abc import ABC, abstractmethod
from typing import List, Optional
from datetime import datetime
from pydantic import BaseModel
import json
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

    def sync_time_profile_from_json(controller: int, json_data: dict | str):
        """Parses TimeProfile JSON and configures profile ID (2..254) on controller."""
        data = json.loads(json_data) if isinstance(json_data, str) else json_data
        weekdays = data.get("weekdays", {})

        return u.set_time_profile(
            controller=controller,
            profile_id=data["profile_id"],
            start_date=datetime.date.fromisoformat(data["start_date"]),
            end_date=datetime.date.fromisoformat(data["end_date"]),
            monday=weekdays.get("monday", False),
            tuesday=weekdays.get("tuesday", False),
            wednesday=weekdays.get("wednesday", False),
            thursday=weekdays.get("thursday", False),
            friday=weekdays.get("friday", False),
            saturday=weekdays.get("saturday", False),
            sunday=weekdays.get("sunday", False),
            segment_1_start=datetime.time.fromisoformat(data["segment_1"]["start"]),
            segment_1_end=datetime.time.fromisoformat(data["segment_1"]["end"]),
            segment_2_start=datetime.time.fromisoformat(data["segment_2"]["start"]),
            segment_2_end=datetime.time.fromisoformat(data["segment_2"]["end"]),
            segment_3_start=datetime.time.fromisoformat(data["segment_3"]["start"]),
            segment_3_end=datetime.time.fromisoformat(data["segment_3"]["end"]),
            linked_profile_id=data.get("linked_profile_id", 0)
        )

    def sync_door_firstcard_from_json(controller: int, json_data: dict | str):
        """Parses Door FirstCard JSON, updates configuration, and refreshes tasklist."""
        data = json.loads(json_data) if isinstance(json_data, str) else json_data
        door_id = data["door_id"]

        firstcard_config = FirstCard(
            start_time=datetime.time.fromisoformat(data["start_time"]),
            end_time=datetime.time.fromisoformat(data["end_time"]),
            active_mode=data["active_mode"],     # 1: NORMALLY_OPEN
            inactive_mode=data["inactive_mode"], # 3: CONTROLLED
            weekdays=Weekdays(**data.get("weekdays", {}))
        )

        # 1. Update door FirstCard schedule
        status = u.set_firstcard(controller, door_id, firstcard_config)
        
        # 2. Reload controller tasklist to activate changes
        u.refresh_tasklist(controller)
        return status

    def sync_card_from_json(controller: int, json_data: dict | str):
        """Parses Card JSON and provisions card access rules and FirstCard flags."""
        data = json.loads(json_data) if isinstance(json_data, str) else json_data
        doors = data.get("doors", {})
        firstcard_dict = {int(k): bool(v) for k, v in data.get("firstcard", {}).items()}

        return u.put_card(
            controller=controller,
            card=data["card_number"],
            start=datetime.date.fromisoformat(data["start_date"]),
            end=datetime.date.fromisoformat(data["end_date"]),
            door1=doors.get("door1", 0), # Assigns 0 (none), 1 (24/7), or 2..254 (TimeProfile ID)
            door2=doors.get("door2", 0),
            door3=doors.get("door3", 0),
            door4=doors.get("door4", 0),
            pin=data.get("pin", 0),
            firstcard=firstcard_dict    # Maps door IDs to bool FirstCard trigger privileges
        )

class Watcher:
    def __init__(self, poll_interval: int = 1200):
        self.poll_interval = poll_interval
        self.last_sync_time: Optional[datetime] = None
        config = load_config()
        connect_string = config.settings.get("database", {}).get("connect_string")
        if not connect_string:
            log_warning("Database connection string not found in configuration.")   
        con = connect(connect_string)
        self.db_con = connect(connect_string)


    def get_changes_since_last_sync(self) -> List[DoorAccessCard]:
        # Placeholder for actual implementation to fetch changes from a database or other source
        cur = self.db_con.cursor()
        objuhppoted = UhppoteRestProvider()

        try:
            query = sql.SQL("SELECT table_change from uhppote.v__synch_chnages")
            cur.execute(query, (self.last_sync_time,))
        
            rows = cur.fetchall()
            cards = []
            for row in rows:
               #`` Call the appropriate method for the class to update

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

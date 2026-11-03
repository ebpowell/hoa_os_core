from flask import json
import httpx
from typing import List, Optional
from datetime import datetime
from base import BaseDoorControllerProvider, DoorAccessCard

class UhppoteRestProvider(BaseDoorControllerProvider):
    def __init__(self, base_url: str = "http://127.0.0.1:8080", controller_id: int = 405419896):
        self.base_url = base_url
        self.controller_id = controller_id
        self.client = httpx.AsyncClient(base_url=self.base_url, timeout=5.0)

    async def grant_access(self, door_id: int) -> bool:
        """Unlocks a door via UHPPOTE REST sidecar."""
        endpoint = f"/uhppote/device/{self.controller_id}/door/{door_id}"
        payload = {"action": "open"}
        
        response = await self.client.post(endpoint, json=payload)
        return response.status_code == 200

    async def sync_card(self, card: DoorAccessCard) -> bool:
        """Upserts a card record in hardware via sidecar."""
        endpoint = f"/uhppote/device/{self.controller_id}/card/{card.card_number}"
        payload = {
            "card": {
                "number": card.card_number,
                "pin": card.pin or 0,
                "from": card.valid_from.strftime("%Y-%m-%d"),
                "to": card.valid_until.strftime("%Y-%m-%d"),
                "doors": {str(d): 1 for d in card.doors}  # Maps [1,2] -> {"1": 1, "2": 1}
            }
        }
        
        response = await self.client.put(endpoint, json=payload)
        return response.status_code == 200

    async def revoke_card(self, card_number: int) -> bool:
        """Deletes a card from hardware."""
        endpoint = f"/uhppote/device/{self.controller_id}/card/{card_number}"
        response = await self.client.delete(endpoint)
        return response.status_code == 200

    async def sync_time_profile_from_json(self, controller: int, json_data: dict | str):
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
    
    async def sync_door_firstcard_from_json(self, controller: int, json_data: dict | str):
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

    async def sync_card_from_json(self, controller: int, json_data: dict | str):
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
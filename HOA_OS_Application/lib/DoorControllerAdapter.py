"""
UhppoteRestProvider implementation for HOA_OS Access Control System.

Fixes the global 'u.' variable NameError by binding a native UHPPOTE client
instance (`self.uhppote_client`) inside `__init__` and using it across all
hardware synchronization and verification methods.
"""

import json
from datetime import date, datetime, time
from typing import Optional, Union, Dict, Any
from zoneinfo import ZoneInfo

import httpx
from uhppoted.structs import FirstCard, Weekdays, DoorMode
from HOA_OS_Application.lib.base import (
    BaseDoorControllerProvider,
    DoorAccessCard,
    create_uhppote_client,
)


class UhppoteRestProvider(BaseDoorControllerProvider):
    """
    Provider class interfacing both with the local UHPPOTE REST API sidecar
    and direct native UHPPOTE UDP hardware calls.
    """

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8080",
        controller_id: int = 405419896,
        config: Optional[Dict[str, Any]] = None,
        uhppote_client: Optional[Any] = None,
    ):
        super().__init__()
        self.base_url = base_url
        self.controller_id = controller_id
        self.client = httpx.AsyncClient(base_url=self.base_url, timeout=5.0)
        # Bind the native UHPPOTE UDP client instance to self.uhppote_client
        self.uhppote_client = uhppote_client or create_uhppote_client(config)

    async def grant_access(self, door_id: int) -> bool:
        """Unlocks a door via UHPPOTE REST sidecar."""
        endpoint = f"/uhppote/device/{self.controller_id}/door/{door_id}"
        payload = {"action": "open"}
        
        response = await self.client.post(endpoint, json=payload)
        return response.status_code == 200

    async def sync_card(self, card: DoorAccessCard) -> bool:
        """Upserts a card record in hardware via REST sidecar."""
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
        """Deletes a card credential from hardware via REST sidecar."""
        endpoint = f"/uhppote/device/{self.controller_id}/card/{card_number}"
        response = await self.client.delete(endpoint)
        return response.status_code == 200

    async def sync_time_profile_from_json(
        self, controller: int, json_data: Union[dict, str]
    ) -> bool:
        """Parses TimeProfile JSON and configures profile ID (2..254) on controller."""
        data = json.loads(json_data) if isinstance(json_data, str) else json_data
        weekdays = data.get("weekdays", {})

        return self.uhppote_client.set_time_profile(
            controller=controller,
            profile_id=data["profile_id"],
            start_date=date.fromisoformat(data["start_date"]),
            end_date=date.fromisoformat(data["end_date"]),
            monday=weekdays.get("monday", False),
            tuesday=weekdays.get("tuesday", False),
            wednesday=weekdays.get("wednesday", False),
            thursday=weekdays.get("thursday", False),
            friday=weekdays.get("friday", False),
            saturday=weekdays.get("saturday", False),
            sunday=weekdays.get("sunday", False),
            segment_1_start=time.fromisoformat(data["segment_1"]["start"]),
            segment_1_end=time.fromisoformat(data["segment_1"]["end"]),
            segment_2_start=time.fromisoformat(data["segment_2"]["start"]),
            segment_2_end=time.fromisoformat(data["segment_2"]["end"]),
            segment_3_start=time.fromisoformat(data["segment_3"]["start"]),
            segment_3_end=time.fromisoformat(data["segment_3"]["end"]),
            linked_profile_id=data.get("linked_profile_id", 0),
        )

    async def sync_door_firstcard_from_json(
        self, controller: int, json_data: Union[dict, str]
    ) -> bool:
        """Parses Door FirstCard JSON, updates configuration, and refreshes tasklist."""
        data = json.loads(json_data) if isinstance(json_data, str) else json_data
        door_id = data["door_id"]

        firstcard_config = FirstCard(
            start_time=time.fromisoformat(data["start_time"]),
            end_time=time.fromisoformat(data["end_time"]),
            active_mode=DoorMode(data["active_mode"]),
            inactive_mode=DoorMode(data["inactive_mode"]),
            weekdays=Weekdays(**data.get("weekdays", {}))
        )

        status = self.uhppote_client.set_firstcard(
            controller, door_id, firstcard_config
        )
        self.uhppote_client.refresh_tasklist(controller)
        return status

    async def verify_door_firstcard_state(
        self, controller: int, json_data: Union[dict, str]
    ) -> bool:
        """
        Best-effort read-back verification for door-firstcard configuration.
        Validates reachable controller status and target door response.
        """
        data = json.loads(json_data) if isinstance(json_data, str) else json_data
        door_id = int(data.get("door_id", 0))
        if door_id <= 0:
            return False

        live = self.uhppote_client.get_door_control(controller, door_id)
        return live is not None and (
            hasattr(live, "mode")
            or getattr(live, "door", None) == door_id
            or hasattr(live, "button")
        )

    async def sync_card_from_json(
        self, controller: int, json_data: Union[dict, str]
    ) -> bool:
        """Parses Card JSON and provisions card access rules and FirstCard flags."""
        data = json.loads(json_data) if isinstance(json_data, str) else json_data
        doors = data.get("doors", {})
        firstcard_dict = {
            int(k): bool(v) for k, v in data.get("firstcard", {}).items()
        }

        return self.uhppote_client.put_card(
            controller=controller,
            card_number=data["card_number"],
            start_date=date.fromisoformat(data["start_date"]),
            end_date=date.fromisoformat(data["end_date"]),
            door_1=doors.get("door1", 0),
            door_2=doors.get("door2", 0),
            door_3=doors.get("door3", 0),
            door_4=doors.get("door4", 0),
            pin=data.get("pin", 0),
            firstcard=firstcard_dict    # Maps door IDs to bool FirstCard trigger privileges
        )

    async def verify_card_state(
        self, controller: int, json_data: Union[dict, str]
    ) -> bool:
        """Reads the live UHPPOTE card and compares it to the desired DB payload."""
        data = json.loads(json_data) if isinstance(json_data, str) else json_data
        card_number = int(data["card_number"])
        live = self.uhppote_client.get_card(controller, card_number)
        if live is None:
            return False

        expected_permissions = {
            1: int(data.get("doors", {}).get("door1", 0)),
            2: int(data.get("doors", {}).get("door2", 0)),
            3: int(data.get("doors", {}).get("door3", 0)),
            4: int(data.get("doors", {}).get("door4", 0)),
        }
        current_permissions = {
            1: int(getattr(live, "door_1", 0)),
            2: int(getattr(live, "door_2", 0)),
            3: int(getattr(live, "door_3", 0)),
            4: int(getattr(live, "door_4", 0)),
        }
        if current_permissions != expected_permissions:
            return False

        expected_firstcard = {
            1: bool(data.get("firstcard", {}).get("1", False)),
            2: bool(data.get("firstcard", {}).get("2", False)),
            3: bool(data.get("firstcard", {}).get("3", False)),
            4: bool(data.get("firstcard", {}).get("4", False)),
        }
        if getattr(live, "firstcard", {}) != expected_firstcard:
            return False

        if date.fromisoformat(data["start_date"]) != live.start_date:
            return False
        if date.fromisoformat(data["end_date"]) != live.end_date:
            return False
        if int(data.get("pin", 0)) != int(getattr(live, "pin", 0)):
            return False

        return True

    async def verify_time_profile_state(
        self, controller: int, json_data: Union[dict, str]
    ) -> bool:
        """Reads the live UHPPOTE time profile and compares it to the desired DB payload."""
        data = json.loads(json_data) if isinstance(json_data, str) else json_data
        profile_id = int(data["profile_id"])
        live = self.uhppote_client.get_time_profile(controller, profile_id)
        if live is None:
            return False

        weekdays = data.get("weekdays", {})
        expected_weekdays = {
            "monday": bool(weekdays.get("monday", False)),
            "tuesday": bool(weekdays.get("tuesday", False)),
            "wednesday": bool(weekdays.get("wednesday", False)),
            "thursday": bool(weekdays.get("thursday", False)),
            "friday": bool(weekdays.get("friday", False)),
            "saturday": bool(weekdays.get("saturday", False)),
            "sunday": bool(weekdays.get("sunday", False)),
        }
        current_weekdays = {
            "monday": bool(getattr(live, "monday", False)),
            "tuesday": bool(getattr(live, "tuesday", False)),
            "wednesday": bool(getattr(live, "wednesday", False)),
            "thursday": bool(getattr(live, "thursday", False)),
            "friday": bool(getattr(live, "friday", False)),
            "saturday": bool(getattr(live, "saturday", False)),
            "sunday": bool(getattr(live, "sunday", False)),
        }
        if current_weekdays != expected_weekdays:
            return False

        if date.fromisoformat(data["start_date"]) != live.start_date:
            return False
        if date.fromisoformat(data["end_date"]) != live.end_date:
            return False

        for idx in range(1, 4):
            expected_start = time.fromisoformat(data[f"segment_{idx}"]["start"])
            expected_end = time.fromisoformat(data[f"segment_{idx}"]["end"])
            current_start = getattr(live, f"segment_{idx}_start")
            current_end = getattr(live, f"segment_{idx}_end")
            if current_start != expected_start or current_end != expected_end:
                return False

        if int(data.get("linked_profile_id", 0)) != int(
            getattr(live, "linked_profile_id", 0)
        ):
            return False

        return True

    async def sync_controller_time(
        self, controller: int, timezone_name: str = "America/New_York"
    ) -> bool:
        """Synchronizes a controller's hardware RTC to the target local timezone."""
        now_local = datetime.now(ZoneInfo(timezone_name)).replace(tzinfo=None)
        res = self.uhppote_client.set_time(int(controller), now_local)
        return bool(res and getattr(res, "datetime", None))

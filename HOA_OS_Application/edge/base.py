from abc import ABC, abstractmethod
import os
from typing import List, Optional
from datetime import datetime
try:
    from pydantic import BaseModel
except ImportError:
    class BaseModel:
        def __init__(self, **kwargs):
            for k, v in kwargs.items():
                setattr(self, k, v)

from uhppoted import uhppote
from HOA_OS_Application.shared.utils import load_config



def create_uhppote_client(config=None):
    config = config if config is not None else load_config()
    uhppoted_config = config.get("uhppoted", {})
    bind = os.getenv("UHPPOTE_BIND") or uhppoted_config.get("bind", "0.0.0.0")
    broadcast = os.getenv("UHPPOTE_BROADCAST") or uhppoted_config.get(
        "broadcast", "255.255.255.255:60000"
    )
    return uhppote.Uhppote(bind=bind, broadcast=broadcast)


u = create_uhppote_client()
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
        """Pushes a time profile configuration from JSON to the controller."""
        pass

    @abstractmethod
    async def sync_door_firstcard_from_json(self, controller: int, json_data: dict | str) -> bool:
        """Pushes a door first-card configuration from JSON to the controller."""
        pass

    @abstractmethod
    async def sync_card_from_json(self, controller: int, json_data: dict | str) -> bool:
        """Pushes a card credential from JSON to the controller."""
        pass

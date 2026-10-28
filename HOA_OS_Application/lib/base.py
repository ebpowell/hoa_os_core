from abc import ABC, abstractmethod
from typing import List, Optional
from datetime import datetime
from pydantic import BaseModel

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
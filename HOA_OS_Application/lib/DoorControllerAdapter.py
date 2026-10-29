import httpx
from typing import List, Optional
from datetime import datetime
from psycopg2 import connect, sql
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
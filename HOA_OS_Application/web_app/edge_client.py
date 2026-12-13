import os

import requests


def unlock_door(controller_id: int, door_no: int) -> bool:
    """Request an authenticated unlock from the configured onsite edge API."""
    endpoint = os.getenv("EDGE_UNLOCK_URL", "").rstrip("/")
    token = os.getenv("EDGE_UNLOCK_TOKEN", "")
    if not endpoint:
        raise RuntimeError("EDGE_UNLOCK_URL must be configured")

    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        response = requests.post(
            f"{endpoint}/api/unlock",
            json={"controller_id": controller_id, "door_no": door_no},
            headers=headers,
            timeout=float(os.getenv("EDGE_UNLOCK_TIMEOUT", "5")),
        )
    except requests.RequestException as exc:
        raise RuntimeError(f"Could not reach the onsite unlock service at {endpoint}: {exc}") from exc

    if response.status_code != 200:
        detail = response.text.strip() if response.text else "No details"
        raise RuntimeError(f"Onsite unlock service returned HTTP {response.status_code}: {detail}")

    try:
        result = response.json()
    except ValueError as exc:
        raise RuntimeError(f"Onsite unlock service returned an invalid JSON response: {exc}") from exc

    return isinstance(result, dict) and result.get("opened") is True
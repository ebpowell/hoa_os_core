"""
DEPRECATED: Legacy BeSeen Door Controller API Client.

Retained for compatibility with archived workflows. Active controller operations
should use the UHPPOTED integration instead.
"""

import os
import warnings
from urllib.parse import urlsplit, urlunsplit
import requests
from HOA_OS_Application.shared.utils import load_config, log_info, log_error

DEFAULT_API_URL = 'http://beseen-api'
DEFAULT_API_PORT = 5000

class ApiClient:
    """Deprecated client retained for legacy BeSeen API integrations."""

    def __init__(self, api_url=None, port=None, timeout=None, config=None, ssl=False):
        warnings.warn(
            "ApiClient is deprecated; use the UHPPOTED integration instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        if config is None:
            config = load_config()
        settings = config.get('settings', {}) if isinstance(config, dict) else {}
        api_server = settings.get('api_server', {})
        env_url = os.getenv('BESEEN_API_URL') or os.getenv('API_URL')
        resolved = api_url or env_url or settings.get('api_url') or api_server.get('host') or DEFAULT_API_URL
        if '://' not in resolved:
            resolved = f"{'https' if ssl else 'http'}://{resolved}"

        parsed_url = urlsplit(resolved)
        if parsed_url.port is None:
            configured_port = port or api_server.get('port') or DEFAULT_API_PORT
            netloc = f"{parsed_url.netloc}:{configured_port}"
        else:
            netloc = parsed_url.netloc
        self.api_url = urlunsplit((
            parsed_url.scheme,
            netloc,
            parsed_url.path.rstrip('/'),
            '',
            ''
        )).rstrip('/')
        self.timeout = timeout or settings.get('api_timeout', 10)

    def _url(self, path):
        return f"{self.api_url}{path}"

    # --- Fob operations -------------------------------------------------

    def get_fob_record_id(self, fob_id, controller_url=None):
        """Fetches the hardware record ID for a given key fob ID. Returns None if not found/failed."""
        try:
            params = {'controller_url': controller_url, 'fob_id': fob_id}
            resp = requests.get(self._url(f"/api/fob/record_id"), params=params, timeout=self.timeout)
            if resp.status_code == 200:
                data = resp.json()
                if data.get('status') == 'success':
                    return data.get('record_id')
            else:
                log_error(f"ApiClient.get_fob_record_id({fob_id}) HTTP {resp.status_code}: {resp.text[:200]}")
                req = resp.request
                # Reconstructing the raw HTTP/1.1 wire string:
                headers_str = "\r\n".join(f"{k}: {v}" for k, v in req.headers.items())
                # GET requests end with an empty line (\r\n\r\n) and no body
                raw_http = f"{req.method} {req.path_url} HTTP/1.1\r\n{headers_str}\r\n\r\n"

                print(raw_http)
                print("Status:", resp.status_code)
                print("Resolved URL:", resp.url)
                print("Response Body:", resp    .text)
        except Exception as e:
            log_error(f"ApiClient.get_fob_record_id({fob_id}) failed: {e}")
        return None

    def add_fob(self, fob_id, owner_name=None, controller_url=None):
        """Adds a new key fob. Returns the API JSON dict on success, else None."""
        payload = {
            'fob_id': fob_id,
            'owner_name': owner_name or f"Fob {fob_id}",
            'controller_url': controller_url
        }
        try:
            resp = requests.post(self._url("/api/fob/add"), json=payload, timeout=self.timeout)
            if resp.status_code in (200, 201):
                return resp.json()
            log_error(f"ApiClient.add_fob({fob_id}) HTTP {resp.status_code}: {resp.text[:200]}")
        except Exception as e:
            log_error(f"ApiClient.add_fob({fob_id}) failed: {e}")
        return None

    def delete_fob(self, fob_id, controller_url=None):
        """Deletes a key fob. Returns the API JSON dict on success, else None."""
        payload = {'fob_id': fob_id, 'controller_url': controller_url}
        try:
            resp = requests.delete(self._url("/api/fob/delete"), json=payload, timeout=self.timeout)
            if resp.status_code == 200:
                return resp.json()
            log_error(f"ApiClient.delete_fob({fob_id}) HTTP {resp.status_code}: {resp.text[:200]}")
        except Exception as e:
            log_error(f"ApiClient.delete_fob({fob_id}) failed: {e}")
        return None

    def update_fob_permissions(self, fob_id, permissions, controller_url=None):
        """Updates door permissions for a hardware record. Returns API JSON dict on success, else None."""
        if isinstance(permissions, dict):
            permissions = [[int(k), bool(v)] for k, v in permissions.items()]
        else:
            permissions = [[int(d), bool(a)] for d, a in permissions]
        payload = {
        'fob_id': fob_id,
            'permissions': permissions,
            'controller_url': controller_url
        }
        try:
            resp = requests.put(self._url("/api/fob/permissions"), json=payload, timeout=self.timeout)
            if resp.status_code == 200:
                return resp.json()
            log_error(f"ApiClient.update_fob_permissions({fob_id}) HTTP {resp.status_code}: {resp.text[:200]}")
        except Exception as e:
            log_error(f"ApiClient.update_fob_permissions({fob_id}) failed: {e}")
        return None

    def get_permissions_record(self, fob_id, controller_url=None):
        """
        Retrieves the live permission rows stored on the controller for a fob.
        Uses BeSeen's /api/fob/permissions endpoint and returns
        its 'live_permissions' field (list of rows), or None on failure.
        """
        try:
            params = {'controller_url': controller_url, 'fob_id': fob_id} if controller_url else {'fob_id': fob_id}
            resp = requests.get(self._url(f"/api/fob/permissions"),
                                params=params, timeout=self.timeout)
            if resp.status_code == 200:
                data = resp.json()
                if data.get('status') == 'success':
                    return data.get('live_permissions')
            else:
                log_error(f"ApiClient.get_permissions_record({fob_id}) HTTP {resp.status_code}")
        except Exception as e:
            log_error(f"ApiClient.get_permissions_record({fob_id}) failed: {e}")
        return None

    def get_controller_fobs(self, controller_url=None, max_pages=1000):
        """
        Retrieves all fobs stored on a controller, following the API's pagination cursor.
        Returns a list of dicts: {record_id, fob_id, status, owner_name, controller_url}.
        Raises ExternalSystemError if the API cannot be reached or returns an error.
        """
        from HOA_OS_Application.archive.exceptions import ExternalSystemError
        fobs = []
        cursor = None
        for _ in range(max_pages):
            params = {}
            if controller_url:
                params['controller_url'] = controller_url
            if cursor is not None:
                params['cursor'] = cursor
            try:
                resp = requests.get(self._url("/api/controller/fobs"), params=params or None,
                                    timeout=max(self.timeout, 30))
            except Exception as e:
                raise ExternalSystemError(None, message=f"BeSeen API unreachable: {e}")
            if resp.status_code != 200:
                raise ExternalSystemError(resp.status_code, resp.text)
            data = resp.json()
            fobs.extend(data.get('fobs', []))
            if not data.get('has_more') or data.get('next_cursor') in (None, cursor):
                break
            cursor = data.get('next_cursor')
        return fobs

    # --- Door operations ------------------------------------------------

    def unlock_door(self, door_no, controller_url, door_desc=None,):
        """
        Requests a momentary remote unlock of a door via BeSeen's POST /api/door/unlock.
        Returns True on success, False otherwise.
        """
        payload = {
            'controller_url': controller_url,
            'door_num': door_no,
            'door_desc': door_desc or f"Door {door_no}" 
        }
        try:
            resp = requests.post(self._url("/api/controller/unlock_door"), json=payload, timeout=self.timeout)
            if resp.status_code == 200 and resp.json().get('status') == 'success':
                log_info(f"ApiClient.unlock_door: door {door_no} ({door_desc}) on {controller_url} unlocked.")
                return True
            log_error(f"ApiClient.unlock_door({door_no}) HTTP {resp.status_code}: {resp.text[:200]}")
        except Exception as e:
            log_error(f"ApiClient.unlock_door({door_no}) failed: {e}")
        return False

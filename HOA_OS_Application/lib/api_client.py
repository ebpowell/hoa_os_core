"""
HOA OS - BeSeen Door Controller API Client Module

Provides a unified client interface (ApiClient) for communicating with the
BeSeen Door Controller REST API server (beseen-api).

This is the ONLY integration point between HOA_OS and the BeSeen codebase.
HOA_OS never imports BeSeen code and never holds door-controller credentials;
all hardware operations are delegated over HTTP.
"""

import os
import requests
from HOA_OS_Application.lib.utils import load_config, log_info, log_error

DEFAULT_API_URL = 'http://beseen-api:5000'


class ApiClient:
    def __init__(self, api_url=None, timeout=None, config=None):
        if config is None:
            config = load_config()
        settings = config.get('settings', {}) if isinstance(config, dict) else {}
        env_url = os.getenv('BESEEN_API_URL') or os.getenv('API_URL')

<<<<<<< HEAD
        resolved = api_url or env_url or settings.get('api_url') or DEFAULT_API_URL
        self.api_url = resolved.rstrip('/')
        self.timeout = timeout or settings.get('api_timeout', 10)

    def _url(self, path):
        return f"{self.api_url}{path}"

    # --- Fob operations -------------------------------------------------

=======
        if api_url:
            self.api_url = api_url.rstrip('/')
        elif env_url:
            self.api_url = env_url.rstrip('/')
        else:
            self.api_url = 'http://localhost-api:5000'

        self.urls = settings.get('urls', ['http://192.168.1.5'])
        self.username = settings.get('username', 'admin')
        self.password = settings.get('password', 'admin')
        self.recovery_delay = settings.get('recovery_delay', 5)

>>>>>>> 7b76870 (Update compiled Python files for urllib3, Werkzeug, and PyYAML packages)
    def get_fob_record_id(self, fob_id, controller_url=None):
        """Fetches the hardware record ID for a given key fob ID. Returns None if not found/failed."""
        try:
            params = {'controller_url': controller_url} if controller_url else None
            resp = requests.get(self._url(f"/api/fob/{fob_id}/record_id"), params=params, timeout=self.timeout)
            if resp.status_code == 200:
                data = resp.json()
                if data.get('status') == 'success':
                    return data.get('record_id')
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
            resp = requests.post(self._url("/api/fob"), json=payload, timeout=self.timeout)
            if resp.status_code in (200, 201):
                return resp.json()
            log_error(f"ApiClient.add_fob({fob_id}) HTTP {resp.status_code}: {resp.text[:200]}")
        except Exception as e:
<<<<<<< HEAD
            log_error(f"ApiClient.add_fob({fob_id}) failed: {e}")
        return None

=======
            log_info(f"ApiClient.add_fob fallback to DataManager: {e}")
        return None  # Return None to indicate failure
       
>>>>>>> 7b76870 (Update compiled Python files for urllib3, Werkzeug, and PyYAML packages)
    def delete_fob(self, fob_id, controller_url=None):
        """Deletes a key fob. Returns the API JSON dict on success, else None."""
        try:
            params = {'controller_url': controller_url} if controller_url else None
            resp = requests.delete(self._url(f"/api/fob/{fob_id}"), params=params, timeout=self.timeout)
            if resp.status_code == 200:
                return resp.json()
            log_error(f"ApiClient.delete_fob({fob_id}) HTTP {resp.status_code}: {resp.text[:200]}")
        except Exception as e:
<<<<<<< HEAD
            log_error(f"ApiClient.delete_fob({fob_id}) failed: {e}")
        return None

=======
            log_info(f"ApiClient.delete_fob fallback to DataManager: {e}")
        return None  # Return None to indicate failure
    
>>>>>>> 7b76870 (Update compiled Python files for urllib3, Werkzeug, and PyYAML packages)
    def update_fob_permissions(self, record_id, permissions, controller_url=None):
        """Updates door permissions for a hardware record. Returns API JSON dict on success, else None."""
        if isinstance(permissions, dict):
            permissions = [[int(k), bool(v)] for k, v in permissions.items()]
        else:
            permissions = [[int(d), bool(a)] for d, a in permissions]
        payload = {
            'record_id': record_id,
            'permissions': permissions,
            'controller_url': controller_url
        }
        try:
            resp = requests.put(self._url("/api/fob/permissions"), json=payload, timeout=self.timeout)
            if resp.status_code == 200:
                return resp.json()
            log_error(f"ApiClient.update_fob_permissions({record_id}) HTTP {resp.status_code}: {resp.text[:200]}")
        except Exception as e:
<<<<<<< HEAD
            log_error(f"ApiClient.update_fob_permissions({record_id}) failed: {e}")
        return None

    def get_permissions_record(self, fob_id, controller_url=None):
        """
        Retrieves the live permission rows stored on the controller for a fob.
        Uses BeSeen's /api/controller/fob/<fob_id>/permissions endpoint and returns
        its 'live_permissions' field (list of rows), or None on failure.
        """
=======
            log_info(f"ApiClient.update_fob_permissions fallback to DataManager: {e}")
        return None  # Return None to indicate failure

    def get_permissions_record(self, record_id, controller_url=None):
        """Retrieves permissions record for a given hardware record ID via REST API or DataManager fallback."""
>>>>>>> 7b76870 (Update compiled Python files for urllib3, Werkzeug, and PyYAML packages)
        try:
            params = {'controller_url': controller_url} if controller_url else None
            resp = requests.get(self._url(f"/api/controller/fob/{fob_id}/permissions"),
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

<<<<<<< HEAD
    def get_controller_fobs(self, controller_url=None, max_pages=1000):
        """
        Retrieves all fobs stored on a controller, following the API's pagination cursor.
        Returns a list of dicts: {record_id, fob_id, status, owner_name, controller_url}.
        Raises ExternalSystemError if the API cannot be reached or returns an error.
        """
        from HOA_OS_Application.lib.exceptions import ExternalSystemError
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

    def unlock_door(self, door_no, door_desc=None, controller_url=None):
        """
        Requests a momentary remote unlock of a door via BeSeen's POST /api/door/unlock.
        Returns True on success, False otherwise.
        """
        payload = {'door_no': door_no, 'door_desc': door_desc, 'controller_url': controller_url}
        try:
            resp = requests.post(self._url("/api/door/unlock"), json=payload, timeout=self.timeout)
            if resp.status_code == 200 and resp.json().get('status') == 'success':
                log_info(f"ApiClient.unlock_door: door {door_no} ({door_desc}) on {controller_url} unlocked.")
                return True
            log_error(f"ApiClient.unlock_door({door_no}) HTTP {resp.status_code}: {resp.text[:200]}")
        except Exception as e:
            log_error(f"ApiClient.unlock_door({door_no}) failed: {e}")
        return False
=======
    def unlock_door(self, controller_url=None, door_num=None):
        """Sends a command to unlock the door via REST API or direct fallback."""
        try:
            params = {'controller_url': controller_url, 'door_num': door_num} if controller_url else None
            resp = requests.post(f"{self.api_url}/api/door/unlock", params=params, timeout=10)
            if resp.status_code == 200:
                return resp.json()
        except Exception as e:
            log_info(f"ApiClient.unlock_door fallback to DataManager: {e}")
        return None  # Return None to indicate failure
>>>>>>> 7b76870 (Update compiled Python files for urllib3, Werkzeug, and PyYAML packages)

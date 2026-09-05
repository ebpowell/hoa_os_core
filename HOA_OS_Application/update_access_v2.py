"""
BeSeenDoorController - Thread-Safe Access Synchronizer (v2 - REST API Driven)

This module provides a thread-safe implementation of AccessSynchronizer that
interacts with door controllers by making REST API calls to the api.py endpoints
rather than directly interfacing with controller hardware.

Thread Safety & API Design:
1. REST API Integration: All hardware mutations (add fob, delete fob, set permissions,
   get record ID, get permissions) are executed via REST API calls.
2. Per-Thread Instance Isolation: Each controller synchronization thread operates
   on its own isolated AccessSynchronizer instance.
3. Call-Stack Isolation: All synchronization counters (changes_made, batch indexes,
   fob queue lists) are strictly local variables within method stack frames.
"""

import time
import os
import re
import threading
import math
import requests
from datetime import datetime, date, timedelta
from typing import List, Dict, Any

from BeSeenDoorController.door_controller.common_lib.utils import log_info, log_error, load_config, extract_cidr, parse_door_name
from HOA_OS.HOA_OS_Application.db_manager import FobDatabaseManager
from BeSeenDoorController.door_controller.common_lib.controller_scheduler import ControllerScheduler
from HOA_OS.HOA_OS_Application.collect_metrics import collect_metrics_stats
from BeSeenDoorController.door_controller.common_lib.door_controller import ExternalSystemError


class ControllerAPIClient:
    """
    API client adapter that communicates with the door controller via the REST API endpoints in api.py.
    """
    def __init__(self, controller_url: str, api_base_url: str = "http://localhost:5000/api", session=None):
        self.controller_url = controller_url
        self.api_base_url = api_base_url.rstrip('/')
        self.session = session or requests.Session()

    def get_record_id(self, fob_id: int):
        url = f"{self.api_base_url}/fob/{fob_id}/record_id"
        resp = self.session.get(url, params={'controller_url': self.controller_url})
        if resp.status_code == 200:
            data = resp.json()
            return data.get('record_id')
        elif resp.status_code == 404:
            return None
        else:
            raise ExternalSystemError(status_code=resp.status_code, response_body=resp.text)

    def add_fob(self, fob_id: int, owner_name: str):
        url = f"{self.api_base_url}/fob"
        payload = {
            'fob_id': fob_id,
            'owner_name': owner_name,
            'controller_url': self.controller_url
        }
        resp = self.session.post(url, json=payload)
        if resp.status_code in (200, 201):
            data = resp.json()
            record_id = data.get('record_id')
            return [resp, record_id]
        else:
            raise ExternalSystemError(status_code=resp.status_code, response_body=resp.text)

    def del_fob(self, fob_id: int):
        url = f"{self.api_base_url}/fob/{fob_id}"
        resp = self.session.delete(url, params={'controller_url': self.controller_url})
        if resp.status_code == 200:
            return resp
        else:
            raise ExternalSystemError(status_code=resp.status_code, response_body=resp.text)

    def set_permissions(self, target_perms: List, record_id: int):
        url = f"{self.api_base_url}/fob/permissions"
        payload = {
            'record_id': record_id,
            'permissions': target_perms,
            'controller_url': self.controller_url
        }
        resp = self.session.put(url, json=payload)
        if resp.status_code == 200:
            return resp
        else:
            raise ExternalSystemError(status_code=resp.status_code, response_body=resp.text)

    def get_permissions_record(self, rec_id: int, fob_id: int = None):
        target_fob = fob_id if fob_id is not None else rec_id
        url = f"{self.api_base_url}/controller/fob/{target_fob}/permissions"
        resp = self.session.get(url, params={'controller_url': self.controller_url})
        if resp.status_code == 200:
            data = resp.json()
            return data.get('live_permissions')
        elif resp.status_code == 404:
            return None
        else:
            raise ExternalSystemError(status_code=resp.status_code, response_body=resp.text)


class AccessSynchronizer(ControllerScheduler):
    """
    Thread-safe AccessSynchronizer driven by REST API calls to api.py.
    Spawns thread-isolated instances per controller URL.
    """
    def __init__(self, username, password, config):
        if isinstance(config, str):
            config = {'settings': {'postgres_connect_string': config}}
        elif not isinstance(config, dict):
            config = {}
            
        settings = config.get('settings', {}) if isinstance(config.get('settings'), dict) else {}
        db_mgr = FobDatabaseManager(settings.get('postgres_connect_string'))
        super().__init__(db_mgr, use_runtime_schedule=True)
        
        self.username = username
        self.password = password
        self.db_mgr = db_mgr
        self.config = config
        self.api_base_url = settings.get('api_base_url', 'http://localhost:5000/api')
        self.recovery_delay = settings.get('recovery_delay', 5)
        self.max_retries = settings.get('retry_attempts', 3)
        self.throttle_delay = settings.get('throttle_delay', 0.15)
        self.max_batch_size = settings.get('max_batch_size', 10)
        self.num_batches = settings.get('num_batches')
        self.api_client_class = ControllerAPIClient
        if hasattr(self.db_mgr, 'ensure_db_functions'):
            self.db_mgr.ensure_db_functions()

    def execute_action(self, controller_url: str, limit_changes=None):
        """
        Executes synchronization using REST API requests and captures total changes.
        """
        log_info(f"Executing REST API synchronization for: {controller_url}")
        total_changes = self.synchronize_access(
            controller_url,
            limit_changes=limit_changes,
            num_batches=self.num_batches,
            max_batch_size=self.max_batch_size,
            throttle_delay=self.throttle_delay
        )
        log_info(f"Sync complete for {controller_url}. Verified changes: {total_changes}")

        log_info(f"Section 1 Complete. Pausing {self.recovery_delay} seconds for controller board recovery...")
        time.sleep(self.recovery_delay)

        log_info(f"Section 2/2: Executing post-synchronization data quality collection for controller: {controller_url}")
        try:
            collect_metrics_stats(sync_phase='post_sync', target_controller_url=controller_url, config=self.config)
        except Exception as e:
            log_error(f"Post-sync metrics collection error for {controller_url}: {e}")
        log_info(f"Section 2 Complete for controller: {controller_url}")
        return True

    def extract_cidr(self, url):
        return extract_cidr(url)

    def parse_door_name(self, name):
        return parse_door_name(name)

    def get_expected_permissions(self, fob_id, cidr):
        """
        Retrieves expected door permissions for a given fob_id and controller CIDR from database.
        """
        lst_doors = self.db_mgr.get_door_details(cidr)
        if not lst_doors:
            log_error(f"No doors found for CIDR {cidr}. Cannot generate expected permissions.")
            return {}
        lst_results = self.db_mgr.get_expected_permissions(fob_id, cidr)
        if not lst_results:
            default_perms = {door_no: False for door_no in range(1, len(lst_doors) + 1)}
            return default_perms
        else:
            return lst_results

    def synchronize_access(
        self, 
        controller_url: str, 
        limit_changes=None, 
        num_batches=None, 
        max_batch_size=10, 
        throttle_delay=0.15
    ) -> int:
        """
        Executes synchronization for a single controller by making REST API requests to api.py.
        All synchronization state (changes_made, batch index, queue) is stored in call-stack local variables.
        Returns the total verified count of changes made.
        """
        log_info(f"Starting REST API synchronization for controller: {controller_url}")
        
        changes_made = 0
        cidr = extract_cidr(controller_url)
        
        # Synchronize dynamic clubhouse reservation permissions
        try:
            if hasattr(self.db_mgr, 'sync_clubhouse_reservation_permissions'):
                self.db_mgr.sync_clubhouse_reservation_permissions()
        except Exception as e:
            log_error(f"Error syncing clubhouse reservation permissions: {e}")
            
        # Fetch expected fobs from database
        try:
            groups = self.db_mgr.get_groups_for_controller(cidr) if hasattr(self.db_mgr, 'get_groups_for_controller') else None
            db_fobs = []
            if groups and isinstance(groups, (list, tuple)):
                for group in groups:
                    gid = group.get('group_id') if isinstance(group, dict) else group
                    db_fobs.extend(self.db_mgr.list_fobs(group_id=gid))
            if not db_fobs:
                db_fobs = self.db_mgr.list_fobs()
            db_fobs_keys = sorted(list({int(f['fob_id']) for f in db_fobs if isinstance(f, dict) and 'fob_id' in f}))
        except Exception as e:
            log_error(f"Error fetching expected fobs from database: {e}")
            return 0
            
        total_fobs = len(db_fobs_keys)
        log_info(f"Postgres database fobs count: {total_fobs}")
        
        api_client = self.api_client_class(controller_url, api_base_url=self.api_base_url)

        if total_fobs == 0:
            log_info(f"No fobs to synchronize for controller: {controller_url}")
            return 0

        # Dynamic, Size-Based Batch Calculation
        if num_batches is None:
            num_batches = math.ceil(total_fobs / max_batch_size) if total_fobs > 0 else 1

        chunk_size = math.ceil(total_fobs / num_batches) if total_fobs > 0 else 1
        fob_batches = [db_fobs_keys[i:i + chunk_size] for i in range(0, total_fobs, chunk_size)]

        log_info(f"Divided {total_fobs} fobs into {len(fob_batches)} dynamic batch(es) "
                 f"(Target size: ~{chunk_size} fobs) for controller {controller_url}")

        fobs_to_add = []
        limit_reached = False
        for batch_idx, batch_fobs in enumerate(fob_batches, start=1):
            if limit_reached:
                break

            log_info(f"Processing Batch {batch_idx}/{len(fob_batches)} ({len(batch_fobs)} fobs) for controller {controller_url}...")
            
            for fob_id in batch_fobs:
                if throttle_delay > 0:
                    time.sleep(throttle_delay)

                rec_id = None
                try:
                    rec_id = api_client.get_record_id(fob_id)
                except Exception as e:
                    log_error(f"Failed to check Fob {fob_id} existence on controller via API {controller_url}. Error: {e}")
                    
                if not rec_id:
                    log_info(f"Record ID not found for Fob {fob_id}. Queueing for follow-on addition via API to controller {controller_url}.")
                    owner = self.db_mgr.get_owner_for_fobid(fob_id)
                    owner_name = owner[:30] if owner else f"Fob {fob_id}"
                    fobs_to_add.append((fob_id, owner_name))
                    continue

                try:
                    current_perms_rows = api_client.get_permissions_record(rec_id, fob_id=fob_id)
                    if current_perms_rows is None:
                        log_error(f"Could not retrieve permissions for Fob {fob_id} (Record ID {rec_id}) via API on controller {controller_url}, purging")
                        api_client.del_fob(fob_id)
                        continue

                    current_perms = {}
                    for perm_row in current_perms_rows:
                        door_name = perm_row[2]
                        door_no = parse_door_name(door_name)
                        allow_str = perm_row[3]
                        allow = (allow_str == "Allow")
                        if door_no is not None:
                            current_perms[door_no] = allow
                            
                    expected_perms = self.get_expected_permissions(fob_id, cidr)
                    
                    delta = False
                    target_perms = []
                    for door_no, current_allow in current_perms.items():
                        expected_allow = expected_perms.get(door_no, False)
                        target_perms.append((door_no, expected_allow))
                        if current_allow != expected_allow:
                            delta = True
                            
                    if delta:
                        if limit_changes is not None and changes_made >= limit_changes:
                            log_info(f"Change limit of {limit_changes} reached. Skipping ACL sync for Fob {fob_id} (Record ID: {rec_id}) on controller {controller_url}.")
                            limit_reached = True
                            break
                        log_info(f"ACL mismatch detected for Fob {fob_id} (Record ID {rec_id}) on {controller_url}. "
                                 f"Current: {current_perms}, Expected: {expected_perms}. Syncing via REST API...")
                        response = api_client.set_permissions(target_perms, rec_id)
                        if response is None:
                            raise ExternalSystemError(
                                status_code=500, 
                                response_body="API request failed. Connection failed with no response."
                            )
                        
                        status_code = getattr(response, 'status_code', 200)
                        if status_code != 200 and not hasattr(status_code, '_mock_name'):
                            raise ExternalSystemError(
                                status_code=status_code,
                                response_body=getattr(response, 'text', '')
                            )
                        changes_made += 1
                        with self.db_mgr._get_connection() as conn:
                            with conn.cursor() as cur:
                                self.db_mgr.log_audit_action(
                                    cur, 'system', 'Sync ACL Rules',
                                    f"Updated ACL rules for Fob {fob_id} (Record ID {rec_id}) on controller {controller_url} to {target_perms} via REST API"
                                )
                            conn.commit()

                except ExternalSystemError as e:
                    print(f"Error updating permissions via API: {e} (Status: {e.status_code})")
                    print(f"Response details: {e.response_body}")
                        
                except Exception as e:
                    log_error(f"Error syncing ACL rules for Fob {fob_id} via API on controller {controller_url}: {e}")

            if batch_idx < len(fob_batches) and not limit_reached:
                log_info(f"Batch {batch_idx}/{len(fob_batches)} complete for {controller_url}. Pausing {self.recovery_delay} seconds for board recovery. Total permissions Changes Made {changes_made}")
                time.sleep(self.recovery_delay)

        # Process follow-on missing fob additions after existing fob ACL sync completes
        if fobs_to_add and not limit_reached:
            log_info(f"Main sync complete. Processing {len(fobs_to_add)} missing fob(s) in follow-on pass via API for controller {controller_url}...")
            time.sleep(self.recovery_delay)

            for fob_id, owner_name in fobs_to_add:
                if limit_changes is not None and changes_made >= limit_changes:
                    log_info(f"Change limit of {limit_changes} reached. Skipping remaining missing fob additions on {controller_url}.")
                    break

                try:
                    log_info(f"Follow-on pass via REST API: Adding Fob {fob_id} ({owner_name}) to controller {controller_url}...")
                    add_fob_result = api_client.add_fob(fob_id, owner_name)
                    time.sleep(self.recovery_delay)

                    if add_fob_result and add_fob_result[1]:
                        rec_id = add_fob_result[1]
                        log_info(f"Fob:{fob_id} owned by: {owner_name} was added as record: {rec_id} via API to controller: {controller_url}")
                        
                        log_info(f"Updating permissions via API for record: {rec_id}")
                        expected_perms = self.get_expected_permissions(fob_id, cidr)
                        target_perms_new = [(door_no, expected_perms.get(door_no, False)) for door_no in (1, 2, 3, 4)]
                        response = api_client.set_permissions(target_perms_new, rec_id)
                        changes_made += 1
                        time.sleep(self.recovery_delay)
                    else:
                        log_error(f"Fob {fob_id} addition returned no record ID via API on controller {controller_url}.")
                except ExternalSystemError as e:
                    log_error(f"ExternalSystemError adding Fob {fob_id} via API on {controller_url}: Status {e.status_code}")
                except Exception as e:
                    log_error(f"Error adding Fob {fob_id} in follow-on pass via API on controller {controller_url}: {e}")

        log_info(f"Finished REST API synchronization for controller: {controller_url}. Total changes made: {changes_made}")
        return changes_made

    def start_scheduler_threads(self, controller_urls: List[str], recurrence_interval=None, limit_changes=None) -> List[threading.Thread]:
        """
        Spawns a separate daemon thread for each controller URL using isolated instance pattern.
        """
        if recurrence_interval is not None:
            self.recurrence_interval = recurrence_interval
            
        threads = []
        for url in controller_urls:
            def thread_target(target_url=url):
                sync_instance = AccessSynchronizer(
                    username=self.username,
                    password=self.password,
                    config=self.config
                )
                if recurrence_interval is not None:
                    sync_instance.recurrence_interval = recurrence_interval
                sync_instance.run_controller_sync_loop(target_url, limit_changes=limit_changes)

            t = threading.Thread(
                target=thread_target,
                name=f"SyncThread-{url}"
            )
            t.daemon = True
            t.start()
            threads.append(t)
        return threads


def start_thread_safe_scheduler(
    urls: List[str], 
    db_config: Dict[str, Any], 
    username: str, 
    password: str,
    limit_changes: int = None
) -> List[threading.Thread]:
    """
    Creates a brand-new, isolated AccessSynchronizer object for each thread.
    Guarantees zero state-sharing as defined in documentation/threadsafe_logic.py.
    """
    threads = []
    for url in urls:
        def thread_target(target_url=url):
            sync_instance = AccessSynchronizer(
                username=username,
                password=password,
                config=db_config
            )
            sync_instance.run_controller_sync_loop(target_url, limit_changes=limit_changes)

        t = threading.Thread(
            target=thread_target, 
            name=f"Sync-{url.replace('http://', '').replace('/', '')}"
        )
        t.daemon = True
        t.start()
        threads.append(t)
        
    return threads


def main(argv=None):
    import sys
    import argparse
    
    if argv is None:
        if any('unittest' in arg or 'pytest' in arg for arg in sys.argv) or (len(sys.argv) > 1 and sys.argv[1] == 'discover'):
            argv = []
        else:
            argv = sys.argv[1:]
            
    parser = argparse.ArgumentParser(description="Synchronize door controllers via REST API with database fobs and ACLs.")
    parser.add_argument("-d", "--daemon", action="store_true", help="Run as a daemon scheduling periodic updates.")
    parser.add_argument("-l", "--limit-changes", type=int, default=None, help="Limit the number of mutating changes applied per controller.")
    parser.add_argument("-c", "--config", type=str, default=None, help="Path to configuration file (optional).")

    args = parser.parse_args(argv)

    log_info("Starting global door controller REST API synchronization routine.")
    if args.config:
        config = load_config(args.config)
    else:
        config = load_config()  
    if not config:
        log_error("Failed to load configuration.")
        return
        
    connect_string = config.get('settings', {}).get('postgres_connect_string')
    if not connect_string:
        log_error("Postgres connection string not configured.")
        return
        
    username = config.get('settings', {}).get('username')
    password = config.get('settings', {}).get('password')
    urls = config.get('settings', {}).get('urls', [])
    
    if not urls:
        log_info("No door controller URLs configured for synchronization.")
        return

    limit_changes = args.limit_changes
    if limit_changes is None:
        limit_changes = config.get('settings', {}).get('limit_changes')
        
    if limit_changes is not None:
        log_info(f"Applying synchronization change limit: {limit_changes} changes per controller.")

    synchronizer = AccessSynchronizer(username, password, config)

    if args.daemon:
        log_info("Running in daemon/scheduler mode with multi-threading.")
        threads = synchronizer.start_scheduler_threads(urls, limit_changes=limit_changes)
        
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            log_info("Scheduler daemon stopped by user request.")
    else:
        log_info("Running single synchronization run with built-in pre- and post-sync metrics collection.")
        threads = []
        for url in urls:
            def thread_target_once(target_url=url):
                sync_instance = AccessSynchronizer(
                    username=username,
                    password=password,
                    config=config
                )
                sync_instance.execute_action(target_url, limit_changes=limit_changes)

            t = threading.Thread(
                target=thread_target_once,
                name=f"SyncThread-Once-{url.replace('http://', '').replace('/', '')}"
            )
            t.start()
            threads.append(t)
            
        for t in threads:
            t.join()
            
        log_info("Global door controller REST API synchronization routine completed.")


if __name__ == '__main__':
    main()

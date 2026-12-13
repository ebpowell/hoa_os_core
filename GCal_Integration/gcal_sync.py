import os
import json
import logging
import datetime
from typing import Dict, Any, List, Optional, Tuple

try:
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    GOOGLE_API_AVAILABLE = True
except ImportError:
    GOOGLE_API_AVAILABLE = False

from HOA_OS_Application.shared.utils import log_info, load_config, log_error

logger = logging.getLogger(__name__)

class GoogleCalendarSync:
    """
    Integrates PostgreSQL clubhouse_reservations table with Google Calendar via Service Account authentication.
    Follows system-centric pattern outlined in gemini_description. Reads configuration from common config file (config.yaml).
    """
    def __init__(
        self,
        service_account_file: Optional[str] = None,
        calendar_id: Optional[str] = None,
        timezone: Optional[str] = None,
        sync_mode: Optional[str] = None,
        db_manager: Any = None
    ):
        config = load_config() or {}
        gcal_cfg = config.get("gcal", {})
        settings_cfg = config.get("settings", {})

        # Sync Mode resolution: 'application', 'database', 'both', 'disabled'
        raw_mode = (
            sync_mode
            or os.environ.get("GCAL_SYNC_MODE")
            or gcal_cfg.get("sync_mode")
            or settings_cfg.get("gcal_sync_mode")
            or "both"
        )
        self.sync_mode = str(raw_mode).strip().lower()

        # Service Account File resolution
        sa_file = (
            service_account_file
            or os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE")
            or gcal_cfg.get("service_account_file")
            or settings_cfg.get("gcal_service_account_file")
            or "service_account.json"
        )
        if not os.path.exists(sa_file):
            candidate_dirs = [
                os.getenv("APP_CONFIG_DIR"),
                "./config",
                "/app/config",
                "/etc/hoa_os", "/etc/door_controller",
                os.path.expanduser("~/.config/hoa_os"), os.path.expanduser("~/.config/door_controller"),
                os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            ]
            for c_dir in candidate_dirs:
                if c_dir:
                    cand_path = os.path.join(c_dir, os.path.basename(sa_file))
                    if os.path.exists(cand_path):
                        sa_file = cand_path
                        break
                    cand_sub_path = os.path.join(c_dir, sa_file)
                    if os.path.exists(cand_sub_path):
                        sa_file = cand_sub_path
                        break

        self.service_account_file = sa_file

        # Calendar ID resolution
        self.calendar_id = (
            calendar_id
            or os.environ.get("CALENDAR_ID")
            or gcal_cfg.get("calendar_id")
            or settings_cfg.get("gcal_calendar_id")
            or "primary"
        )

        # Timezone resolution
        self.timezone = (
            timezone
            or os.environ.get("GCAL_TIMEZONE")
            or gcal_cfg.get("timezone")
            or settings_cfg.get("gcal_timezone")
            or "America/New_York"
        )

        self.db_manager = db_manager
        self.calendar_service = None

        if GOOGLE_API_AVAILABLE and os.path.exists(self.service_account_file):
            try:
                scopes = ['https://www.googleapis.com/auth/calendar']
                creds = service_account.Credentials.from_service_account_file(
                    self.service_account_file, scopes=scopes
                )
                self.calendar_service = build('calendar', 'v3', credentials=creds)
                log_info(f"GoogleCalendarSync: Initialized Google Calendar service with {self.service_account_file} (sync_mode='{self.sync_mode}')")
            except Exception as e:
                log_error(f"GoogleCalendarSync Warning: Could not initialize Google Calendar service: {e}")
        else:
            if not GOOGLE_API_AVAILABLE:
                log_error("GoogleCalendarSync Warning: google-auth / google-api-python-client packages not installed.")
            if not os.path.exists(self.service_account_file):
                log_error(f"GoogleCalendarSync Warning: Service Account file '{self.service_account_file}' not found.")

        if self.calendar_id.endswith(".iam.gserviceaccount.com") or self.calendar_id == "primary":
            log_info(
                f"GoogleCalendarSync Notice: calendar_id is set to '{self.calendar_id}'. "
                "When using a Google Service Account, 'primary' or service account email targets the Service Account's private calendar. "
                "To display events in a human user/community Google Calendar, set calendar_id to the shared Google Calendar ID in config.yaml."
            )

    def is_application_sync_enabled(self) -> bool:
        """Returns True if sync_mode allows application-level sync (application, both, all)."""
        return self.sync_mode in ('application', 'app', 'web_app', 'both', 'all')

    def is_database_sync_enabled(self) -> bool:
        """Returns True if sync_mode allows database trigger-level sync (database, db, postgres, both, all)."""
        return self.sync_mode in ('database', 'db', 'postgres', 'both', 'all')

    def is_eligible_for_sync(self, res: Dict[str, Any]) -> bool:
        """
        Determines if a reservation is eligible to be synced to Google Calendar.
        - Community / HOA / Board events do not require payment, deposit, or agreement flags.
        - Config option sync_all_reservations: true or require_payment_for_sync: false syncs all reservations.
        - Private events otherwise require payment_made, deposit_on_file, and agreement_received.
        """
        config = load_config() or {}
        gcal_cfg = config.get("gcal", {})
        if gcal_cfg.get("sync_all_reservations") is True or gcal_cfg.get("require_payment_for_sync") is False:
            return True

        event_type = str(res.get('event_type') or 'Private Event')
        property_id = res.get('property_id')

        is_community_or_hoa = (
            event_type in (
                'HOA Event', 'Community Event', 'Community Organization', 'Board Meeting',
                'Maintenance', 'Association Business', 'Board of Directors', 'Social Event'
            )
            or (property_id is None and event_type != 'Private Event')
        )

        if is_community_or_hoa:
            return True

        # For Private Events, verify payment_made, deposit_on_file, and agreement_received are all True
        payment_made = bool(res.get('payment_made'))
        deposit_on_file = bool(res.get('deposit_on_file'))
        agreement_received = bool(res.get('agreement_received') or res.get('agreement_recieved'))

        return payment_made and deposit_on_file and agreement_received

    def format_event_payload(self, res: Dict[str, Any]) -> Dict[str, Any]:
        """
        Formats a database reservation dictionary into a Google Calendar API event body.
        Handles community/HOA events that do not have property address or owner associated.
        """
        res_id = res.get('reservation_id')
        event_type = res.get('event_type', 'Private Event')
        property_id = res.get('property_id')

        # Address resolution
        if res.get('address'):
            address = res.get('address')
        elif property_id:
            address = f"Property {property_id}"
        else:
            address = "Community Clubhouse"

        owner_name = res.get('owner_name', '')
        event_name = res.get('event_name', '')
        event_desc = res.get('event_description', '')
        res_date = res.get('reservation_date')
        from_time = res.get('from_time', '08:00:00')
        to_time = res.get('to_time', '23:00:00')
        fee = res.get('fee', 0.0)
        early_setup = res.get('early_setup', False)
        reschedule_required = res.get('reschedule_required', False)

        # Parse date and times
        if isinstance(res_date, str):
            res_date_str = res_date
        elif hasattr(res_date, 'strftime'):
            res_date_str = res_date.strftime('%Y-%m-%d')
        else:
            res_date_str = str(res_date)

        from_time_str = from_time.strftime('%H:%M:%S') if hasattr(from_time, 'strftime') else str(from_time or '08:00:00')
        to_time_str = to_time.strftime('%H:%M:%S') if hasattr(to_time, 'strftime') else str(to_time or '23:00:00')

        if len(from_time_str) == 5:
            from_time_str += ":00"
        if len(to_time_str) == 5:
            to_time_str += ":00"

        start_iso = f"{res_date_str}T{from_time_str}"
        end_iso = f"{res_date_str}T{to_time_str}"

        community_or_hoa_types = (
            'HOA Event', 'Community Event', 'Community Organization', 'Board Meeting',
            'Maintenance', 'Association Business', 'Board of Directors', 'Social Event'
        )
        location = res.get('door_desc') or 'Community Clubhouse'

        if event_type in community_or_hoa_types:
            default_name = (
                'Facility Maintenance' if event_type == 'Maintenance'
                else ('Board Meeting' if event_type in ('HOA Event', 'Board of Directors', 'Board Meeting')
                      else ('Association Business' if event_type == 'Association Business'
                            else event_type))
            )
            summary = f"{event_type}: {event_name or default_name}"
            description = (
                f"Official {event_type}\n"
                f"Event Name: {event_name or 'N/A'}\n"
                f"Details: {event_desc or 'None'}\n"
                f"Location: {address}\n"
                f"Date: {res_date_str}\n"
                f"Time: {from_time_str} - {to_time_str}\n"
                f"Reservation ID: #{res_id}"
            )
        else:
            is_early_setup_block = str(event_name or '').strip().lower().startswith('early setup')
            if is_early_setup_block:
                summary = f"Clubhouse Early Setup - {address}"
            else:
                summary = f"Clubhouse Reservation - {address}"
            description = (
                f"Clubhouse Reservation for {address}\n"
                f"Property Owner: {owner_name or 'N/A'}\n"
                f"Event Type: {event_type}\n"
                f"Fee: ${float(fee or 0):.2f}\n"
                f"Early Setup: {'Yes' if early_setup else 'No'}\n"
                f"Status: {'⚠️ Reschedule Required (HOA Conflict)' if reschedule_required else 'Active'}\n"
                f"Reservation ID: #{res_id}"
            )

        event_payload = {
            'summary': summary,
            'description': description,
            'location': location,
            'start': {
                'dateTime': start_iso,
                'timeZone': self.timezone,
            },
            'end': {
                'dateTime': end_iso,
                'timeZone': self.timezone,
            },
            'extendedProperties': {
                'private': {
                    'reservation_id': str(res_id),
                    'event_type': str(event_type),
                    'reschedule_required': str(reschedule_required)
                }
            }
        }
        return event_payload

    @staticmethod
    def _reservation_date_key(value: Any) -> str:
        if hasattr(value, 'strftime'):
            return value.strftime('%Y-%m-%d')
        return str(value)

    @staticmethod
    def _reservation_time_key(value: Any) -> str:
        if hasattr(value, 'strftime'):
            return value.strftime('%H:%M:%S')
        time_str = str(value or '')
        return f"{time_str}:00" if len(time_str) == 5 else time_str

    def _combine_owner_reservations(self, reservation: Dict[str, Any]) -> Dict[str, Any]:
        """Combine multi-block rows for the same event on the same date into one calendar range."""
        if not self.db_manager:
            return reservation

        event_type = str(reservation.get('event_type') or 'Private Event')
        owner_name = reservation.get('owner_name')
        property_id = reservation.get('property_id')
        event_name = (reservation.get('event_name') or '').strip()
        door_id = reservation.get('door_id')
        reservation_date = self._reservation_date_key(reservation.get('reservation_date'))

        rows = getattr(self, '_reservation_sync_rows', None)
        if rows is None:
            rows = self.db_manager.list_reservations()

        community_or_hoa_types = (
            'HOA Event', 'Community Event', 'Community Organization', 'Board Meeting',
            'Maintenance', 'Association Business', 'Board of Directors', 'Social Event'
        )

        if event_type in community_or_hoa_types:
            matching_rows = [
                row for row in rows
                if str(row.get('event_type') or 'Private Event') == event_type
                and self._reservation_date_key(row.get('reservation_date')) == reservation_date
                and (row.get('event_name') or '').strip() == event_name
                and row.get('property_id') == property_id
                and row.get('door_id') == door_id
            ]
        else:
            if property_id is None:
                return reservation
            matching_rows = [
                row for row in rows
                if str(row.get('event_type') or 'Private Event') == event_type
                and row.get('property_id') == property_id
                and (not owner_name or row.get('owner_name') == owner_name)
                and row.get('door_id') == door_id
                and self._reservation_date_key(row.get('reservation_date')) == reservation_date
            ]

        if not any(str(row.get('reservation_id')) == str(reservation.get('reservation_id')) for row in matching_rows):
            matching_rows.append(reservation)
        matching_rows = list({
            str(row.get('reservation_id')): row for row in matching_rows
        }.values())
        if len(matching_rows) < 2:
            return reservation

        combined = dict(reservation)
        combined['reservation_ids'] = sorted(
            {str(row.get('reservation_id')) for row in matching_rows},
            key=lambda value: (not value.isdigit(), int(value) if value.isdigit() else value)
        )
        combined['reservation_id'] = combined['reservation_ids'][0]
        start_times = [row.get('from_time') for row in matching_rows if row.get('from_time') is not None]
        end_times = [row.get('to_time') for row in matching_rows if row.get('to_time') is not None]
        if start_times:
            combined['from_time'] = min(start_times, key=self._reservation_time_key)
        if end_times:
            combined['to_time'] = max(end_times, key=self._reservation_time_key)
        combined['fee'] = sum(float(row.get('fee') or 0) for row in matching_rows)
        combined['early_setup'] = any(bool(row.get('early_setup')) for row in matching_rows)
        combined['reschedule_required'] = any(bool(row.get('reschedule_required')) for row in matching_rows)
        for status_field in ('payment_made', 'deposit_on_file', 'agreement_received'):
            combined[status_field] = all(bool(row.get(status_field)) for row in matching_rows)
        return combined

    def _fetch_existing_gcal_events(self) -> Dict[str, Any]:
        """Helper to list all non-cancelled existing GCal events keyed by reservation_id (with pagination)."""
        existing_gcal_events = {}
        if self.calendar_service:
            try:
                page_token = None
                while True:
                    list_kwargs = {
                        'calendarId': self.calendar_id,
                        'maxResults': 2500,
                    }
                    if page_token:
                        list_kwargs['pageToken'] = page_token
                    events_result = self.calendar_service.events().list(**list_kwargs).execute()
                    items = events_result.get('items', [])
                    for item in items:
                        if item.get('status') == 'cancelled':
                            continue
                        ext_props = item.get('extendedProperties', {}).get('private', {})
                        res_id_prop = ext_props.get('reservation_id')
                        if res_id_prop:
                            existing_gcal_events[str(res_id_prop).strip()] = item
                        res_ids_prop = ext_props.get('reservation_ids', '')
                        if res_ids_prop:
                            for reservation_id in res_ids_prop.split(','):
                                clean_id = reservation_id.strip()
                                if clean_id:
                                    existing_gcal_events[clean_id] = item
                    page_token = events_result.get('nextPageToken')
                    if not page_token:
                        break
            except Exception as e:
                log_info(f"GoogleCalendarSync Warning: Could not list existing GCal events: {e}")
        return existing_gcal_events

    def sync_single_reservation(
        self,
        res: Dict[str, Any],
        existing_gcal_events: Optional[Dict[str, Any]] = None,
        dry_run: bool = False
    ) -> Dict[str, Any]:
        """
        Syncs a single reservation to Google Calendar (Insert or Update).
        Private Events require payment_made, deposit_on_file, and agreement_received to be True.
        """
        res = self._combine_owner_reservations(res)
        res_id_str = str(res.get('reservation_id'))
        reservation_ids = res.get('reservation_ids') or [res_id_str]

        if not self.is_eligible_for_sync(res):
            log_info(f"GoogleCalendarSync Notice: Reservation #{res_id_str} ({res.get('event_type', 'Private Event')}) does not meet GCal sync criteria (requires payment_made, deposit_on_file, and agreement_received).")
            if existing_gcal_events is None and self.calendar_service and not dry_run:
                existing_gcal_events = self._fetch_existing_gcal_events()

            existing_events = {
                event.get('id'): event
                for reservation_id in reservation_ids
                if existing_gcal_events and (event := existing_gcal_events.get(reservation_id))
            }
            if existing_events:
                log_info(f"GoogleCalendarSync Notice: Removing existing GCal Event for Reservation #{res_id_str} because it no longer meets criteria.")
                delete_results = []
                deleted_event_ids = set()
                for reservation_id in reservation_ids:
                    event = existing_gcal_events.get(reservation_id)
                    if event and event.get('id') not in deleted_event_ids:
                        delete_results.append(self.delete_single_reservation(
                            reservation_id,
                            existing_gcal_events=existing_gcal_events,
                            dry_run=dry_run
                        ))
                        deleted_event_ids.add(event.get('id'))
                return delete_results[0]

            return {'reservation_id': res_id_str, 'action': 'skipped_ineligible', 'reason': 'Missing required payment, deposit, or agreement'}

        payload = self.format_event_payload(res)
        payload['extendedProperties']['private']['reservation_ids'] = ','.join(reservation_ids)

        if dry_run:
            log_info(f"[DRY-RUN] Would sync Reservation #{res_id_str} ({payload['summary']}) to Google Calendar")
            return {
                'reservation_id': res_id_str,
                'reservation_ids': reservation_ids,
                'action': 'dry_run',
                'payload': payload
            }

        if not self.calendar_service:
            err_msg = (
                f"Google Calendar API service is not initialized. Check service_account_file '{self.service_account_file}' "
                "path and ensure google-auth and google-api-python-client packages are installed."
            )
            log_error(f"GoogleCalendarSync Error: Cannot sync reservation #{res_id_str}. {err_msg}")
            return {'reservation_id': res_id_str, 'action': 'error', 'error': err_msg}

        if existing_gcal_events is None:
            existing_gcal_events = self._fetch_existing_gcal_events()

        try:
            matching_events = {
                event.get('id'): event
                for reservation_id in reservation_ids
                if (event := existing_gcal_events.get(reservation_id))
            }
            if matching_events:
                gcal_event = matching_events.get(
                    existing_gcal_events.get(res_id_str, {}).get('id')
                ) or next(iter(matching_events.values()))
                gcal_id = gcal_event['id']
                for duplicate_event in matching_events.values():
                    if duplicate_event['id'] != gcal_id:
                        self.calendar_service.events().delete(
                            calendarId=self.calendar_id,
                            eventId=duplicate_event['id']
                        ).execute()
                updated_event = self.calendar_service.events().update(
                    calendarId=self.calendar_id,
                    eventId=gcal_id,
                    body=payload
                ).execute()
                for reservation_id in reservation_ids:
                    existing_gcal_events[reservation_id] = updated_event
                log_info(f"GoogleCalendarSync: Updated GCal Event {gcal_id} for Reservation #{res_id_str}")
                return {'reservation_id': res_id_str, 'action': 'updated', 'gcal_id': gcal_id, 'link': updated_event.get('htmlLink')}
            else:
                created_event = self.calendar_service.events().insert(
                    calendarId=self.calendar_id,
                    body=payload
                ).execute()
                gcal_id = created_event.get('id')
                for reservation_id in reservation_ids:
                    existing_gcal_events[reservation_id] = created_event
                log_info(f"GoogleCalendarSync: Created GCal Event {gcal_id} for Reservation #{res_id_str}")
                return {'reservation_id': res_id_str, 'action': 'created', 'gcal_id': gcal_id, 'link': created_event.get('htmlLink')}
        except Exception as e:
            log_error(f"GoogleCalendarSync Error syncing Reservation #{res_id_str}: {e}")
            return {'reservation_id': res_id_str, 'action': 'error', 'error': str(e)}

    def delete_single_reservation(
        self,
        reservation_id: Any,
        existing_gcal_events: Optional[Dict[str, Any]] = None,
        dry_run: bool = False
    ) -> Dict[str, Any]:
        """
        Deletes a single reservation from Google Calendar by reservation_id.
        """
        res_id_str = str(reservation_id)
        if dry_run:
            log_info(f"[DRY-RUN] Would delete GCal Event for Reservation #{res_id_str}")
            return {'reservation_id': res_id_str, 'action': 'dry_run_deleted'}

        if not self.calendar_service:
            err_msg = f"Google Calendar API service is not initialized. Cannot delete reservation #{res_id_str}."
            log_error(f"GoogleCalendarSync Error: {err_msg}")
            return {'reservation_id': res_id_str, 'action': 'error', 'error': err_msg}

        if existing_gcal_events is None:
            existing_gcal_events = self._fetch_existing_gcal_events()

        if res_id_str in existing_gcal_events:
            gcal_event = existing_gcal_events[res_id_str]
            gcal_id = gcal_event['id']
            try:
                self.calendar_service.events().delete(
                    calendarId=self.calendar_id,
                    eventId=gcal_id
                ).execute()
                for mapped_reservation_id, mapped_event in list(existing_gcal_events.items()):
                    if mapped_event.get('id') == gcal_id:
                        del existing_gcal_events[mapped_reservation_id]
                log_info(f"GoogleCalendarSync: Deleted GCal Event {gcal_id} for Reservation #{res_id_str}")
                return {'reservation_id': res_id_str, 'action': 'deleted', 'gcal_id': gcal_id}
            except Exception as e:
                log_error(f"GoogleCalendarSync Error deleting Reservation #{res_id_str}: {e}")
                return {'reservation_id': res_id_str, 'action': 'error', 'error': str(e)}
        else:
            log_info(f"GoogleCalendarSync Notice: No existing GCal Event found for Reservation #{res_id_str} to delete")
            return {'reservation_id': res_id_str, 'action': 'not_found'}

    def process_trigger_event(
        self,
        event_type: str,
        old_row: Optional[Dict[str, Any]] = None,
        new_row: Optional[Dict[str, Any]] = None,
        dry_run: bool = False
    ) -> Dict[str, Any]:
        """
        Processes a PostgreSQL trigger event (INSERT, UPDATE, DELETE).
        """
        if not self.is_database_sync_enabled():
            log_info(f"GoogleCalendarSync Notice: Database trigger sync is disabled by configuration (sync_mode='{self.sync_mode}').")
            return {
                'action': 'skipped_disabled',
                'reason': f"Database trigger sync is disabled by configuration (sync_mode='{self.sync_mode}')."
            }

        event_upper = (event_type or "").upper()
        if event_upper in ("INSERT", "UPDATE"):
            if not new_row:
                raise ValueError(f"new_row must be provided for {event_upper} trigger event.")
            return self.sync_single_reservation(new_row, dry_run=dry_run)
        elif event_upper == "DELETE":
            res_id = (old_row or {}).get('reservation_id')
            if res_id is None:
                raise ValueError("old_row containing reservation_id must be provided for DELETE trigger event.")
            return self.delete_single_reservation(res_id, dry_run=dry_run)
        else:
            raise ValueError(f"Unknown trigger event type: {event_type}")

    def sync_reservations(self, dry_run: bool = False) -> Tuple[int, int, List[Dict[str, Any]]]:
        """
        Syncs all reservations from PostgreSQL database to Google Calendar.
        Returns tuple of (created_count, updated_count, synced_events_list).
        """
        if not self.db_manager:
            from HOA_OS_Application.web_app.db_manager import FobDatabaseManager
            self.db_manager = FobDatabaseManager()

        reservations = self.db_manager.list_reservations()
        created_count = 0
        updated_count = 0
        results = []

        self._reservation_sync_rows = reservations
        existing_gcal_events = self._fetch_existing_gcal_events() if (self.calendar_service and not dry_run) else {}

        try:
            active_db_res_ids = {str(r.get('reservation_id')) for r in reservations if r.get('reservation_id') is not None}

            for res in reservations:
                combined_reservation = self._combine_owner_reservations(res)
                if (
                    combined_reservation.get('reservation_ids')
                    and str(combined_reservation['reservation_id']) != str(res.get('reservation_id'))
                ):
                    continue
                res_result = self.sync_single_reservation(res, existing_gcal_events=existing_gcal_events, dry_run=dry_run)
                results.append(res_result)
                action = res_result.get('action')
                if action == 'created':
                    created_count += 1
                elif action == 'updated':
                    updated_count += 1
                elif action == 'dry_run':
                    created_count += 1

            # Prune orphaned future HOA_OS-managed events whose reservations were deleted from Postgres
            if existing_gcal_events and not dry_run:
                today_str = datetime.date.today().strftime('%Y-%m-%d')
                pruned_event_ids = set()
                for mapped_res_id, gcal_event in list(existing_gcal_events.items()):
                    gcal_id = gcal_event.get('id')
                    if not gcal_id or gcal_id in pruned_event_ids:
                        continue
                    ext_props = gcal_event.get('extendedProperties', {}).get('private', {})
                    event_res_ids = {
                        rid.strip()
                        for rid in (ext_props.get('reservation_ids') or ext_props.get('reservation_id') or '').split(',')
                        if rid.strip()
                    }
                    if not event_res_ids or (event_res_ids & active_db_res_ids):
                        continue
                    start_dt = (gcal_event.get('start') or {}).get('dateTime') or (gcal_event.get('start') or {}).get('date') or ''
                    if start_dt[:10] >= today_str:
                        del_result = self.delete_single_reservation(
                            mapped_res_id,
                            existing_gcal_events=existing_gcal_events,
                            dry_run=dry_run
                        )
                        results.append(del_result)
                        pruned_event_ids.add(gcal_id)
        finally:
            del self._reservation_sync_rows

        return created_count, updated_count, results

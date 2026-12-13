"""
DEPRECATED: This module has been deprecated and archived.
Orphaned card handling and periodic controller reconciliation is now managed
by HOA_OS_Application.edge.watcher / uhppoted event workflows.
"""

import warnings
warnings.warn(
    "HOA_OS_Application.trim_fobs is deprecated and has been archived.",
    DeprecationWarning,
    stacklevel=2,
)

import argparse
import threading
import time

from HOA_OS_Application.edge.base import u as uhppote_client
from HOA_OS_Application.archive.controller_scheduler import ControllerScheduler
from HOA_OS_Application.web_app.db_manager import FobDatabaseManager
from HOA_OS_Application.shared.utils import load_config, log_error, log_info


class RemoveOrphanedFobs(ControllerScheduler):
    """Remove controller cards not present in the controller-scoped DB card view."""

    def __init__(self, db_mgr_or_conn_str=None, recurrence_interval=3600, uhppote=None):
        if hasattr(db_mgr_or_conn_str, "_get_connection"):
            db_mgr = db_mgr_or_conn_str
        else:
            db_mgr = FobDatabaseManager(db_mgr_or_conn_str)

        super().__init__(
            db_mgr,
            recurrence_interval=recurrence_interval,
            use_runtime_schedule=False,
        )
        self.db_mgr = db_mgr
        self.uhppote = uhppote or uhppote_client

    def execute_action(self, controller_id, limit_changes=None):
        return self.remove_orphans(controller_id, limit_changes=limit_changes)

    def get_controller_ids(self):
        with self.db_mgr._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT DISTINCT controller FROM door_controller.door "
                    "WHERE controller IS NOT NULL ORDER BY controller"
                )
                return [int(row[0]) for row in cur.fetchall()]

    def get_expected_fobs(self, controller_id):
        with self.db_mgr._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT DISTINCT card_number "
                    "FROM uhppoted.v_card_consolidated "
                    "WHERE controller_id = %s",
                    (controller_id,),
                )
                return {int(row[0]) for row in cur.fetchall()}

    def get_all_fobs_from_controller(self, controller_id):
        """Return card numbers read from every reported controller card slot."""
        response = self.uhppote.get_cards(controller_id)
        if response is None or int(response.controller) != int(controller_id):
            raise RuntimeError(f"Unable to read card count from controller {controller_id}")

        card_count = int(response.cards)
        if card_count < 0:
            raise RuntimeError(f"Controller {controller_id} returned an invalid card count")

        cards = []
        for card_index in range(card_count):
            record = self.uhppote.get_card_by_index(controller_id, card_index)
            if record is None or int(record.controller) != int(controller_id):
                raise RuntimeError(
                    f"Unable to read card index {card_index} from controller {controller_id}"
                )

            card_number = int(record.card_number)
            if card_number not in (0, 0xFFFFFFFF):
                cards.append(card_number)
        return cards

    def remove_orphans(self, controller_id, limit_changes=None):
        """Delete controller cards absent from the controller's expected DB view."""
        controller_id = int(controller_id)
        if limit_changes is not None and limit_changes < 0:
            raise ValueError("limit_changes must be non-negative")

        log_info(f"Starting orphaned card reconciliation for controller {controller_id}")
        try:
            controller_fobs = set(self.get_all_fobs_from_controller(controller_id))
            expected_fobs = self.get_expected_fobs(controller_id)
        except Exception as exc:
            log_error(f"Unable to read fob inventory for controller {controller_id}: {exc}")
            return False

        orphaned_fobs = sorted(controller_fobs - expected_fobs)
        log_info(
            f"Controller {controller_id} has {len(controller_fobs)} cards; "
            f"the database expects {len(expected_fobs)}"
        )

        changes_made = 0
        succeeded = True
        for fob_id in orphaned_fobs:
            if limit_changes is not None and changes_made >= limit_changes:
                log_info(
                    f"Change limit {limit_changes} reached for controller {controller_id}"
                )
                break

            try:
                result = self.uhppote.delete_card(controller_id, fob_id)
                if (
                    result is None
                    or int(result.controller) != controller_id
                    or not bool(result.deleted)
                ):
                    succeeded = False
                    log_error(
                        f"UHPPOTED did not confirm deletion of card {fob_id} "
                        f"from controller {controller_id}"
                    )
                    continue

                with self.db_mgr._get_connection() as conn:
                    with conn.cursor() as cur:
                        self.db_mgr.log_audit_action(
                            cur,
                            "system",
                            "Sync Expunge Fob",
                            f"Deleted card {fob_id} from controller {controller_id}",
                        )
                    conn.commit()
                changes_made += 1
                log_info(f"Deleted orphaned card {fob_id} from controller {controller_id}")
            except Exception as exc:
                succeeded = False
                log_error(
                    f"Failed to delete card {fob_id} from controller {controller_id}: {exc}"
                )

        log_info(f"Finished orphaned card reconciliation for controller {controller_id}")
        return succeeded

    def start_scheduler_threads(self, controller_ids, recurrence_interval=None, limit_changes=None):
        if recurrence_interval is not None:
            self.recurrence_interval = recurrence_interval

        threads = []
        for controller_id in controller_ids:
            thread = threading.Thread(
                target=self.run_controller_sync_loop,
                args=(controller_id, self.recurrence_interval, limit_changes),
                name=f"TrimFobs-{controller_id}",
                daemon=True,
            )
            thread.start()
            threads.append(thread)
        return threads

    def run_controller_sync_loop(self, controller_id, recurrence_interval=None, limit_changes=None):
        interval = recurrence_interval or self.recurrence_interval or 3600
        log_info(f"Starting fob reconciliation loop for controller {controller_id}")
        while True:
            self.remove_orphans(controller_id, limit_changes=limit_changes)
            time.sleep(interval)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Remove orphaned cards from UHPPOTE controllers.")
    parser.add_argument("-d", "--daemon", action="store_true", help="Run continuously.")
    parser.add_argument(
        "-l",
        "--limit-changes",
        type=int,
        default=None,
        help="Limit card deletions per controller in each pass.",
    )
    args = parser.parse_args(argv)

    config = load_config()
    settings = config.get("settings", {})
    connect_string = settings.get("postgres_connect_string")
    if not connect_string:
        log_error("Postgres connection string not configured.")
        return 1

    limit_changes = args.limit_changes
    if limit_changes is None:
        limit_changes = settings.get("limit_changes")
    recurrence_interval = int(settings.get("recurrence", 3600))

    synchronizer = RemoveOrphanedFobs(
        FobDatabaseManager(connect_string),
        recurrence_interval=recurrence_interval,
    )
    controller_ids = synchronizer.get_controller_ids()
    if not controller_ids:
        log_info("No configured door controllers found in the database.")
        return 0

    if args.daemon:
        threads = synchronizer.start_scheduler_threads(
            controller_ids,
            recurrence_interval=recurrence_interval,
            limit_changes=limit_changes,
        )
        try:
            for thread in threads:
                thread.join()
        except KeyboardInterrupt:
            log_info("Controller fob reconciliation stopped by user request.")
        return 0

    all_succeeded = True
    for controller_id in controller_ids:
        if not synchronizer.remove_orphans(controller_id, limit_changes=limit_changes):
            all_succeeded = False
    return 0 if all_succeeded else 1


if __name__ == "__main__":
    raise SystemExit(main())
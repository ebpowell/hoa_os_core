-- Decommissioned: direct-to-hardware fob sync trigger.
--
-- Previously this script installed key_fobs.process_fob_changes_py(), a PL/Python
-- trigger that imported BeSeenDoorController's DataManager and wrote to the door
-- controllers from inside Postgres on every key_fobs.keyfobs INSERT/DELETE.
--
-- HOA_OS now communicates with BeSeen exclusively via its REST API. Controller
-- state is reconciled by the HOA_OS sync daemon (update_access / sync_controller)
-- and orphan removal (trim_fobs), both of which use ApiClient.
--
-- This script removes the legacy trigger and function from existing databases.

DROP TRIGGER IF EXISTS fob_sync_py_trigger ON key_fobs.keyfobs;
DROP FUNCTION IF EXISTS key_fobs.process_fob_changes_py();

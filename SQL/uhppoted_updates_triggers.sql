-- =============================================================================
-- UHPPOTE Synchronization Triggers for uhppoted.uhppoted_updates
-- =============================================================================
-- Description:
--   Automatically queues change events into uhppoted.uhppoted_updates whenever
--   cards, permissions, or reservations are modified.
--   
--   Columns in uhppoted.uhppoted_updates:
--     - record_date          : CURRENT_DATE
--     - table_change         : 'card', 'static_time_profile', 'event_time_profile', 'door_firstcard'
--     - synched              : FALSE
--     - controller_serial_no : controller serial number from door_controller.controller
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Trigger Function & Trigger for key_fobs.keyfobs (Cards)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION uhppoted.f_trg_keyfobs_update()
RETURNS TRIGGER AS $$
BEGIN
    INSERT INTO uhppoted.uhppoted_updates (
        record_date,
        table_change,
        synched,
        controller_serial_no
    )
    SELECT
        CURRENT_DATE,
        'card',
        FALSE,
        c.controller_serial_no
    FROM (
        SELECT DISTINCT controller_serial_no
        FROM door_controller.controller
        WHERE controller_serial_no IS NOT NULL
    ) c;

    RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_keyfobs_uhppoted_updates ON key_fobs.keyfobs;

CREATE TRIGGER trg_keyfobs_uhppoted_updates
AFTER INSERT OR UPDATE OR DELETE ON key_fobs.keyfobs
FOR EACH STATEMENT
EXECUTE FUNCTION uhppoted.f_trg_keyfobs_update();


-- -----------------------------------------------------------------------------
-- 2. Trigger Function & Trigger for key_fobs.group_permissions (Static Time Profiles)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION uhppoted.f_trg_group_permissions_update()
RETURNS TRIGGER AS $$
BEGIN
    INSERT INTO uhppoted.uhppoted_updates (
        record_date,
        table_change,
        synched,
        controller_serial_no
    )
    SELECT
        CURRENT_DATE,
        'static_time_profile',
        FALSE,
        c.controller_serial_no
    FROM (
        SELECT DISTINCT controller_serial_no
        FROM door_controller.controller
        WHERE controller_serial_no IS NOT NULL
    ) c;

    RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_group_permissions_uhppoted_updates ON key_fobs.group_permissions;

CREATE TRIGGER trg_group_permissions_uhppoted_updates
AFTER INSERT OR UPDATE OR DELETE ON key_fobs.group_permissions
FOR EACH STATEMENT
EXECUTE FUNCTION uhppoted.f_trg_group_permissions_update();


-- -----------------------------------------------------------------------------
-- 3. Trigger Function & Trigger for key_fobs.clubhouse_reservations
--    (Event Time Profiles & Door FirstCard)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION uhppoted.f_trg_clubhouse_reservations_update()
RETURNS TRIGGER AS $$
BEGIN
    -- Queue event_time_profile changes
    INSERT INTO uhppoted.uhppoted_updates (
        record_date,
        table_change,
        synched,
        controller_serial_no
    )
    SELECT
        CURRENT_DATE,
        'event_time_profile',
        FALSE,
        c.controller_serial_no
    FROM (
        SELECT DISTINCT controller_serial_no
        FROM door_controller.controller
        WHERE controller_serial_no IS NOT NULL
    ) c;

    -- Queue door_firstcard changes
    INSERT INTO uhppoted.uhppoted_updates (
        record_date,
        table_change,
        synched,
        controller_serial_no
    )
    SELECT
        CURRENT_DATE,
        'door_firstcard',
        FALSE,
        c.controller_serial_no
    FROM (
        SELECT DISTINCT controller_serial_no
        FROM door_controller.controller
        WHERE controller_serial_no IS NOT NULL
    ) c;

    RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_clubhouse_reservations_uhppoted_updates ON key_fobs.clubhouse_reservations;

CREATE TRIGGER trg_clubhouse_reservations_uhppoted_updates
AFTER INSERT OR UPDATE OR DELETE ON key_fobs.clubhouse_reservations
FOR EACH STATEMENT
EXECUTE FUNCTION uhppoted.f_trg_clubhouse_reservations_update();

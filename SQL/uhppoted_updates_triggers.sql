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
        c.serial_number 
    FROM (
        SELECT DISTINCT serial_number
        FROM door_controller.controller
        WHERE serial_number IS NOT NULL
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
-- 2. Trigger Function & Trigger for key_fobs.group_permissions (Static Time Profiles & Cards)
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
        c.serial_number as controller_serial_no
    FROM (
        SELECT DISTINCT serial_number
        FROM door_controller.controller
        WHERE serial_number IS NOT NULL
    ) c;

    -- Also re-sync cards since static time profile IDs or door permissions may have changed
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
        c.serial_number as controller_serial_no
    FROM (
        SELECT DISTINCT serial_number
        FROM door_controller.controller
        WHERE serial_number IS NOT NULL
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
--    (Event Time Profiles, Door FirstCard, and Card Event Permissions)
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
        c.serial_number as controller_serial_no
    FROM (
        SELECT DISTINCT serial_number
        FROM door_controller.controller
        WHERE serial_number IS NOT NULL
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
        c.serial_number as controller_serial_no
    FROM (
        SELECT DISTINCT serial_number
        FROM door_controller.controller
        WHERE serial_number IS NOT NULL
    ) c;

    -- Queue card changes (v_card_consolidated binds resident fobs to event time profiles & firstcard)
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
        c.serial_number as controller_serial_no
    FROM (
        SELECT DISTINCT serial_number
        FROM door_controller.controller
        WHERE serial_number IS NOT NULL
    ) c;

    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_clubhouse_reservations_uhppoted_updates ON key_fobs.clubhouse_reservations;

CREATE TRIGGER trg_clubhouse_reservations_uhppoted_updates
AFTER INSERT OR UPDATE OF
    property_id,
    reservation_date,
    from_time,
    to_time,
    payment_made,
    deposit_on_file,
    agreement_received,
    event_type,
    door_id,
    early_setup,
    reschedule_required
OR DELETE ON key_fobs.clubhouse_reservations
FOR EACH STATEMENT
EXECUTE FUNCTION uhppoted.f_trg_clubhouse_reservations_update();


-- -----------------------------------------------------------------------------
-- 4. Trigger Function & Trigger for key_fobs.property_group_permissions (Cards)
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION uhppoted.f_trg_property_group_permissions_update()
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
        c.serial_number as controller_serial_no
    FROM (
        SELECT DISTINCT serial_number
        FROM door_controller.controller
        WHERE serial_number IS NOT NULL
    ) c;

    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_property_group_permissions_uhppoted_updates ON key_fobs.property_group_permissions;

CREATE TRIGGER trg_property_group_permissions_uhppoted_updates
AFTER INSERT OR UPDATE OR DELETE ON key_fobs.property_group_permissions
FOR EACH STATEMENT
EXECUTE FUNCTION uhppoted.f_trg_property_group_permissions_update();


-- -----------------------------------------------------------------------------
-- 5. Metadata Timestamp Trigger for uhppoted.uhppoted_updates
--    - Populates created_timestamp on INSERT if not provided
--    - Populates pushed_timestamp when synched is set to TRUE
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION uhppoted.f_trg_uhppoted_updates_timestamps()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.created_timestamp IS NULL THEN
            NEW.created_timestamp := CURRENT_TIMESTAMP;
        END IF;
        IF NEW.synched IS TRUE AND NEW.pushed_timestamp IS NULL THEN
            NEW.pushed_timestamp := CURRENT_TIMESTAMP;
        END IF;
    ELSIF TG_OP = 'UPDATE' THEN
        IF NEW.synched IS TRUE AND OLD.synched IS DISTINCT FROM TRUE THEN
            NEW.pushed_timestamp := COALESCE(NEW.pushed_timestamp, CURRENT_TIMESTAMP);
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_uhppoted_updates_timestamps ON uhppoted.uhppoted_updates;

CREATE TRIGGER trg_uhppoted_updates_timestamps
BEFORE INSERT OR UPDATE ON uhppoted.uhppoted_updates
FOR EACH ROW
EXECUTE FUNCTION uhppoted.f_trg_uhppoted_updates_timestamps();

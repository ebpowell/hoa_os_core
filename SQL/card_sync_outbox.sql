-- =============================================================================
-- UHPPOTE Access Control System - Transactional Outbox Schema & Trigger DDL
-- =============================================================================
-- Description:
--   Implements the Transactional Outbox Pattern for PostgreSQL to support instant,
--   event-driven access card synchronization across physical door controllers.
--   When records in key_fobs are inserted, updated, or deleted, changes are queued
--   and an instant NOTIFY signal is emitted over the 'uhppote_card_sync' channel.
-- =============================================================================

-- 1. Create the Transactional Outbox Queue Table
CREATE TABLE IF NOT EXISTS uhppoted.card_sync_queue (
    queue_id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    controller_id    BIGINT NOT NULL,
    fob_id           BIGINT NOT NULL,
    action           VARCHAR(10) NOT NULL CHECK (action IN ('UPSERT', 'DELETE')),
    status           VARCHAR(20) NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'PROCESSING', 'FAILED', 'COMPLETED')),
    attempts         INT NOT NULL DEFAULT 0,
    last_error       TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT CLOCK_TIMESTAMP(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT CLOCK_TIMESTAMP(),
    CONSTRAINT uq_controller_fob_pending UNIQUE (controller_id, fob_id)
);

-- Partial index to optimize polling for unhandled or failed sync jobs
CREATE INDEX IF NOT EXISTS idx_card_sync_queue_status 
    ON uhppoted.card_sync_queue (status, created_at)
    WHERE status IN ('PENDING', 'FAILED');

-- 2. Trigger Function to Enqueue Changes & Emit Notification
CREATE OR REPLACE FUNCTION uhppoted.f_notify_card_change()
RETURNS TRIGGER AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        INSERT INTO uhppoted.card_sync_queue (controller_id, fob_id, action, status)
        SELECT DISTINCT d.controller, OLD.fob_id, 'DELETE', 'PENDING'
        FROM door_controller.door d
        WHERE d.controller IS NOT NULL
        ON CONFLICT (controller_id, fob_id) 
        DO UPDATE SET 
            action = EXCLUDED.action,
            status = 'PENDING',
            attempts = 0,
            updated_at = CLOCK_TIMESTAMP();

        PERFORM pg_notify(
            'uhppote_card_sync', 
            json_build_object('fob_id', OLD.fob_id, 'action', 'DELETE')::text
        );
    ELSIF TG_OP = 'UPDATE' THEN
        -- If fob_id changed, delete the old fob from controllers first
        IF OLD.fob_id IS DISTINCT FROM NEW.fob_id THEN
            INSERT INTO uhppoted.card_sync_queue (controller_id, fob_id, action, status)
            SELECT DISTINCT d.controller, OLD.fob_id, 'DELETE', 'PENDING'
            FROM door_controller.door d
            WHERE d.controller IS NOT NULL
            ON CONFLICT (controller_id, fob_id) 
            DO UPDATE SET 
                action = EXCLUDED.action,
                status = 'PENDING',
                attempts = 0,
                updated_at = CLOCK_TIMESTAMP();

            PERFORM pg_notify(
                'uhppote_card_sync', 
                json_build_object('fob_id', OLD.fob_id, 'action', 'DELETE')::text
            );
        END IF;

        -- Enqueue upsert for new fob
        INSERT INTO uhppoted.card_sync_queue (controller_id, fob_id, action, status)
        SELECT DISTINCT d.controller, NEW.fob_id, 'UPSERT', 'PENDING'
        FROM door_controller.door d
        WHERE d.controller IS NOT NULL
        ON CONFLICT (controller_id, fob_id) 
        DO UPDATE SET 
            action = EXCLUDED.action,
            status = 'PENDING',
            attempts = 0,
            updated_at = CLOCK_TIMESTAMP();

        PERFORM pg_notify(
            'uhppote_card_sync', 
            json_build_object('fob_id', NEW.fob_id, 'action', 'UPSERT')::text
        );
    ELSE -- INSERT
        INSERT INTO uhppoted.card_sync_queue (controller_id, fob_id, action, status)
        SELECT DISTINCT d.controller, NEW.fob_id, 'UPSERT', 'PENDING'
        FROM door_controller.door d
        WHERE d.controller IS NOT NULL
        ON CONFLICT (controller_id, fob_id) 
        DO UPDATE SET 
            action = EXCLUDED.action,
            status = 'PENDING',
            attempts = 0,
            updated_at = CLOCK_TIMESTAMP();

        PERFORM pg_notify(
            'uhppote_card_sync', 
            json_build_object('fob_id', NEW.fob_id, 'action', 'UPSERT')::text
        );
    END IF;

    RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql;

-- 3. Attach Triggers to Core Tables
DROP TRIGGER IF EXISTS trg_keyfobs_sync ON key_fobs.keyfobs;

CREATE TRIGGER trg_keyfobs_sync
    AFTER INSERT OR UPDATE OR DELETE ON key_fobs.keyfobs
    FOR EACH ROW EXECUTE FUNCTION uhppoted.f_notify_card_change();

-- Migration 13: Add fobids_validated to clubhouse_reservations and structured metadata to audit_logs
-- Supports atomic Private Event keyfob acknowledgement and refusal auditing.

ALTER TABLE key_fobs.clubhouse_reservations
    ADD COLUMN IF NOT EXISTS fobids_validated BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE key_fobs.audit_logs
    ADD COLUMN IF NOT EXISTS reservation_id INT,
    ADD COLUMN IF NOT EXISTS property_id INT,
    ADD COLUMN IF NOT EXISTS metadata JSONB;

CREATE INDEX IF NOT EXISTS idx_audit_logs_action
    ON key_fobs.audit_logs (action);

CREATE INDEX IF NOT EXISTS idx_audit_logs_reservation_id
    ON key_fobs.audit_logs (reservation_id)
    WHERE reservation_id IS NOT NULL;

-- =============================================================================
-- UHPPOTE Integration Schema, Tables, Views, and Helper Functions
-- =============================================================================
-- Idempotent initialization script for Docker (/docker-entrypoint-initdb.d/)
-- and deploy_triggers.py. Preserves existing data when re-applied.
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS uhppoted;

CREATE SEQUENCE IF NOT EXISTS uhppoted.newtable_rowid_seq
    INCREMENT BY 1
    MINVALUE 1
    MAXVALUE 2147483647
    START 1
    CACHE 1
    NO CYCLE;

-- Table storing per-event type FirstCard trigger flags
CREATE TABLE IF NOT EXISTS uhppoted.firstcard (
    identifier TEXT NOT NULL,
    controller_serial_no INT NOT NULL,
    door_1 BOOLEAN NOT NULL DEFAULT FALSE,
    door_2 BOOLEAN NOT NULL DEFAULT FALSE,
    door_3 BOOLEAN NOT NULL DEFAULT FALSE,
    door_4 BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (identifier, controller_serial_no)
);

-- Outbox table polled by watcher.py to synchronize door controllers
CREATE TABLE IF NOT EXISTS uhppoted.uhppoted_updates (
    rowid int4 DEFAULT nextval('uhppoted.newtable_rowid_seq'::regclass) NOT NULL,
    record_date date NOT NULL,
    table_change varchar NOT NULL,
    synched bool NOT NULL,
    controller_serial_no int NOT NULL,
    created_timestamp timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    pushed_timestamp timestamptz NULL,
    CONSTRAINT newtable_pk PRIMARY KEY (rowid)
);

-- Ensure metadata timestamp columns exist on pre-existing databases
ALTER TABLE uhppoted.uhppoted_updates
    ADD COLUMN IF NOT EXISTS created_timestamp timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP;
ALTER TABLE uhppoted.uhppoted_updates
    ADD COLUMN IF NOT EXISTS pushed_timestamp timestamptz NULL;

-- Used to generate an event-specific list of weekdays with 1st card permissions
CREATE OR REPLACE FUNCTION uhppoted.f_get_weekdays_json(p_date DATE)
RETURNS JSONB AS $$
DECLARE
    v_dow INT;
BEGIN
    -- EXTRACT(ISODOW FROM date): 1 = Monday, 2 = Tuesday, ..., 7 = Sunday
    v_dow := EXTRACT(ISODOW FROM p_date);
    RETURN jsonb_build_object(
        'monday', (v_dow = 1),
        'tuesday', (v_dow = 2),
        'wednesday', (v_dow = 3),
        'thursday', (v_dow = 4),
        'friday', (v_dow = 5),
        'saturday', (v_dow = 6),
        'sunday', (v_dow = 7)
    );
END;
$$ LANGUAGE plpgsql IMMUTABLE STRICT;

-- Function to extract view rows by controller_id as a JSONB array
CREATE OR REPLACE FUNCTION uhppoted.v_view_to_json_filtered(
    p_view_name regclass,
    p_filter_column text,
    p_filter_value anyelement
)
RETURNS jsonb
LANGUAGE plpgsql
AS $$
DECLARE
    v_result jsonb;
BEGIN
    EXECUTE format('
        SELECT COALESCE(
            jsonb_agg(to_jsonb(t) - %L),
            ''[]''::jsonb
        )
        FROM %s t
        WHERE t.%I = $1',
        p_filter_column,
        p_view_name,
        p_filter_column
    )
    INTO v_result
    USING p_filter_value;

    RETURN v_result;
END;
$$;

-- Static Time Profiles (positive Allow rules only; deterministic ordering)
CREATE OR REPLACE VIEW uhppoted.v_static_timeprofile AS
WITH times AS (
    SELECT DISTINCT
        gp.start_month,
        gp.end_month,
        gp.start_time,
        gp.end_time,
        gp.start_day_of_month,
        gp.end_day_of_month,
        gp.group_id,
        d.controller_serial_no
    FROM key_fobs.group_permissions gp
    INNER JOIN door_controller.door d
        ON d.door_id = gp.door_id
    WHERE gp.allow = TRUE
),
base_result AS (
    SELECT
        to_date(concat(t.start_day_of_month::text, '-', t.start_month::text, '-', date_part('year'::text, (now() AT TIME ZONE 'America/New_York'))::text), 'DD-MM-YYYY'::text) AS start_date,
        to_date(concat(t.end_day_of_month::text, '-', t.end_month::text, '-', date_part('year'::text, (now() AT TIME ZONE 'America/New_York'))::text), 'DD-MM-YYYY'::text) AS end_date,
        g.days AS weekdays,
        jsonb_build_object('start', t.start_time, 'end', t.end_time) AS segment_1,
        0 AS linked_profile_id,
        t.controller_serial_no AS controller_serial_no,
        t.start_time,
        t.end_time,
        g.group_id
    FROM times t
    INNER JOIN key_fobs.groups g
        ON t.group_id = g.group_id
)
SELECT
    row_number() OVER (
        PARTITION BY controller_serial_no
        ORDER BY start_date, start_time, end_date, end_time, group_id
    ) + 1 AS profile_id,
    group_id,
    start_date,
    end_date,
    weekdays,
    segment_1,
    jsonb_build_object('start', '00:00', 'end', '00:00') AS segment_2,
    jsonb_build_object('start', '00:00', 'end', '00:00') AS segment_3,
    linked_profile_id,
    controller_serial_no AS controller_id
FROM base_result
ORDER BY controller_serial_no, profile_id;

-- Event Time Profiles (HOA / Clubhouse rentals for today in America/New_York)
-- Consolidates up to 3 booked blocks per (property_id, door_id, reservation_date) into segment_1..segment_3
CREATE OR REPLACE VIEW uhppoted.v_event_timeprofile AS
WITH distinct_blocks AS (
    SELECT
        MIN(kk.reservation_id) AS reservation_id,
        kk.door_id,
        kk.reservation_date,
        kk.from_time AS start_time,
        kk.to_time AS end_time,
        kk.property_id
    FROM key_fobs.clubhouse_reservations kk
    WHERE kk.reservation_date = (NOW() AT TIME ZONE 'America/New_York')::DATE
      AND kk.payment_made = true
      AND kk.deposit_on_file = true
      AND kk.agreement_received = true
    GROUP BY kk.property_id, kk.door_id, kk.reservation_date, kk.from_time, kk.to_time
),
ranked_events AS (
    SELECT
        db.reservation_id,
        db.door_id,
        db.reservation_date,
        db.start_time,
        db.end_time,
        db.property_id,
        ROW_NUMBER() OVER (
            PARTITION BY db.property_id, db.door_id, db.reservation_date
            ORDER BY db.start_time ASC, db.end_time ASC, db.reservation_id ASC
        ) AS seg_no
    FROM distinct_blocks db
),
events AS (
    SELECT
        MIN(reservation_id) AS reservation_id,
        door_id,
        uhppoted.f_get_weekdays_json(reservation_date) AS weekdays,
        reservation_date,
        MIN(start_time) AS start_time,
        MAX(end_time) AS end_time,
        property_id,
        COALESCE(
            MAX(jsonb_build_object('start', start_time, 'end', end_time)::text) FILTER (WHERE seg_no = 1),
            '{"start":"00:00","end":"00:00"}'
        )::jsonb AS segment_1,
        COALESCE(
            MAX(jsonb_build_object('start', start_time, 'end', end_time)::text) FILTER (WHERE seg_no = 2),
            '{"start":"00:00","end":"00:00"}'
        )::jsonb AS segment_2,
        COALESCE(
            MAX(jsonb_build_object('start', start_time, 'end', end_time)::text) FILTER (WHERE seg_no = 3),
            '{"start":"00:00","end":"00:00"}'
        )::jsonb AS segment_3
    FROM ranked_events
    GROUP BY property_id, door_id, reservation_date
)
SELECT DISTINCT
    row_number() OVER (
        PARTITION BY dc.serial_number
        ORDER BY tp.start_time ASC, tp.end_time ASC, tp.reservation_id ASC
    ) + 100 AS profile_id,
    tp.reservation_date AS start_date,
    tp.reservation_date AS end_date,
    tp.weekdays,
    tp.segment_1,
    tp.segment_2,
    tp.segment_3,
    0 AS linked_profile_id,
    dc.ip_address,
    dc.serial_number AS controller_id,
    tp.property_id,
    tp.door_id,
    tp.start_time
FROM events tp
INNER JOIN door_controller.door d
    ON d.door_id = tp.door_id
INNER JOIN door_controller.controller dc
    ON dc.serial_number = d.controller_serial_no
ORDER BY dc.serial_number, profile_id;

-- Function to retrieve the static time profile ID for a card based on group_id, door_no, and controller
DROP FUNCTION IF EXISTS uhppoted.f_get_static_timeprofileid(int, int, int) CASCADE;
CREATE OR REPLACE FUNCTION uhppoted.f_get_static_timeprofileid(
    p_group_id int,
    p_door_no int,
    p_controller_serial_no bigint
)
RETURNS int
LANGUAGE sql
STABLE
AS $$
    SELECT COALESCE(
        (
            SELECT stp.profile_id
            FROM uhppoted.v_static_timeprofile stp
            INNER JOIN key_fobs.group_permissions gp
                ON gp.group_id = stp.group_id
               AND gp.allow = TRUE
            INNER JOIN door_controller.door d
                ON gp.door_id = d.door_id
               AND d.controller_serial_no = stp.controller_id
            WHERE gp.group_id = p_group_id
              AND d.controller_serial_no = p_controller_serial_no
              AND d.door_no = p_door_no
              AND stp.start_date = to_date(concat(gp.start_day_of_month::text, '-', gp.start_month::text, '-', date_part('year'::text, (now() AT TIME ZONE 'America/New_York'))::text), 'DD-MM-YYYY'::text)
              AND stp.end_date = to_date(concat(gp.end_day_of_month::text, '-', gp.end_month::text, '-', date_part('year'::text, (now() AT TIME ZONE 'America/New_York'))::text), 'DD-MM-YYYY'::text)
              AND (stp.segment_1 ->> 'start')::time = gp.start_time
              AND (stp.segment_1 ->> 'end')::time = gp.end_time
            ORDER BY stp.profile_id
            LIMIT 1
        ),
        0
    );
$$;

-- Function to retrieve the event time profile ID for a card based on property_id and event details
DROP FUNCTION IF EXISTS uhppoted.f_get_event_timeprofileid(int, date, time, int, int) CASCADE;
CREATE OR REPLACE FUNCTION uhppoted.f_get_event_timeprofileid(
    p_property_id int,
    p_start_date date,
    p_start_time time,
    p_door_no int,
    p_controller_serial_no bigint
)
RETURNS int
LANGUAGE sql
STABLE
AS $$
    SELECT COALESCE(
        (
            SELECT stp.profile_id
            FROM uhppoted.v_event_timeprofile stp
            INNER JOIN door_controller.door d
                ON stp.door_id = d.door_id
            WHERE stp.start_date = p_start_date
              AND stp.start_time = p_start_time
              AND d.controller_serial_no = p_controller_serial_no
              AND d.door_no = p_door_no
              AND stp.property_id = p_property_id
            LIMIT 1
        ),
        0
    );
$$;

DROP FUNCTION IF EXISTS uhppoted.f_get_event_type(date, time, int, int) CASCADE;
CREATE OR REPLACE FUNCTION uhppoted.f_get_event_type(
    p_start_date date,
    p_start_time time,
    p_door_no int,
    p_controller_serial_no bigint
)
RETURNS text
LANGUAGE sql
STABLE
AS $$
    SELECT chr.event_type
    FROM key_fobs.clubhouse_reservations chr
    INNER JOIN door_controller.door d
        ON chr.door_id = d.door_id
    WHERE chr.reservation_date = p_start_date
      AND chr.from_time = p_start_time
      AND d.door_no = p_door_no
      AND d.controller_serial_no = p_controller_serial_no;
$$;

-- FirstCard helper function
DROP FUNCTION IF EXISTS uhppoted.f_get_firstcard_perms(text, int) CASCADE;
CREATE OR REPLACE FUNCTION uhppoted.f_get_firstcard_perms(
    p_identifier text,
    p_controller_serial_no bigint
)
RETURNS jsonb
LANGUAGE sql
STABLE
AS $$
    SELECT
        jsonb_build_object(
            'door_1', f.door_1,
            'door_2', f.door_2,
            'door_3', f.door_3,
            'door_4', f.door_4
        ) firstcard
    FROM uhppoted.firstcard f
    WHERE f.identifier = p_identifier
      AND f.controller_serial_no = p_controller_serial_no;
$$;

-- Consolidated Card Permissions View
CREATE OR REPLACE VIEW uhppoted.v_card_consolidated AS
WITH ref_time AS (
    SELECT NOW() AT TIME ZONE 'America/New_York' AS now_ny
),
suspended_props AS (
    SELECT DISTINCT pgp.property_id
    FROM key_fobs.property_group_permissions pgp
    INNER JOIN key_fobs.groups g
        ON g.group_id = pgp.group_id
    WHERE g.group_id = 99
       OR LOWER(g.name) = 'suspended'
),
controllers AS (
    SELECT DISTINCT serial_number AS controller_id
    FROM door_controller.controller
    WHERE serial_number IS NOT NULL
),
static_base AS (
    SELECT
        kf.fob_id,
        p.property_id,
        c.controller_id,
        BOOL_OR(sp.property_id IS NOT NULL) AS is_suspended,
        MAX(CASE WHEN d.door_no = 1 AND gp.allow = TRUE AND g.group_id IS NOT NULL THEN pgp.group_id END) AS group_id_d1,
        MAX(CASE WHEN d.door_no = 2 AND gp.allow = TRUE AND g.group_id IS NOT NULL THEN pgp.group_id END) AS group_id_d2,
        MAX(CASE WHEN d.door_no = 3 AND gp.allow = TRUE AND g.group_id IS NOT NULL THEN pgp.group_id END) AS group_id_d3,
        MAX(CASE WHEN d.door_no = 4 AND gp.allow = TRUE AND g.group_id IS NOT NULL THEN pgp.group_id END) AS group_id_d4,
        BOOL_OR(d.door_no = 1 AND gp.allow = TRUE AND g.first_card_name IS NOT NULL AND d.first_swipe_times IS NOT NULL) AS static_firstcard_d1,
        BOOL_OR(d.door_no = 2 AND gp.allow = TRUE AND g.first_card_name IS NOT NULL AND d.first_swipe_times IS NOT NULL) AS static_firstcard_d2,
        BOOL_OR(d.door_no = 3 AND gp.allow = TRUE AND g.first_card_name IS NOT NULL AND d.first_swipe_times IS NOT NULL) AS static_firstcard_d3,
        BOOL_OR(d.door_no = 4 AND gp.allow = TRUE AND g.first_card_name IS NOT NULL AND d.first_swipe_times IS NOT NULL) AS static_firstcard_d4,
        COALESCE(
            MIN(
                CASE
                    WHEN (gp.start_month < gp.end_month) OR
                         (gp.start_month = gp.end_month AND gp.start_day_of_month <= gp.end_day_of_month) THEN
                        MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.start_month, 1) +
                        (LEAST(gp.start_day_of_month, DATE_PART('day', (DATE_TRUNC('month', MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.start_month, 1)) + INTERVAL '1 month - 1 day'))::INT) - 1) * INTERVAL '1 day'
                    WHEN DATE_PART('month', r.now_ny)::INT <= gp.end_month THEN
                        MAKE_DATE(DATE_PART('year', r.now_ny)::INT - 1, gp.start_month, 1) +
                        (LEAST(gp.start_day_of_month, DATE_PART('day', (DATE_TRUNC('month', MAKE_DATE(DATE_PART('year', r.now_ny)::INT - 1, gp.start_month, 1)) + INTERVAL '1 month - 1 day'))::INT) - 1) * INTERVAL '1 day'
                    ELSE
                        MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.start_month, 1) +
                        (LEAST(gp.start_day_of_month, DATE_PART('day', (DATE_TRUNC('month', MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.start_month, 1)) + INTERVAL '1 month - 1 day'))::INT) - 1) * INTERVAL '1 day'
                END
            ) FILTER (WHERE d.door_id IS NOT NULL AND gp.allow = TRUE),
            MIN(
                CASE
                    WHEN (gp.start_month < gp.end_month) OR
                         (gp.start_month = gp.end_month AND gp.start_day_of_month <= gp.end_day_of_month) THEN
                        MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.start_month, 1) +
                        (LEAST(gp.start_day_of_month, DATE_PART('day', (DATE_TRUNC('month', MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.start_month, 1)) + INTERVAL '1 month - 1 day'))::INT) - 1) * INTERVAL '1 day'
                    WHEN DATE_PART('month', r.now_ny)::INT <= gp.end_month THEN
                        MAKE_DATE(DATE_PART('year', r.now_ny)::INT - 1, gp.start_month, 1) +
                        (LEAST(gp.start_day_of_month, DATE_PART('day', (DATE_TRUNC('month', MAKE_DATE(DATE_PART('year', r.now_ny)::INT - 1, gp.start_month, 1)) + INTERVAL '1 month - 1 day'))::INT) - 1) * INTERVAL '1 day'
                    ELSE
                        MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.start_month, 1) +
                        (LEAST(gp.start_day_of_month, DATE_PART('day', (DATE_TRUNC('month', MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.start_month, 1)) + INTERVAL '1 month - 1 day'))::INT) - 1) * INTERVAL '1 day'
                END
            ) FILTER (WHERE d.door_id IS NOT NULL),
            MAKE_DATE(DATE_PART('year', r.now_ny)::INT, 1, 1)::timestamp
        )::DATE AS static_start_date,
        COALESCE(
            MAX(
                CASE
                    WHEN (gp.start_month < gp.end_month) OR
                         (gp.start_month = gp.end_month AND gp.start_day_of_month <= gp.end_day_of_month) THEN
                        MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.end_month, 1) +
                        (LEAST(gp.end_day_of_month, DATE_PART('day', (DATE_TRUNC('month', MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.end_month, 1)) + INTERVAL '1 month - 1 day'))::INT) - 1) * INTERVAL '1 day'
                    WHEN DATE_PART('month', r.now_ny)::INT <= gp.end_month THEN
                        MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.end_month, 1) +
                        (LEAST(gp.end_day_of_month, DATE_PART('day', (DATE_TRUNC('month', MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.end_month, 1)) + INTERVAL '1 month - 1 day'))::INT) - 1) * INTERVAL '1 day'
                    ELSE
                        MAKE_DATE(DATE_PART('year', r.now_ny)::INT + 1, gp.end_month, 1) +
                        (LEAST(gp.end_day_of_month, DATE_PART('day', (DATE_TRUNC('month', MAKE_DATE(DATE_PART('year', r.now_ny)::INT + 1, gp.end_month, 1)) + INTERVAL '1 month - 1 day'))::INT) - 1) * INTERVAL '1 day'
                END
            ) FILTER (WHERE d.door_id IS NOT NULL AND gp.allow = TRUE),
            MAX(
                CASE
                    WHEN (gp.start_month < gp.end_month) OR
                         (gp.start_month = gp.end_month AND gp.start_day_of_month <= gp.end_day_of_month) THEN
                        MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.end_month, 1) +
                        (LEAST(gp.end_day_of_month, DATE_PART('day', (DATE_TRUNC('month', MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.end_month, 1)) + INTERVAL '1 month - 1 day'))::INT) - 1) * INTERVAL '1 day'
                    WHEN DATE_PART('month', r.now_ny)::INT <= gp.end_month THEN
                        MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.end_month, 1) +
                        (LEAST(gp.end_day_of_month, DATE_PART('day', (DATE_TRUNC('month', MAKE_DATE(DATE_PART('year', r.now_ny)::INT, gp.end_month, 1)) + INTERVAL '1 month - 1 day'))::INT) - 1) * INTERVAL '1 day'
                    ELSE
                        MAKE_DATE(DATE_PART('year', r.now_ny)::INT + 1, gp.end_month, 1) +
                        (LEAST(gp.end_day_of_month, DATE_PART('day', (DATE_TRUNC('month', MAKE_DATE(DATE_PART('year', r.now_ny)::INT + 1, gp.end_month, 1)) + INTERVAL '1 month - 1 day'))::INT) - 1) * INTERVAL '1 day'
                END
            ) FILTER (WHERE d.door_id IS NOT NULL),
            MAKE_DATE(DATE_PART('year', r.now_ny)::INT, 12, 31)::timestamp
        )::DATE AS static_end_date
    FROM key_fobs.keyfobs kf
    INNER JOIN key_fobs.properties p
        ON kf.property_id = p.property_id
    CROSS JOIN controllers c
    LEFT JOIN key_fobs.property_group_permissions pgp
        ON p.property_id = pgp.property_id
    LEFT JOIN key_fobs.group_permissions gp
        ON gp.group_id = pgp.group_id
    LEFT JOIN key_fobs.groups g
        ON g.group_id = gp.group_id
    LEFT JOIN suspended_props sp
        ON sp.property_id = p.property_id
    LEFT JOIN door_controller.door d
        ON d.door_id = gp.door_id
       AND d.controller_serial_no = c.controller_id
    CROSS JOIN ref_time r
    GROUP BY kf.fob_id, p.property_id, c.controller_id, r.now_ny
),
active_reservations AS (
    SELECT
        kf.fob_id,
        chr.property_id,
        d.controller_serial_no AS controller_id,
        chr.reservation_date,
        MIN(chr.from_time) AS from_time,
        MAX(CASE WHEN d.door_no = 1 THEN chr.event_type END) AS event_type_d1,
        MAX(CASE WHEN d.door_no = 2 THEN chr.event_type END) AS event_type_d2,
        MAX(CASE WHEN d.door_no = 3 THEN chr.event_type END) AS event_type_d3,
        MAX(CASE WHEN d.door_no = 4 THEN chr.event_type END) AS event_type_d4
    FROM key_fobs.clubhouse_reservations chr
    INNER JOIN key_fobs.keyfobs kf
        ON kf.property_id = chr.property_id
    INNER JOIN door_controller.door d
        ON d.door_id = chr.door_id
    CROSS JOIN ref_time r
    WHERE chr.reservation_date = r.now_ny::DATE
      AND chr.payment_made = TRUE
      AND chr.deposit_on_file = TRUE
      AND chr.agreement_received = TRUE
    GROUP BY kf.fob_id, chr.property_id, d.controller_serial_no, chr.reservation_date
)
SELECT
    COALESCE(sb.fob_id, ar.fob_id) AS card_number,
    LEAST(
        COALESCE(sb.static_start_date, ar.reservation_date),
        COALESCE(ar.reservation_date, sb.static_start_date)
    ) AS start_date,
    GREATEST(
        COALESCE(sb.static_end_date, ar.reservation_date),
        COALESCE(ar.reservation_date, sb.static_end_date)
    ) AS end_date,
    JSONB_BUILD_OBJECT(
        'door1', CASE
                     WHEN COALESCE(sb.is_suspended, FALSE) THEN 0
                     WHEN sb.group_id_d1 IS NOT NULL AND uhppoted.f_get_static_timeprofileid(sb.group_id_d1, 1, COALESCE(sb.controller_id, ar.controller_id)) = 1 THEN 1
                     WHEN ar.reservation_date IS NOT NULL AND COALESCE(uhppoted.f_get_event_timeprofileid(COALESCE(sb.property_id, ar.property_id), ar.reservation_date, ar.from_time, 1, COALESCE(sb.controller_id, ar.controller_id)), 0) >= 2
                          THEN uhppoted.f_get_event_timeprofileid(COALESCE(sb.property_id, ar.property_id), ar.reservation_date, ar.from_time, 1, COALESCE(sb.controller_id, ar.controller_id))
                     ELSE COALESCE(uhppoted.f_get_static_timeprofileid(sb.group_id_d1, 1, COALESCE(sb.controller_id, ar.controller_id)), 0)
                 END,
        'door2', CASE
                     WHEN COALESCE(sb.is_suspended, FALSE) THEN 0
                     WHEN sb.group_id_d2 IS NOT NULL AND uhppoted.f_get_static_timeprofileid(sb.group_id_d2, 2, COALESCE(sb.controller_id, ar.controller_id)) = 1 THEN 1
                     WHEN ar.reservation_date IS NOT NULL AND COALESCE(uhppoted.f_get_event_timeprofileid(COALESCE(sb.property_id, ar.property_id), ar.reservation_date, ar.from_time, 2, COALESCE(sb.controller_id, ar.controller_id)), 0) >= 2
                          THEN uhppoted.f_get_event_timeprofileid(COALESCE(sb.property_id, ar.property_id), ar.reservation_date, ar.from_time, 2, COALESCE(sb.controller_id, ar.controller_id))
                     ELSE COALESCE(uhppoted.f_get_static_timeprofileid(sb.group_id_d2, 2, COALESCE(sb.controller_id, ar.controller_id)), 0)
                 END,
        'door3', CASE
                     WHEN COALESCE(sb.is_suspended, FALSE) THEN 0
                     WHEN sb.group_id_d3 IS NOT NULL AND uhppoted.f_get_static_timeprofileid(sb.group_id_d3, 3, COALESCE(sb.controller_id, ar.controller_id)) = 1 THEN 1
                     WHEN ar.reservation_date IS NOT NULL AND COALESCE(uhppoted.f_get_event_timeprofileid(COALESCE(sb.property_id, ar.property_id), ar.reservation_date, ar.from_time, 3, COALESCE(sb.controller_id, ar.controller_id)), 0) >= 2
                          THEN uhppoted.f_get_event_timeprofileid(COALESCE(sb.property_id, ar.property_id), ar.reservation_date, ar.from_time, 3, COALESCE(sb.controller_id, ar.controller_id))
                     ELSE COALESCE(uhppoted.f_get_static_timeprofileid(sb.group_id_d3, 3, COALESCE(sb.controller_id, ar.controller_id)), 0)
                 END,
        'door4', CASE
                     WHEN COALESCE(sb.is_suspended, FALSE) THEN 0
                     WHEN sb.group_id_d4 IS NOT NULL AND uhppoted.f_get_static_timeprofileid(sb.group_id_d4, 4, COALESCE(sb.controller_id, ar.controller_id)) = 1 THEN 1
                     WHEN ar.reservation_date IS NOT NULL AND COALESCE(uhppoted.f_get_event_timeprofileid(COALESCE(sb.property_id, ar.property_id), ar.reservation_date, ar.from_time, 4, COALESCE(sb.controller_id, ar.controller_id)), 0) >= 2
                          THEN uhppoted.f_get_event_timeprofileid(COALESCE(sb.property_id, ar.property_id), ar.reservation_date, ar.from_time, 4, COALESCE(sb.controller_id, ar.controller_id))
                     ELSE COALESCE(uhppoted.f_get_static_timeprofileid(sb.group_id_d4, 4, COALESCE(sb.controller_id, ar.controller_id)), 0)
                 END
    ) AS doors,
    0 AS pin,
    JSONB_BUILD_OBJECT(
        '1', CASE
                 WHEN COALESCE(sb.is_suspended, FALSE) THEN FALSE
                 WHEN ar.event_type_d1 IS NOT NULL THEN COALESCE((uhppoted.f_get_firstcard_perms(ar.event_type_d1, COALESCE(sb.controller_id, ar.controller_id)) ->> 'door_1')::BOOLEAN, TRUE)
                 WHEN COALESCE(sb.static_firstcard_d1, FALSE) THEN TRUE
                 ELSE FALSE
             END,
        '2', CASE
                 WHEN COALESCE(sb.is_suspended, FALSE) THEN FALSE
                 WHEN ar.event_type_d2 IS NOT NULL THEN COALESCE((uhppoted.f_get_firstcard_perms(ar.event_type_d2, COALESCE(sb.controller_id, ar.controller_id)) ->> 'door_2')::BOOLEAN, TRUE)
                 WHEN COALESCE(sb.static_firstcard_d2, FALSE) THEN TRUE
                 ELSE FALSE
             END,
        '3', CASE
                 WHEN COALESCE(sb.is_suspended, FALSE) THEN FALSE
                 WHEN ar.event_type_d3 IS NOT NULL THEN COALESCE((uhppoted.f_get_firstcard_perms(ar.event_type_d3, COALESCE(sb.controller_id, ar.controller_id)) ->> 'door_3')::BOOLEAN, TRUE)
                 WHEN COALESCE(sb.static_firstcard_d3, FALSE) THEN TRUE
                 ELSE FALSE
             END,
        '4', CASE
                 WHEN COALESCE(sb.is_suspended, FALSE) THEN FALSE
                 WHEN ar.event_type_d4 IS NOT NULL THEN COALESCE((uhppoted.f_get_firstcard_perms(ar.event_type_d4, COALESCE(sb.controller_id, ar.controller_id)) ->> 'door_4')::BOOLEAN, TRUE)
                 WHEN COALESCE(sb.static_firstcard_d4, FALSE) THEN TRUE
                 ELSE FALSE
             END
    ) AS firstcard,
    COALESCE(sb.controller_id, ar.controller_id) AS controller_id
FROM static_base sb
FULL OUTER JOIN active_reservations ar
    ON ar.fob_id = sb.fob_id
   AND ar.property_id = sb.property_id
   AND ar.controller_id = sb.controller_id;

-- Door-level FirstCard schedule view (clears stale schedules on days with no active reservation)
CREATE OR REPLACE VIEW uhppoted.v_door_firstcard AS
WITH active_events AS (
    SELECT
        d.controller_serial_no AS controller_id,
        d.door_no AS door_id,
        MIN(chr.from_time) AS start_time,
        MAX(chr.to_time) AS end_time,
        1 AS active_mode,
        3 AS inactive_mode,
        uhppoted.f_get_weekdays_json(chr.reservation_date) AS weekdays
    FROM key_fobs.clubhouse_reservations chr
    INNER JOIN door_controller.door d
        ON d.door_id = chr.door_id
    CROSS JOIN (SELECT NOW() AT TIME ZONE 'America/New_York' AS now_ny) r
    WHERE chr.reservation_date = r.now_ny::DATE
      AND chr.payment_made = TRUE
      AND chr.deposit_on_file = TRUE
      AND chr.agreement_received = TRUE
    GROUP BY d.controller_serial_no, d.door_no, chr.reservation_date
),
disabled_defaults AS (
    SELECT DISTINCT
        d.controller_serial_no AS controller_id,
        d.door_no AS door_id,
        TIME '00:00:00' AS start_time,
        TIME '00:00:00' AS end_time,
        3 AS active_mode,
        3 AS inactive_mode,
        jsonb_build_object(
            'monday', FALSE,
            'tuesday', FALSE,
            'wednesday', FALSE,
            'thursday', FALSE,
            'friday', FALSE,
            'saturday', FALSE,
            'sunday', FALSE
        ) AS weekdays
    FROM door_controller.door d
    WHERE d.first_swipe_times IS NOT NULL
      AND d.controller_serial_no IS NOT NULL
      AND NOT EXISTS (
          SELECT 1
          FROM active_events ae
          WHERE ae.controller_id = d.controller_serial_no
            AND ae.door_id = d.door_no
      )
)
SELECT
    controller_id,
    door_id,
    TO_CHAR(start_time, 'HH24:MI') AS start_time,
    TO_CHAR(end_time, 'HH24:MI') AS end_time,
    active_mode,
    inactive_mode,
    weekdays
FROM (
    SELECT * FROM active_events
    UNION ALL
    SELECT * FROM disabled_defaults
) combined;

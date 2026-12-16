-- Weekdays function
CREATE SCHEMA IF NOT EXISTS uhppoted;

-- uhppoted.newtable_rowid_seq definition

-- DROP SEQUENCE uhppoted.newtable_rowid_seq;

CREATE SEQUENCE uhppoted.newtable_rowid_seq
	INCREMENT BY 1
	MINVALUE 1
	MAXVALUE 2147483647
	START 1
	CACHE 1
	NO CYCLE;

-- Table storing per-event type FirstCard trigger flags 
drop table if exists uhppoted.firstcard;
CREATE TABLE IF NOT EXISTS uhppoted.firstcard ( 
	identifier TEXT NOT NULL, 
	controller_serial_no INT NOT NULL, 
	door_1 BOOLEAN NOT NULL DEFAULT FALSE, 
	door_2 BOOLEAN NOT NULL DEFAULT FALSE, 
	door_3 BOOLEAN NOT NULL DEFAULT FALSE, 
	door_4 BOOLEAN NOT NULL DEFAULT FALSE, 
	PRIMARY KEY (identifier, controller_serial_no) );

drop table if exists uhppoted.uhppoted_updates;
CREATE TABLE uhppoted.uhppoted_updates (
	rowid int4 DEFAULT nextval('uhppoted.newtable_rowid_seq'::regclass) NOT NULL,
	record_date date NOT NULL,
	table_change varchar NOT NULL,
	synched bool NOT NULL,
	controller_serial_no int NOT NULL,
	created_timestamp timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
	pushed_timestamp timestamptz NULL,
	CONSTRAINT newtable_pk PRIMARY KEY (rowid)
);

-- Used to generate a event specific list of weekdays with 1st card permissions
drop function if exists uhppoted.f_get_weekdays_json(DATE);
CREATE OR REPLACE FUNCTION uhppoted.f_get_weekdays_json(p_date DATE)
RETURNS JSONB AS $$ 
DECLARE 
	v_dow INT;
BEGIN -- EXTRACT(ISODOW FROM date): 1 = Monday, 2 = Tuesday, ..., 7 = Sunday 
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


-- Database updates 
-- Use to inform daily su=ync which values need to be propogated to system
-- DEPRECATED: Replaced by uhppoted.uhppoted_updates polling in watcher.py; not called by Python code.
drop view if exists uhppoted.v_synch_changes;
create or replace view uhppoted.v_synch_changes as 
select uu.table_change from uhppoted.uhppoted_updates uu
where uu.record_date =current_date and uu.synched = false;


/* Function to extract values bu controller_id as json objects */
drop function if exists uhppoted.v_view_to_json_filtered(
    regclass,
    text,
    anyelement
);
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
    -- %s treats p_view_name safely via regclass
    -- %I safely quotes the column identifier to prevent SQL injection
    -- $1 receives p_filter_value parameterized
    -- ' - %L' removes the filter field key from each generated JSON object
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


-- Function to retreive the timeprofile for a card based on group_id, door_no, and controller
drop function if exists uhppoted.f_get_static_timeprofileid(int, int, int) CASCADE;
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


-- Function to retreive the timeprofile for a card based on property_id, event details and door_id
drop function if exists uhppoted.f_get_event_timeprofileid(
	int,
    date,
    time,
    int, 
    int
) CASCADE; 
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


drop function if exists uhppoted.f_get_event_type(
    date,
    time,
    int,
    int
) cascade; 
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
			inner join door_controller.door d
			on chr.door_id = d.door_id
			where chr.reservation_date = p_start_date
			and chr.from_time = p_start_time
			and d.door_no = p_door_no
			and d.controller_serial_no = p_controller_serial_no
$$;

--FirstCard Helper function
drop function if exists uhppoted.f_get_firstcard_perms(
	text,
	int
) cascade; 
DROP FUNCTION IF EXISTS uhppoted.f_get_firstcard_perms(text, int) CASCADE;
CREATE OR REPLACE FUNCTION uhppoted.f_get_firstcard_perms(
	p_identifier text,
	p_controller_serial_no bigint
)
RETURNS jsonb
LANGUAGE sql
STABLE
AS $$
	select 
		jsonb_build_object('door_1', f.door_1,
							'door_2', f.door_2,
							'door_3', f.door_3,
							'door_4', f.door_4) firstcard
		from uhppoted.firstcard f 
		where f.identifier = p_identifier
		and f.controller_serial_no = p_controller_serial_no;
$$;


-- TimeProfile

--Static

drop view uhppoted.v_static_timeprofile;
create or replace view uhppoted.v_static_timeprofile as
with times as
(
	select distinct  
		gp.start_month, 
		gp.end_month, 
		gp.start_time, 
		gp.end_time, 
		gp.start_day_of_month,
		gp.end_day_of_month, 
		gp.group_id, 
		d.controller_serial_no
	from key_fobs.group_permissions gp
	inner join door_controller.door d 
		on d.door_id = gp.door_id
	where gp.allow = TRUE
),
base_result as (
	select 
		to_date(concat(t.start_day_of_month::text, '-', t.start_month::text, '-', date_part('year'::text, (now() AT TIME ZONE 'America/New_York'))::text), 'DD-MM-YYYY'::text) AS start_date,
		to_date(concat(t.end_day_of_month::text, '-', t.end_month::text, '-', date_part('year'::text, (now() AT TIME ZONE 'America/New_York'))::text), 'DD-MM-YYYY'::text) AS end_date,
		g.days weekdays,
		jsonb_build_object('start', t.start_time, 'end', t.end_time) segment_1,
        0 as linked_profile_id,
        t.controller_serial_no AS controller_serial_no,
		t.start_time,
		t.end_time,
		g.group_id
	from times t 
	inner join key_fobs.groups g 
		on t.group_id = g.group_id
)
select 
	row_number() over (
        partition by controller_serial_no
		order by start_date, start_time, end_date, end_time, group_id
	) +1 as profile_id,
	group_id,
	start_date,
	end_date,
	weekdays,
	segment_1,
    jsonb_build_object('start', '00:00', 'end', '00:00') AS segment_2,
    jsonb_build_object('start', '00:00', 'end', '00:00') AS segment_3,
    linked_profile_id,
    controller_serial_no as controller_id
from base_result
    order by controller_serial_no, profile_id;



/* Events - HOA / Clubhouse rental, added daily */

drop view uhppoted.v_event_timeprofile;
create or replace view uhppoted.v_event_timeprofile as
with distinct_blocks as
(
	select
		min(kk.reservation_id) as reservation_id,
		kk.door_id,
		kk.reservation_date,
		kk.from_time as start_time,
		kk.to_time as end_time,
		kk.property_id
	from key_fobs.clubhouse_reservations kk
	where kk.reservation_date = (NOW() AT TIME ZONE 'America/New_York')::DATE
	  and kk.payment_made = true 
	  and kk.deposit_on_file = true 
	  and kk.agreement_received = true
	group by kk.property_id, kk.door_id, kk.reservation_date, kk.from_time, kk.to_time
),
ranked_events as
(
	select 
		db.reservation_id,
		db.door_id,
		db.reservation_date,
		db.start_time,
		db.end_time,
		db.property_id,
		row_number() over (
			partition by db.property_id, db.door_id, db.reservation_date
			order by db.start_time asc, db.end_time asc, db.reservation_id asc
		) as seg_no
	from distinct_blocks db
),
events as
(
	select
		min(reservation_id) as reservation_id,
		door_id,
		uhppoted.f_get_weekdays_json(reservation_date) as weekdays,
		reservation_date,
		min(start_time) as start_time,
		max(end_time) as end_time,
		property_id,
		coalesce(
			max(jsonb_build_object('start', start_time, 'end', end_time)::text) filter (where seg_no = 1),
			'{"start":"00:00","end":"00:00"}'
		)::jsonb as segment_1,
		coalesce(
			max(jsonb_build_object('start', start_time, 'end', end_time)::text) filter (where seg_no = 2),
			'{"start":"00:00","end":"00:00"}'
		)::jsonb as segment_2,
		coalesce(
			max(jsonb_build_object('start', start_time, 'end', end_time)::text) filter (where seg_no = 3),
			'{"start":"00:00","end":"00:00"}'
		)::jsonb as segment_3
	from ranked_events
	group by property_id, door_id, reservation_date
)
select 
	distinct
	row_number() over (
		partition by dc.serial_number
		order by tp.start_time asc, tp.end_time asc, tp.reservation_id asc
	)+100 as profile_id,
	tp.reservation_date as start_date, 
	tp.reservation_date as end_date, 
	tp.weekdays,
	tp.segment_1,
    tp.segment_2,
    tp.segment_3,
    0 as linked_profile_id,
	dc.ip_address,
	dc.serial_number as controller_id,
	tp.property_id, 
	tp.door_id,
	tp.start_time
from events tp
inner join door_controller.door d 
	on d.door_id = tp.door_id
inner join door_controller.controller dc
	on dc.serial_number = d.controller_serial_no
order by dc.serial_number, profile_id;



/*
 *Fields:
    id              (int)             Time profile ID.
    start_date      (datetime.date)   Date from which the time profile is active.
    end_date        (datetime.date)   Date after which the time profile is no longer active.
    weekdays        (int)             Days of the week on which the time profile is active.
    segments        (int)             Time slots during the day during which the time profile is active.
    linked_profile  (int)             Linked profile used to extend the active days/time segments (0 for none).

    Weekdays:
       monday       (bool)      True if profile is active on Mondays.
       tuesday      (bool)      True if profile is active on Tuesdays.
       wednesday    (bool)      True if profile is active on Wednesdays.
       thursday     (bool)      True if profile is active on Thursdays.
       friday       (bool)      True if profile is active on Fridays.
       saturday     (bool)      True if profile is active on Saturdays.
       sunday       (bool)      True if profile is active on Sundays.

    TimeSegment:
       start        (datetime.time)   Time after which profile is active on any given day.
       end          (datetime.time)   Time after which profile is no longer active on any given day.
 */

/*
 * {
 * "profile_id": 2, 
 * "start_date": "2026-01-01", 
 * "end_date": "2026-12-31", 
 * "weekdays": { "monday": true, 
 * 				"tuesday": true, 
 * 				"wednesday": true, 
 * 				"thursday": true, 
 * 				"friday": true, 
 * 				"saturday": false, 
 * 				"sunday": false }, 
 * "segment_1": {"start": "08:00", "end": "12:00"}, 
 * "segment_2": {"start": "13:00", "end": "17:00"}, 
 * "segment_3": {"start": "00:00", "end": "00:00"}, 
 * "linked_profile_id": 0 
 * }
 */


-- Card
drop view if exists uhppoted.v_card_consolidated cascade;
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
    -- Extract individual door booleans from f_get_firstcard_perms jsonb output (default TRUE for active reservation doors & FirstCard-privileged static groups so FirstCard windows don't deadlock with reason=10)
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



/*
Fields:
      card         (uint32)  Card number.
      start_date   (date)    Date from which card is valid.
      end_date     (date)    Date after which card is no longer valid.
      permissions  (dict)    Maps doors [1..4] to permissions [0..255], where:
                             - 0 is no access
                             - 1 is unrestricted 24/7  access
                             - 2..255 is the time profile ID used to restrict access
      pin          (uint32)  Keypad PIN code (0 if none).
      firstcard    (dict)    First-card privileges for doors 1..4 (e.g. {1:True, 2:False, 3:False, 4:True})


*/ 

/*
{
"card_number": 10001,
"start_date": "2026-11-03",
"end_date": "2026-11-03",
"doors": {"door1": 2, 
			"door2": 0, 
			"door3": 0, 
			"door4": 0 }, 
"pin": 0, 
"firstcard": { 	"1": true, 
				"2": false, 
				"3": false, 
				"4": false } 
}
*/

-- FirstCard - Use for Social Events (HOA sponsored)


-- First-card permissions


-- Card-level FirstCard permissions view
-- DEPRECATED: Not referenced by Python application components. Replaced by uhppoted.v_door_firstcard.
drop view if exists uhppoted.v_firstcard cascade;
CREATE OR REPLACE VIEW uhppoted.v_firstcard AS 
	SELECT controller_serial_no as controller_id, 
		identifier, 
		door_1, 
		door_2, 
		door_3, 
		door_4 
	FROM uhppoted.firstcard;

drop view if exists uhppoted.v_door_firstcard cascade;
CREATE OR REPLACE VIEW uhppoted.v_door_firstcard AS 
WITH active_events AS 
( 
	SELECT d.controller_serial_no AS controller_id, 
		d.door_no AS door_id, 
		MIN(chr.from_time) AS start_time, 
		MAX(chr.to_time) AS end_time, 
		1 AS active_mode, -- 1: NORMALLY_OPEN (holds door open after first valid swipe) 
		3 AS inactive_mode, -- 3: CONTROLLED (reverts to standard access control after schedule ends) 
		uhppoted.f_get_weekdays_json(chr.reservation_date) AS weekdays
	FROM key_fobs.clubhouse_reservations chr 
	INNER JOIN door_controller.door d ON d.door_id = chr.door_id 
	CROSS JOIN ( SELECT NOW() AT TIME ZONE 'America/New_York' AS now_ny ) r 
	WHERE chr.reservation_date = r.now_ny::DATE AND chr.payment_made = TRUE 
	AND chr.deposit_on_file = TRUE AND chr.agreement_received = TRUE 
	GROUP BY d.controller_serial_no, d.door_no, chr.reservation_date
),
disabled_defaults AS
(
	SELECT DISTINCT d.controller_serial_no AS controller_id,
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
		  SELECT 1 FROM active_events ae
		  WHERE ae.controller_id = d.controller_serial_no
		    AND ae.door_id = d.door_no
	  )
)
SELECT controller_id, 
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


/*

 *  * set_firstcard(controller, door, firstcard)

controller  uint32|tuple  controller serial number or (id, address, protocol) tuple
door        uint8         door ID [1..4]
firstcard   FirstCard     FirstCard dataclass instance initialised with the first-card configuration for the door.

@dataclass(frozen=True)
class FirstCard:
    start_time:    datetime.time    # time of day (HHmm) from which first-card mode can be activated.
    end_time:      datetime.time    # time of day (HHmm) after which first-card mode is deactivated.
    active_mode:   DoorMode         # door control mode after activation (NORMALLY_OPEN, NORMALLY_CLOSED, CONTROLLED)
    inactive_mode: DoorMode         # door control mode when first-card mode is deactivated (NORMALLY_OPEN, NORMALLY_CLOSED, CONTROLLED, FIRST_CARD_ONLY)
    weekdays:      Weekdays         # days on which first-card mode can be activated.


Returns True if the first-card configuration was accepted - the first-card mode will only take effect after a subsequent
refresh_tasklist command.

Raises an Exception if the call failed for any reason.
 */


/*
{ 
"door_id": 1, 
"start_time": "11:00", 
"end_time": "16:00", 
"active_mode": 1, 
"inactive_mode": 3, 
"weekdays": { 
			"monday": false, 
			"tuesday": true, 
			"wednesday": false, 
			"thursday": false, 
			"friday": false, 
			"saturday": false, 
			"sunday": false 
		} 
}
*/




-- Task


/*add_task(controller, task)

controller  uint32|tuple  controller serial number or (id, address, protocol) tuple
start_date  datetime.date Task 'valid from' date.
end_date    datetime.date Task 'valid until' date.
monday      bool          Task enabled on Monday.
tuesday     bool          Task enabled on Tuesday.
wednesday   bool          Task enabled on Wednesday.
thursday    bool          Task enabled on Thursday.
friday      bool          Task enabled on Friday.
saturday    bool          Task enabled on Saturday.
sunday      bool          Task enabled on Sunday.
start_time  time          Task 'run at' time (HHmm).
door        uint8         Door [1..4] to which task is assigned.
task_type   uint8         Task type
                             0:  door controlled
                             1:  door unlocked
                             2:  door locked
                             3:  disable time profile
                             4:  enable time profile
                             5:  card, no password
                             6:  card, IN password
                             7:  card, password
                             8:  enable 'more cards'
                             9:  disable 'more cards'
                             10: trigger once
                             11: disable pushbutton
                             12: enable pushbutton
more_cards  uint8         Number of cards for the 'more cards' task.
timeout     float       Optional operation timeout (in seconds). Defaults to 2.5s.

Returns an AddTaskResponse dataclass instance.

Raises an Exception if the call failed for any reason.

*/
/************************ Debugging *********************/


select uhppoted.f_get_static_timeprofileid(8, 1, 1);
select uhppoted.f_get_static_timeprofileid(8, 2, 1);
select uhppoted.f_get_static_timeprofileid(8, 3, 1);
select uhppoted.f_get_static_timeprofileid(8, 4, 1);


select uhppoted.f_get_event_timeprofileid(110, current_date, '7:00', 1, 1);
select uhppoted.f_get_event_timeprofileid(110, current_date, '7:00', 2, 1);
select uhppoted.f_get_event_timeprofileid(110, current_date, '7:00', 3, 1);
select uhppoted.f_get_event_timeprofileid(110, current_date, '7:00', 4, 1);

select uhppoted.f_get_firstcard_perms(uhppoted.f_get_event_type(current_date,
    							'07:00',
    							1,
    							1), 1);

SELECT uhppoted.v_view_to_json_filtered(
    'uhppoted.v_card_consolidated'::regclass,
    'controller_id'::text,
    1
);

SELECT uhppoted.v_view_to_json_filtered(
    'uhppoted.v_static_timeprofile'::regclass,
    'controller'::text,
    1
);

SELECT uhppoted.v_view_to_json_filtered(
    'uhppoted.v_event_timeprofile'::regclass,
    'controller_id'::text,
    2
);

SELECT uhppoted.v_view_to_json_filtered(
    'uhppoted.v_door_firstcard'::regclass,
    'controller_id'::text,
    1
);


SELECT DISTINCT table_change FROM uhppoted.uhppoted_updates WHERE controller_id = 1 and synched = false


select uhppoted.v_view_to_json_filtered('uhppoted.v_card_consolidated'::regclass,'controller_id',2);

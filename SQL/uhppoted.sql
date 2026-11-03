-- Weekdays function
-- Used to generate a event specific list of weekdays with 1st card permissions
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
create or replace view uhppoted.v_synch_changes as 
select uu.table_change  from uhppoted.uhppoted_updates uu cardcardcard
where uu.record_date =current_date and uu.synched = false;

/* Function to extract values bu controller_id as json objects */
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


-- Function to retreive the timeprofile for a card based on group_id and door_id

CREATE OR REPLACE FUNCTION uhppoted.f_get_static_timeprofileid(
    p_group_id int, 
    p_door_no int, 
    p_controller int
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
            INNER JOIN door_controller.door d 
                ON gp.door_id = d.door_id
            WHERE gp.group_id = p_group_id 
              AND d.controller = p_controller
              AND d.door_no = p_door_no
            LIMIT 1
        ),
        0
    );
$$;


-- Function to retreive the timeprofile for a card based on property_id, event details and door_id
CREATE OR REPLACE FUNCTION uhppoted.f_get_event_timeprofileid(
	p_property_id int,
    p_start_date date,
    p_start_time time,
    p_door_no int, 
    p_controller int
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
              AND d.controller = p_controller
              AND d.door_no = p_door_no
			  AND stp.property_id = p_property_id
            LIMIT 1
        ),
        0
    );
$$;

CREATE OR REPLACE FUNCTION uhppoted.f_get_event_type(
    p_start_date date,
    p_start_time time,
    p_door_no int,
    p_controller int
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
			and d.controller = p_controller
$$;

--FirstCard Helper function

CREATE OR REPLACE FUNCTION uhppoted.f_get_firstcard_perms(
	p_identifier text,
	p_controller_id int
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
		and f.controller_id = p_controller_id;
$$;


-- TimeProfile

--Static

/*
with times as
(
	select distinct  
	start_month, 
	end_month, 
	start_time, 
	end_time, 
	gp.start_day_of_month,
	gp.end_day_of_month, 
	group_id, 
	d.controller
	from key_fobs.group_permissions gp
	inner join door_controller.door d 
	on d.door_id = gp.door_id
)
select 
ROW_NUMBER() OVER (ORDER BY controller ASC) AS row_id, 
to_date(concat(t.start_day_of_month::text, '-', t.start_month::text, '-', date_part('year'::text, (now() AT TIME ZONE 'America/New_York'))::text), 'DD-MM-YYYY'::text) AS start_date,
to_date(concat(t.end_day_of_month::text, '-', t.end_month::text, '-', date_part('year'::text, (now() AT TIME ZONE 'America/New_York'))::text), 'DD-MM-YYYY'::text) AS end_date,
g.days weekdays,
jsonb_build_object('start', t.start_time, 'end', t.end_time) segment_1,
'0' as linkled_profile_id,
controller
from times t inner join 
key_fobs.groups g on
t.group_id = g.group_id;
*/

drop view uhppoted.v_static_timeprofile;
create or replace view uhppoted.v_static_timeprofile as
with times as
(
	select distinct  
		start_month, 
		end_month, 
		start_time, 
		end_time, 
		gp.start_day_of_month,
		gp.end_day_of_month, 
		group_id, 
		d.controller
	from key_fobs.group_permissions gp
	inner join door_controller.door d 
		on d.door_id = gp.door_id
),
base_result as (
	select 
		to_date(concat(t.start_day_of_month::text, '-', t.start_month::text, '-', date_part('year'::text, (now() AT TIME ZONE 'America/New_York'))::text), 'DD-MM-YYYY'::text) AS start_date,
		to_date(concat(t.end_day_of_month::text, '-', t.end_month::text, '-', date_part('year'::text, (now() AT TIME ZONE 'America/New_York'))::text), 'DD-MM-YYYY'::text) AS end_date,
		g.days weekdays,
		jsonb_build_object('start', t.start_time, 'end', t.end_time) segment_1,
		'0' as linkled_profile_id,
		t.controller,
		t.start_time,
		t.end_time,
		g.group_id
	from times t 
	inner join key_fobs.groups g 
		on t.group_id = g.group_id
)
select 
	row_number() over (
		partition by controller 
		order by start_date, start_time, end_date, end_time
	) +1 as profile_id,
	group_id,
	start_date,
	end_date,
	weekdays,
	segment_1,
	linkled_profile_id,
	controller
from base_result
order by controller, profile_id;



/* Events - HOA / Clubhouse rental, added daily */
--create or replace view uhppoted.v_event_timeprofile as
/*with timeprofile_ids as 
(
	with events as 
	(
		select ROW_NUMBER() OVER (ORDER BY reservation_id ASC) AS row_id,
		reservation_id,
		door_id,
		uhppoted.f_get_weekdays_json(reservation_date) weekdays,
		reservation_date,
		from_time start_time,
		to_time end_time
		from key_fobs.clubhouse_reservations
		where reservation_date = current_date 
		and payment_made = true and deposit_on_file = true and agreement_received = true
	)
	select reservation_id, 
	row_id,
	door_id,
	weekdays,
	reservation_date,
	start_time,
	end_time
	from events
)
select 
row_id,
reservation_date tart_date, 
reservation_date end_date, 
weekdays,
jsonb_build_object('start', tp.start_time, 'end', tp.end_time) segment_1,
'0' as linked_profile_id,
dc.ip_address
from timeprofile_ids tp
inner join door_controller.door d 
on d.door_id = tp.door_id
inner join door_controller.controller dc
on dc.controller_id = d.controller;
*/

drop view uhppoted.v_event_timeprofile;
create or replace view uhppoted.v_event_timeprofile as
with events as 
(
	select 
		reservation_id,
		door_id,
		uhppoted.f_get_weekdays_json(reservation_date) as weekdays,
		reservation_date,
		from_time as start_time,
		to_time as end_time,
		kk.property_id
	from key_fobs.clubhouse_reservations kk
	where reservation_date = current_date 
	  and payment_made = true 
	  and deposit_on_file = true 
	  and agreement_received = true
)
select 
	distinct
	row_number() over (
		partition by dc.controller_id 
		order by tp.start_time asc, tp.end_time asc, tp.reservation_id asc
	)+100 as profile_id,
	tp.reservation_date as start_date, 
	tp.reservation_date as end_date, 
	tp.weekdays,
	jsonb_build_object('start', tp.start_time, 'end', tp.end_time) as segment_1,
	'0' as linked_profile_id,
	dc.ip_address,
	dc.controller_id,
	property_id, 
	tp.door_id,
	tp.start_time
from events tp
inner join door_controller.door d 
	on d.door_id = tp.door_id
inner join door_controller.controller dc
	on dc.controller_id = d.controller
order by dc.controller_id, profile_id;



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



-- Basic Access - no wintegrates with generating the event accecss as well
/********************** Deprecated - merged with event in Consolidated **************************************
drop veiw uhppoted.v_int_static_card;
create or replace view uhppoted.v_int_static_card as
with permissions as
( 
	select 
		gp.door_id,
		gp.group_id,
		make_date(
			date_part('year', now() at time zone 'America/New_York')::int,
			gp.start_month,
			gp.start_day_of_month
		) as start_date,
		make_date(
			date_part('year', now() at time zone 'America/New_York')::int,
			gp.end_month,
			gp.end_day_of_month
		) as end_date,
		d.controller
	from key_fobs.group_permissions gp
	inner join door_controller.door d
		on d.door_id = gp.door_id
)
select 
	kf.fob_id,
	gp.start_date,
	gp.end_date,
	jsonb_build_object(
		'door1', coalesce(uhppoted.f_get_static_timeprofileid(gp.group_id, 1, gp.controller), 0),
		'door2', coalesce(uhppoted.f_get_static_timeprofileid(gp.group_id, 2, gp.controller), 0),
		'door3', coalesce(uhppoted.f_get_static_timeprofileid(gp.group_id, 3, gp.controller), 0),
		'door4', coalesce(uhppoted.f_get_static_timeprofileid(gp.group_id, 4, gp.controller), 0)
	) as doors,
	'0' as pin,
	Null as firstcard,
	gp.controller as controller_id
from key_fobs.keyfobs kf
inner join key_fobs.properties p
	on kf.property_id = p.property_id
inner join key_fobs.property_group_permissions pgp
	on p.property_id = pgp.property_id
inner join key_fobs.groups g
	on g.group_id = pgp.group_id
inner join permissions gp
	on g.group_id = gp.group_id;

*/

/*
-- Event Cards
*/
/********************* Deprecated - now integrated with static in the Consolidated view ******
drop view uhppoted.v_int_event_card;
create or replace view uhppoted.v_int_event_card as
with permissions as
( 
	select 
	 chr.property_id,
	 kf.fob_id, 
	 reservation_date start_date,
	 reservation_date end_date,
	 from_time start_time,
	 door_no,
	 controller,
	 event_type,
	 max(pgp.group_id) group_id
	 from key_fobs.clubhouse_reservations chr
	 inner join door_controller.door d
	 on d.door_id = chr.door_id
	 inner join key_fobs.properties p
	 on p.property_id = chr.property_id
	 inner join key_fobs.property_group_permissions pgp
	 on pgp.property_id = chr.property_id
	 inner join key_fobs.keyfobs kf 
	 on kf.property_id = chr.property_id
	 where reservation_date > current_date - 1
	 group by chr.property_id, fob_id, reservation_date, from_time, door_no, event_type, d.controller
)
select 
	fob_id,
	start_date,
	end_date,
	jsonb_build_object(
		'door1', coalesce(nullif(uhppoted.f_get_static_timeprofileid(p.group_id, 1, p.controller), 0),
			nullif(uhppoted.f_get_event_timeprofileid(property_id, start_date, start_time, 1, p.controller), 0), 0),
		'door2', coalesce(nullif(uhppoted.f_get_static_timeprofileid(p.group_id, 2, p.controller), 0),
			nullif(uhppoted.f_get_event_timeprofileid(property_id, start_date, start_time, 2, p.controller), 0), 0),
		'door3', coalesce(nullif(uhppoted.f_get_static_timeprofileid(p.group_id, 3, p.controller), 0),
			nullif(uhppoted.f_get_event_timeprofileid(property_id, start_date, start_time, 3, p.controller), 0), 0),
		'door4', coalesce(nullif(uhppoted.f_get_static_timeprofileid(p.group_id, 4, p.controller), 0),
			nullif(uhppoted.f_get_event_timeprofileid(property_id, start_date, start_time, 4, p.controller), 0), 0)
	) as doors,
	'0' as pin,
	uhppoted.f_get_firstcard_perms(uhppoted.f_get_event_type(start_date,
    							start_time,
    							door_no,
    							controller), controller) as firstcard,
	controller controller_id
from permissions p;

*/



CREATE OR REPLACE VIEW uhppoted.v_card_consolidated AS
WITH ref_time AS (
    SELECT NOW() AT TIME ZONE 'America/New_York' AS now_ny
),
static_base AS (
    SELECT 
        kf.fob_id,
        p.property_id,
        d.controller AS controller_id,
        MAX(pgp.group_id) AS group_id,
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
        )::DATE AS static_start_date,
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
        )::DATE AS static_end_date
    FROM key_fobs.keyfobs kf
    INNER JOIN key_fobs.properties p 
        ON kf.property_id = p.property_id
    INNER JOIN key_fobs.property_group_permissions pgp 
        ON p.property_id = pgp.property_id
    INNER JOIN key_fobs.group_permissions gp 
        ON gp.group_id = pgp.group_id
    INNER JOIN door_controller.door d 
        ON d.door_id = gp.door_id
    CROSS JOIN ref_time r
    GROUP BY kf.fob_id, p.property_id, d.controller
),
active_reservations AS (
    SELECT 
        chr.property_id,
        d.controller AS controller_id,
        chr.reservation_date,
        chr.from_time,
        MAX(CASE WHEN d.door_no = 1 THEN chr.event_type END) AS event_type_d1,
        MAX(CASE WHEN d.door_no = 2 THEN chr.event_type END) AS event_type_d2,
        MAX(CASE WHEN d.door_no = 3 THEN chr.event_type END) AS event_type_d3,
        MAX(CASE WHEN d.door_no = 4 THEN chr.event_type END) AS event_type_d4
    FROM key_fobs.clubhouse_reservations chr
    INNER JOIN door_controller.door d 
        ON d.door_id = chr.door_id
    CROSS JOIN ref_time r
    WHERE chr.reservation_date = r.now_ny::DATE
      AND chr.payment_made = TRUE 
      AND chr.deposit_on_file = TRUE 
      AND chr.agreement_received = TRUE
    GROUP BY chr.property_id, d.controller, chr.reservation_date, chr.from_time
)
SELECT 
    sb.fob_id,
    LEAST(sb.static_start_date, COALESCE(ar.reservation_date, sb.static_start_date)) AS start_date,
    GREATEST(sb.static_end_date, COALESCE(ar.reservation_date, sb.static_end_date)) AS end_date,
    JSONB_BUILD_OBJECT(
        'door1', CASE 
                     WHEN uhppoted.f_get_static_timeprofileid(sb.group_id, 1, sb.controller_id) = 1 THEN 1
                     WHEN ar.reservation_date IS NOT NULL AND COALESCE(uhppoted.f_get_event_timeprofileid(sb.property_id, ar.reservation_date, ar.from_time, 1, sb.controller_id), 0) >= 2 
                          THEN uhppoted.f_get_event_timeprofileid(sb.property_id, ar.reservation_date, ar.from_time, 1, sb.controller_id)
                     ELSE COALESCE(uhppoted.f_get_static_timeprofileid(sb.group_id, 1, sb.controller_id), 0)
                 END,
        'door2', CASE 
                     WHEN uhppoted.f_get_static_timeprofileid(sb.group_id, 2, sb.controller_id) = 1 THEN 1
                     WHEN ar.reservation_date IS NOT NULL AND COALESCE(uhppoted.f_get_event_timeprofileid(sb.property_id, ar.reservation_date, ar.from_time, 2, sb.controller_id), 0) >= 2 
                          THEN uhppoted.f_get_event_timeprofileid(sb.property_id, ar.reservation_date, ar.from_time, 2, sb.controller_id)
                     ELSE COALESCE(uhppoted.f_get_static_timeprofileid(sb.group_id, 2, sb.controller_id), 0)
                 END,
        'door3', CASE 
                     WHEN uhppoted.f_get_static_timeprofileid(sb.group_id, 3, sb.controller_id) = 1 THEN 1
                     WHEN ar.reservation_date IS NOT NULL AND COALESCE(uhppoted.f_get_event_timeprofileid(sb.property_id, ar.reservation_date, ar.from_time, 3, sb.controller_id), 0) >= 2 
                          THEN uhppoted.f_get_event_timeprofileid(sb.property_id, ar.reservation_date, ar.from_time, 3, sb.controller_id)
                     ELSE COALESCE(uhppoted.f_get_static_timeprofileid(sb.group_id, 3, sb.controller_id), 0)
                 END,
        'door4', CASE 
                     WHEN uhppoted.f_get_static_timeprofileid(sb.group_id, 4, sb.controller_id) = 1 THEN 1
                     WHEN ar.reservation_date IS NOT NULL AND COALESCE(uhppoted.f_get_event_timeprofileid(sb.property_id, ar.reservation_date, ar.from_time, 4, sb.controller_id), 0) >= 2 
                          THEN uhppoted.f_get_event_timeprofileid(sb.property_id, ar.reservation_date, ar.from_time, 4, sb.controller_id)
                     ELSE COALESCE(uhppoted.f_get_static_timeprofileid(sb.group_id, 4, sb.controller_id), 0)
                 END
    ) AS doors,
    0 AS pin,
    -- Extract individual door booleans from f_get_firstcard_perms jsonb output
    JSONB_BUILD_OBJECT(
        '1', COALESCE((uhppoted.f_get_firstcard_perms(ar.event_type_d1, sb.controller_id) ->> 'door_1')::BOOLEAN, FALSE),
        '2', COALESCE((uhppoted.f_get_firstcard_perms(ar.event_type_d2, sb.controller_id) ->> 'door_2')::BOOLEAN, FALSE),
        '3', COALESCE((uhppoted.f_get_firstcard_perms(ar.event_type_d3, sb.controller_id) ->> 'door_3')::BOOLEAN, FALSE),
        '4', COALESCE((uhppoted.f_get_firstcard_perms(ar.event_type_d4, sb.controller_id) ->> 'door_4')::BOOLEAN, FALSE)
    ) AS firstcard,
    sb.controller_id
FROM static_base sb
LEFT JOIN active_reservations ar 
    ON ar.property_id = sb.property_id 
   AND ar.controller_id = sb.controller_id;




/* **** DEPRECATED

-- Event Access - overload the card record with the clubhouse access
-- Allows the base profile to remain in effect, but add EVENT profile to the impacted door
create or replace view uhppoted.v_int_event_card as
select 
fob_id,
date('1/1/2019') start_date,
date('12/31/2040') end_date,
???? doors,
'0' pin,
g.firstcard
from key_fobs.keyfobs kf
inner join key_fobs.properties p
on kf.property_id = p.property_id
inner join key_fobs.groups g
on g.property_id = p.property_id
inner join key_fobs.group_permissions gp
g.group_id = gp.group_id;
*/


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

-- Social Committee / BoD for HOA Events / 

-- Door Level
-- create or replace view uhppoted.v_firstcard as
select start_time, 
end_time,
"NORMALLY_OPEN" active_mode,
"CONTROLLER" inactive_mode,


where g.firstcard = true;

-- Card Level - We need to replace the card record for the duration of the event. 




/*
 * set_firstcard(controller, door, firstcard)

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
create or replace view uhppoted.v_task as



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


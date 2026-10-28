-- TimeProfile
create or replace view uhppoted.v_static_timeprofile as
with times as
(
select distinct  start_month, end_month, start_time, end_time from key_fobs.group_permissions gp
)
select ROW_NUMBER() OVER (ORDER BY start_time ASC) AS id, 
start_month, 
end_month, 
start_time, 
end_time
from times; 

/* Events - HOA / Clubhouse rental, added daily */
create or replace view uhppoted.v_event_timeprofile as
with events as
(
select ROW_NUMBER() OVER (ORDER BY start_time ASC) AS id,
reservation_date start_date,
reservation_date end_date,
start_time,
end_time
from key_fobs.clubhouse_reservations
where reservation_date = today();
)
select id+100 id, 
start_date, 
end_date, 
start_time, 
end_time
from events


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

-- Card

-- Basic Access
create or replace view uhppoted.v_int_card as
select 
fob_id,
date('1/1/2019') start_date,
date('12/31/2040') endt_date,
1234 pin,
'{1:False, 2:False, 3:False, 4:False'

from key_fobs.keyfobs kf

-- Event Access - overload the card record with the clubhouse access
create or replace view uhppoted.v_int_card as
select 
fob_id,
date('1/1/2019') start_date,
date('12/31/2040') endt_date,
1234 pin,
'{1:False, 2:False, 3:False, 4:False'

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
-- Task
create or replace view uhppoted.v_task as






-- FirstCard
-- Social Committee / BoD for HOA Events

create or replace view uhppoted.v_firstcard as



/* Work space
 * 
*/

with times as
(
select distinct  start_month, end_month, start_time, end_time from key_fobs.group_permissions gp
)
select ROW_NUMBER() OVER (ORDER BY start_time ASC) AS rowid, start_month, end_month, start_time, end_time
from times;



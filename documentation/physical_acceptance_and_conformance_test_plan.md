# HOA_OS Physical Acceptance & Conformance Test Plan

This framework verifies that a deployed **HOA_OS** stack (Web App, PostgreSQL + Triggers, Google Calendar integration, `hoa-os-edge`, and UHPPOTE door controllers) behaves conformantly in real-world physical scenarios.

---

## 1. 4-Layer Conformance Verification Model

Every test case in this plan is only marked **PASS** when all four layers agree:

```mermaid
flowchart LR
    L1["Layer 1: Web UI & GCal<br/>(Action + Calendar State)"] --> L2["Layer 2: PostgreSQL<br/>(Tables, Views, Outbox, Audit)"]
    L2 --> L3["Layer 3: Edge & Controller<br/>(Watcher Logs + Live Readback)"]
    L3 --> L4["Layer 4: Physical Door<br/>(Fob Swipe, Latch, UDP Event)"]
```

| Layer | What to Verify | Tools / Sources |
| :--- | :--- | :--- |
| **1. Application** | UI state, flash feedback, Google Calendar event created/updated/deleted | Web UI (`:5000`), Google Calendar |
| **2. Database** | `clubhouse_reservations`, `uhppoted_updates` (`synched`, `created_timestamp`, `pushed_timestamp`), `v_event_timeprofile`, `v_door_firstcard`, `v_card_consolidated`, `audit_logs`, `t_keyswipes` | `psql` / DBeaver |
| **3. Edge & Controller** | `hoa-os-edge` logs (Tier 1 & Tier 2 sync, no errors/warnings), live controller state readback | `docker logs hoa-os-edge`, `query_time_profiles.py`, `query_controller_cards.py` |
| **4. Physical Hardware** | Actual fob tap at reader, audible/visual reader feedback, physical latch unlock/hold/lock | Physical test fobs at doors |

---

## 2. Physical Hardware & Test Kit Prerequisites

### Deployed Controller & Door Matrix
| Controller Serial | IP Address | Door # | `door_id` | Location |
| :--- | :--- | :---: | :---: | :--- |
| `423170127` | `192.168.1.6` | 1 | 3 | WW Clubhouse |
| `423170127` | `192.168.1.6` | 2 | 4 | WW Mens Restroom |
| `423170127` | `192.168.1.6` | 3 | 5 | WW Womens Restroom |
| `423170127` | `192.168.1.6` | 4 | 6 | WW Front Pool |
| `223196806` | `192.168.1.5` | 1 | 1 | WHA Back Pool |
| `223196806` | `192.168.1.5` | 2 | 2 | WHA Tennis Court |

### Physical Fobs Required
- **Fob R (Resident Test Fob):** Assigned to a standard resident property with **no** 24/7 clubhouse access.
- **Fob M (Manager / Board Fob):** Assigned to a Board/Admin/Manager group or configured in `DOUBLE_SWIPE_MANAGER_CARDS`.
- **Fob U (Unauthorized / Unassigned Fob):** Valid physical RFID fob **not** granted access to WW Clubhouse.

> [!TIP]
> For faster physical test cycles, temporarily set `WATCHER_POLL_INTERVAL=60` on `hoa-os-edge`, then restore it to `600` (or `3600`) after conformance sign-off.

---

## 3. Test Suites

### Suite A: Pre-Flight & Infrastructure Conformance
Run before any physical door tests.

| ID | Check | How to Verify | Expected Result |
| :--- | :--- | :--- | :--- |
| **A1** | All UHPPOTE triggers installed & enabled | Run Query Q1 below | `trg_keyfobs_uhppoted_updates`, `trg_group_permissions_uhppoted_updates`, `trg_clubhouse_reservations_uhppoted_updates`, `trg_property_group_permissions_uhppoted_updates`, `trg_uhppoted_updates_timestamps` all return `tgenabled = 'O'`. |
| **A2** | Metadata timestamp columns present | Run Query Q2 below | `uhppoted.uhppoted_updates` has `created_timestamp` (`timestamptz`) and `pushed_timestamp` (`timestamptz`). |
| **A3** | Zero `idle in transaction` watcher sessions | Run Query Q3 below after 2 poll cycles | 0 rows in `state = 'idle in transaction'` for the edge DB user. |
| **A4** | Controller clocks synchronized | Run `python -m HOA_OS_Application.sync_controller_time` | Both controllers (`423170127`, `223196806`) within ±2 seconds of wall clock. |
| **A5** | Edge services healthy | `docker logs --tail 30 hoa-os-edge` | Edge Unlock API (`:5001`), SwipeListener (`:60001`), and Watcher loop all running with 0 errors. |

---

### Suite B: Same-Day Reservation Lifecycle (Create → Approve → Swipe → Expire)
Tests the end-to-end reservation workflow when options are enabled **after** creation.

| ID | Scenario & Physical Action | Expected Verification Across All 4 Layers |
| :--- | :--- | :--- |
| **B1** | **Create incomplete reservation:** In Web UI, create a Private Event for **today** (starting ~15 min from now, 1-hour window) for **Fob R's** property on WW Clubhouse (`door_id=3`). Leave *Deposit on File*, *Paid*, and *Agreement* **OFF**. | • **L1:** Reservation listed in UI; **no** GCal event created.<br>• **L2:** `uhppoted_updates` receives `event_time_profile`, `door_firstcard`, `card` with `created_timestamp` set. `v_event_timeprofile` returns **0 rows**.<br>• **L3:** Watcher marks rows `synched = TRUE` and sets `pushed_timestamp`.<br>• **L4:** Tap **Fob R** at WW Clubhouse → **Forbid** (door stays locked). |
| **B2** | **Enable Deposit, Paid, and Agreement:** Toggle all three flags **ON** in Web UI (or upload signed PDF + confirm payment). Wait one watcher cycle. | • **L1:** GCal event appears with correct date/time/title.<br>• **L2:** New rows in `uhppoted_updates` for `event_time_profile`, `door_firstcard`, and `card` (`created_timestamp` populated); `v_event_timeprofile` shows `profile_id = 101+` for `controller_id = 423170127`; `v_card_consolidated` maps **Fob R** `door1` to that `profile_id`.<br>• **L3:** `hoa-os-edge` logs sync in order **`event_time_profile` → `door_firstcard` → `card`**; all marked `synched = TRUE` with `pushed_timestamp >= created_timestamp`. Live controller readback (`query_time_profiles.py` & `query_controller_cards.py`) confirms profile & card.<br>• **L4:** Tap **Fob R** at WW Clubhouse **during** the window → **Allow** (latch unlocks; if FirstCard enabled for event type, door holds open). |
| **B3** | **Out-of-window enforcement:** Tap **Fob R** at WW Clubhouse **5 minutes before** `from_time` and **5 minutes after** `to_time`. | • **L4:** Both swipes return **Forbid**; door remains locked.<br>• **L2:** `t_keyswipes` logs both `Forbid` events with Eastern Time timestamps. |

---

### Suite C: Next-Day Rollover & Timezone Conformance *(Nov 28 Regression)*
Directly tests the failure mode that caused the Nov 28 lockout.

| ID | Scenario & Physical Action | Expected Verification Across All 4 Layers |
| :--- | :--- | :--- |
| **C1** | **Advance approval (Day 0):** Create and approve (*Deposit*, *Paid*, *Agreement* = `TRUE`) a reservation for **tomorrow** (Day 1) for **Fob R's** property. Wait one watcher cycle on Day 0. | • **L1:** GCal event created for Day 1.<br>• **L2/L3:** Tier 1 runs on Day 0, finds 0 payloads for Day 0, marks Day 0 rows `synched = TRUE` with `pushed_timestamp`.<br>• **L2:** Query Q3 confirms **no** `idle in transaction` session remains open. |
| **C2** | **Overnight rollover (Day 1 after 00:00 ET):** Inspect logs and DB after the first watcher cycle past midnight ET on Day 1 (before event start). | • **L3:** `hoa-os-edge` logs: `Controller 423170127 has upcoming Tier 2 events for current date; syncing event_time_profile, door_firstcard, and card`.<br>• **L2:** New `uhppoted_updates` row with `record_date = Day 1`, `table_change = 'event_time_profile'`, `synched = TRUE`, and `pushed_timestamp` populated.<br>• **L3:** Live controller readback shows profile `101+` and **Fob R** mapped to it. |
| **C3** | **Day 1 physical entry:** Tap **Fob R** at WW Clubhouse at event start time on Day 1. | • **L4:** **Allow** (latch unlocks cleanly on first tap). |
| **C4** | **UTC rollover boundary (after 7:00 PM / 8:00 PM ET):** With an active reservation on the current ET date after UTC midnight (`00:00 UTC`), query `v_event_timeprofile`, `v_door_firstcard`, and `v_card_consolidated`. | • **L2:** All three views return the **same** `America/New_York` date and still include the evening event until `23:59:59 ET`. |

---

### Suite D: Card Provisioning, Group Changes & Revocation

| ID | Scenario & Physical Action | Expected Verification Across All 4 Layers |
| :--- | :--- | :--- |
| **D1** | **Add new fob:** Assign a new physical fob to a property with Front Pool access via Web UI. Wait one watcher cycle. | • **L2:** `trg_keyfobs_uhppoted_updates` inserts `'card'` (`synched = FALSE`, `created_timestamp` set).<br>• **L3:** Watcher syncs `'card'` and sets `synched = TRUE`, `pushed_timestamp`.<br>• **L4:** Physical tap at WW Front Pool → **Allow**. |
| **D2** | **Modify property group permissions:** Change a property's group membership in Web UI. Wait one watcher cycle. | • **L2:** `trg_property_group_permissions_uhppoted_updates` inserts `'card'`.<br>• **L3:** Watcher syncs `'card'` and verifies live controller state.<br>• **L4:** Physical tap reflects the updated door access. |
| **D3** | **Revoke/delete fob:** Remove the test fob in Web UI. Wait one watcher cycle. | • **L2/L3:** `'card'` queued and synced to controller.<br>• **L4:** Physical tap at WW Front Pool → **Forbid**. |

---

### Suite E: Remote Unlock, Double-Swipe Lock & Early Close *(Bonus Issue #4 Regression)*

| ID | Scenario & Physical Action | Expected Verification Across All 4 Layers |
| :--- | :--- | :--- |
| **E1** | **Remote Door Unlock:** Trigger remote unlock for WW Clubhouse from Web UI. | • **L4:** Physical door unlocks momentarily.<br>• **L2:** `key_fobs.audit_logs` records `Remote Door Unlock` with operator username. |
| **E2** | **Authorized Double-Swipe Lock:** While WW Clubhouse is unlocked (NORMALLY_OPEN / FirstCard active), tap **Fob R** (or **Fob M**) twice within 1–4 seconds. | • **L3:** `hoa-os-edge` logs `[DOUBLE-SWIPE] Detected double swipe...` → `Door 1 on Controller 423170127 successfully reset to CONTROLLED mode (mode 3)` with **zero** `tuple index out of range` warnings.<br>• **L4:** Door relocks into controlled mode.<br>• **L2:** `audit_logs` records `Double Swipe Door Lock`. |
| **E3** | **Unauthorized Double-Swipe Rejection:** While WW Clubhouse is open, tap **Fob U** twice within 1–4 seconds. | • **L3:** `hoa-os-edge` logs `Card <Fob U> is not authorized to lock door 1.` with **no** DB warning and **no** `set_door_control` call.<br>• **L4:** Door state is **unchanged**. |
| **E4** | **Manager Single-Swipe Early Close:** While WW Clubhouse is open, tap **Fob M** once. | • **L3:** `hoa-os-edge` logs `[EARLY-CLOSE] Manager card ...` → door reset to `CONTROLLED`.<br>• **L4:** Door relocks immediately.<br>• **L2:** `audit_logs` records `Manager Early Close Lock`. |

---

### Suite F: Real-Time Swipe Logging & Timezone Accuracy

| ID | Scenario & Physical Action | Expected Verification Across All 4 Layers |
| :--- | :--- | :--- |
| **F1** | Tap a fob at **Controller `423170127`** (WW Clubhouse) and **Controller `223196806`** (WHA Tennis Court). Note wall-clock ET time. | • **L3:** `[SWIPE]` lines appear immediately in `hoa-os-edge` logs.<br>• **L2/L1:** `door_controller.t_keyswipes` and Web UI Key Swipes page show both events with timestamps within ±5 seconds of actual Eastern Time. |

---

### Suite G: Fault Tolerance & Recovery

| ID | Scenario & Physical Action | Expected Verification Across All 4 Layers |
| :--- | :--- | :--- |
| **G1** | **Controller offline during update:** Temporarily disconnect network/power to a test controller (or block UDP 60000), modify a reservation, wait 1 cycle, then restore connectivity and wait 1 cycle. | • **During outage (L2/L3):** Watcher logs sync error; `uhppoted_updates` row **remains** `synched = FALSE` and `pushed_timestamp IS NULL`.<br>• **After recovery (L2/L3/L4):** Next cycle succeeds, marks `synched = TRUE` with `pushed_timestamp`, and physical swipe succeeds. |
| **G2** | **Edge container restart:** Run `docker restart hoa-os-edge`, then tap a fob and trigger a reservation edit. | • **L3/L4:** Swipe listener and watcher recover automatically; no `idle in transaction` sessions; next sync succeeds. |

---

## 4. SQL Conformance Verification Queries

### Q1 — Verify All Triggers Are Installed & Enabled (`'O'`)
```sql
SELECT tgrelid::regclass AS table_name, tgname, tgenabled
FROM pg_trigger
WHERE tgname LIKE '%uhppoted%' AND NOT tgisinternal
ORDER BY 1, 2;
```

### Q2 — Verify `uhppoted_updates` Columns & Recent Sync Latencies
```sql
SELECT rowid, record_date, table_change, controller_serial_no,
       synched, created_timestamp, pushed_timestamp,
       (pushed_timestamp - created_timestamp) AS sync_latency
FROM uhppoted.uhppoted_updates
ORDER BY rowid DESC
LIMIT 20;
```

### Q3 — Verify Zero `idle in transaction` Sessions
```sql
SELECT pid, usename, application_name, state, xact_start, query_start, left(query, 80) AS query
FROM pg_stat_activity
WHERE datname = current_database()
  AND state = 'idle in transaction';
```

### Q4 — Inspect Today's Active Event Views (Eastern Time)
```sql
SELECT * FROM uhppoted.v_event_timeprofile;
SELECT * FROM uhppoted.v_door_firstcard;
SELECT card_number, start_date, end_date, doors, firstcard, controller_id
FROM uhppoted.v_card_consolidated
WHERE card_number IN (<FOB_R>);
```

### Q5 — Verify Audit Trail & Swipe Logs
```sql
SELECT * FROM key_fobs.audit_logs ORDER BY 1 DESC LIMIT 15;
SELECT * FROM door_controller.t_keyswipes ORDER BY 1 DESC LIMIT 15;
```

---

## 5. Conformance Sign-Off Scorecard

| Suite | Test IDs | Pass / Fail | Tester | Date (ET) | Notes / Evidence (rowid / log timestamp) |
| :--- | :--- | :---: | :--- | :--- | :--- |
| **A. Pre-Flight** | A1–A5 | [ ] | | | |
| **B. Same-Day Reservation** | B1–B3 | [ ] | | | |
| **C. Overnight Rollover** | C1–C4 | [ ] | | | |
| **D. Card & Group Sync** | D1–D3 | [ ] | | | |
| **E. Door Lock & Double-Swipe** | E1–E4 | [ ] | | | |
| **F. Swipe Telemetry & TZ** | F1 | [ ] | | | |
| **G. Fault Recovery** | G1–G2 | [ ] | | | |

# HOA_OS Physical Conformance Test Execution Checklist

Use this checklist alongside [physical_acceptance_and_conformance_test_plan.md](physical_acceptance_and_conformance_test_plan.md) to record results during a physical acceptance test run.

---

## Test Run Metadata

| Field | Value |
| :--- | :--- |
| **Test Run ID / Date (ET)** | |
| **Tester Name** | |
| **Target Environment / DB Host** | |
| **`hoa-os-edge` Commit / Image Tag** | |
| **`hoa-os-web` Commit / Image Tag** | |
| **`WATCHER_POLL_INTERVAL` (during test)** | |
| **Fob R (Resident Test Fob / Property ID)** | Fob: `__________` / Property ID: `____` |
| **Fob M (Manager / Board Fob)** | Fob: `__________` |
| **Fob U (Unauthorized Fob)** | Fob: `__________` |

---

## Suite A: Pre-Flight & Infrastructure Conformance

*Command:* `python -m HOA_OS_Application.verify_conformance preflight`

- [ ] **A1 — UHPPOTE DB Triggers Installed & Enabled (`'O'`)**
  - Result: `[ ] PASS  [ ] FAIL` | Time (ET): `________`
  - Notes: `________________________________________________________________`
- [ ] **A2 — `uhppoted_updates` Timestamp Columns Present (`created_timestamp`, `pushed_timestamp`)**
  - Result: `[ ] PASS  [ ] FAIL` | Time (ET): `________`
  - Notes: `________________________________________________________________`
- [ ] **A3 — Zero `idle in transaction` Sessions (verified after 2 poll cycles)**
  - Result: `[ ] PASS  [ ] FAIL` | Time (ET): `________`
  - Notes: `________________________________________________________________`
- [ ] **A4 — Controller Clocks Synchronized (±2s via `sync_controller_time`)**
  - Result: `[ ] PASS  [ ] FAIL` | Time (ET): `________`
  - Controller `423170127` drift: `______` | Controller `223196806` drift: `______`
- [ ] **A5 — Edge Services Healthy (`:5001` API, `:60001` SwipeListener, Watcher loop)**
  - Result: `[ ] PASS  [ ] FAIL` | Time (ET): `________`
  - Notes: `________________________________________________________________`

---

## Suite B: Same-Day Reservation Lifecycle (Create → Approve → Swipe → Expire)

*Target Door:* WW Clubhouse (`door_id=3`, Controller `423170127`, Door `1`)  
*Test Reservation ID:* `________` | *Window (ET):* `______` – `______`

- [ ] **B1 — Incomplete Reservation Created (Deposit/Paid/Agreement OFF)**
  - [ ] L1: Listed in Web UI; **no** GCal event created
  - [ ] L2: `uhppoted_updates` queued `event_time_profile`, `door_firstcard`, `card` (`created_timestamp` set); `v_event_timeprofile` has 0 rows
  - [ ] L3: Watcher marked rows `synched = TRUE` with `pushed_timestamp`
  - [ ] L4: Physical tap of **Fob R** at WW Clubhouse → **Forbid**
  - Result: `[ ] PASS  [ ] FAIL` | Time (ET): `________` | `rowid`s: `____________`
- [ ] **B2 — Enable Deposit on File, Paid, and Agreement After Creation**
  - [ ] L1: GCal event created/updated with correct date, time, and title
  - [ ] L2: `uhppoted_updates` queued `event_time_profile`, `door_firstcard`, `card`; `v_event_timeprofile` shows `profile_id` (`____`); `v_card_consolidated` maps **Fob R** `door1` to that profile
  - [ ] L3: `hoa-os-edge` synced in order `event_time_profile` → `door_firstcard` → `card`; `pushed_timestamp >= created_timestamp`; live controller readback (`verify_conformance controller --fob <Fob R>`) passed
  - [ ] L4: Physical tap of **Fob R** during window → **Allow** (latch unlocks / FirstCard holds if configured)
  - Result: `[ ] PASS  [ ] FAIL` | Time (ET): `________` | `rowid`s: `____________` | Sync latency: `______`
- [ ] **B3 — Out-of-Window Enforcement**
  - [ ] L4: Tap **Fob R** 5 min **before** `from_time` → **Forbid**
  - [ ] L4: Tap **Fob R** 5 min **after** `to_time` → **Forbid**
  - [ ] L2: Both `Forbid` swipes recorded in `door_controller.t_keyswipes` in ET
  - Result: `[ ] PASS  [ ] FAIL` | Time (ET): `________`

---

## Suite C: Next-Day Rollover & Timezone Conformance *(Nov 28 Regression)*

*Test Reservation ID:* `________` | *Day 1 Date:* `__________` | *Window (ET):* `______` – `______`

- [ ] **C1 — Advance Approval on Day 0**
  - [ ] L1: Approved reservation created for Day 1; GCal event visible
  - [ ] L2/L3: Day 0 Tier 1 cycle cleared with 0 payloads (`synched = TRUE`, `pushed_timestamp` set)
  - [ ] L2: `verify_conformance preflight` confirms **0** `idle in transaction` sessions
  - Result: `[ ] PASS  [ ] FAIL` | Day 0 Time (ET): `________`
- [ ] **C2 — Overnight Rollover (Day 1 After 00:00 ET)**
  - [ ] L3: `hoa-os-edge` logged Tier 2 sync (`event_time_profile`, `door_firstcard`, `card`) on first cycle past midnight ET
  - [ ] L2: `uhppoted_updates` has `record_date = Day 1`, `synched = TRUE`, `pushed_timestamp` populated
  - [ ] L3: Live controller readback (`verify_conformance controller --fob <Fob R>`) passed
  - Result: `[ ] PASS  [ ] FAIL` | Day 1 Sync Time (ET): `________` | `rowid`: `______`
- [ ] **C3 — Day 1 Physical Entry**
  - [ ] L4: Physical tap of **Fob R** at WW Clubhouse at event start → **Allow** on first tap
  - Result: `[ ] PASS  [ ] FAIL` | Time (ET): `________`
- [ ] **C4 — UTC Midnight Rollover Boundary (After 7:00/8:00 PM ET)**
  - [ ] L2: `v_event_timeprofile`, `v_door_firstcard`, and `v_card_consolidated` all agree on current `America/New_York` date
  - Result: `[ ] PASS  [ ] FAIL  [ ] N/A` | Time (ET): `________`

---

## Suite D: Card Provisioning, Group Changes & Revocation

*Test Fob Used:* `__________` | *Target Door:* `__________________`

- [ ] **D1 — Add / Assign New Fob**
  - [ ] L2/L3: Trigger queued `'card'` → Watcher synced → `pushed_timestamp` set
  - [ ] L4: Physical tap → **Allow**
  - Result: `[ ] PASS  [ ] FAIL` | Time (ET): `________` | `rowid`: `______`
- [ ] **D2 — Modify Property Group Permissions**
  - [ ] L2/L3: `trg_property_group_permissions_uhppoted_updates` queued `'card'` → Watcher synced
  - [ ] L4: Physical tap reflects updated door access
  - Result: `[ ] PASS  [ ] FAIL` | Time (ET): `________` | `rowid`: `______`
- [ ] **D3 — Revoke / Delete Fob**
  - [ ] L2/L3: `'card'` queued and synced to controller
  - [ ] L4: Physical tap → **Forbid**
  - Result: `[ ] PASS  [ ] FAIL` | Time (ET): `________` | `rowid`: `______`

---

## Suite E: Remote Unlock, Double-Swipe Lock & Early Close *(Bonus Issue #4 Regression)*

- [ ] **E1 — Remote Door Unlock (Web UI)**
  - [ ] L4: WW Clubhouse physically unlocks momentarily
  - [ ] L2: `audit_logs` records `Remote Door Unlock` with operator username
  - Result: `[ ] PASS  [ ] FAIL` | Time (ET): `________`
- [ ] **E2 — Authorized Card Double-Swipe Lock**
  - [ ] L3: `hoa-os-edge` logs `[DOUBLE-SWIPE]` → `Door 1 on Controller 423170127 successfully reset to CONTROLLED mode (mode 3)` with **zero** `tuple index out of range` warnings
  - [ ] L4: Door physically relocks into `CONTROLLED` mode
  - [ ] L2: `audit_logs` records `Double Swipe Door Lock`
  - Result: `[ ] PASS  [ ] FAIL` | Time (ET): `________`
- [ ] **E3 — Unauthorized Card Double-Swipe Rejection**
  - [ ] L3: Tap **Fob U** twice within 1–4s → `hoa-os-edge` logs `Card <Fob U> is not authorized to lock door 1.` with **no** DB warning and **no** lock command
  - [ ] L4: Door state remains unchanged
  - Result: `[ ] PASS  [ ] FAIL` | Time (ET): `________`
- [ ] **E4 — Manager Single-Swipe Early Close**
  - [ ] L3: Tap **Fob M** once → `hoa-os-edge` logs `[EARLY-CLOSE]` → door reset to `CONTROLLED`
  - [ ] L4: Door relocks immediately
  - [ ] L2: `audit_logs` records `Manager Early Close Lock`
  - Result: `[ ] PASS  [ ] FAIL  [ ] N/A` | Time (ET): `________`

---

## Suite F: Real-Time Swipe Logging & Timezone Accuracy

*Command:* `python -m HOA_OS_Application.verify_conformance swipes --minutes 15`

- [ ] **F1 — Dual-Controller Swipe Telemetry & Eastern Time Accuracy**
  - [ ] Controller `423170127` (WW Clubhouse): Wall time `________` vs DB time `________` (within ±5s)
  - [ ] Controller `223196806` (WHA Tennis Court): Wall time `________` vs DB time `________` (within ±5s)
  - [ ] Both events visible in Web UI Key Swipes page
  - Result: `[ ] PASS  [ ] FAIL`

---

## Suite G: Fault Tolerance & Recovery

- [ ] **G1 — Controller Offline During Update & Automatic Recovery**
  - [ ] During outage: Watcher logged error; `uhppoted_updates` stayed `synched = FALSE`, `pushed_timestamp IS NULL`
  - [ ] After restore: Next cycle succeeded, set `synched = TRUE` + `pushed_timestamp`, physical swipe succeeded
  - Result: `[ ] PASS  [ ] FAIL  [ ] N/A` | Time (ET): `________`
- [ ] **G2 — Edge Container Restart (`docker restart hoa-os-edge`)**
  - [ ] Swipe listener & watcher recovered automatically; 0 `idle in transaction` sessions; next sync succeeded
  - Result: `[ ] PASS  [ ] FAIL  [ ] N/A` | Time (ET): `________`

---

## Post-Test Cleanup & Restoration

- [ ] Deleted temporary test reservation(s) and verified removal from Google Calendar
- [ ] Restored **Fob R** / test property group permissions to production state
- [ ] Restored `WATCHER_POLL_INTERVAL` to production value (`600` / `3600`)
- [ ] Final `verify_conformance preflight` returned **0 failures**

---

## Defect / Issue Log

| # | Test ID | Severity | Symptom / Log Excerpt | Action / Ticket |
| :-: | :--- | :--- | :--- | :--- |
| 1 | | | | |
| 2 | | | | |
| 3 | | | | |

---

## Final Conformance Sign-Off

| Field | Value |
| :--- | :--- |
| **Overall Verdict** | `[ ] PASS — Approved for Production`   `[ ] FAIL — Remediation Required` |
| **Signed By** | |
| **Date / Time (ET)** | |

# Task: Refactor HOA_OS Navigation into a Two-Tier Domain Shell & Merge Redundant Booking Tabs

Inspect the current frontend layout, navigation bar, routing files, and booking/event APIs in this repository. Refactor the existing flat 10-tab navigation into a two-tier domain-based shell with flat role-tier access control, lightweight telemetry, and a unified `Reservations & Events` view that merges `HOA Events` and `Clubhouse Reservations` while supporting four distinct HOA Event types.

## 1. Visual & Functional Constraints
- **Preserve existing views & API contracts:** Do not break existing backend endpoints, database calls, or the internal functionality of the untouched screens.
- **Preserve the visual design system:** Keep the current dark-mode palette (deep slate/navy surfaces, purple active states, subtle card borders, pill controls) and the existing top-right utility controls (`Light Mode` toggle, `Database Connected` status pill, username + role badge, and `Logout`).
- **No cluttered landing page:** Do not create a separate widget-heavy dashboard page. Users should land directly on their role's primary working screen.

## 2. Two-Tier Navigation Architecture
Replace the single row of 10 flat tabs with two distinct navigation layers (9 total views across 3 domains):

### Layer 1: Primary Domains (Top Header Bar)
Place the 3 primary domains in the top header bar next to the `HOA_OS` logo:
1. **Clubhouse & Events**
2. **Access & Security**
3. **Administration**

Clicking the `HOA_OS` logo should navigate to the active user's `defaultRoute`.

### Layer 2: Contextual Sub-Tabs (Workspace Sub-Nav)
Keep the existing pill-style tab bar directly below the top header, dynamically rendering **only** the sub-tabs belonging to the active primary domain in this exact order:

- **Clubhouse & Events**
  1. `Calendar View` *(default for this domain)*
  2. `Reservations & Events` *(merged view replacing `HOA Events` and `Clubhouse Reservations`)*
  3. `Clubhouse Deposits`
- **Access & Security**
  1. `Remote Door Unlock` *(default for this domain)*
  2. `Fob Management`
  3. `Group Access Control`
  4. `Access Rules`
- **Administration**
  1. `Ownership Management` *(default for this domain)*
  2. `Observability Metrics`

Clicking a Primary Domain in Layer 1 should navigate directly to that domain's default (first) sub-tab.

## 3. Unified `Reservations & Events` View Specification
Consolidate the existing `HOA Events` and `Clubhouse Reservations` screens into a single two-column workspace using the existing left-form / right-registry layout:

- **Left Column (Unified Creation Form):**
  - Add a top-level segmented toggle for **Booking Type**: `Private Reservation` vs. `HOA / Community Event`.
  - **When `Private Reservation` is selected:** Render the existing resident/lot booking fields, standard timeslot blocks, applicable rate/deposit display, and standard conflict-blocking validation.
  - **When `HOA / Community Event` is selected:**
    - Render a required **Event Type** selector (segmented pills or styled select matching the dark UI) with exactly these 4 options:
      1. `Association Business`
      2. `Board of Directors`
      3. `Social Event`
      4. `Maintenance`
    - Render the existing `Single Event` / `Recurring Series` toggle, timeslot blocks with `Select All (Full Day)`, description/notes field, and the `$0.00` `HOA Board Precedence` (auto-displace conflicts) callout.
  - Route form submissions to the appropriate existing backend endpoint(s) based on the selected booking type. Inspect the backend model/schema for HOA events: if an `event_type` (or equivalent category) field does not yet exist, add a non-breaking schema migration/field with a safe fallback for legacy rows so existing records continue rendering cleanly.

- **Right Column (Unified Registry Table):**
  - Combine both datasets into a single chronological table with a color-coded category pill per row (`Private` for resident bookings, or the specific HOA subtype: `Association Business`, `Board of Directors`, `Social Event`, `Maintenance`).
  - Place a compact filter control next to the existing search input so users can filter by `All`, `Private`, `HOA Events`, or narrow down to any of the 4 specific HOA Event types.
  - Preserve existing row actions (e.g., `Cancel`) wired to each record's respective endpoint.

- **Calendar View Consistency:**
  - Where practical without overhauling the calendar component, apply the same color-coded distinction for `Private` bookings and the 4 HOA Event types in `Calendar View` so the visual taxonomy stays consistent across the `Clubhouse & Events` domain.

## 4. Lightweight Telemetry & Management by Exception
Maintain metric transparency without adding extra clicks or visual clutter:
- **Clickable Status Pill:** Make the existing `Database Connected` pill in the top header clickable to jump directly to `Observability Metrics` (interactive only when the user's role has access to `Administration`).
- **Inline Exception Badges:** Add support for optional compact count/status badges directly on domain or sub-tab pills (e.g., showing a subtle badge on `Clubhouse Deposits` only when pending/actionable deposits > 0, or a quiet status indicator on `Access & Security` if a door controller is offline). Hide badges when counts are zero or status is healthy so the default state stays clean.
- If backend endpoints for these counts/statuses don't exist yet, stub a clean, typed telemetry hook/service with mock-safe fallbacks and `// TODO` comments showing where to wire the live API.

## 5. Flat Role-Tier Configuration & Default Routing
Create a centralized, config-driven role definition module (e.g., `roleConfig.ts` or `roles.js`, matching the project's stack) using flat role tiers:

- `SYSADMIN`:
  - `defaultRoute`: Calendar View
  - `allowedDomains`: `['clubhouse', 'access', 'admin']`
  - `canScheduleHoaEvents`: `true`
  - `showSystemTelemetry`: `true`
- `BOARD`:
  - `defaultRoute`: Calendar View
  - `allowedDomains`: `['clubhouse', 'admin']` (hide `Observability Metrics` or restrict to read-only)
  - `canScheduleHoaEvents`: `true`
  - `showSystemTelemetry`: `false`
- `CLUBHOUSE_LEAD`:
  - `defaultRoute`: Calendar View
  - `allowedDomains`: `['clubhouse']`
  - `canScheduleHoaEvents`: `false` *(defaults the merged form to `Private Reservation`)*
  - `showSystemTelemetry`: `false`
- `PROP_MANAGER`:
  - `defaultRoute`: Calendar View
  - `allowedDomains`: `['clubhouse', 'access']`
  - `canScheduleHoaEvents`: `true` *(defaults the merged form to `Private Reservation`)*
  - `showSystemTelemetry`: `true`
 - 'HOMEOWNER':
  - `defaultRoute`: Calendar View
  - `allowedDomains`: `['clubhouse']`
  - `canScheduleHoaEvents`: `false` *(defaults the merged form to `Private Reservation`)*
  - `showSystemTelemetry`: `false`

**Routing Behavior:**
- Read the user's role from the existing auth/session state (defaulting safely to `SYSADMIN` if the current dev session only uses that tier).
- Treat the root route (`/`) as a role-based redirect to the user's `defaultRoute` (initially `Calendar View`).
- Filter both Layer 1 domains and Layer 2 sub-tabs using the role config, and guard restricted routes so unauthorized users are redirected back to their `defaultRoute`.

## 6. Execution Plan
1. Inspect the current codebase structure, router setup, header/tab components, `Calendar View`, and both the `HOA Events` and `Clubhouse Reservations` components + backend models/endpoints.
2. Present a brief file-by-file plan before making edits, detailing the route map, how the two booking components/endpoints will be merged, and whether a schema update is needed to persist the 4 HOA Event types.
3. Implement the refactored two-tier layout, merged `Reservations & Events` screen with the 4 HOA Event types, role config, route guards, and telemetry stubs with zero regressions in existing views.
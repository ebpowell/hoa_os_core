# HOA_OS — Role-Based Visual Navigation Maps & Two-Tier Architecture Guide

## 1. Executive Architecture & Shell Overview

The **HOA_OS** management interface utilizes a **two-tier domain-based navigation shell** that consolidates 9 operational views into 3 high-level functional domains. The architecture eliminates sprawling, flat navigation bars in favor of a hierarchical layout governed by flat role tiers (`SYSADMIN`, `BOARD`, `PROP_MANAGER`, `CLUBHOUSE_LEAD`, `HOMEOWNER`).

```
+-----------------------------------------------------------------------------------------------------------------------+
|  [Logo] HOA_OS   (●) [ Clubhouse & Events ]  [ Access & Security ]  [ Administration ]                                |
|                                                                                                                       |
|  Utility Controls: [☀️/🌙 Light Mode]   [⚡ Database Connected]   [👤 username  ROLE_BADGE]   [🚪 Logout]             |
+-----------------------------------------------------------------------------------------------------------------------+
|  Contextual Sub-Nav Bar (Layer 2):                                                                                    |
|  [ Calendar View ]   [ Reservations & Events ]   [ Clubhouse Deposits ① ]                                             |
+-----------------------------------------------------------------------------------------------------------------------+
```

### Navigation Layers

- **Layer 1: Primary Domains (Top Header Bar)**
  - `clubhouse` → **Clubhouse & Events**: Centralized calendar scheduling, reservation workflows, community events, and deposit handling.
  - `access` → **Access & Security**: Physical entry control, real-time UDP swipe auditing, RFID/fob provisioning, and hardware door actuation.
  - `admin` → **Administration**: Master property/lot ownership rosters and system-level observability metrics.
- **Layer 2: Contextual Sub-Tabs (Workspace Sub-Nav)**
  - Sub-navigation tabs render dynamically based on the active domain and the authenticated user's assigned role tier.
- **Utility & Telemetry Header Bar**
  - **Clickable Status Pill**: The `Database Connected` status pill provides direct navigation to `/metrics` (Observability Metrics) **only** for users with `canAccessMetrics: true` (`SYSADMIN`). For other roles, it renders as a static health indicator.
  - **Inline Exception Badges**: Domain pills and sub-tab links display numeric badges when actionable items require attention (e.g., `pending_deposits > 0` on Clubhouse Deposits, or `offline_controllers > 0` on Access & Security). Badges automatically collapse when counts return to zero.

---

## 2. Visual Navigation Maps by Role Type

```
=============================================================================================
ROLE 1: SYSADMIN (System Administrator)
Default Route: /calendar | Allowed Domains: ['clubhouse', 'access', 'admin']
Capabilities: Full System Access, Telemetry Routing, Hardware Actuation & Maintenance Scheduling
=============================================================================================

Top Header Bar (Layer 1):
+-----------------------------------------------------------------------------------------+
|  [Logo] HOA_OS  -->  (Active Domain: Clubhouse & Events)   (Access & Security)   (Admin)|
+-----------------------------------------------------------------------------------------+
     |
     +---> [Clubhouse & Events] (/calendar)
     |       |-- 📅 Calendar View [/calendar] (Default Domain Landing)
     |       |-- 📝 Reservations & Events [/reservations]
     |       |     |-- Mode Toggle: [Private Reservation] vs. [HOA / Community Event]
     |       |     |-- HOA Event Types: Association Business | Board of Directors | Social Event | Maintenance
     |       |     \-- Registry Table: Full filter (All / Private / HOA Subtypes), Search & Pagination
     |       \-- 💳 Clubhouse Deposits [/deposits] (Badge: Pending Count)
     |
     +---> [Access & Security] (/doors)
     |       |-- 🔓 Remote Door Unlock [/doors] (Default Domain Landing; Badge: Offline Count)
     |       |-- 🏷️ Fob Management [/fobs] (Fob CRUD, Replacements, Audit Logs, 20/page pagination)
     |       |-- 👥 Group Access Control [/groups] (Property-to-Group mappings & cascades)
     |       |-- 🛡️ Access Rules [/access_rules] (CIDR & Door schedule permissions)
     |       \-- 📋 Key Swipes [/key_swipes] (Live UDP 60001 swipe feed & door controller audit)
     |
     \---> [Administration] (/ownership)
             |-- 🏠 Ownership Management [/ownership] (Default Domain Landing; Lot directory)
             \-- 📊 Observability Metrics [/metrics] (Clickable from header status pill or sub-nav)
```

```
=============================================================================================
ROLE 2: BOARD (Board of Directors / Secretary)
Default Route: /calendar | Allowed Domains: ['clubhouse', 'admin']
Capabilities: HOA & Community Governance, Ownership Directory (Hardware & Metrics Restricted)
=============================================================================================

Top Header Bar (Layer 1):
+-----------------------------------------------------------------------------------------+
|  [Logo] HOA_OS  -->  (Active Domain: Clubhouse & Events)             (Administration)   |
+-----------------------------------------------------------------------------------------+
     |
     +---> [Clubhouse & Events] (/calendar)
     |       |-- 📅 Calendar View [/calendar] (Default Domain Landing)
     |       |-- 📝 Reservations & Events [/reservations]
     |       |     |-- Mode Toggle: [Private Reservation] vs. [HOA / Community Event]
     |       |     |-- Can Schedule: Association Business, Board Meetings, Social Events, Maintenance
     |       |     \-- Registry Table: Full visibility into resident & board bookings
     |       \-- 💳 Clubhouse Deposits [/deposits] (Review deposit states)
     |
     \---> [Administration] (/ownership)
             |-- 🏠 Ownership Management [/ownership] (Default Domain Landing; Resident Lot Data)
             \-- [Observability Metrics HIDDEN / RESTRICTED]
```

```
=============================================================================================
ROLE 3: PROP_MANAGER (Property Management Company / Operators)
Default Route: /calendar | Allowed Domains: ['clubhouse', 'access']
Capabilities: Facility Reservations, Door Actuation, Fob Operations (Admin Domain Restricted)
=============================================================================================

Top Header Bar (Layer 1):
+-----------------------------------------------------------------------------------------+
|  [Logo] HOA_OS  -->  (Active Domain: Clubhouse & Events)   (Access & Security)           |
+-----------------------------------------------------------------------------------------+
     |
     +---> [Clubhouse & Events] (/calendar)
     |       |-- 📅 Calendar View [/calendar] (Default Domain Landing)
     |       |-- 📝 Reservations & Events [/reservations]
     |       |     |-- Defaults to: [Private Reservation] (Resident lot booking, fee engine)
     |       |     \-- Can toggle to: [HOA / Community Event] for facility maintenance/business
     |       \-- 💳 Clubhouse Deposits [/deposits] (Verify security checks & Stripe holds)
     |
     \---> [Access & Security] (/doors)
             |-- 🔓 Remote Door Unlock [/doors] (Default Domain Landing; Momentary UDP open)
             |-- 🏷️ Fob Management [/fobs] (Issue fobs, reassign property badges)
             |-- [Group Access Control HIDDEN - Secretary/SysAdmin only]
             |-- [Access Rules HIDDEN - Secretary/SysAdmin only]
             \-- 📋 Key Swipes [/key_swipes] (Recent swipe monitoring)
```

```
=============================================================================================
ROLE 4: CLUBHOUSE_LEAD (Clubhouse / Pool Lead)
Default Route: /calendar | Allowed Domains: ['clubhouse']
Capabilities: Facility Calendar & Resident Booking Administration
=============================================================================================

Top Header Bar (Layer 1):
+-----------------------------------------------------------------------------------------+
|  [Logo] HOA_OS  -->  (Active Domain: Clubhouse & Events)                                 |
+-----------------------------------------------------------------------------------------+
     |
     \---> [Clubhouse & Events] (/calendar)
             |-- 📅 Calendar View [/calendar] (Default Domain Landing)
             |-- 📝 Reservations & Events [/reservations]
             |     |-- Form Locked to: [Private Reservation] (canScheduleHoaEvents = false)
             |     \-- Registry Table: Review resident bookings and clubhouse availability
             \-- 💳 Clubhouse Deposits [/deposits] (Monitor deposit verification)
```

```
=============================================================================================
ROLE 5: HOMEOWNER (Resident / Property Owner)
Default Route: /calendar | Allowed Domains: ['clubhouse']
Capabilities: Self-Service Community Calendar & Private Clubhouse Rental Requests
=============================================================================================

Top Header Bar (Layer 1):
+-----------------------------------------------------------------------------------------+
|  [Logo] HOA_OS  -->  (Active Domain: Clubhouse & Events)                                 |
+-----------------------------------------------------------------------------------------+
     |
     \---> [Clubhouse & Events] (/calendar)
             |-- 📅 Calendar View [/calendar] (Default Domain Landing; Visual schedule lookup)
             |-- 📝 Reservations & Events [/reservations]
             |     |-- Form Locked to: [Private Reservation]
             |     |-- Standard lot selection, time blocks (Morning/Afternoon/Evening), fee calc
             |     \-- Registry: View confirmed reservations (read-only community schedule)
             \-- [Clubhouse Deposits: Restricted to personal lot deposit status]
```

---

## 3. Role-Tier Access & Routing Matrix

| Role Tier | Normalized Roles | Allowed Domains | Default Landing Route | Accessible Contextual Sub-Tabs | Can Schedule HOA Events? | Status Pill Clickable? |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`SYSADMIN`** | `SysAdmin`, `sysadmin`, `None` (fallback) | `clubhouse`, `access`, `admin` | `/calendar` | • **Clubhouse**: Calendar View, Reservations & Events, Deposits<br/>• **Access**: Remote Unlock, Fobs, Group Access, Access Rules, Key Swipes<br/>• **Admin**: Ownership, Observability Metrics | **Yes** | **Yes** (`/metrics`) |
| **`BOARD`** | `Secretary`, `Board` | `clubhouse`, `admin` | `/calendar` | • **Clubhouse**: Calendar View, Reservations & Events, Deposits<br/>• **Admin**: Ownership Management *(Metrics hidden)* | **Yes** | **No** (Static badge) |
| **`PROP_MANAGER`** | `ManagementCo`, `operator1` | `clubhouse`, `access` | `/calendar` | • **Clubhouse**: Calendar View, Reservations & Events, Deposits<br/>• **Access**: Remote Unlock, Fobs, Key Swipes *(Groups & Rules hidden)* | **Yes** *(Form defaults to Private)* | **No** (Static badge) |
| **`CLUBHOUSE_LEAD`** | `ClubhouseLead` | `clubhouse` | `/calendar` | • **Clubhouse**: Calendar View, Reservations & Events, Deposits | **No** *(Locked to Private)* | **No** (Static badge) |
| **`HOMEOWNER`** | `Resident`, Homeowner | `clubhouse` | `/calendar` | • **Clubhouse**: Calendar View, Reservations & Events | **No** *(Locked to Private)* | **No** (Static badge) |

---

## 4. Unified Reservations & Events View Specification

The consolidated `/reservations` view replaces legacy independent booking tabs with a responsive two-column layout:

```
+-------------------------------------------------------+-------------------------------------------------------+
| LEFT COLUMN: Creation Workspace                       | RIGHT COLUMN: Reservations & Events Registry          |
+-------------------------------------------------------+-------------------------------------------------------+
| [ Segmented Toggle: Private vs. HOA Event ]           | Filter Pills: [ All ] [ Private ] [ HOA Events ]      |
|                                                       | Search Box: [ Filter by address, title, or type... ]  |
| --- Private Reservation Form ---                      +-------------------------------------------------------+
| Property / Lot Selector with dynamic typeahead        | [Table / Event Cards]                                 |
| Date & Slot Selection (Morning / Afternoon / Evening) | Date | Type | Property/Organizer | Status | Action    |
| Rental Fee & Security Deposit Calculation             | ----------------------------------------------------- |
| Conflict Detection Indicator                          | 2026-11-20 | Board Mtg   | Board of Directors | Confirmed |
|                                                       | 2026-11-22 | Private Res | Lot 42 (Smith)     | Pending   |
| --- HOA / Community Event Form (Privileged) ---       |                                                       |
| Event Type: Association Business | Board Meeting |   | [Pagination Controls: < Previous  Page 1 of 4  Next >]|
|             Social Event | Facility Maintenance       |                                                       |
| Scheduling: Single Event vs. Recurring Series         |                                                       |
| Time Selection: Standard Slots vs. Full Day           |                                                       |
| Board Precedence Notice ($0.00 auto-dispensation)     |                                                       |
+-------------------------------------------------------+-------------------------------------------------------+
```

### Event Classification & Priority Rules

1. **Private Reservations**: Booked on behalf of specific lots or residents. Requires active deposit tracking and validation against existing bookings.
2. **HOA & Community Events**:
   - `Association Business`: Official member assemblies and annual general meetings.
   - `Board of Directors`: Executive and open board sessions.
   - `Social Event`: Community-wide gatherings, holiday parties, and pool socials.
   - `Maintenance`: Facility repairs, clubhouse deep cleaning, pool servicing, and system maintenance.
3. **HOA Board Precedence**: Authorized administrative users scheduling Board or Maintenance events can supersede pending private holds, automatically waiving rental fees (`$0.00` charge) and generating dedicated hardware event time profiles.

---

## 5. Security Guarding & Enforcement Mechanics

- **Authentication Guarding (`@login_required`)**: Protects all internal endpoints, ensuring an authenticated session exists before routing.
- **Domain Guarding (`@domain_required(domain_id)`)**: Compares the target endpoint's primary domain against the user's `allowedDomains` list. Unauthorized attempts result in a flash notification and an immediate redirect to `/calendar`.
- **Sub-Nav Filtering (`build_nav_context`)**: Contextual sub-tabs are pruned server-side during template rendering to ensure restricted administrative tabs never leak into non-privileged user DOMs.
- **Client-Side Mode Enforcement**: When non-privileged users load the `/reservations` route, the client template omits or disables the HOA Event creation controls, restricting input exclusively to standard private reservation parameters.

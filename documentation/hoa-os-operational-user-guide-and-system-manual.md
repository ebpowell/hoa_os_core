# HOA_OS Operational User Guide & System Manual

## 1. System Overview & Operating Architecture

HOA_OS is a comprehensive operations platform purpose-built for homeowners associations, facility managers, and security personnel. The platform unifies physical access control, clubhouse reservations, resident administration, and financial accounting into a synchronized, database-first control plane. Rather than relying on disparate third-party services that create fragmented data silos, HOA_OS positions a central PostgreSQL database as the definitive operational system of record. Every state mutation—whether an administrator updates keyfob permissions, a resident books the community clubhouse, or a maintenance technician modifies access schedules—originates within or immediately commits to this transactional foundation.

Physical door automation is driven natively through UHPPOTE access controller hardware. The system bridges cloud-based administration with physical facilities through an event-driven edge synchronization pipeline. Database triggers detect administrative actions and queue atomic tasks into specialized tracking tables. Onsite edge daemons poll these queues, serialize hardware payloads into binary datagrams or REST invocations, and push configurations directly to the controllers in real time. This ensures that facility security policies remain strictly enforced at the physical perimeter even during transient internet disruptions.

### Hybrid Cloud and Edge Deployment Topology

The system architecture is bifurcated into two coordinated deployment environments connected across an encrypted network bridge:

1. **Cloud Management Deployment (`docker-compose.cloud.yaml`)**:
   - **Web Management Dashboard (`hoa-os-web`)**: A production Flask application running under a WSGI application server, exposing administrative and resident interfaces on port `5000`.
   - **PostgreSQL Operational Database (`postgres`)**: The relational system of record (`wntworth_db`) managing core relational schemas (`key_fobs`, `door_controller`, `uhppoted`, `finances`, and `webgui`).
   - **Asynchronous Integrations**: Integrated background handlers for Stripe payment processing, legal contract and waiver validation, and two-way Google Calendar synchronization (`GCal_Integration`).

2. **Onsite Physical Facility Deployment (`docker-compose.edge.yaml`)**:
   - **Unified Edge Runner (`hoa-os-edge`)**: A multi-threaded supervisor executing on a local hardware gateway (such as a Raspberry Pi 4/5 ARM64 or x86 mini-PC) connected directly to the facility controller local area network. It manages three coordinated sub-services: the Hourly Access Watcher, the Real-Time Swipe Listener, and the authenticated Edge Unlock API.
   - **Multi-Arch Go REST Daemon (`hoa-os-uhppoted-rest`)**: A native Go daemon compiled directly from upstream source code, running on port `8080` to provide standardized HTTP REST access for controller inspection, diagnostic queries, and direct board configuration.
   - **Watchtower Automated Maintenance (`hoa-os-watchtower`)**: An automated container updater polling container registries to maintain edge software parity without requiring manual field maintenance.


### Network Boundaries and Security Controls

The physical security of doors, gates, and clubhouse facilities requires rigorous isolation across network perimeters. HOA_OS enforces four distinct security layers:

- **Private Site-to-Cloud Encrypted VPN**: Cloud infrastructure and onsite edge gateways communicate exclusively across an encrypted virtual private network tunnel (WireGuard or OpenVPN).
- **Restricted Database Listener Binding**: PostgreSQL listens strictly on the internal private VPN interface address specified by the `POSTGRES_BIND_ADDRESS` configuration parameter (typically `192.168.51.250`). Port `5432` is never exposed to the public internet.
- **Authenticated Edge Unlock Gateway**: When an authorized operator triggers a remote door unlock from the cloud web interface, `hoa-os-web` dispatches an HTTP POST request to the edge service unlock endpoint. This request carries a shared secret bearer token (`EDGE_UNLOCK_TOKEN`). The edge daemon authenticates the bearer token, verifies that the target controller serial number and door identifier exist within the database, and only then issues local UDP datagrams to the hardware.
- **Host Networking Isolation on Edge Gateways**: Edge containers execute with Docker `network_mode: host`. This enables native broadcast packet transmission across `255.255.255.255:60000` for device discovery and ensures uninhibited capture of incoming asynchronous swipe event notifications on UDP port `60001`.

## 2. Two-Tier Navigation Architecture & Role-Based Access Control

The HOA_OS user interface is structured around a streamlined two-tier domain shell designed to eliminate operational friction. Instead of a flat tab bar or an overcrowded dashboard cluttered with unneeded widgets, the system directs users straight into their primary functional workspace based on their authenticated role.

### Visual Design System & Top Utility Controls

The web console utilizes an ergonomic dark-mode aesthetic featuring deep slate and navy background surfaces, purple active state indicators, subtle card borders, and pill-shaped controls. The persistent top utility bar contains essential global controls:

- **Theme Toggle**: Allows seamless switching between Dark Mode and Light Mode (`localStorage` key `hoa_os_theme`), updating interface typography and contrast dynamically while retaining preferences across user sessions.
- **Clickable Database Status Pill**: Displays real-time operational database connectivity (`Database Connected`). For administrative users with access to the Administration domain, clicking this pill navigates directly to the Observability Metrics console.
- **User Identity & Role Badge**: Displays the active username alongside a distinct role badge indicating current administrative privileges.
- **Session Logout**: Terminates authenticated session state and redirects to the login screen.


### Navigation Hierarchy: Primary Domains & Contextual Sub-Tabs

Navigation is organized into two distinct functional layers comprising nine specific operational views across three core domains:

#### 1. Clubhouse & Events Domain (`clubhouse`)
Serves as the primary operational workspace for facility scheduling, resident reservations, community gatherings, and rental escrow management:
1. **Calendar View** *(Default route: `/calendar`)*: Full-calendar visualization of all facility bookings, community meetings, maintenance windows, and private parties.
2. **Reservations & Events** *(Route: `/reservations`)*: Unified two-column console for scheduling, approving, and reviewing both private resident rentals and official association events.
3. **Clubhouse Deposits** *(Route: `/deposits`)*: Accounting interface for managing security deposits, tracking check and digital receipts, and logging returns or forfeitures.

#### 2. Access & Security Domain (`access`)
Dedicated to physical perimeter defense, credential lifecycle tracking, and automated door actuation:
1. **Remote Door Unlock** *(Default route: `/remote_unlock`)*: Manual override console enabling operators to momentarily pulse doors or lock down entryways remotely.
2. **Fob Management** *(Route: `/fobs`)*: Inventory management for issuing, replacing, and revoking physical RFID keyfobs assigned to residential properties.
3. **Group Access Control** *(Route: `/groups`)*: Role and group assignment interface mapping properties to defined access categories.
4. **Access Rules** *(Route: `/access_rules`)*: Time-profile scheduler configuring explicit day-of-week and hourly permission windows across specific doors.

#### 3. Administration Domain (`admin`)
Houses core registry maintenance, compliance auditing, and hardware observability:
1. **Ownership Management** *(Default route: `/ownership`)*: Master registry linking physical street addresses and Knox County lot identifiers to verified property owners.
2. **Observability Metrics** *(Route: `/observability`)*: Hardware diagnostic hub displaying controller sync status, swipe telemetry, denied-access exceptions, and system audit logs.

### Role-Tier Configuration Matrix

Access permissions are enforced through a centralized role configuration engine that maps user roles to allowable domains, sub-tabs, and operational capabilities:

| Role Tier | Default Landing Route | Allowed Domains | HOA Event Scheduling | System Telemetry Access | Operational Scope |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **SYSADMIN** | Calendar View | Clubhouse, Access, Admin | Full Permitted | Full Telemetry & Metrics | Complete system control, hardware configuration, and administrative overrides. |
| **BOARD** | Calendar View | Clubhouse, Admin | Full Permitted | Read-Only (Metrics Hidden) | Governance, association event creation, ownership auditing, and deposit review. |
| **PROP_MANAGER** | Calendar View | Clubhouse, Access | Full Permitted | Full Telemetry & Metrics | Daily property operations, fob provisioning, gate scheduling, and access troubleshooting. |
| **CLUBHOUSE_LEAD**| Calendar View | Clubhouse | Private Only (Form Default) | Restricted | Facility rental coordination, schedule conflict resolution, and deposit verification. |
| **HOMEOWNER** | Calendar View | Clubhouse | Restricted (View Only) | Restricted | Resident self-service, calendar viewing, and private reservation requests. |


### Lightweight Telemetry & Management by Exception

To avoid cluttering the interface with redundant status dashboards, HOA_OS applies a management-by-exception methodology using compact visual badges:

- **Actionable Deposit Badges**: The `Clubhouse Deposits` sub-tab displays a subtle numeric pill badge when pending deposits require administrative verification or escrow return. When all deposits are reconciled, the badge automatically hides.
- **Hardware Disconnect Indicators**: The `Access & Security` domain header displays a warning indicator if any physical controller fails to respond to scheduled health checks or misses its synchronization window.
- **Automated Route Protection**: Users attempting to access restricted routes outside their role tier are intercepted by route guards and safely redirected to their assigned `defaultRoute`.

## 3. Operational Workflows — Clubhouse & Events Domain

The Clubhouse & Events domain coordinates all spatial reservations, community activities, and associated financial accounting. The system enforces strict scheduling validation to prevent conflicting bookings while ensuring that official association business takes precedence.

### Calendar View Operations

The Calendar View (`/calendar`) provides an interactive monthly, weekly, and daily representation of clubhouse occupancy. 

1. **Navigating the Schedule**: Operators can traverse months using forward and back controls or jump directly to the current date. Active events are rendered as colored blocks indicating the booking title, time block, and category.
2. **Inspecting Event Details**: Clicking any calendar day activates the day detail modal (`openDayModal`). The modal lists every confirmed reservation for that date, detailing the reserving property address, event classification, assigned door access window, and deposit status.
3. **Visual Classification**: Event entries adhere to a consistent color taxonomy:
   - Emerald / Green: Private Resident Clubhouse Rentals.
   - Blue / Indigo: Association Business & Committee Gatherings.
   - Purple: Board of Directors Meetings.
   - Amber / Orange: Community Social Events.
   - Rose / Red: Facility Maintenance & Physical Closures.

### Unified Reservations & Events Management

The unified Reservations & Events workspace (`/reservations`) consolidates previously disparate booking screens into a cohesive two-column interface. The left column provides an adaptive booking creation form, while the right column maintains a real-time chronological registry table.

#### Booking Creation Workflow: Private Reservations
When an administrator or resident selects **Private Reservation**:

1. **Property Selection**: The operator chooses the reserving homeowner from the address lookup list. The system automatically inspects `key_fobs.clubhouse_deposits` to determine if a valid security deposit is already on file for that property.
2. **Date and Timeslot Selection**: The user selects the target calendar date and one or more standard reservation blocks:
   - Block 1 (Morning): 08:00 to 12:00.
   - Block 2 (Afternoon): 12:00 to 17:00.
   - Block 3 (Evening): 18:00 to 23:00.
   - Full Day: Combines all blocks.
3. **Fee and Deposit Calculation**: Standard rental fees (configured in `key_fobs.reservation_fee_config`) and security deposit requirements (\$250.00 standard) are calculated and displayed.
4. **Validation and Conflict Prevention**: Submitting the form validates that no existing private or association booking occupies the requested time window. Upon confirmation, the booking is committed to `key_fobs.clubhouse_reservations`.

#### Booking Creation Workflow: HOA & Community Events
Authorized administrators (SysAdmin, Board, Property Manager) can switch the toggle to **HOA / Community Event**:

1. **Select HOA Event Type**: A mandatory selector requires choosing one of four distinct event subtypes:
   - `Association Business`: General member meetings, committee hearings, budget reviews.
   - `Board of Directors`: Executive board sessions and official votes.
   - `Social Event`: Community pool parties, holiday socials, open clubhouse gatherings.
   - `Maintenance`: Facility servicing, deep cleaning, pool chemical treatments, HVAC inspections.
2. **Scheduling Controls**: Provides a toggle between a *Single Event* and a *Recurring Series* (e.g., monthly board meetings).
3. **HOA Board Precedence (Auto-Displacement)**: Official HOA events are assessed at \$0.00 rental fees. Under community governance rules, official association meetings carry absolute scheduling precedence. If an HOA event is scheduled over an existing private resident reservation, the system automatically displaces the conflicting private booking, flags the resident reservation for administrative notification, and updates the door controller schedule accordingly.
4. **Door & Vendor Assignment**: Maintenance events allow assigning specific facility doors (such as Door 3 for the Front Clubhouse Door or Door 6 for the Pool Front Gate) and recording the contractor or vendor name.

#### Registry Table Actions & Filtering
The right-hand registry displays all scheduled events in chronological order. Operators can search by address or title and filter records using dedicated filter pills (`All`, `Private`, `HOA Events`, or individual subtypes). Each row provides direct cancellation and modification controls linked to backend validation routines.

### Clubhouse Deposits Management & Financial Ledger

The Clubhouse Deposits interface (`/deposits`) manages escrow funds associated with facility rentals. Operators can track whether a deposit has been collected, verify check numbers or Stripe transaction identifiers, and log financial status transitions:

- **Pending**: A reservation has been requested, but the deposit has not yet cleared or been received.
- **On File / Paid**: Funds have cleared escrow and are actively held against potential facility damage.
- **Returned**: Following post-event inspection, the deposit is released back to the resident.
- **Forfeited**: If facility rules are violated or physical damages occur, funds are transferred into the association operating account alongside an audit explanation.

Financial data synchronizes with double-entry ledger summaries (`finances.budget_categories_values_hist`), maintaining an auditable transaction history across fiscal years.

### Google Calendar Synchronization Pipeline

To ensure board members and residents can view facility availability on personal mobile devices, HOA_OS features a two-way synchronization engine (`GCal_Integration/gcal_sync.py`):

1. **Authentication**: Connects to the Google Calendar API v3 using a Google Cloud Service Account JSON key (`config/service_account.json`).
2. **Configurable Synchronization Modes (`GCAL_SYNC_MODE`)**:
   - `application`: Real-time API push and poll managed directly by web application request lifecycles.
   - `database`: Relies on database triggers to record calendar synchronization requirements into change logs.
   - `both`: Employs both immediate application-level API dispatch and transactional trigger queuing.
   - `disabled`: Suspends external calendar communication during testing or offline maintenance.
3. **Automated Event Reflection**: Creating, updating, or canceling a reservation in the web interface instantly updates the linked Google Calendar event, reflecting the booking title, address, and exact time boundaries.


## 4. Operational Workflows — Access & Security Domain

The Access & Security domain governs physical security credentials, door schedules, and hardware actuation across all neighborhood community assets.

### Remote Door Unlock Operations

The Remote Door Unlock console (`/remote_unlock`) allows authorized personnel to actuate physical doors remotely from any browser:

1. **Target Facility Selection**: Operators select from active controllers and doors discovered in the database:
   - Door 1 (Controller 1): Clubhouse Door, Front (`door_id: 3`).
   - Door 2 (Controller 1): Clubhouse Men's Restroom (`door_id: 4`).
   - Door 3 (Controller 1): Clubhouse Women's Restroom (`door_id: 5`).
   - Door 4 (Controller 1): Pool Front Gate (`door_id: 6`).
   - Door 1 (Controller 2): Pool Back Gate (`door_id: 1`).
   - Door 2 (Controller 2): Tennis Court Gate (`door_id: 2`).
2. **Issuing the Unlock Command**: Clicking the **Unlock Door** button sends an authenticated request across the private VPN to the onsite Waitress WSGI edge server (`http://<edge-vpn-ip>:5001/unlock`).
3. **Execution and Audit Trail**: The edge daemon executes `uhppote.open_door` over local UDP broadcast. The door strikes release for the configured momentary delay (typically 3 to 5 seconds), and an entry is logged in `key_fobs.audit_logs`.

### Keyfob Lifecycle Management

The Fob Management console (`/fobs`) controls the lifecycle of physical RFID credentials assigned to residents and vendors.

#### 1. Issuing a New Keyfob
1. The operator navigates to `/fobs` and clicks **Assign New Fob**.
2. Enter the physical RFID card number printed on the credential (e.g., `2819571`) and select the target property address.
3. Submitting the form executes an insert into `key_fobs.keyfobs`. 
4. The database trigger `uhppoted.f_trg_keyfobs_update` fires automatically, writing a record into `uhppoted.uhppoted_updates` with `table_change = 'card'` and `synched = FALSE`.
5. On the next synchronization cycle, the edge watcher pushes the new credential and its associated permission slots to the physical controllers.

#### 2. Replacing a Lost or Damaged Keyfob
1. Locate the existing credential in the fob registry table.
2. Select **Replace Fob**. Enter the new RFID credential number.
3. The application executes an atomic replacement:
   - Logs the transition into `key_fobs.fob_replacements` recording `property_id`, `replaced_fob_id`, `new_fob_id`, and `replaced_at`.
   - Deletes the old fob from `key_fobs.keyfobs` and inserts the replacement.
   - Deletion and insertion triggers queue immediate hardware updates.
   - The edge watcher pushes the updated card table to physical controllers, instantly invalidating the lost credential while activating the new one.

#### 3. Revoking Credentials
To suspend or terminate access (e.g., delinquent dues or moved residents), the operator clicks **Remove Fob**. The record is purged from `key_fobs.keyfobs`, queuing a card update that strips access privileges on the physical controllers.

### Group Access Control & Permissions Scheduling

HOA_OS implements a role-based access model that decouples individual physical fobs from door schedules. Fobs are assigned to properties, properties are mapped to groups, and groups are granted specific door permission profiles.

#### Predefined System Groups
- `Homeowner (Group 7)`: Standard resident access to neighborhood amenities (pool gates, tennis courts).
- `Board (Group 10)`: Board member credentials with extended facility privileges.
- `Clubhouse / Pool Lead (Group 11)`: Facility managers possessing 24/7 access to all doors and utility rooms.
- `Clubhouse Rental (Group 8)`: Dynamic group granted temporary access during active clubhouse reservations.
- `Maintenance (Group 2)` & `Cleaner (Group 3)`: Service staff permitted access during scheduled work windows.
- `Pool Contractor (Group 4)`, `Landscaper (Group 5)`, `Pool Inspector (Group 6)`: Vendor credentials restricted to specific gates and hours.
- `Suspended (Group 1)`: Delinquent or restricted accounts possessing zero door permissions.

#### Access Rules Configuration
The Access Rules console (`/access_rules`) defines temporal permissions in `key_fobs.group_permissions`:

1. **Rule Definition**: Operators select a Group, a Target Door, an annual date range (Start Date to End Date), and daily operational hours (Start Time to End Time).
2. **Positive-Only Enforcement (Default Deny)**: HOA_OS stores strictly positive `Allow = TRUE` rules. If no explicit allow rule covers a group for a given door, date, and time, access is implicitly forbidden.
3. **Seasonal Schedules**: For amenities such as the community pool, rules are parameterized by calendar months and days (e.g., May 17 to October 15, 06:00 to 22:00 for Homeowners; 22:00 to 23:59 set to `Allow = FALSE`).

## 5. Operational Workflows — Administration & Observability Domain

The Administration domain maintains core data integrity, audit trails, and hardware telemetry across the HOA_OS platform.

### Ownership Management

The Ownership Management console (`/ownership`) maintains the legal registry of community properties:

- **Property Records**: Lists all subdivision properties, mapping street addresses to internal identifiers and Knox County lot records.
- **Homeowner Details**: Links properties to resident names. When home titles transfer, administrators update owner details in `key_fobs.owners`. The application updates linked credentials, preserving full historical continuity.
- **Audit Logs View**: Displays a real-time audit stream from `key_fobs.audit_logs`, tracking administrative actions, user logins, fob replacements, and manual door actuations.

### System Observability & Hardware Metrics

The Observability console (`/observability`) provides critical telemetry into edge health and hardware performance:

- **Controller Connectivity & Sync Status**: Tracks communication health across physical controllers. Queries `uhppoted.uhppoted_updates` to display pending synchronization tasks (`card`, `static_time_profile`, `event_time_profile`, `door_firstcard`).
- **Live Swipe Stream & Telemetry**: Inspects real-time swipe activity ingested into `door_controller.t_keyswipes`. Operators can review event timestamps, door descriptions, credential numbers, and granted (`Allow`) versus denied (`Forbid`) statuses.
- **Access Denied Analysis**: Evaluates access denial patterns using administrative views (`door_controller.v_export_resident_forbids` and `door_controller.v_export_valid_forbids`). This enables administrators to diagnose whether a denied resident swipe was caused by an expired seasonal schedule, an unassigned fob, or a malfunctioning card reader.


## 6. Edge Infrastructure & Hardware Controller Plane

At the hardware layer, HOA_OS interfaces directly with UHPPOTE network access controllers. These industrial controllers manage electronic door strikes, magnetic locks, request-to-exit buttons, and Wiegand RFID card readers across 1-door, 2-door, and 4-door configurations.

### Unified Edge Runner Architecture

The `hoa-os-edge` container executes `HOA_OS_Application/edge_runner.py`, supervising three coordinated sub-services within a single resilient process:

#### 1. Hourly Access Watcher (`HOA_OS_Application/watcher.py`)
The Watcher loop synchronizes relational database state with controller memory:
- **Polling Loop**: Operates on a configurable cycle controlled by `WATCHER_POLL_INTERVAL` (defaulting to `3600` seconds / 1 hour).
- **Dynamic Controller Discovery**: Discovers online controllers by querying `door_controller.door`.
- **Change Queue Processing**: Inspects `uhppoted.v_synch_changes` for un-synchronized updates. When records are flagged with `synched = FALSE`, the watcher fetches filtered JSON payloads generated by `uhppoted.v_view_to_json_filtered()`:
  - Cards (`v_card_consolidated`): Uploads card numbers, PIN codes, date validity bounds, and door time-profile mappings.
  - Static Time Profiles (`v_static_timeprofile`): Configures standard recurring weekly schedules into controller memory slots (slots 2 through 16; slot 1 represents permanent 24/7 access).
  - Event Time Profiles (`v_event_timeprofile`): Configures temporary reservation access windows.
  - Door FirstCard Rules (`v_door_firstcard`): Programs hold-open and first-card unlock policies.
- **Tasklist Refresh**: Upon uploading changes, the watcher invokes `refresh_tasklist` on the controller hardware, forcing internal firmware timers to reload and enact changes immediately.
- **Transaction Acknowledgment**: Updates `uhppoted.uhppoted_updates` setting `synched = TRUE` with the completion timestamp.

#### 2. Real-Time Swipe Listener (`HOA_OS_Application/realtime_swipe_listener.py`)
Captures live telemetry as residents interact with physical card readers:
- **UDP Datagram Capture**: Binds to UDP port `60001` with `0.0.0.0` host networking to intercept broadcast event packets emitted by UHPPOTE boards.
- **Packet Decoding**: Decodes binary payload structures into structured fields: controller serial number, reader door ID, card number, granted/denied access status, and hardware timestamp.
- **Transactional Persistence**: Immediately inserts decoded swipe events into `door_controller.t_keyswipes` in PostgreSQL.

#### 3. Double-Swipe & Early-Close Lock Detection (`HOA_OS_Application/double_swipe_lock.py`)
During private rentals and community events, clubhouse entry doors are frequently configured in `NORMALLY_OPEN` mode (mode 1), keeping the latch unlocked for arriving guests. However, when an event ends early, the facility must not remain unsecured. HOA_OS implements automated early-close lock monitoring:

- **Gesture Detection Window**: Tracks consecutive swipes from the same authorized card within a configurable time window (`DOUBLE_SWIPE_WINDOW`, default `5.0` seconds).
- **Double-Swipe Execution**: If an authorized resident double-swipes their badge at the door reader within 5 seconds, the handler intercepts the event, bypasses normal hold-open timers, and dispatches a `set_door_control` command setting the door mode to `CONTROLLED` (mode 3), instantly engaging the physical lock.
- **Manager Single-Swipe Override**: Designated manager cards (`DOUBLE_SWIPE_MANAGER_CARDS`, e.g., card `999999`) trigger an immediate lock engagement on a single swipe.
- **Re-arm Cooldown & Audit**: Enforces a safety cooldown (`DOUBLE_SWIPE_COOLDOWN`, default `5.0` seconds) to prevent duplicate command bouncing, and records all lock events in `key_fobs.audit_logs`.

#### 4. Edge Unlock API (`HOA_OS_Application/edge_api.py`)
A production Waitress WSGI HTTP server listening on port `5001`. It validates bearer token authentication from `hoa-os-web` and translates cloud unlock requests into raw UDP commands targeting controller IP sockets directly.

### Dynamic Access Windows & FirstCard Control

For clubhouse reservations, access is managed through dynamic event time profiles and FirstCard rules:

1. When a reservation is inserted into `key_fobs.clubhouse_reservations`, database trigger `trg_uhppoted_updates_clubhouse_reservations` queues two sync actions: `event_time_profile` and `door_firstcard`.
2. The watcher programs a temporary controller time profile slot bounded by the reservation start and end times.
3. A FirstCard rule (`uhppoted.v_door_firstcard`) is configured on the clubhouse door. Prior to the host's arrival, the door remains locked (`CONTROLLED`, mode 3).
4. When the reserving resident presents their authorized badge during the reservation window, the controller grants access and switches to `NORMALLY_OPEN` (mode 1), allowing party guests to enter freely without requiring badges.
5. At the conclusion of the scheduled time window (or upon an early-close double swipe), the profile expires, and the door automatically returns to locked `CONTROLLED` mode.

### Hardware Inspection CLI Utilities

The system provides standalone Python CLI tools for hardware auditing:

```bash
# Query total card count and memory occupancy on a controller
python3 -m HOA_OS_Application.query_controller_cards <controller_serial_no>

# Inspect specific card permissions and validity dates in controller memory
python3 -m HOA_OS_Application.query_controller_cards <controller_serial_no> --card 123456

# Dump all active cards stored in controller non-volatile memory
python3 -m HOA_OS_Application.query_controller_cards <controller_serial_no> --dump

# Query programmed time profile slots (slots 1–16) on a controller
python3 -m HOA_OS_Application.query_time_profiles <controller_serial_no>

# Query specific profile slot details
python3 -m HOA_OS_Application.query_time_profiles <controller_serial_no> --profile 2
```


## 7. System Configuration, Deployment & Operational CLI

HOA_OS is deployed using containerized Docker stacks configured through environment variables and role-specific YAML files.

### Configuration Files

Configuration files are maintained in `config/`:

- **`config/edge.yaml`**: Deployed on onsite edge gateways. Defines PostgreSQL VPN connection strings and local UHPPOTE UDP socket parameters.
- **`config/webapp.yaml`**: Deployed in cloud environments. Configures logging, database connections, API server bindings, Google Calendar service accounts, and SSL certificates.


### Master Environment Variable Reference

- `HOA_OS_MODE`: Operational mode profile selector (`edge` loads edge gateway profile, other values load cloud web dashboard).
- `APP_CONFIG_DIR`: Filesystem directory containing active configuration files.
- `APP_CONFIG_FILE`: Explicit filename override for configuration parameters.
- `DATABASE_URL`: Connection string URI for PostgreSQL database cluster.
- `POSTGRES_BIND_ADDRESS`: IP interface address binding for database daemon (defaults to VPN subnet).
- `EDGE_UNLOCK_URL`: Gateway URL target for remote door actuation commands.
- `EDGE_UNLOCK_TOKEN`: Authorization token protecting edge actuation endpoint.
- `EDGE_API_PORT`: Network port for edge HTTP unlock listener (defaults to 5001).
- `UHPPOTE_BIND`: Local IP binding address for UDP controller communications.
- `UHPPOTE_BROADCAST`: Broadcast address and port for hardware datagram commands (defaults to port 60000).
- `UHPPOTE_LISTEN`: UDP socket port for capturing live swipe event datagrams (port 60001).
- `WATCHER_POLL_INTERVAL`: Database polling cycle duration in seconds (defaults to 3600s / 1 hour).
- `GCAL_SYNC_MODE`: Google Calendar synchronization engine mode (`application`, `database`, `both`, or `disabled`).
- `GOOGLE_SERVICE_ACCOUNT_FILE`: Filesystem path to Google Cloud API service account credentials.
- `CALENDAR_ID`: Target Google Calendar resource identifier.
- `DOUBLE_SWIPE_ENABLED`: Boolean toggle activating early-close lock monitoring.
- `DOUBLE_SWIPE_WINDOW`: Time window in seconds detecting consecutive card swipes (defaults to 5.0s).
- `DOUBLE_SWIPE_COOLDOWN`: Minimum delay in seconds between door lock commands (defaults to 5.0s).
- `DOUBLE_SWIPE_MANAGER_CARDS`: Designator card identifiers triggering instant lockdown on single swipe.
- `TZ`: Official timezone configuration across all containers (`America/New_York`).


### Deployment Procedures

#### 1. Cloud Stack Deployment
```bash
# Build and start central web application and database containers
docker compose -f docker-compose.cloud.yaml up -d --build

# Verify database service health
docker exec -it hoa-os-postgres pg_isready

# Follow application logs
docker logs -f hoa-os-web
```

#### 2. Onsite Edge Gateway Deployment
```bash
# Deploy edge services on onsite gateway
docker compose -f docker-compose.edge.yaml up -d --build

# Inspect running edge supervisor and REST daemons
docker ps --filter "name=hoa-os"

# Follow edge synchronization and swipe logs
docker logs -f hoa-os-edge
```

#### 3. Local Full-Stack Development Stack
```bash
# Launch integrated development environment on a single workstation
docker compose -f docker-compose.local-v2.yaml up -d --build
```

#### 4. Python Virtual Environment Setup & Testing
```bash
# Initialize virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies and project in editable development mode
pip install -r requirements.txt
pip install -e .

# Execute full automated test suite
python3 -m unittest discover tests
```

### Operational CLI Command Reference

| Operational Task | CLI Command Execution | Description |
| :--- | :--- | :--- |
| **Launch Web Dashboard** | `hoa_os_web` | Starts the Flask management interface under WSGI server. |
| **Run Unified Edge Runner**| `python3 -m HOA_OS_Application.edge_runner` | Starts Watcher, Swipe Listener, and Edge API supervisor. |
| **Run Standalone Watcher** | `python3 -m HOA_OS_Application.watcher` | Executes hourly hardware synchronization loop independently. |
| **Run Swipe Listener** | `python3 -m HOA_OS_Application.realtime_swipe_listener` | Starts UDP 60001 listener persisting live events to PostgreSQL. |
| **Force Early-Close Lock** | `python3 -m HOA_OS_Application.double_swipe_lock --controller <SN> --door 1 --lock` | Immediately forces physical door from NORMALLY_OPEN to CONTROLLED. |
| **Query Controller Cards** | `python3 -m HOA_OS_Application.query_controller_cards <SN> --dump` | Reads and dumps all cards stored in controller EEPROM memory. |
| **Query Time Profiles** | `python3 -m HOA_OS_Application.query_time_profiles <SN>` | Inspects hardware time profile slots 1 through 16 on controller. |
| **Push GCal Events** | `python3 -m GCal_Integration.gcalendar_event` | Synchronizes reservations from PostgreSQL to Google Calendar. |
| **Deploy DB Triggers** | `deploy_triggers` | Deploys schema functions, views, and update triggers. |

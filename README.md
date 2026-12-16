# HOA_OS — Homeowners Association Door Controller & Operations System

**HOA_OS** is an enterprise operations platform for physical access control, clubhouse reservations, resident administration, and financial workflows. The system runs natively against **UHPPOTE** door controller hardware through Python bindings, native Go-based `uhppoted-rest`, and a PostgreSQL-backed state synchronization pipeline.

The architecture employs an event-driven, database-first control plane: PostgreSQL serves as the operational system of record, while database triggers queue synchronization tasks that on-site edge processes push to physical door controllers in real time.

---

## Architecture Overview

```mermaid
flowchart LR
    Managers["Managers & Residents"]

    subgraph Cloud["Cloud Deployment: docker-compose.cloud.yaml"]
        Web["hoa-os-web<br/>Flask Dashboard & Management UI"]
        DB[("PostgreSQL<br/>System of Record")]
        SQL["Views, Triggers, & Functions"]
        GCalSync["GCal Sync Engine<br/>Two-Way Calendar Sync"]
        
        Web --> DB
        DB --- SQL
        GCalSync <--> DB
    end

    subgraph Site["Onsite Edge Deployment: docker-compose.edge.yaml"]
        subgraph EdgeRunner["hoa-os-edge (Unified Edge Runner)"]
            Watcher["Hourly Access Watcher<br/>Card & Time Profile Sync"]
            SwipeListener["Real-Time Swipe Listener<br/>UDP 60001 to t_keyswipes"]
            EdgeAPI["Edge Unlock API<br/>Authenticated HTTP :5001"]
        end
        
        Rest["hoa-os-uhppoted-rest<br/>Go uhppoted-rest on :8080"]
        Watchtower["Watchtower<br/>Auto-updater"]
        
        Watchtower -.->|"updates"| EdgeRunner
        Watchtower -.->|"updates"| Rest
    end

    Controllers["UHPPOTE Door Controllers"]
    Stripe["Stripe Payment Engine"]
    GoogleCal["Google Calendar API"]
    DocProc["Contract & Waiver Processing"]

    Managers --> Web
    Watcher <-->|"Protected PostgreSQL Connection<br/>Poll uhppoted.uhppoted_updates"| DB
    SwipeListener -->|"Insert Swipe Events"| DB
    Watcher -->|"Native UDP / REST"| Controllers
    Controllers -->|"Live UDP Datagrams"| SwipeListener
    Rest -->|"Local Hardware API"| Controllers
    Web -->|"Remote Unlock over Private VPN"| EdgeAPI
    EdgeAPI -->|"Native UDP open_door"| Controllers
    Web --> Stripe
    GCalSync <--> GoogleCal
    Web --> DocProc
```

---

## Edge + Cloud Deployment Topology

`HOA_OS` is architected as a hybrid deployment that cleanly separates central administration from physical on-site hardware control:

- **Cloud Site**: Runs centrally on a cloud virtual server or dedicated host. Houses the web dashboard (`hoa-os-web`), the PostgreSQL database (`postgres`), financial processing (Stripe), contract document validation, and Google Calendar synchronization.
- **Onsite Controller Site**: Runs at each physical clubhouse or facility on an edge gateway (e.g., Raspberry Pi 4/5 ARM64 or x86 mini-PC) connected to the local controller VLAN. Runs the unified `hoa-os-edge` service and the multi-arch `uhppoted-rest` daemon.

```text
Cloud Deployment Site                                   Onsite Controller Facility
+------------------------------+       +-----------------------------------------------+
| hoa-os-web                   |<----->| hoa-os-edge (Unified Edge Runner)             |
| Flask Dashboard & UI         |  VPN  | - Access Watcher (Hourly sync loop)           |
+------------------------------+       | - Real-Time Swipe Listener (UDP 60001)        |
| PostgreSQL Database          |<----->| - Edge Unlock API (Waitress HTTP :5001)       |
| System of Record (wntworth)  |  VPN  +-----------------------------------------------+
+------------------------------+       | hoa-os-uhppoted-rest (Go daemon on :8080)     |
                                       | Watchtower (Automatic container updater)      |
                                       +-----------------------+-----------------------+
                                                               |
                                                   Local Broadcast / UDP
                                                   (255.255.255.255:60000)
                                                               v
                                                +-------------------------------+
                                                | Physical UHPPOTE Controllers  |
                                                +-------------------------------+
```

### Network Boundaries and Security Controls

1. **Private Site-to-Cloud VPN**: All communication between cloud and edge transits an encrypted private network (e.g., WireGuard or OpenVPN).
2. **PostgreSQL Protection**: PostgreSQL is configured to bind strictly to the private VPN interface address (`POSTGRES_BIND_ADDRESS`). Port `5432` is never exposed directly to the public internet.
3. **Authenticated Edge API**: The cloud web application initiates remote door unlocks by issuing an HTTP `POST` to the edge service (`http://<edge-vpn-ip>:5001/unlock`). Requests require a shared bearer token (`EDGE_UNLOCK_TOKEN`). The edge API verifies the token and validates that the requested controller serial number and door ID exist in the PostgreSQL database before sending hardware datagrams.
4. **Host Networking on Edge**: The edge containers (`hoa-os-edge` and `hoa-os-uhppoted-rest`) run with Docker `network_mode: host` to allow broadcast discovery (`255.255.255.255:60000`) and capture direct UDP event packets on port `60001`.

---

## Scheduling & Google Calendar Synchronization

Clubhouse reservations and temporary access windows are central to the operational workflow of `HOA_OS`. The system ensures that confirmed reservations automatically grant door access strictly during the reservation window.

### 1. Google Calendar Two-Way Synchronization (`GCal_Integration`)
- **Integration Engine**: [`GCal_Integration/gcal_sync.py`](GCal_Integration/gcal_sync.py) and [`GCal_Integration/gcalendar_event.py`](GCal_Integration/gcalendar_event.py).
- **Authentication**: Connects to the Google Calendar API v3 using a Google Cloud Service Account JSON key (`config/service_account.json`).
- **Configurable Sync Modes**: Configured in `config/webapp.yaml` via `gcal.sync_mode` (or `GCAL_SYNC_MODE` env var):
  - `application`: Real-time push and poll managed directly by the web application processes.
  - `database`: Relies on database triggers to log calendar sync requirements.
  - `both`: Employs both application and database synchronization triggers.
  - `disabled`: Disables Google Calendar sync for local or offline testing.
- **Calendar Embedding**: Provides interactive full-calendar views and responsive embedded widgets in the resident portal ([`HOA_OS_Application/web_app/templates/calendar.html`](HOA_OS_Application/web_app/templates/calendar.html)).

### 2. Dynamic Access Windows, Event Time Profiles & FirstCard
- **Reservation Lifecycle**:
  1. A resident books a clubhouse reservation (1–3 time blocks, with optional previous-day **Early Set-up** for Block 3 `18:00–23:00`) through the web portal.
  2. For **Private Event** reservations, the scheduler is prompted to individually verify both assigned `keyfobids` via the **Keyfob ID Validation Modal** (paired with the **Keyfob IDs Validated** status switch) or explicitly accept the lock-out responsibility disclaimer; both outcomes are recorded atomically in `key_fobs.audit_logs` (`PRIVATE_EVENT_FOB_ACKNOWLEDGED` / `PRIVATE_EVENT_FOB_VALIDATION_REFUSED`) alongside `fobids_validated` on the reservation. Non-Private Event types bypass this check.
  3. Stripe captures the rental fee and authorizes or holds the security deposit.
  4. Rental contracts, rules agreements, and liability waivers are processed and verified.
  5. Status updates (`payment_made`, `deposit_on_file`, `agreement_received`) automatically propagate to any companion previous-day Early Set-up reservation row via [`db_manager.py`](HOA_OS_Application/web_app/db_manager.py).
- **Database Trigger Queuing**:
  - Statement-level triggers in [`init/11_uhppoted_updates_triggers.sql`](init/11_uhppoted_updates_triggers.sql) (and [`SQL/uhppoted_updates_triggers.sql`](SQL/uhppoted_updates_triggers.sql)) fire on `INSERT`, `UPDATE`, or `DELETE`:
    - `trg_keyfobs_uhppoted_updates` & `trg_property_group_permissions_uhppoted_updates` → queue `card`.
    - `trg_group_permissions_uhppoted_updates` → queues `static_time_profile` and `card`.
    - `trg_clubhouse_reservations_uhppoted_updates` → queues `event_time_profile`, `door_firstcard`, and `card` (scoped to `UPDATE OF` access-relevant columns only; updating `fobids_validated` does **not** fire the trigger or affect `uhppoted` views).

### 3. Private Event Keyfob ID Validation & Audit Workflow
Scheduling a **Private Event** reservation includes an operator verification workflow that is decoupled from UHPPOTE hardware access views and sync triggers:
- **Main Interface Switch (`Keyfob IDs Validated`)**: Shown for `Private Event` reservations (hidden/disabled for HOA event types: `Association Business`, `Board of Directors`, `Social Event`, `Maintenance`). Defaults to **OFF**, cannot be manually flipped **ON** without completing the modal, resets to **OFF** if the reserving address changes, and displays persisted `fobids_validated` status on existing reservation rows.
- **Validation Modal & Refusal Pop-Up**:
  - Submitting a Private Event with the switch **OFF** (or clicking the **OFF** switch) fetches the address's assigned `keyfobids` via `GET /api/properties/<property_id>/keyfobs` (or alias `GET /api/addresses/<property_id>/keyfobs`) and requires individual confirmation of both keyfob IDs before **Confirm & Continue** enables.
  - Selecting **Cancel** opens a lock-out responsibility disclaimer pop-up; choosing **Proceed & Schedule** still books the reservation with `fobids_validated: false` and `fob_validation_refused: true`.
- **REST API & Atomic Audit Trail**:
  - `POST /reservations`, `POST /api/reservations`, and `PUT /api/reservations/<reservation_id>` accept either a fully validated state (`fobids_validated: true` with `fob_1_acknowledged: true`, `fob_2_acknowledged: true`, and both `keyfobids`) or an explicit refusal (`fobids_validated: false`, `fob_validation_refused: true`), rejecting incomplete/conflicting Private Event payloads with HTTP `400 Bad Request`.
  - Within the same PostgreSQL transaction as the reservation write, `key_fobs.audit_logs` records `PRIVATE_EVENT_FOB_ACKNOWLEDGED` or `PRIVATE_EVENT_FOB_VALIDATION_REFUSED` with `reservation_id`, `property_id`, acknowledging/refusing `username`, `metadata` (`JSONB`), and UTC `TIMESTAMPTZ`.
- **Native UHPPOTE Views (`init/10_uhppoted.sql`)**:
  - **Static Time Profiles (`uhppoted.v_static_timeprofile`)**: Generates deterministic, allow-only time profiles (`profile_id` `2..99`) per controller from `key_fobs.group_permissions` (`WHERE allow = TRUE`).
  - **Event Time Profiles (`uhppoted.v_event_timeprofile`)**: Generates same-day reservation profiles (`profile_id` `101+`) in `America/New_York`, consolidating up to 3 booked blocks per `(property_id, door_id, reservation_date)` into UHPPOTE's `segment_1`, `segment_2`, and `segment_3`.
  - **Consolidated Card Permissions (`uhppoted.v_card_consolidated`)**: Resolves permissions **per door** across all groups assigned to a property (enforcing `0` across all doors for `Suspended` properties), merges active reservations, and grants `firstcard = True` on FirstCard-capable doors (`WW Clubhouse`) to active reservations and FirstCard-privileged static groups (**Board**, **Clubhouse / Pool Lead**, **Social Committee**).
  - **Door FirstCard Schedules (`uhppoted.v_door_firstcard`)**: Configures the door's FirstCard window spanning `MIN(from_time)` to `MAX(to_time)` on reservation days, and emits a disabled schedule (`00:00–00:00`, all weekdays `False`) on days with no active reservation so stale FirstCard windows are cleared from controller EEPROM.

---

## Package Layout & Container Granularity

`HOA_OS_Application` is organized into role-scoped subpackages so each container image bundles only its own code and dependencies (driven by `HOA_OS_BUILD_TARGET` in [`setup.py`](setup.py), split requirements files, and [`.dockerignore`](.dockerignore)):

| Subpackage | Role | Included In |
| :--- | :--- | :--- |
| `HOA_OS_Application/shared/` | Cross-role utilities (`utils.py`: config, `.env`/`.pgpass` DSN builder, logging, SSL/CIDR helpers) | All images |
| `HOA_OS_Application/web_app/` | Flask dashboard, role config, templates/static assets, `db_manager.py`, `db_migrations.py`, `ledger_manager.py`, `edge_client.py`, `deploy_triggers.py` | `Dockerfile.hoa-os-app` (`requirements_web.txt`) |
| `HOA_OS_Application/edge/` | Unified edge runner, watcher, UDP swipe listener, edge unlock API, UHPPOTE adapters, and hardware CLIs | `Dockerfile.edge` (`requirements_edge.txt`, multi-stage runtime with no compilers) |
| `HOA_OS_Application/archive/` | Deprecated legacy BeSeen scripts & clients | Local dev only (excluded from all container builds) |

---

## Core System Components

### 1. Unified Edge Runner (`HOA_OS_Application/edge/edge_runner.py`)
Deployed onsite via [`docker-compose.edge.yaml`](docker-compose.edge.yaml) in the `hoa-os-edge` service (`hoa_os_edge`). Combines three services into a single supervised process:

- **Hourly Access Watcher ([`HOA_OS_Application/edge/watcher.py`](HOA_OS_Application/edge/watcher.py))**:
  - Dynamically discovers active controllers from `door_controller.controller`.
  - Synchronizes controller hardware RTC clocks to `America/New_York` on startup, daily rollover, and DST transitions.
  - Re-evaluates PostgreSQL connections with resilient reconnection logic (`autocommit = True`).
  - Polls `uhppoted.uhppoted_updates` (Tier 1) in strict dependency order (`static_time_profile` → `event_time_profile` → `door_firstcard` → `card`) and runs daily Tier 2 event rollovers.
  - Serializes payloads via `uhppoted.v_view_to_json_filtered()`, pushes updates to physical controllers, and performs read-back state verification with retry/backoff in [`DoorControllerAdapter.py`](HOA_OS_Application/edge/DoorControllerAdapter.py).
  - Calls `refresh_tasklist` on the hardware so FirstCard updates take effect immediately.
  - Poll interval is configurable via `WATCHER_POLL_INTERVAL` (defaults to 3600s / 1 hour).
- **Real-Time Swipe Listener ([`HOA_OS_Application/edge/realtime_swipe_listener.py`](HOA_OS_Application/edge/realtime_swipe_listener.py))**:
  - Binds to UDP port `60001` to capture broadcast event notifications dispatched by UHPPOTE boards.
  - Decodes binary event packets into controller serial number, card number, door ID, granted/denied status, and timestamp.
  - Immediately persists swipe logs into `door_controller.t_keyswipes` in PostgreSQL.
  - **Double-Swipe & Early-Close Lock Detection ([`HOA_OS_Application/edge/double_swipe_lock.py`](HOA_OS_Application/edge/double_swipe_lock.py))**:
    - Automatically monitors swipes for early-close gestures during active events / reservations when doors are set to `NORMALLY_OPEN` (mode 1).
    - If an authorized resident double-swipes on the door within 5 seconds (or a designated manager card swipes once), the system immediately issues a `set_door_control` command resetting the door to `CONTROLLED` mode (mode 3), engaging the physical lock.
    - All lock executions are recorded in `key_fobs.audit_logs`.
- **Edge Unlock API ([`HOA_OS_Application/edge/edge_api.py`](HOA_OS_Application/edge/edge_api.py))**:
  - Production-ready Waitress WSGI HTTP server listening on port `5001`.
  - Accepts authenticated unlock commands from `hoa-os-web` and executes `uhppote.open_door` directly over local UDP.

### 2. Multi-Arch Go REST Daemon (`Dockerfile.edge` / `uhppoted-rest`)
- Built directly from official upstream Go source code ([Codeberg `uhppoted-rest`](https://codeberg.org/uhppoted/uhppoted-rest.git)).
- Compiled for multi-arch compatibility (`linux/amd64` and `linux/arm64` for Raspberry Pi).
- Runs on port `8080` to provide standard REST endpoints for hardware inspection and controller configuration.

### 3. Controller Hardware Inspection & Conformance Utilities
- **[`HOA_OS_Application/edge/query_controller_cards.py`](HOA_OS_Application/edge/query_controller_cards.py)**:
  - Query total card count on a controller, inspect a specific card's validity range, door profile IDs, and FirstCard flags, or dump all cards stored in non-volatile memory.
- **[`HOA_OS_Application/edge/query_time_profiles.py`](HOA_OS_Application/edge/query_time_profiles.py)**:
  - Query a specific time profile slot (`2..254`) or scan and display all configured static (`2..99`) and event (`101+`) time profiles on a controller.
- **[`HOA_OS_Application/edge/sync_controller_time.py`](HOA_OS_Application/edge/sync_controller_time.py)**:
  - Inspect and synchronize controller hardware RTC clocks to `America/New_York`.
- **[`HOA_OS_Application/edge/verify_conformance.py`](HOA_OS_Application/edge/verify_conformance.py)**:
  - End-to-end physical conformance and deployment verification CLI validating triggers, views, hardware card/profile state, and audit logs.

### 4. Fob Maintenance & Deprecation Notice
- **`trim_fobs.py` Deprecation**:
  - Legacy `trim_fobs.py` has been deprecated and moved to [`HOA_OS_Application/archive/trim_fobs.py`](HOA_OS_Application/archive/trim_fobs.py).
  - Fob expiration and access revocations are now handled directly through database triggers on `keyfobs` and native UHPPOTE card start/end validity dates.

---

## Configuration

Non-sensitive PostgreSQL connection metadata is managed via `.env` (`PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSFILE`), database authentication is handled securely via `.pgpass`, and application behavior is configured in role-specific YAML files under `config/`.

### PostgreSQL Configuration (`.env` & `.pgpass`)

1. Copy [`.env.example`](.env.example) to `.env` and set your non-sensitive PostgreSQL connection parameters (no passwords):
   ```env
   PGHOST=localhost
   PGPORT=5432
   PGDATABASE=your_database
   PGUSER=your_username
   PGPASSFILE=.pgpass
   ```
2. Copy [`.pgpass.example`](.pgpass.example) to `.pgpass`, fill in the `hostname:port:database:username:password` entries, and restrict permissions so `libpq` accepts the file:
   ```bash
   cp .pgpass.example .pgpass
   chmod 600 .pgpass
   ```
   Both `.env` and `.pgpass` are excluded in `.gitignore` and `.dockerignore`. Docker Compose services mount `./.pgpass:/app/.pgpass:ro` and build passwordless DSNs automatically via `HOA_OS_Application.shared.utils.build_postgres_dsn()`.
   - **Non-root container UID permissions (`hoa-os-web`)**: Because `hoa-os-web` runs as non-root `USER doorcontroller`, a host-owned `0600` `.pgpass` may be unreadable across UIDs. On shared hosts, set `chown <host_user>:<doorcontroller_gid> .pgpass && chmod 640 .pgpass` (or `0644` on dedicated single-tenant hosts). `ensure_pgpass_ready()` in [`utils.py`](HOA_OS_Application/shared/utils.py) automatically stages a private `0600` copy in `/tmp/.pgpass_<uid>` owned by the container user, normalizes CRLF line endings, and re-syncs automatically whenever the host `.pgpass` file changes.

### Role-Specific Configuration Files

- **[`config/edge.yaml`](config/edge.yaml)**: Configuration for on-site edge gateways.
- **[`config/webapp.yaml`](config/webapp.yaml)**: Configuration for cloud web dashboard, Google Calendar, Stripe, and SSL.

Configuration lookup priority:
1. File explicitly pointed to by `APP_CONFIG_FILE`.
2. Role selected by `HOA_OS_MODE` (`edge` loads `config/edge.yaml`; other values load `config/webapp.yaml`).

### Configuration Structure

#### Edge Configuration (`config/edge.yaml`)
```yaml
app_name: HOA_OS
environment: production
version: 0.1.0

settings:
  # PostgreSQL connection metadata (PGHOST, PGPORT, PGDATABASE, PGUSER) is loaded from .env;
  # authentication is handled securely via .pgpass (PGPASSFILE).

uhppoted:
  bind: "0.0.0.0"
  broadcast: "255.255.255.255:60000"

clubhouse:
  door_id: 3
```

#### Web Application Configuration (`config/webapp.yaml`)
```yaml
app_name: HOA_OS
environment: production
version: 0.1.0

settings:
  log_level: INFO
  # PostgreSQL connection metadata (PGHOST, PGPORT, PGDATABASE, PGUSER) is loaded from .env;
  # authentication is handled securely via .pgpass (PGPASSFILE).

gcal:
  sync_mode: application  # Options: application, database, both, disabled
  service_account_file: config/service_account.json
  calendar_id: <google_calendar_id>
  timezone: America/New_York

ssl:
  enabled: false
  cert_file: config/certs/server.crt
  key_file: config/certs/server.key

clubhouse:
  door_id: 3
```

### Environment Variables

| Variable | Description | Typical Value / Default |
| :--- | :--- | :--- |
| `PGHOST` | PostgreSQL server hostname or VPN IP (`.env`) | `192.168.51.250` or `postgres` |
| `PGPORT` | PostgreSQL server port (`.env`) | `5432` |
| `PGDATABASE` | PostgreSQL database name (`.env`) | `wntworth_db` |
| `PGUSER` | PostgreSQL username (`.env`) | `wentworth_user` |
| `PGPASSFILE` | Path to libpq `.pgpass` credentials file (`.env` / container mount) | `.pgpass` or `/app/.pgpass` |
| `POSTGRES_PASSWORD_FILE` | Optional Docker secret file path for initial `postgres` container bootstrap | `/run/secrets/postgres_password` |
| `DATABASE_URL` | Optional full PostgreSQL DSN override (takes precedence over `PG*` if set) | *(unset by default)* |
| `APP_CONFIG_DIR` | Directory containing YAML configuration files | `/app/config` |
| `APP_CONFIG_FILE` | Explicit path or filename to YAML config file | `edge.yaml` or `webapp.yaml` |
| `HOA_OS_MODE` | Selects config profile: `edge` loads `edge.yaml`; others load `webapp.yaml` | `edge` or `cloud` |
| `AUTO_APPLY_MIGRATIONS` | Run checksum-tracked `init/*.sql` migrations automatically on `hoa_os_web` startup | `true` |
| `CONTROLLER_TIMEZONE` | Timezone used for UHPPOTE controller RTC synchronization and swipe timestamps | `America/New_York` |
| `POSTGRES_BIND_ADDRESS` | Interface address for PostgreSQL listener in cloud container | `<db_ip_address>` (VPN IP) |
| `EDGE_UNLOCK_URL` | Cloud web app URL pointing to edge unlock endpoint | `http://<edge-vpn-ip>:5001` |
| `EDGE_UNLOCK_TOKEN` | Shared secret bearer token for remote door unlock requests | Strong random secret |
| `EDGE_API_BIND` | Local interface address for the edge unlock API | `0.0.0.0` (all interfaces) or VPN IP |
| `EDGE_API_PORT` | Port for the edge unlock API | `5001` |
| `UHPPOTE_BIND` | Local interface address for UHPPOTE UDP sockets | `0.0.0.0` |
| `UHPPOTE_BROADCAST` | Broadcast destination address and port for controller commands | `255.255.255.255:60000` |
| `UHPPOTE_LISTEN` | UDP socket for listening to swipe datagrams | `0.0.0.0:60001` |
| `WATCHER_POLL_INTERVAL` | Polling frequency for watcher loop in seconds | `3600` (1 hour) |
| `GCAL_SYNC_MODE` | Google Calendar synchronization strategy | `application` |
| `GOOGLE_SERVICE_ACCOUNT_FILE`| Path to Google Cloud service account JSON credentials | `config/service_account.json` |
| `CALENDAR_ID` | Google Calendar identifier | `primary` or calendar email |
| `GCAL_TIMEZONE` | Timezone for calendar synchronization | `America/New_York` |
| `DOUBLE_SWIPE_ENABLED` | Enable double-swipe and early-close lock monitoring | `true` |
| `DOUBLE_SWIPE_WINDOW` | Time window in seconds to detect consecutive swipes | `5.0` |
| `DOUBLE_SWIPE_COOLDOWN`| Cooldown in seconds before another lock on the same door | `5.0` |
| `DOUBLE_SWIPE_MANAGER_CARDS`| Comma-separated card numbers for instant early close | `999999` |
| `TZ` | System timezone for all containers | `America/New_York` |

---

## Database Architecture & SQL Files

The PostgreSQL database enforces the operational rules, auditing, and hardware synchronization payloads.

### Initialization Scripts (`init/`)

| File | Purpose |
| :--- | :--- |
| `init/01_init_db.sql` | Primary table schema definitions (`t_keyswipes`, `t_keyfobs`, `t_doors`, etc.). |
| `init/02_f_get_runtimes.sql` | Functions calculating controller execution times and reservation schedule windows. |
| `init/03_fob_sync_trigger.sql` | Baseline fob synchronization triggers. |
| `init/04_observability.sql` | Metrics, health tracking, and observability logging tables. |
| `init/05_f_get_permissions.sql` | Stored procedures deriving expected permissions per fob and door CIDR. |
| `init/06_gcal_sync_trigger.sql` | Triggers synchronizing calendar events with temporal door permissions. |
| `init/07_v_export_runtimes.sql` | Deprecated view for legacy export compatibility. |
| `init/08_f_get_group_for_runtime.sql` | Group mapping and runtime permission lookup functions. |
| `init/09_create_reservation_tables.sql` | Clubhouse reservations, deposit ledgers, and rental fee tables. |
| `init/10_uhppoted.sql` | Idempotent UHPPOTE schema, `uhppoted.uhppoted_updates`, `v_static_timeprofile`, `v_event_timeprofile`, `v_card_consolidated`, `v_door_firstcard`, and `bigint`-compatible controller helper functions. |
| `init/11_uhppoted_updates_triggers.sql` | Idempotent statement-level triggers queueing `card`, `static_time_profile`, `event_time_profile`, and `door_firstcard` updates (scoping reservation `UPDATE OF` to access-relevant columns, excluding `fobids_validated`) plus metadata timestamp triggers. |
| `init/12_card_sync_outbox.sql` | Outbox queue table and LISTEN/NOTIFY triggers for asynchronous card sync. |
| `init/13_audit_logs_metadata.sql` | Adds `fobids_validated` to `key_fobs.clubhouse_reservations` and structured `reservation_id`, `property_id`, and `metadata JSONB` columns to `key_fobs.audit_logs`. |

### Automatic Schema Migrations (`HOA_OS_Application/web_app/db_migrations.py`)

Because PostgreSQL only executes `/docker-entrypoint-initdb.d/*.sql` when initializing a brand-new `postgres_data` volume, `hoa-os-web` runs an automatic, checksum-tracked migration check on startup via [`db_migrations.py`](HOA_OS_Application/web_app/db_migrations.py):

- **Baked into the image**: [`Dockerfile.hoa-os-app`](Dockerfile.hoa-os-app) copies `init/` into `/app/init` (and `docker-compose.cloud.yaml` does not bind-mount a host `./init` folder over it).
- **SHA-256 tracking**: Incremental scripts (`02_*.sql` through `13_*.sql`, skipping bootstrap `01_init_db.sql`) are tracked in `public.schema_migrations`. Any new or modified SQL file is applied automatically on container boot under a PostgreSQL advisory lock (`pg_advisory_lock`).
- **Automatic hardware re-sync**: Whenever `10_uhppoted.sql` is applied or updated, the migration runner automatically queues `static_time_profile`, `event_time_profile`, `door_firstcard`, and `card` updates in `uhppoted.uhppoted_updates` so `hoa-os-edge` pushes the updated schedules to all controllers.
- **Zero-touch Watchtower upgrades**: When Watchtower (`nickfedor/watchtower:latest`) pulls a new `ghcr.io/ebpowell/hoa_os/hoa-os-app:latest` image and restarts `hoa-os-web`, schema updates apply automatically with no manual `psql` steps. Set `AUTO_APPLY_MIGRATIONS=false` to disable.

### UHPPOTE Schema & Triggers (`SQL/`)

| File | Purpose |
| :--- | :--- |
| [`SQL/uhppoted.sql`](SQL/uhppoted.sql) | Standalone reference copy of the UHPPOTE integration schema, views, and helper functions (kept in sync with `init/10_uhppoted.sql`). |
| [`SQL/uhppoted_updates_triggers.sql`](SQL/uhppoted_updates_triggers.sql) | Standalone reference copy of the `uhppoted.uhppoted_updates` triggers (kept in sync with `init/11_uhppoted_updates_triggers.sql`). |
| `SQL/archive/` | Archived and deprecated legacy SQL files. |

---

## Operational Entry Points & CLI

When installed or run via Python, the following entry points are available:

```bash
# Start Flask web management dashboard
hoa_os_web

# Run unified edge runner (Watcher + Real-Time Swipe Listener + Edge Unlock API)
hoa_os_edge
# or:
python3 -m HOA_OS_Application.edge.edge_runner

# Run hourly access watcher loop independently
python3 -m HOA_OS_Application.edge.watcher

# Run real-time swipe event listener independently (UDP 60001)
python3 -m HOA_OS_Application.edge.realtime_swipe_listener

# Standalone double-swipe & early-close lock utility
python3 -m HOA_OS_Application.edge.double_swipe_lock --controller <controller_sn> --door 1 --lock

# Query cards stored in controller non-volatile memory
python3 -m HOA_OS_Application.edge.query_controller_cards <controller_serial_no>
python3 -m HOA_OS_Application.edge.query_controller_cards <controller_serial_no> --card 123456
python3 -m HOA_OS_Application.edge.query_controller_cards <controller_serial_no> --dump

# Query time profile slots programmed on a controller
python3 -m HOA_OS_Application.edge.query_time_profiles <controller_serial_no>
python3 -m HOA_OS_Application.edge.query_time_profiles <controller_serial_no> --profile 2

# Synchronize controller hardware RTC clock to America/New_York
python3 -m HOA_OS_Application.edge.sync_controller_time --all

# Run physical conformance and deployment verification checks
python3 -m HOA_OS_Application.edge.verify_conformance

# Push reservations from PostgreSQL to Google Calendar
python3 -m GCal_Integration.gcalendar_event

# Run incremental checksum-tracked SQL migrations manually
python3 -c "from HOA_OS_Application.web_app.db_migrations import apply_migrations; apply_migrations()"

# Deploy all init SQL scripts (legacy full-apply CLI)
deploy_triggers
```

---

## Deployment & Setup

### Prerequisites (`.env` & `.pgpass`)
Before starting any stack, create your local `.env` and `.pgpass` files from the provided templates:
```bash
cp .env.example .env
cp .pgpass.example .pgpass
chmod 600 .pgpass
# Edit .env (PGHOST, PGPORT, PGDATABASE, PGUSER) and .pgpass with your environment's values
```

### 1. Hybrid Cloud & Edge Deployment

#### Cloud Deployment (`docker-compose.cloud.yaml`)
Start the central web application, database, and Watchtower updater:
```bash
docker compose -f docker-compose.cloud.yaml up -d --build
```
- Spawns `hoa-os-web` on port `5000`, `hoa-os-postgres` on port `5432`, and `hoa-os-watchtower` (`nickfedor/watchtower:latest`).
- PostgreSQL binds to the private VPN IP defined by `POSTGRES_BIND_ADDRESS`.
- `hoa-os-web` connects using `PGHOST`/`PGPORT`/`PGDATABASE`/`PGUSER` from `.env` and `./.pgpass:/app/.pgpass:ro`, and automatically applies any pending/modified `init/*.sql` migrations on startup (`AUTO_APPLY_MIGRATIONS=true`).
- Configure `EDGE_UNLOCK_URL` to point across the VPN to `http://<edge-vpn-ip>:5001`.

#### Edge Deployment (`docker-compose.edge.yaml`)
Deploy on the on-site gateway (Raspberry Pi or mini-PC on controller LAN):
```bash
docker compose -f docker-compose.edge.yaml up -d --build
```
- Spawns:
  - `hoa-os-uhppoted-rest`: Go REST daemon on port `8080` (host networking).
  - `hoa-os-edge`: Unified Edge Runner (Watcher, Swipe Listener, Unlock API on port `5001`).
  - `hoa-os-watchtower`: Automated image updater polling GitHub Container Registry (GHCR).
- Set `PGHOST` (cloud VPN IP), `PGPORT`, `PGDATABASE`, and `PGUSER` in `.env`, and provide matching credentials in `.pgpass` (`chmod 600 .pgpass`).
- Configure `EDGE_UNLOCK_TOKEN` with the identical secret used in the cloud stack.

### 2. Local Full-Stack Development (`docker-compose.local-v2.yaml`)
Spins up an integrated development environment with web app, database, edge runner, and REST daemon on a single machine:
```bash
docker compose -f docker-compose.local-v2.yaml up -d --build
```

### 3. Running Locally in a Virtual Environment

```bash
# Create and activate virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies and project in editable mode
pip install -r requirements.txt
pip install -e .

# Run test suite
python3 -m unittest discover tests
```

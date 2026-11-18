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
- **Integration Engine**: [GCal_Integration/gcal_sync.py](file:///home/ebpowell/GIT_REPO/HOA_OS/GCal_Integration/gcal_sync.py) and [GCal_Integration/gcalendar_event.py](file:///home/ebpowell/GIT_REPO/HOA_OS/GCal_Integration/gcalendar_event.py).
- **Authentication**: Connects to the Google Calendar API v3 using a Google Cloud Service Account JSON key (`config/service_account.json`).
- **Configurable Sync Modes**: Configured in `config/webapp.yaml` via `gcal.sync_mode` (or `GCAL_SYNC_MODE` env var):
  - `application`: Real-time push and poll managed directly by the web application processes.
  - `database`: Relies on database triggers to log calendar sync requirements.
  - `both`: Employs both application and database synchronization triggers.
  - `disabled`: Disables Google Calendar sync for local or offline testing.
- **Calendar Embedding**: Provides interactive full-calendar views and responsive embedded widgets in the resident portal ([HOA_OS_Application/web_app/templates/calendar.html](file:///home/ebpowell/GIT_REPO/HOA_OS/HOA_OS_Application/web_app/templates/calendar.html)).

### 2. Dynamic Access Windows & Event Time Profiles
- **Reservation Lifecycle**:
  1. A resident books a clubhouse reservation through the web portal.
  2. Stripe captures the rental fee and authorizes or holds the security deposit.
  3. Rental contracts, rules agreements, and liability waivers are processed and verified.
  4. The reservation is inserted into `key_fobs.clubhouse_reservations`.
- **Database Trigger Queuing**:
  - The trigger `trg_uhppoted_updates_clubhouse_reservations` in [SQL/uhppoted_updates_triggers.sql](file:///home/ebpowell/GIT_REPO/HOA_OS/SQL/uhppoted_updates_triggers.sql) automatically executes upon `INSERT`, `UPDATE`, or `DELETE`.
  - Queues two sync actions into `uhppoted.uhppoted_updates`:
    - `event_time_profile`: Configures temporary controller time profiles (slots 2–16) bounded by the reservation start and end times.
    - `door_firstcard`: Configures first-card unlock rules allowing resident badges to unlock the facility during the reservation.
- **Runtime Calculations**:
  - [init/02_f_get_runtimes.sql](file:///home/ebpowell/GIT_REPO/HOA_OS/init/02_f_get_runtimes.sql) and [init/08_f_get_group_for_runtime.sql](file:///home/ebpowell/GIT_REPO/HOA_OS/init/08_f_get_group_for_runtime.sql) compute execution times and group access blocks.
  - When the event concludes, the watcher deactivates or clears the event profile on the controller hardware, revoking temporal access without requiring manual intervention.

---

## Core System Components

### 1. Unified Edge Runner (`HOA_OS_Application/edge_runner.py`)
Deployed onsite via [docker-compose.edge.yaml](file:///home/ebpowell/GIT_REPO/HOA_OS/docker-compose.edge.yaml) in the `hoa-os-edge` service. Combines three services into a single supervised process:

- **Hourly Access Watcher ([HOA_OS_Application/watcher.py](file:///home/ebpowell/GIT_REPO/HOA_OS/HOA_OS_Application/watcher.py))**:
  - Dynamically discovers active controllers from `door_controller.door`.
  - Re-evaluates PostgreSQL connections with resilient reconnection logic.
  - Polls `uhppoted.v_synch_changes` for pending changes (`card`, `static_time_profile`, `event_time_profile`, `first_card`).
  - Serializes payloads via `uhppoted.v_view_to_json_filtered()` and pushes changes to physical controllers.
  - Calls `refresh_tasklist` on the hardware so updates take effect immediately.
  - Poll interval is configurable via `WATCHER_POLL_INTERVAL` (defaults to 3600s / 1 hour).
- **Real-Time Swipe Listener ([HOA_OS_Application/realtime_swipe_listener.py](file:///home/ebpowell/GIT_REPO/HOA_OS/HOA_OS_Application/realtime_swipe_listener.py))**:
  - Binds to UDP port `60001` to capture broadcast event notifications dispatched by UHPPOTE boards.
  - Decodes binary event packets into controller serial number, card number, door ID, granted/denied status, and timestamp.
  - Immediately persists swipe logs into `door_controller.t_keyswipes` in PostgreSQL.
  - **Double-Swipe & Early-Close Lock Detection ([HOA_OS_Application/double_swipe_lock.py](file:///home/ebpowell/GIT_REPO/HOA_OS/HOA_OS_Application/double_swipe_lock.py))**:
    - Automatically monitors swipes for early-close gestures during active events / reservations when doors are set to `NORMALLY_OPEN` (mode 1).
    - If an authorized resident double-swipes on the door within 5 seconds (or a designated manager card swipes once), the system immediately issues a `set_door_control` command resetting the door to `CONTROLLED` mode (mode 3), engaging the physical lock.
    - All lock executions are recorded in `key_fobs.audit_logs`.
- **Edge Unlock API ([HOA_OS_Application/edge_api.py](file:///home/ebpowell/GIT_REPO/HOA_OS/HOA_OS_Application/edge_api.py))**:
  - Production-ready Waitress WSGI HTTP server listening on port `5001`.
  - Accepts authenticated unlock commands from `hoa-os-web` and executes `uhppote.open_door` directly over local UDP.

### 2. Multi-Arch Go REST Daemon (`Dockerfile.edge` / `uhppoted-rest`)
- Built directly from official upstream Go source code ([Codeberg `uhppoted-rest`](https://codeberg.org/uhppoted/uhppoted-rest.git)).
- Compiled for multi-arch compatibility (`linux/amd64` and `linux/arm64` for Raspberry Pi).
- Runs on port `8080` to provide standard REST endpoints for hardware inspection and controller configuration.

### 3. Controller Hardware Inspection Utilities
- **[HOA_OS_Application/query_controller_cards.py](file:///home/ebpowell/GIT_REPO/HOA_OS/HOA_OS_Application/query_controller_cards.py)**:
  - Query total card count on a controller.
  - Lookup specific card number access permissions and date ranges.
  - Dump all active cards stored in controller non-volatile memory.
- **[HOA_OS_Application/query_time_profiles.py](file:///home/ebpowell/GIT_REPO/HOA_OS/HOA_OS_Application/query_time_profiles.py)**:
  - Query specific time profile slot configuration (slots 1–16).
  - Scan and display all active, programmed time profile slots on a controller.

### 4. Fob Maintenance & Deprecation Notice
- **`trim_fobs.py` Deprecation**:
  - Legacy `trim_fobs.py` has been deprecated and moved to [HOA_OS_Application/archive/trim_fobs.py](file:///home/ebpowell/GIT_REPO/HOA_OS/HOA_OS_Application/archive/trim_fobs.py).
  - Fob expiration and access revocations are now handled directly through database triggers on `keyfobs` and native UHPPOTE card start/end validity dates.

---

## Configuration

Configuration is managed using role-specific YAML files located in `config/`, augmented by environment variable overrides.

### Role-Specific Configuration Files

- **[config/edge.yaml](file:///home/ebpowell/GIT_REPO/HOA_OS/config/edge.yaml)**: Configuration for on-site edge gateways.
- **[config/webapp.yaml](file:///home/ebpowell/GIT_REPO/HOA_OS/config/webapp.yaml)**: Configuration for cloud web dashboard, Google Calendar, Stripe, and SSL.

Configuration lookup priority:
1. File explicitly pointed to by `APP_CONFIG_FILE`.
2. Role selected by `HOA_OS_MODE` (`edge` loads `config/edge.yaml`; other values load `config/webapp.yaml`).
3. Default path `config/config.yaml`.

### Configuration Structure

#### Edge Configuration (`config/edge.yaml`)
```yaml
app_name: HOA_OS
environment: production
version: 0.1.0

settings:
  # Connection string to PostgreSQL over private VPN
  postgres_connect_string: "host=192.168.51.250 dbname=wntworth_db user=wentworth_user password=ww_s3cret"

uhppoted:
  bind: "0.0.0.0"
  broadcast: "255.255.255.255:60000"
  listen: "0.0.0.0:60001"
```

#### Web Application Configuration (`config/webapp.yaml`)
```yaml
app_name: HOA_OS
environment: production
version: 0.1.0

settings:
  log_level: INFO
  postgres_connect_string: "host=192.168.51.250 dbname=wntworth_db user=wentworth_user password=ww_s3cret"
  api_server:
    host: wentworthhoa.ddns.net
    port: 5005
    key: secret_api_key

gcal:
  sync_mode: application  # Options: application, database, both, disabled
  service_account_file: config/service_account.json
  calendar_id: fe1dd15ae5db62a39bf4b930895a9d52462e94dea1062870dfdfb93678caf379@group.calendar.google.com
  timezone: America/New_York

ssl:
  enabled: false
  cert_file: config/certs/server.crt
  key_file: config/certs/server.key
```

### Environment Variables

| Variable | Description | Typical Value / Default |
| :--- | :--- | :--- |
| `APP_CONFIG_DIR` | Directory containing YAML configuration files | `/app/config` |
| `APP_CONFIG_FILE` | Explicit path or filename to YAML config file | `edge.yaml` or `webapp.yaml` |
| `HOA_OS_MODE` | Selects config profile: `edge` loads `edge.yaml`; others load `webapp.yaml` | `edge` or `cloud` |
| `DATABASE_URL` | PostgreSQL URL override for the web application | `postgresql://user:pass@host:5432/db` |
| `POSTGRES_USER` | PostgreSQL username | `wentworth_user` |
| `POSTGRES_PASSWORD` | PostgreSQL password | `ww_s3cret` |
| `POSTGRES_DB` | PostgreSQL database name | `wntworth_db` |
| `POSTGRES_BIND_ADDRESS` | Interface address for PostgreSQL listener in cloud container | `192.168.51.250` (VPN IP) |
| `EDGE_UNLOCK_URL` | Cloud web app URL pointing to edge unlock endpoint | `http://192.168.51.100:5001` |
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

### UHPPOTE Schema & Triggers (`SQL/`)

| File | Purpose |
| :--- | :--- |
| [SQL/uhppoted.sql](file:///home/ebpowell/GIT_REPO/HOA_OS/SQL/uhppoted.sql) | Core UHPPOTE integration schema: `uhppoted.uhppoted_updates`, `v_card_consolidated`, `v_static_timeprofile`, `v_event_timeprofile`, `v_door_firstcard`, and payload serializer `v_view_to_json_filtered()`. |
| [SQL/uhppoted_updates_triggers.sql](file:///home/ebpowell/GIT_REPO/HOA_OS/SQL/uhppoted_updates_triggers.sql) | Statement-level triggers queuing sync changes on `key_fobs.keyfobs` (`card`), `key_fobs.group_permissions` (`static_time_profile`), and `key_fobs.clubhouse_reservations` (`event_time_profile`, `door_firstcard`). |
| `SQL/archive/` | Archived and deprecated legacy SQL files. |

---

## Operational Entry Points & CLI

When installed or run via Python, the following entry points are available:

```bash
# Start Flask web management dashboard
hoa_os_web

# Run unified edge runner (Watcher + Real-Time Swipe Listener + Edge Unlock API)
python3 -m HOA_OS_Application.edge_runner

# Run hourly access watcher loop independently
python3 -m HOA_OS_Application.watcher

# Run real-time swipe event listener independently (UDP 60001)
python3 -m HOA_OS_Application.realtime_swipe_listener

# Standalone double-swipe & early-close lock utility
python3 -m HOA_OS_Application.double_swipe_lock --controller <controller_sn> --door 1 --lock

# Query cards stored in controller non-volatile memory
python3 -m HOA_OS_Application.query_controller_cards <controller_serial_no>
python3 -m HOA_OS_Application.query_controller_cards <controller_serial_no> --card 123456
python3 -m HOA_OS_Application.query_controller_cards <controller_serial_no> --dump

# Query time profile slots programmed on a controller
python3 -m HOA_OS_Application.query_time_profiles <controller_serial_no>
python3 -m HOA_OS_Application.query_time_profiles <controller_serial_no> --profile 2

# Push reservations from PostgreSQL to Google Calendar
python3 -m GCal_Integration.gcalendar_event

# Deploy database triggers and schema updates
deploy_triggers
```

---

## Deployment & Setup

### 1. Hybrid Cloud & Edge Deployment

#### Cloud Deployment (`docker-compose.cloud.yaml`)
Start the central web application and database:
```bash
docker compose -f docker-compose.cloud.yaml up -d --build
```
- Spawns `hoa-os-web` on port `5000` and `postgres` on port `5432`.
- PostgreSQL binds to the private VPN IP defined by `POSTGRES_BIND_ADDRESS`.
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
- Set `settings.postgres_connect_string` in `config/edge.yaml` to point over the VPN to the cloud database.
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

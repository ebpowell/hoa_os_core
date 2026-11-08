# HOA_OS — Homeowners Association Door Controller & Operations System

HOA_OS is an HOA operations platform for access control, reservations, and resident administration. The system now runs against UHPPOTE hardware through the `uhppoted` Python integration and a PostgreSQL-backed state model, rather than relying on a BeSeen-specific controller layer.

This README reflects the backend refactor that moved `HOA_OS` onto a UHPPOTED-driven control plane, including database-triggered synchronization, controller-side card/time-profile provisioning, and the watcher-based pipeline that pushes database changes to the hardware layer.

---

## Architecture Overview

```mermaid
flowchart LR
    Managers[Managers and residents]

    subgraph Cloud["Cloud deployment: docker-compose.cloud.yaml"]
        Web[hoa-os-web<br/>Flask dashboard and application]
        WebBinding[UHPPOTED Python binding<br/>in web process]
        DB[(PostgreSQL<br/>system of record)]
        SQL[Views, triggers, and functions]
        Web --> DB
        DB --- SQL
        Web --> WebBinding
    end

    subgraph Site["Onsite deployment: docker-compose.edge.yaml"]
        Edge[edge-sync<br/>database watcher]
        EdgeBinding[UHPPOTED Python bindings<br/>watcher card and profile sync]
        Trim[trim_fobs CLI<br/>on-demand reconciliation]
        Rest[uhppoted-rest<br/>HTTP API on port 8080]
        EdgeAPI[edge-api<br/>authenticated unlock endpoint]
        Updates[Watchtower]
        Edge --> EdgeBinding
        Trim --> EdgeBinding
        Updates -. updates .-> Edge
        Updates -. updates .-> Rest
    end

    Controllers[UHPPOTE door controllers]
    Stripe[Stripe]
    Calendar[Google Calendar]
    Documents[Document processing]

    Managers --> Web
    Edge <-->|Protected PostgreSQL connection<br/>poll changes and read expected state| DB
    Trim -->|read expected controller cards| DB
    EdgeBinding -->|Local UDP| Controllers
    Rest -->|Local controller API| Controllers
    Web -->|Unlock request over private VPN| EdgeAPI
    EdgeAPI --> EdgeBinding
    Web --> Stripe
    Web --> Calendar
    Web --> Documents
```

Remote unlocks are sent from `hoa-os-web` to the authenticated `edge-api` endpoint over the private site VPN. The edge service verifies the shared bearer token and confirms the controller/door pair exists in PostgreSQL before issuing the UHPPOTED command locally.

---

## What changed in the backend

The backend has been substantially reworked to support the UHPPOTED model.

### 1. Controller abstraction moved from legacy BeSeen calls to UHPPOTE primitives
The old controller interaction model depended on a BeSeen-specific API layer. That logic has been replaced by the UHPPOTE stack centered on:

- `uhppoted` Python bindings
- `uhppote.Uhppote`
- `uhppoted.structs` data types for door modes, time profiles, and cards
- direct controller calls such as `set_time_profile`, `set_firstcard`, `put_card`, and `refresh_tasklist`

The controller adapter layer now lives in `HOA_OS_Application/lib/DoorControllerAdapter.py` and is built around `UhppoteRestProvider`.

### 2. Database-driven change propagation is now a first-class backend process
Rather than treating the controller as the source of truth, the backend now treats PostgreSQL as the operational system of record and pushes changes to the UHPPOTE controller layer when approved database records change.

The watcher process in `HOA_OS_Application/watcher.py`:

- polls `uhppoted.v_synch_changes`
- extracts the relevant record types (`card`, `static_time_profile`, `event_time_profile`, `first_card`)
- serializes the corresponding view payloads
- calls the UHPPOTE adapter to apply the change on controller hardware
- marks the row as synchronized in `uhppoted.uhppoted_updates`

This is a significant backend change from a simple sync job into an event-driven synchronization pipeline.

### 3. Access synchronization is now coordinated through the UHPPOTED data model
The synchronization engine still updates resident permissions and ACL state, but it does so in a model that maps naturally to UHPPOTE cards, door states, and timeprofile configuration. The application now explicitly handles:

- card provisioning and revocation
- door first-card scheduling
- time-profile synchronization
- tasklist refresh after controller updates

This is implemented in the shared controller abstraction layer, specifically `HOA_OS_Application/lib/base.py`.

### 4. PostgreSQL schema and SQL patterns are now UHPPOTED-aware
The application relies on Postgres objects under the `uhppoted` schema for synchronization metadata and change tracking. Background jobs and triggers now line up with the UHPPOTE database model rather than the older direct door controller schema.

Examples include:

- `uhppoted.v_synch_changes`
- `uhppoted.v_card_consolidated`
- `uhppoted.v_static_timeprofile`
- `uhppoted.v_event_timeprofile`
- `uhppoted.uhppoted_updates`

---

## Core Features

### 1. Key Fob & Resident Management
- Key fob lifecycle tracking, assignment, suspension, and revocation.
- Automated expiry and cleanup routines via `trim_fobs`.
- Resident-to-unit and resident-to-fob ownership mapping.

### 2. Access Control Rules Engine
- Group-based access definitions for residents, board members, maintenance, and temporary users.
- Door-level permission model with controller-aware synchronization.
- Thread-safe synchronization across controller workloads and database-driven change sets.

### 3. UHPPOTED Card & Time Profile Synchronization
- Card updates are pushed through the UHPPOTE API layer.
- Time-profile changes and first-card rules are applied through controller-native structures.
- Tasklist refresh ensures the latest configuration is active on the device.

### 4. Clubhouse Reservations & Payment Processing
- Reservation calendars and access windows remain a key operational function.
- Stripe integration handles deposits and fees(To Do).
- Document processing validates agreements and waivers(To Do).
- Temporal access windows continue to be created from reservation events and calendar syncs.

### 5. Google Calendar Integration
- Booking events are synchronized with Google Calendar.
- Event-driven permission windows are translated into door access behavior.

### 6. Web Dashboard & Observability
- Flask dashboard for operations, access administration, reservations, deposits, and audit information (To Do - Integrate with UHPPOTED datamodel).
- Metrics collection and post-sync validation monitor controller health and permission integrity(To Do - Integrate with UHPPOTED datamodel).

---

## Backend Processes

The major backend processes now reflect the UHPPOTED architecture:

| Process | Role | UHPPOTED-specific behavior |
| :--- | :--- | :--- |
| `watcher.py` | Monitors database change sets and applies controller updates | Pulls from `uhppoted` change views and pushes card/time-profile payloads to the controller |
| `update_access_v2.py` | Synchronizes permission state across controllers | Uses the updated access/control abstraction and database-derived expected permission sets |
| `trim_fobs.py` | Removes expired or orphaned fobs | Executes cleanup against the broader door-access model after controller synchronization |
| `collect_metrics.py` | Collects controller health and validation metrics | Measures the health of the controller layer and sync correctness after UHPPOTED updates |
| `deploy_triggers.py` | Deploys DB functions and trigger logic | Configures the database-side synchronization pipeline used by the UHPPOTED change model |

---

## Database Architecture & Init Scripts

The `init/` directory contains the database-side enforcement layer for the application. These scripts are part of the system moving onto the UHPPOTED-based change and synchronization model.

| File | Purpose |
| :--- | :--- |
| `01_init_db.sql` | Base schema for access, keyfobs, doors, logs, and operational tables. |
| `02_f_get_runtimes.sql` | Controller timing and runtime-derived calculations. |
| `03_fob_sync_trigger.sql` | Trigger logic for key fob changes and synchronization events. |
| `04_observability.sql` | Metrics and health tracking tables. |
| `05_f_get_permissions.sql` | Permission derivation and expected ACL generation. |
| `06_gcal_sync_trigger.sql` | Reservation and calendar-driven access updates. |
| `07_v_export_runtimes.sql` | Runtime and exported reporting views. |
| `08_f_get_group_for_runtime.sql` | Group mapping and runtime permission lookup. |
| `09_create_reservation_tables.sql` | Reservation ledger and deposit tables. |

---

## Configuration

Configuration is stored in YAML and environment variables, but the backend now expects a UHPPOTED-aware deployment model.

### Role-specific configuration files

The configuration directory contains separate files for each deployment role:

- `config/edge.yaml`: onsite database connection, controller addresses, and UHPPOTED bind/broadcast settings.
- `config/webapp.yaml`: web application and related tools, including database, Google Calendar, API compatibility, and SSL settings.

The same PostgreSQL connection setting is present in both files because the edge worker and web application each connect to the system-of-record database. Set it appropriately for each installation. `HOA_OS_MODE=edge` selects the edge file; other modes select the webapp file. `APP_CONFIG_FILE` can select an explicit file and takes precedence.

### Example configuration

```yaml
settings:
    postgres_connect_string: "postgresql://wentworth_user:ww_s3cret@postgres:5432/wntworth_db"

uhppoted:
    bind: "0.0.0.0"
    broadcast: "255.255.255.255:60000"
```

`UHPPOTE_BIND` and `UHPPOTE_BROADCAST` environment variables override the corresponding YAML values. The Docker Compose edge service supplies these variables for the onsite controller network.

### Environment variables

| Variable | Description | Typical value |
| :--- | :--- | :--- |
| `APP_CONFIG_DIR` | App configuration directory | `/app/config` |
| `APP_CONFIG_FILE` | Explicit config filename or path; overrides mode selection | `edge.yaml` |
| `HOA_OS_MODE` | Selects edge config when `edge`; otherwise selects webapp config | `edge` or `cloud` |
| `POSTGRES_USER` | PostgreSQL user | `wentworth_user` |
| `POSTGRES_PASSWORD` | PostgreSQL password | `ww_s3cret` |
| `POSTGRES_DB` | Database name | `wntworth_db` |
| `UHPPOTE_BIND` | Local address/interface used by UHPPOTED | `0.0.0.0` |
| `UHPPOTE_BROADCAST` | UHPPOTE UDP broadcast address and port | `255.255.255.255:60000` |
| `TZ` | Timezone | `America/New_York` |

---

## Operational model

The current operational model is:

1. The application stores access decisions and resident state in PostgreSQL.
2. SQL and trigger logic detect relevant changes.
3. The watcher process reads the UHPPOTED synchronization views.
4. The controller adapter converts those records into UHPPOTE card/time-profile operations.
5. The controller task list is refreshed so the new state becomes active.
6. Metrics and validation checks confirm the controller state matches the expected DB state.

This is the main architectural shift: the controller layer is no longer treated as a bespoke BeSeen endpoint; it is now an active, database-synchronized UHPPOTE device ecosystem that HOA_OS manages through the `uhppoted` integration layer.

---

## CLI & execution commands

When installed via `setup.py`, the system exposes these operational entry points:

```bash
# Start the web management dashboard
hoa_os_web

# Run a single synchronization pass across configured controllers
sync_controller

# Run the synchronization engine as a daemon
sync_controller --daemon

# Trigger key fob cleanup and expiration handling
trim_fobs

# Deploy database triggers and functions
deploy_triggers

# Collect controller observation and validation metrics
collect_metrics
```

---

## Deployment & Local Development

### Hybrid Docker Compose deployment

Run the cloud stack at the central site:

```bash
docker compose -f docker-compose.cloud.yaml up -d --build
```

Run the edge stack on the onsite device. Set `settings.postgres_connect_string` in `config/edge.yaml` to the PostgreSQL connection reachable over the site-to-cloud network (preferably a VPN). Set `EDGE_API_BIND` to the onsite VPN interface address and `EDGE_UNLOCK_TOKEN` to a strong shared secret also configured for the cloud stack:

```bash
    docker compose -f docker-compose.edge.yaml up -d --build
```

The edge compose file runs `hoa-os-edge` with the Python `uhppoted` bindings installed, the authenticated `edge-api` on the VPN interface (port 5001), the official `uhppoted/restd` service for REST endpoints (port 8080), and Watchtower. Controller-facing services use host networking for local UDP/broadcast access. Restrict both HTTP endpoints to trusted site devices with the host firewall or network controls; the unlock API must only be reachable over the private VPN.

The cloud compose file contains only `hoa-os-web` and PostgreSQL. PostgreSQL binds to loopback by default. To allow edge access, set `POSTGRES_BIND_ADDRESS` to the cloud host's private/VPN interface address and allow port 5432 only over the protected site-to-cloud network; do not expose it directly to the public internet.

Each compose file uses a separate configuration file: `config/edge.yaml` and `config/webapp.yaml`. The edge stack reads its database connection from `config/edge.yaml`; the cloud stack supplies its database connection to the web application through `DATABASE_URL`. Configure `EDGE_UNLOCK_URL` on the cloud stack as `http://<edge-vpn-address>:5001`; configure the same `EDGE_UNLOCK_TOKEN` on both stacks.

### Edge + cloud deployment topology

The project is designed for a hybrid deployment model that matches the controller installation pattern:

- The edge service runs on-site, next to the UHPPOTE hardware.
- The edge runtime owns local network access to the controller and runs the synchronization watcher.
- The cloud tier hosts the web application, PostgreSQL database, reporting, and admin workflows.

This is the deployment split now represented in the repository:

```text
Cloud site                                              Onsite controller site
+------------------------------+       +-----------------------------------+
| hoa-os-web                   |<----->| edge-sync                         |
| PostgreSQL and SQL logic     |  VPN  | watcher / UHPPOTED Python bindings|
+------------------------------+       | uhppoted-rest API :8080           |
                         | Watchtower                        |
                         +----------------+------------------+
                                 |
                                local UDP
                                 v
                          +---------------------------+
                          | UHPPOTE controllers       |
                          +---------------------------+
```

The repository includes separate compose files for the edge and cloud roles. The edge runtime communicates directly with the UHPPOTED controller network while the main web app and database run centrally.

The deployment services represent that split:

- `hoa-os-web`: central Flask application and admin dashboard
- `postgres`: PostgreSQL system-of-record database
- `edge-sync`: on-site synchronization worker with Python UHPPOTED bindings
- `edge-api`: authenticated onsite endpoint for cloud-initiated door unlocks
- `uhppoted-rest`: on-site UHPPOTED REST endpoints
- `watchtower`: edge image update service

Run only the cloud deployment when desired by using `docker-compose.cloud.yaml`; install and start `docker-compose.edge.yaml` separately at each controller site.

### Running locally with a virtual environment

```bash
source my_venv/bin/activate
pip install -e .
python3 -m unittest discover tests
```

---

## Notes

- Some migration artifacts and older naming still exist in comments or legacy modules during the transition period.
- The effective runtime architecture is now UHPPOTED-backed, database-driven, and split between edge-local controller synchronization and centralized cloud services.
- This README reflects the current behavior and deployment model rather than the older BeSeen assumptions.



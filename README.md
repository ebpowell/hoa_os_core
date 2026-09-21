# HOA_OS — Homeowners Association Door Controller & Operations System

**HOA_OS** is a enterprise-grade web application, synchronization daemon, and automation suite designed for managing physical door access controllers, clubhouse reservations, resident key fobs, and security rules. Built around the **BeSeen Door Controller** hardware driver, `HOA_OS` acts as the single source of truth for access control across HOA properties.

---

## Architecture Overview

```mermaid
flowchart TD
    subgraph Client Layer
        UI[Flask Web App UI / Management Dashboard]
        CLI[CLI Synchronization Tools]
    end

    subgraph Service Layer - HOA OS
        WebApp[BeSeen_web / app.py]
        SyncEngine[AccessSynchronizer v2 / update_access_v2.py]
        TrimEngine[TrimFobs Daemon / trim_fobs.py]
        MetricsEngine[Collect Metrics / collect_metrics.py]
        ApiClient[ApiClient / api_client.py]
    end

    subgraph External Integrations
        Stripe[Stripe Payment Engine]
        GCal[Google Calendar API]
        DocProc[Contract & Document Verification]
    end

    subgraph Database Layer
        PostgreSQL[(PostgreSQL / wntworth_db)]
        SQLTriggers[SQL Triggers & Views]
    end

    subgraph Hardware API & Physical Controllers
        BeSeenAPI[BeSeen REST API / beseen-api:5000]
        Hardware[BeSeen Door Controller Boards]
    end

    UI --> WebApp
    CLI --> SyncEngine
    WebApp --> PostgreSQL
    WebApp --> Stripe
    WebApp --> GCal
    WebApp --> DocProc

    SyncEngine --> PostgreSQL
    SyncEngine --> ApiClient
    TrimEngine --> PostgreSQL
    MetricsEngine --> PostgreSQL

    ApiClient -->|REST API| BeSeenAPI
    ApiClient -->|Fallback / Direct| Hardware
    BeSeenAPI --> Hardware
    PostgreSQL --- SQLTriggers
```

---

## Core Features

### 1. Key Fob & Resident Management
- **Key Fob Lifecycle**: Issue, track, assign, suspend, or revoke key fobs per resident unit.
- **Automated Fob Trimming (`trim_fobs`)**: Periodic daemon that automatically purges or deactivates expired fobs.
- **Ownership Mapping**: Map key fobs to resident profiles, property units, and permission groups.

### 2. Access Control Rules Engine
- **Group-Based Access**: Define permission groups (e.g., Residents, Pool Only, Board Members, Maintenance).
- **Door-Level Granularity**: Configure access permissions per door and per controller CIDR.
- **Thread-Safe Access Synchronization (`update_access_v2.py`)**: Multi-threaded, state-isolated synchronization engine that compares live controller states against the database and executes atomic permission updates.

### 3. Clubhouse Reservations & Payment Processing
- **Interactive Calendar**: Web-based event booking system for community clubhouses and common areas.
- **Stripe Integration (`PaymentProcessing`)**: Secure collection and refund management for reservation security deposits and rental fees.
- **Contract Verification (`DocumentProcessing`)**: Automated validation of rental agreements and liability waivers.
- **Dynamic Access Windows**: SQL triggers (`gcal_sync_trigger.sql`) automatically grant temp fob permissions during active reservation windows and revoke them upon expiration.

### 4. Google Calendar Two-Way Sync
- Seamlessly synchronizes reservation bookings with Google Calendar (`gcalendar_event.py`).
- Translates Google Calendar events into temporary door access permissions.

### 5. Web Management UI (`BeSeen_web`)
- Responsive management dashboard built with Flask, semantic HTML5, and custom styling.
- Features real-time tables, reservation tracking, deposit ledgers, access rule configurations, and metrics visualization.

### 6. Observability & Metrics Engine
- **Chart.js Dashboard**: Visualizes controller online/offline status, daily swipe counts, hardware latency, and active fob statistics.
- **Post-Sync Quality Checks**: Automated metric gathering post-synchronization pass (`collect_metrics.py`).

---

## Component Topology & Docker Services

`HOA_OS` is packaged with Docker Compose for seamless containerized deployment:

| Container Service | Entry Command | Description |
| :--- | :--- | :--- |
| `hoa-os` | `hoa_os_web` / `BeSeen_web` | Flask Web Application & REST management server running on port `5000`. |
| `doorcontroller` | `sync_controller --daemon` | Background multi-threaded daemon synchronizing ACL rules with door controllers. |
| `trimfobs` | `trim_fobs --daemon` | Automated key fob maintenance daemon. |
| `postgres` | PostgreSQL Container | Database container with pre-configured schemas, triggers, and views (`init/`). |
| `watchtower` | Watchtower Container | Automated container update manager monitoring container images. |

---

## Configuration

Configuration is managed via YAML (`config.yaml`) or environment variables.

### Candidate Configuration File Locations
1. `APP_CONFIG_DIR/config.yaml`
2. `./config/config.yaml`
3. `/etc/door_controller/config.yaml`

### Key Configuration Parameters

```yaml
settings:
  # PostgreSQL Connection String
  postgres_connect_string: "postgresql://wentworth_user:ww_s3cret@postgres:5432/wntworth_db"

  # Target Door Controller Board URLs
  urls:
    - "http://192.168.1.100"
    - "http://69.21.119.147"

  # REST API Service Endpoint (optional, defaults to http://beseen-api:5000)
  api_url: "http://beseen-api:5000"

  # Authentication credentials for hardware controllers
  username: "admin"
  password: "admin_password"

  # Synchronization parameters
  recovery_delay: 5      # Seconds to wait for controller board recovery
  retry_attempts: 3      # Number of retries on connection error
  throttle_delay: 0.15   # Delay (seconds) between fob checks
  max_batch_size: 10     # Max fobs per sync batch
  limit_changes: null    # Optional limit on mutating changes per sync pass
```

### Environment Variables

| Variable | Description | Default |
| :--- | :--- | :--- |
| `APP_CONFIG_DIR` | Path to application config directory | `/app/config` |
| `BESEEN_API_URL` / `API_URL` | Override URL for BeSeen REST API service | `http://beseen-api:5000` |
| `POSTGRES_USER` | PostgreSQL superuser username | `wentworth_user` |
| `POSTGRES_PASSWORD` | PostgreSQL database password | `ww_s3cret` |
| `POSTGRES_DB` | PostgreSQL database name | `wntworth_db` |
| `TZ` | Container Timezone | `America/New_York` |

---

## Seamless REST API Integration (`ApiClient`)

`HOA_OS` features a dual-layer communication engine via `ApiClient`:

1. **REST API Mode**: When the `beseen-api` REST service is active, `ApiClient` routes fob lookups, additions, deletions, and ACL permission updates through REST endpoints (`/api/fob`, `/api/fob/permissions`, etc.).
2. **Automatic Hardware Fallback**: If the REST API endpoint is unreachable or offline, `ApiClient` transparently falls back to direct `DataManager` HTTP communication with the physical hardware controllers.

---

## Database Architecture & Init Scripts

The `init/` directory contains initialization scripts executed sequentially when provisioning PostgreSQL:

| File | Purpose |
| :--- | :--- |
| `01_init_db.sql` | Primary table schema definitions (`t_keyswipes`, `t_keyfobs`, `t_doors`, etc.). |
| `02_f_get_runtimes.sql` | Functions calculating controller execution times. |
| `03_fob_sync_trigger.sql` | SQL triggers monitoring key fob changes. |
| `04_observability.sql` | Metrics, health tracking, and observability logging tables. |
| `05_f_get_permissions.sql` | Stored procedures deriving expected permissions per fob and door CIDR. |
| `06_gcal_sync_trigger.sql` | Triggers synchronizing calendar events with temporal door permissions. |
| `07_v_export_runtimes.sql` | Database views exposing runtime statistics. |
| `08_f_get_group_for_runtime.sql` | Group mapping lookup functions. |
| `09_create_reservation_tables.sql` | Reservation ledgers and deposit tracking tables. |

---

## CLI & Execution Commands

When installed via `setup.py`, the following console entry points are available:

```bash
# Start the web management dashboard
BeSeen_web

# Run single synchronization pass across all configured door controllers
sync_controller

# Run synchronization engine as a periodic daemon
sync_controller --daemon

# Manually trigger fob trimming & expiration cleanup
trim_fobs

# Deploy database triggers and functions
deploy_triggers

# Collect controller observability stats
collect_metrics
```

---

## Deployment & Running Locally

### Using Docker Compose (Recommended)

```bash
# Start all HOA_OS services in detached mode
docker compose up -d

# View service logs
docker compose logs -f hoa-os
```

### Running Locally with Virtual Environment

```bash
# Activate virtual environment
source my_venv/bin/activate

# Install dependencies
pip install -e .

# Run unit tests
python3 -m unittest discover tests
```

---

## License

`HOA_OS` is licensed under the GPL-v2 License.

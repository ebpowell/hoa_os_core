# Example of common utility functions used by multiple tools
import datetime
import logging
import os
import stat
import tempfile
import webbrowser
import sys
import ipaddress
import socket
from urllib.parse import urlparse

# Configure basic logging for all tools using this utility
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s',
                    handlers=[logging.StreamHandler(sys.stdout)
                    ]
)


def get_current_timestamp():
    """Returns the current timestamp in ISO format."""
    return datetime.datetime.now().isoformat()


def log_info(message):
    """Logs an informational message."""
    message = f"{get_current_timestamp()} - {message}"
    logging.info(message)


def log_error(message, exc_info=False):
    """Logs an error message, optionally with exception info."""
    message = f"{get_current_timestamp()} - {message}"
    logging.error(message, exc_info=exc_info)

def log_warning(message, exc_info=False):
    """Logs a warning message, optionally with exception info."""
    message = f"{get_current_timestamp()} - {message}"
    logging.warning(message, exc_info=exc_info)



def _is_placeholder_value(value):
    """
    Return True if value is an unexpanded template placeholder such as '{$VAR}',
    '${VAR}', or a PyYAML-parsed flow mapping from unquoted `{$VAR}` (e.g. {'$VAR': None}).
    """
    if isinstance(value, dict):
        return True
    if not isinstance(value, str):
        return False
    stripped = value.strip()
    return (
        (stripped.startswith('{$') and stripped.endswith('}'))
        or (stripped.startswith('${') and stripped.endswith('}'))
    )


def load_dotenv_file(env_path=None):
    """
    Load non-sensitive environment variables (such as PGHOST, PGPORT, PGDATABASE,
    PGUSER, PGPASSFILE) from a .env file without overriding already-set variables.
    Relative PGPASSFILE values are resolved relative to the .env directory so libpq
    can always locate the .pgpass file.
    Returns the loaded file path or None.
    """
    if os.getenv('HOA_OS_DISABLE_DOTENV', '').strip().lower() in ('1', 'true', 'yes'):
        return None

    candidates = []
    if env_path:
        candidates.append(env_path)
    else:
        env_dir = os.getenv('APP_CONFIG_DIR')
        if env_dir:
            candidates.append(os.path.join(env_dir, '.env'))
            candidates.append(os.path.join(os.path.dirname(os.path.abspath(env_dir)), '.env'))
        else:
            candidates.extend([
                os.path.join(os.getcwd(), '.env'),
                '/app/.env',
            ])

    chosen = next((p for p in candidates if p and os.path.isfile(p)), None)
    if not chosen:
        return None

    base_dir = os.path.dirname(os.path.abspath(chosen))
    try:
        with open(chosen, 'r', encoding='utf-8') as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                if line.startswith('export '):
                    line = line[len('export '):].strip()
                key, value = line.split('=', 1)
                key = key.strip()
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                    value = value[1:-1]
                if not key:
                    continue
                if key == 'PGPASSFILE' and value and not os.path.isabs(value):
                    value = os.path.abspath(os.path.join(base_dir, value))
                os.environ.setdefault(key, value)
    except Exception as exc:
        log_warning(f"Unable to read .env file '{chosen}': {exc}")
        return None

    return chosen


_PGPASS_SOURCE_PATH = None
_PGPASS_STAGED_SIG = None


def ensure_pgpass_ready():
    """
    Ensure PGPASSFILE (when configured) exists, is readable, and satisfies libpq's
    strict 0600 permission requirement.

    In non-root Docker containers (e.g. USER doorcontroller), a bind-mounted host
    .pgpass often has group/world read bits (0640/0644) so the container UID can
    read it, which causes libpq to ignore the file. When that happens, stage a
    private 0600 copy owned by the current UID in the temp directory and point
    PGPASSFILE to it, re-syncing automatically whenever the source file changes.
    """
    global _PGPASS_SOURCE_PATH, _PGPASS_STAGED_SIG

    current_env = os.getenv('PGPASSFILE', '').strip()
    if not current_env:
        return None

    staged_path = os.path.join(tempfile.gettempdir(), f".pgpass_{os.getuid()}")
    if current_env != staged_path:
        _PGPASS_SOURCE_PATH = current_env
    pgpass = _PGPASS_SOURCE_PATH or current_env

    if not os.path.isfile(pgpass):
        log_warning(
            f"PGPASSFILE '{pgpass}' does not exist. Create it from .pgpass.example "
            f"(format: hostname:port:database:username:password) and run 'chmod 600 {pgpass}'."
        )
        return None

    if not os.access(pgpass, os.R_OK):
        log_warning(
            f"PGPASSFILE '{pgpass}' is not readable by UID {os.getuid()}. "
            f"Verify file ownership/permissions or mount it readable for this user."
        )
        return None

    try:
        st = os.stat(pgpass)
        mode = stat.S_IMODE(st.st_mode)
        if mode & 0o077:
            sig = (pgpass, st.st_mtime_ns, st.st_size)
            if _PGPASS_STAGED_SIG != sig or not os.path.isfile(staged_path):
                with open(pgpass, 'rb') as src:
                    # Normalize CRLF -> LF so Windows line endings never break libpq matching
                    data = src.read().replace(b'\r\n', b'\n')
                fd = os.open(staged_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                try:
                    os.fchmod(fd, 0o600)
                    os.write(fd, data)
                finally:
                    os.close(fd)
                _PGPASS_STAGED_SIG = sig
                log_info(f"Staged 0600 PGPASSFILE copy from '{pgpass}' to '{staged_path}'.")
            os.environ['PGPASSFILE'] = staged_path
            return staged_path
    except Exception as exc:
        log_warning(f"Unable to prepare PGPASSFILE '{pgpass}': {exc}")

    return pgpass


def build_postgres_dsn(config=None, conn_str=None):
    """
    Resolve a PostgreSQL connection string (DSN) using consolidated .env + .pgpass
    conventions. Passwords are never embedded when constructing a DSN from PG* vars;
    libpq reads credentials from PGPASSFILE or ~/.pgpass.

    Precedence:
      1. Explicit `conn_str` argument (if non-empty and not an unexpanded placeholder)
      2. `DATABASE_URL` environment variable (legacy/override compatibility)
      3. Standard libpq env vars: `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`
      4. `config['settings']['postgres_connect_string']` (if non-placeholder)
    """
    ensure_pgpass_ready()

    if isinstance(conn_str, str) and conn_str.strip() and not _is_placeholder_value(conn_str):
        return conn_str.strip()

    database_url = os.getenv('DATABASE_URL', '').strip()
    if database_url and not _is_placeholder_value(database_url):
        return database_url

    pg_host = os.getenv('PGHOST', '').strip()
    pg_port = os.getenv('PGPORT', '').strip()
    pg_db = os.getenv('PGDATABASE', '').strip()
    pg_user = os.getenv('PGUSER', '').strip()

    if pg_host or pg_db or pg_user:
        parts = []
        if pg_host:
            parts.append(f"host={pg_host}")
        if pg_port:
            parts.append(f"port={pg_port}")
        if pg_db:
            parts.append(f"dbname={pg_db}")
        if pg_user:
            parts.append(f"user={pg_user}")
        return " ".join(parts)

    if isinstance(config, dict):
        cfg_dsn = config.get('settings', {}).get('postgres_connect_string')
        if isinstance(cfg_dsn, str) and cfg_dsn.strip() and not _is_placeholder_value(cfg_dsn):
            return cfg_dsn.strip()

    return None


def load_config(config_filename=None):
    """
    Loads a role-specific YAML configuration file unless a path is provided.
    HOA_OS_MODE=edge selects edge.yaml; other modes select webapp.yaml.
    Searches APP_CONFIG_DIR, /app/config, /etc/hoa_os, ~/.config/hoa_os,
    ./config, and legacy /etc/door_controller and ~/.config/door_controller.
    Populates settings.postgres_connect_string from DATABASE_URL or standard
    libpq PGHOST/PGPORT/PGDATABASE/PGUSER variables (with auth via .pgpass).
    Returns {} if no configuration file can be found and no PG env vars are set.
    """
    load_dotenv_file()
    candidate_dirs = []
    try:
        import yaml

        if config_filename is None:
            config_filename = os.getenv('APP_CONFIG_FILE')
            if not config_filename:
                mode = os.getenv('HOA_OS_MODE', 'webapp').strip().lower()
                config_filename = 'edge.yaml' if mode == 'edge' else 'webapp.yaml'

        if os.path.isabs(config_filename) or os.path.dirname(config_filename):
            config_path = config_filename if os.path.exists(config_filename) else None
        else:
            env_dir = os.getenv('APP_CONFIG_DIR')
            if env_dir:
                candidate_dirs.append(env_dir)
            else:
                candidate_dirs.extend([
                    '/app/config',
                    '/etc/hoa_os',
                    os.path.expanduser('~/.config/hoa_os'),
                    './config',
                    '/etc/door_controller',
                    os.path.expanduser('~/.config/door_controller'),
                ])

            config_path = None
            for directory in candidate_dirs:
                possible_path = os.path.join(directory, config_filename)
                if os.path.exists(possible_path):
                    config_path = possible_path
                    break

        if config_path:
            with open(config_path, 'r') as f:
                config = yaml.safe_load(f) or {}
        else:
            search_location = candidate_dirs or [os.path.dirname(config_filename) or '.']
            log_error(f"Config file '{config_filename}' not found in candidate directories: {search_location}")
            config = {}

        # Remove unexpanded template placeholders like {$POSTGRES_CONNECT_STRING}
        if isinstance(config.get('settings'), dict):
            existing_dsn = config['settings'].get('postgres_connect_string')
            if _is_placeholder_value(existing_dsn):
                config['settings'].pop('postgres_connect_string', None)

        env_dsn = build_postgres_dsn(config=None)
        if env_dsn:
            config.setdefault('settings', {})['postgres_connect_string'] = env_dsn

        return config

    except Exception as e:
        log_error(f"Error loading config file: {e}", exc_info=True)
        env_dsn = build_postgres_dsn(config=None)
        if env_dsn:
            return {'settings': {'postgres_connect_string': env_dsn}}
        return {}

def render_output(html_string):
# html_string = "<h1>Hello World!</h1><p>This will open in your browser.</p>"

# Open from a string
    webbrowser.open_new_tab(f"data:text/html,{html_string}")

    # Or save to a file and open the file
    with open("temp.html", "w") as f:
        f.write(html_string)
    webbrowser.open_new_tab("temp.html")\

def extract_cidr(url):
    """
    Extracts the IP and appends '/32' subnet mask from a given controller URL.
    """
    CIDR = resolve_to_cidr(url)[0].with_prefixlen
    ip_port = CIDR.split("://")[-1]
    ip = ip_port.split(":")[0]
    if ip.find("/") != -1:  # Already has port range or CIDR
        return ip
    else: # Append /32 for single host
        return f"{ip}/32"

def parse_door_name(door_name):
    """
    Parses door name like "Door 01" to an integer.
    """
    if not door_name:
        return None
    digits = ''.join(c for c in door_name if c.isdigit())
    if digits:
        return int(digits)
    return None


def get_ssl_config(cli_args=None):
    """
    Resolves SSL configuration options from CLI arguments, environment variables, or config.yaml.
    """
    cfg = {
        'enabled': False,
        'cert': None,
        'key': None
    }
    
    try:
        config_data = load_config()
        ssl_section = config_data.get('ssl', {}) if isinstance(config_data, dict) else {}
        cfg['enabled'] = bool(ssl_section.get('enabled', False))
        cfg['cert'] = ssl_section.get('cert_file') or ssl_section.get('cert')
        cfg['key'] = ssl_section.get('key_file') or ssl_section.get('key')
    except Exception as e:
        log_info(f"Notice: Unable to parse ssl section from config file: {e}")

    env_ssl = os.environ.get('SSL_ENABLED', '').strip().lower()
    if env_ssl in ('true', '1', 'yes', 'on'):
        cfg['enabled'] = True
    elif env_ssl in ('false', '0', 'no', 'off'):
        cfg['enabled'] = False

    env_cert = os.environ.get('SSL_CERT') or os.environ.get('SSL_CERT_PATH') or os.environ.get('SSL_CERT_FILE')
    if env_cert:
        cfg['cert'] = env_cert

    env_key = os.environ.get('SSL_KEY') or os.environ.get('SSL_KEY_PATH') or os.environ.get('SSL_KEY_FILE')
    if env_key:
        cfg['key'] = env_key

    if cli_args:
        if getattr(cli_args, 'ssl', False):
            cfg['enabled'] = True
        if getattr(cli_args, 'cert', None):
            cfg['cert'] = getattr(cli_args, 'cert')
        if getattr(cli_args, 'key', None):
            cfg['key'] = getattr(cli_args, 'key')

    return cfg


def get_ssl_context(ssl_cfg):
    """
    Returns Flask/WSGI ssl_context based on resolved ssl_cfg.
    - If enabled and cert/key exist: returns (cert_path, key_path).
    - If enabled and no valid cert/key provided: returns 'adhoc'.
    - If disabled: returns None.
    """
    if not ssl_cfg or not ssl_cfg.get('enabled'):
        return None

    cert = ssl_cfg.get('cert')
    key = ssl_cfg.get('key')

    if cert and key:
        if os.path.exists(cert) and os.path.exists(key):
            return (cert, key)
        else:
            log_info(f"SSL Warning: Certificate path ({cert}) or Key path ({key}) not found on disk. Falling back to adhoc SSL context.")
            return 'adhoc'
    else:
        return 'adhoc'


def configure_app_security(app_instance, ssl_enabled=False):
    """
    Configures session cookie security flags and security headers on the Flask app.
    """
    app_instance.config['SESSION_COOKIE_HTTPONLY'] = True
    app_instance.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    app_instance.config['SSL_ENABLED'] = ssl_enabled
    
    if ssl_enabled:
        app_instance.config['SESSION_COOKIE_SECURE'] = True
    else:
        app_instance.config['SESSION_COOKIE_SECURE'] = False

def resolve_to_cidr(uri_or_target: str) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """Parse a URI, domain, or IP/CIDR string and return a list of CIDR networks.
    
    If the target is already a valid CIDR or IP, it returns that network.
    Otherwise, it performs a DNS lookup and wraps resolved addresses into /32 or /128 networks.
    """
    # 1. Normalize and extract the host if a full URI scheme is present
    
    target = uri_or_target.strip()
    if "://" in target:
        parsed = urlparse(target)
        target = parsed.hostname or parsed.netloc

    # Strip port if present in non-bracketed host:port format
    if ":" in target and not target.startswith("[") and "/" not in target:
        # Check if it's an IPv6 address or host:port
        try:
            ipaddress.ip_address(target)
        except ValueError:
            target = target.split(":", 1)[0]

    # 2. Check if already a valid CIDR (or bare IP address)
    try:
        # strict=False allows bare IPs (e.g., '192.168.1.1' -> /32) 
        # as well as host bits in CIDRs (e.g., '192.168.1.10/24' -> 192.168.1.0/24)
        return [ipaddress.ip_network(target, strict=False)]
    except ValueError:
        pass

    # 3. Fallback: Perform DNS lookup
    try:
        # getaddrinfo resolves both IPv4 and IPv6 without hardcoding socket.AF_INET
        addr_info = socket.getaddrinfo(target, None, socket.AF_UNSPEC, socket.SOCK_STREAM)
        
        # Deduplicate while preserving order
        unique_ips = dict.fromkeys(info[4][0] for info in addr_info)
        
        # Convert resolved IP strings into single-host CIDR objects (/32 or /128)
        return [ipaddress.ip_network(ip) for ip in unique_ips]
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve host '{target}': {exc}") from exc
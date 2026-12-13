import hmac
import os

from flask import Flask, jsonify, request
try:
    from psycopg2 import connect
except ImportError:
    connect = None

from HOA_OS_Application.shared.utils import load_config, log_error
from HOA_OS_Application.edge.watcher import unlock_door as uhppoted_unlock


app = Flask(__name__)


@app.get("/healthz")
def healthcheck():
    return jsonify({"status": "ok"})


@app.post("/api/unlock")
def unlock_controller_door():
    expected_token = os.getenv("EDGE_UNLOCK_TOKEN", "")
    if expected_token:
        auth_scheme, _, supplied_token = request.headers.get("Authorization", "").partition(" ")
        if auth_scheme.lower() != "bearer" or not hmac.compare_digest(
            supplied_token, expected_token
        ):
            return jsonify({"error": "unauthorized"}), 401

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "JSON object required"}), 400

    controller_id = payload.get("controller_id")
    door_no = payload.get("door_no")
    if (
        type(controller_id) is not int
        or controller_id <= 0
        or type(door_no) is not int
        or door_no not in (1, 2, 3, 4)
    ):
        return jsonify({"error": "valid controller_id and door_no are required"}), 400

    config = load_config()
    connect_string = config.get("settings", {}).get("postgres_connect_string")
    if not connect_string:
        return jsonify({"error": "database is not configured"}), 503

    try:
        with connect(connect_string) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT COALESCE(controller_serial_no, controller), controller_ip
                    FROM door_controller.door
                    WHERE (controller = %s OR controller_serial_no = %s) AND door_no = %s
                    LIMIT 1
                    """,
                    (controller_id, controller_id, door_no),
                )
                door_row = cur.fetchone()

                if not door_row:
                    return jsonify({"error": "controller door not found"}), 404

                # Determine hardware serial number and controller IP
                if len(door_row) > 1 and door_row[0]:
                    target_serial = int(door_row[0])
                    raw_ip = str(door_row[1]).replace("/32", "").strip() if door_row[1] else None
                    target_ip = f"{raw_ip}:60000" if raw_ip and ":" not in raw_ip else raw_ip
                elif door_row and door_row[0] and int(door_row[0]) > 1000:
                    target_serial = int(door_row[0])
                    target_ip = None
                else:
                    target_serial = controller_id
                    target_ip = None

                # If serial is a small integer (< 1000), it is likely a DB primary key (e.g. 1 or 2);
                # resolve the actual physical hardware serial number from door_controller.controller
                if target_serial < 1000:
                    try:
                        cur.execute(
                            """
                            SELECT COALESCE(controller_serial_no, serial_number), ip_address
                            FROM door_controller.controller
                            WHERE controller_id = %s OR id = %s
                            LIMIT 1
                            """,
                            (target_serial, target_serial),
                        )
                        c_row = cur.fetchone()
                        if c_row and c_row[0]:
                            target_serial = int(c_row[0])
                            if not target_ip and c_row[1]:
                                raw_ip = str(c_row[1]).replace("/32", "").strip()
                                target_ip = f"{raw_ip}:60000" if ":" not in raw_ip else raw_ip
                    except Exception:
                        pass
    except Exception as exc:
        log_error(f"Edge unlock authorization lookup failed: {exc}")
        return jsonify({"error": "could not validate controller door"}), 503

    try:
        if target_ip:
            opened = uhppoted_unlock(target_serial, door_no, controller_ip=target_ip)
        else:
            opened = uhppoted_unlock(target_serial, door_no)
    except Exception as exc:
        log_error(f"UHPPOTED unlock failed for controller {target_serial} (requested {controller_id}), door {door_no}: {exc}")
        return jsonify({"error": "controller unlock failed"}), 502

    if not opened:
        return jsonify({"error": "controller did not confirm unlock", "opened": False}), 502
    return jsonify({"opened": True}), 200


def main():
    if not os.getenv("EDGE_UNLOCK_TOKEN"):
        log_error("WARNING: EDGE_UNLOCK_TOKEN is not configured; running in unauthenticated mode.")

    from waitress import serve

    host = os.getenv("EDGE_API_BIND", "0.0.0.0")
    port = int(os.getenv("EDGE_API_PORT", "5001"))
    serve(app, host=host, port=port)


if __name__ == "__main__":
    main()
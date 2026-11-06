import hmac
import os

from flask import Flask, jsonify, request
from psycopg2 import connect

from HOA_OS_Application.lib.utils import load_config, log_error
from HOA_OS_Application.watcher import unlock_door as uhppoted_unlock


app = Flask(__name__)


@app.get("/healthz")
def healthcheck():
    return jsonify({"status": "ok"})


@app.post("/api/unlock")
def unlock_controller_door():
    expected_token = os.getenv("EDGE_UNLOCK_TOKEN", "")
    if not expected_token:
        return jsonify({"error": "unlock service is not configured"}), 503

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
                    "SELECT 1 FROM door_controller.door "
                    "WHERE controller = %s AND door_no = %s",
                    (controller_id, door_no),
                )
                known_door = cur.fetchone()
    except Exception as exc:
        log_error(f"Edge unlock authorization lookup failed: {exc}")
        return jsonify({"error": "could not validate controller door"}), 503

    if not known_door:
        return jsonify({"error": "controller door not found"}), 404

    try:
        opened = uhppoted_unlock(controller_id, door_no)
    except Exception as exc:
        log_error(f"UHPPOTED unlock failed for controller {controller_id}, door {door_no}: {exc}")
        return jsonify({"error": "controller unlock failed"}), 502

    if not opened:
        return jsonify({"error": "controller did not confirm unlock", "opened": False}), 502
    return jsonify({"opened": True}), 200


def main():
    if not os.getenv("EDGE_UNLOCK_TOKEN"):
        raise RuntimeError("EDGE_UNLOCK_TOKEN must be configured before starting the edge API")

    from waitress import serve

    host = os.getenv("EDGE_API_BIND", "127.0.0.1")
    port = int(os.getenv("EDGE_API_PORT", "5001"))
    serve(app, host=host, port=port)


if __name__ == "__main__":
    main()
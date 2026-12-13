"""
Unified Edge Services Runner for HOA_OS

Runs edge services within a single container lifecycle:
  1. Hourly Access Watcher (Watcher.sync_controllers)
  2. Real-Time Swipe Listener (UDP event listener -> door_controller.t_keyswipes)
  3. Waitress HTTP REST Unlock API (edge_api:app)

Handles graceful shutdown across all background tasks on SIGINT/SIGTERM.
"""

import asyncio
import os
import signal
import sys
import threading
from waitress.server import create_server

from HOA_OS_Application.shared.utils import log_info, log_error
from HOA_OS_Application.edge.watcher import Watcher
from HOA_OS_Application.edge.realtime_swipe_listener import SwipeListener
from HOA_OS_Application.edge.edge_api import app as edge_flask_app


class EdgeSupervisor:
    def __init__(self):
        self.running = True
        self.threads = []
        self.swipe_listener = None
        self.api_server = None

    def start_api_server(self):
        """Starts Waitress WSGI server in a background daemon thread."""
        host = os.getenv("EDGE_API_BIND", "0.0.0.0")
        port = int(os.getenv("EDGE_API_PORT", "5001"))
        log_info(f"Starting Edge Unlock API on http://{host}:{port}")
        try:
            self.api_server = create_server(edge_flask_app, host=host, port=port)
            self.api_server.run()
        except Exception as e:
            if self.running:
                log_error(f"Edge API server encountered error: {e}")

    def start_swipe_listener(self):
        """Starts UHPPOTE real-time UDP swipe listener in a background thread."""
        try:
            self.swipe_listener = SwipeListener()
            self.swipe_listener.run()
        except Exception as e:
            if self.running:
                log_error(f"Swipe listener encountered error: {e}")

    async def run_watcher_loop(self):
        """Runs the periodic controller synchronization loop."""
        poll_interval = int(os.getenv("WATCHER_POLL_INTERVAL", "3600"))
        log_info(f"Starting Access Watcher loop with interval {poll_interval}s.")
        watcher = Watcher(poll_interval=poll_interval)
        try:
            while self.running:
                try:
                    await watcher.sync_controllers()
                except Exception as e:
                    log_error(f"Error during controller sync cycle: {e}")

                log_info(f"Sync complete. Sleeping for {watcher.poll_interval}s.")
                # Sleep in short increments to respond quickly to shutdown signals
                slept = 0
                while self.running and slept < watcher.poll_interval:
                    await asyncio.sleep(min(5, watcher.poll_interval - slept))
                    slept += 5
        finally:
            await watcher.u.client.aclose()

    def stop(self):
        """Stops all running edge services cleanly."""
        log_info("Stopping edge supervisor and child services...")
        self.running = False

        if self.swipe_listener:
            try:
                self.swipe_listener.close()
            except Exception:
                pass

        if self.api_server:
            try:
                self.api_server.close()
            except Exception:
                pass


def main():
    supervisor = EdgeSupervisor()

    def handle_signal(sig, frame):
        log_info(f"Received exit signal ({sig}). Initiating shutdown...")
        supervisor.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    # 1. Start Swipe Listener thread
    t_listener = threading.Thread(target=supervisor.start_swipe_listener, name="SwipeListenerThread", daemon=True)
    t_listener.start()

    # 2. Start Edge API thread
    if os.getenv("EDGE_UNLOCK_TOKEN"):
        log_info("Starting Edge Unlock API with bearer token authentication.")
    else:
        log_info("EDGE_UNLOCK_TOKEN not set; starting Edge Unlock API in unauthenticated local mode.")
    t_api = threading.Thread(target=supervisor.start_api_server, name="EdgeApiThread", daemon=True)
    t_api.start()

    # 3. Run Watcher on main async event loop
    try:
        asyncio.run(supervisor.run_watcher_loop())
    except (KeyboardInterrupt, SystemExit):
        supervisor.stop()


if __name__ == "__main__":
    main()

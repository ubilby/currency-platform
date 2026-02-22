"""
Simple health check HTTP server.

Exposes GET /health for Docker healthcheck and monitoring.
"""
import json
import threading
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler

from src.config import settings
from src.logger import get_logger

log = get_logger(__name__)

# Shared state updated by ingestion cycles
_status = {
    "status": "starting",
    "last_cycle": None,
    "cycles_total": 0,
    "errors_total": 0,
}
_lock = threading.Lock()


def update_status(success: bool) -> None:
    """Called after each ingestion cycle."""
    with _lock:
        _status["status"] = "healthy"
        _status["last_cycle"] = datetime.utcnow().isoformat()
        _status["cycles_total"] += 1
        if not success:
            _status["errors_total"] += 1


class HealthHandler(BaseHTTPRequestHandler):
    """Handler for /health endpoint."""

    def do_GET(self):
        if self.path == "/health":
            with _lock:
                body = json.dumps(_status)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body.encode())
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        """Suppress default access log."""
        pass


def start_health_server() -> threading.Thread:
    """Start health server in a background thread."""
    server = HTTPServer(("0.0.0.0", settings.health_port), HealthHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    log.info("health_server_started", port=settings.health_port)
    return thread

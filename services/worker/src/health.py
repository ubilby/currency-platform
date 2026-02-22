"""
Simple health check HTTP server for worker.
"""
import json
import threading
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler

from src.config import settings
from src.logger import get_logger

log = get_logger(__name__)

_status = {
    "status": "starting",
    "last_message": None,
    "processed": 0,
    "duplicates": 0,
    "invalid": 0,
    "errors": 0,
}
_lock = threading.Lock()


def update_status(success: bool) -> None:
    """Called after each processed message."""
    with _lock:
        _status["status"] = "healthy"
        _status["last_message"] = datetime.utcnow().isoformat()
        if success:
            _status["processed"] += 1
        else:
            _status["errors"] += 1


class HealthHandler(BaseHTTPRequestHandler):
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
        pass


def start_health_server() -> threading.Thread:
    server = HTTPServer(("0.0.0.0", settings.health_port), HealthHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    log.info("health_server_started", port=settings.health_port)
    return thread

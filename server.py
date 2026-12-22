"""AgentDesk server — Python standard library only, no pip install needed.

Run:  python3 server.py        then open http://127.0.0.1:8765
Port: PORT env var (default 8765). Binds to localhost only by default.
"""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from agent import TOOLS, brain_mode, handle_approval, handle_command, load_memory

BASE_DIR = Path(__file__).resolve().parent
INDEX = BASE_DIR / "static" / "index.html"


class Handler(BaseHTTPRequestHandler):
    def _json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return {}

    def do_GET(self):  # noqa: N802 (stdlib naming)
        if self.path in ("/", "/index.html"):
            body = INDEX.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/health":
            self._json({"ok": True, "app": "AgentDesk", "mode": brain_mode()})
        elif self.path == "/api/tools":
            self._json({"tools": TOOLS})
        elif self.path == "/api/memory":
            self._json(load_memory())
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):  # noqa: N802
        data = self._read_json()
        if self.path == "/api/command":
            text = str(data.get("text", "")).strip()
            if not text:
                return self._json({"error": "text required"}, 400)
            return self._json(handle_command(text))
        if self.path == "/api/approve":
            return self._json(handle_approval(str(data.get("approval_id", "")),
                                              bool(data.get("approved"))))
        return self._json({"error": "not found"}, 404)

    def log_message(self, fmt, *args):  # keep console clean
        print(f"[agentdesk] {fmt % args}")


def main() -> None:
    port = int(os.environ.get("PORT", "8765"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"AgentDesk chal raha hai: http://127.0.0.1:{port}  (Ctrl+C band karne ke liye)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBand kar diya.")


if __name__ == "__main__":
    main()

"""A fake Groq server on 127.0.0.1 for tests. It is a MOCK: tests using it prove how our adapter behaves, NOT that the live Groq service works."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class MockGroq:
    def __init__(self, content: str = "ok [1]", status: int = 200, delay: float = 0.0, finish_reason: str = "stop", raw: bytes | None = None,
                 headers: dict | None = None):
        self.content, self.status, self.delay, self.finish_reason, self.raw, self.headers = content, status, delay, finish_reason, raw, headers or {}
        self.calls: list[dict] = []
        self.models = ["model-a", "model-b"]
        outer = self

        class H(BaseHTTPRequestHandler):
            def _send(self, code: int, body: bytes) -> None:
                self.send_response(code)
                for k, v in outer.headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.calls.append(dict(path=self.path, auth=self.headers.get("Authorization"), body=body, agent=self.headers.get("User-Agent")))
                if outer.delay:
                    time.sleep(outer.delay)
                if outer.raw is not None:
                    return self._send(outer.status, outer.raw)
                if outer.status != 200:
                    return self._send(outer.status, json.dumps({"error": {"message": "mock error", "code": "mock"}}).encode())
                self._send(200, json.dumps({"choices": [{"message": {"content": outer.content}, "finish_reason": outer.finish_reason}]}).encode())

            def do_GET(self):
                outer.calls.append(dict(path=self.path, auth=self.headers.get("Authorization"), body=None, agent=self.headers.get("User-Agent")))
                self._send(200, json.dumps({"data": [{"id": m} for m in outer.models]}).encode())

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/openai/v1"

    def __enter__(self) -> "MockGroq":
        self.thread.start()
        return self

    def __exit__(self, *a) -> None:
        self.server.shutdown()
        self.server.server_close()

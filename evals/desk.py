"""The scoring page: one trip at a time, on this computer only.

It sends the trip and your own earlier answers, nothing else: not the case, the half, what the checks found, or that a judge exists.
"""

from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import scored, shown
from .cases import ROOT

PORT = 8765
BIGGEST = 20_000


def state(name: str, who: str) -> dict[str, Any]:
    rows = scored.trips(name)
    mine = set(scored.second(rows)) if who != "owner" else {x["no"] for x in rows}
    said, whole = scored.said(name, who), scored.done(name, who)
    return {"who": who, "questions": [{"id": k, "name": a, "what": b} for k, (a, b) in shown.QUESTIONS.items()], "scale": shown.SCALE,
            "trips": [{"no": x["no"], "trip": shown.view(x["case"], x["trip"]), "done": str(x["no"]) in whole,
                       "mine": {k: said.get(str(x["no"]), {}).get(k, {}) for k in ("scores", "why")}} for x in rows if x["no"] in mine]}


def server(name: str, who: str, port: int = PORT) -> ThreadingHTTPServer:
    if not re.fullmatch(r"[a-z0-9-]{1,20}", who):
        raise SystemExit("--who takes up to 20 small letters, numbers or dashes")
    allowed, lock = {x["no"] for x in state(name, who)["trips"]}, threading.Lock()

    class Desk(BaseHTTPRequestHandler):
        def log_message(self, *a: Any) -> None:
            pass

        def _send(self, code: int, body: bytes, kind: str) -> None:
            self.send_response(code)
            for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                         ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, data: Any) -> None:
            self._send(code, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _ours(self) -> bool:
            """Only this page may talk to it: another website open in the browser must not read or write scores."""
            host = f"127.0.0.1:{self.server.server_address[1]}"
            return self.headers.get("Host") in (host, host.replace("127.0.0.1", "localhost")) and self.headers.get("Origin") in (None, f"http://{self.headers.get('Host')}")

        def do_GET(self) -> None:
            if not self._ours():
                return self._json(403, {"error": "not allowed"})
            if self.path == "/":
                return self._send(200, (ROOT / "desk.html").read_bytes(), "text/html; charset=utf-8")
            return self._json(200, state(name, who)) if self.path == "/trips" else self._json(404, {"error": "not found"})

        def do_POST(self) -> None:
            size = int(self.headers.get("Content-Length") or 0)
            if not self._ours() or self.headers.get("Content-Type") != "application/json":
                return self._json(403, {"error": "not allowed"})
            if self.path != "/score" or not 0 < size <= BIGGEST:
                return self._json(400, {"error": "not a score"})
            try:
                d = json.loads(self.rfile.read(size))
                if d["no"] not in allowed:
                    raise ValueError("no such trip")
                with lock:
                    whole = scored.keep(name, who, d["no"], d["scores"], d["why"])
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                return self._json(400, {"error": str(e)[:200]})
            return self._json(200, {"done": whole})

    return ThreadingHTTPServer(("127.0.0.1", port), Desk)


def serve(name: str, who: str, port: int = PORT) -> None:
    try:
        s = server(name, who, port)
    except OSError:
        raise SystemExit(f"Port {port} is in use, maybe by a scoring page that is already open: http://127.0.0.1:{port}. Or add --port {port + 1}.") from None
    print(f"Scoring page for {who}: http://127.0.0.1:{port}\nEvery answer is saved as you go, in {scored.SCORED / name / f'scores-{who}.json'}. Stop with Ctrl+C.", flush=True)
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        print("\nClosed. Your scores are saved.")

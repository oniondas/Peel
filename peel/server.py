"""Local UI server: static files + JSON + SSE over the JSONL trace.

Binds to 127.0.0.1 only. POSTs (kill, veto, renew) require a same-origin
request (Host and Origin must be this server), so a web page you visit
can't press the kill button or veto for you.
"""

from __future__ import annotations

import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .config import Settings
from .safety import lease
from .safety.killswitch import read_kill, request_kill

UI_DIR = Path(__file__).resolve().parent.parent / "ui"
RUN_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
# A night writes to its trace at least every few minutes (each agent call is
# traced). A run still marked running with a trace this quiet was killed from
# outside (Ctrl-C, closed laptop, crash) and will never finish.
STALE_S = 15 * 60


def live_status(run_dir: Path, status: str) -> str:
    if status != "running":
        return status
    trace = run_dir / "trace.jsonl"
    last = trace.stat().st_mtime if trace.exists() else (run_dir / "state.json").stat().st_mtime
    return "interrupted" if time.time() - last > STALE_S else status
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".svg": "image/svg+xml", ".woff2": "font/woff2", ".json": "application/json", ".png": "image/png"}


def make_handler(s: Settings, port: int):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H(BaseHTTPRequestHandler):
        server_version = "peel"

        def log_message(self, *a):
            pass

        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

        def _run_dir(self, rid: str) -> Path | None:
            if rid == "latest":
                runs = sorted((p for p in s.runs_dir.glob("*") if (p / "state.json").exists()), key=lambda p: p.stat().st_mtime)
                return runs[-1] if runs else None
            if not RUN_ID.match(rid):
                return None
            d = s.runs_dir / rid
            return d if (d / "state.json").exists() else None

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                return self._static("index.html")
            if path.startswith("/ui/"):
                return self._static(path[4:])
            if path == "/api/runs":
                runs = []
                for d in sorted(s.runs_dir.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True):
                    f = d / "state.json"
                    if f.exists():
                        st = json.loads(f.read_text(encoding="utf-8"))
                        runs.append({"id": d.name, "status": live_status(d, st["status"]), "goal": st["goal"], "mode": st["mode"],
                                     "n": len(st["hypotheses"]), "inr": st["cost"]["metered_inr"]})
                return self._json(runs)
            if path == "/api/status":
                return self._json({"lease": lease.status(s.lease_file), "kill": read_kill(s.kill_file)})
            m = re.match(r"^/api/run/([^/]+)(/brief|/events)?$", path)
            if m:
                d = self._run_dir(m.group(1))
                if not d:
                    return self._json({"error": "no such run"}, 404)
                if m.group(2) == "/brief":
                    f = d / "brief.md"
                    return self._send(200, f.read_bytes() if f.exists() else b"", "text/markdown; charset=utf-8")
                if m.group(2) == "/events":
                    return self._sse(d / "trace.jsonl")
                st = json.loads((d / "state.json").read_text(encoding="utf-8"))
                st["status"] = live_status(d, st["status"])
                return self._json(st)
            self._json({"error": "not found"}, 404)

        def _static(self, rel: str):
            f = (UI_DIR / rel).resolve()
            if not str(f).startswith(str(UI_DIR)) or not f.is_file():
                return self._json({"error": "not found"}, 404)
            self._send(200, f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"))

        def _sse(self, trace: Path):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            pos, idle = 0, 0
            try:
                while idle < 600:
                    if trace.exists():
                        with open(trace, "r", encoding="utf-8") as fh:
                            fh.seek(pos)
                            chunk = fh.read()
                            pos = fh.tell()
                        for line in chunk.splitlines():
                            if line.strip():
                                self.wfile.write(f"data: {line}\n\n".encode())
                                idle = 0
                        self.wfile.flush()
                        if '"kind": "run.end"' in chunk:
                            self.wfile.write(b"event: end\ndata: {}\n\n")
                            self.wfile.flush()
                            return
                    time.sleep(0.25)
                    idle += 1
            except (BrokenPipeError, ConnectionResetError):
                return

        def _same_origin(self) -> bool:
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin", "")
            return host in allowed_hosts and (not origin or origin.split("//", 1)[-1] in allowed_hosts)

        def do_POST(self):
            if not self._same_origin():
                return self._json({"error": "cross-origin request refused"}, 403)
            n = int(self.headers.get("Content-Length", "0") or 0)
            body = json.loads(self.rfile.read(min(n, 65536)) or b"{}")
            if self.path == "/api/kill":
                info = request_kill(s.kill_file, "UI kill button", by="ui")
                return self._json({"ok": True, **info})
            if self.path == "/api/renew":
                return self._json(lease.renew(s.lease_file, float(body.get("hours", 12)), by="ui"))
            if self.path == "/api/veto":
                from . import veto

                d = self._run_dir(str(body.get("run", "latest")))
                if not d:
                    return self._json({"error": "no such run"}, 404)
                try:
                    e = veto.add(s.vetoes_file, d, str(body.get("hid", "")), str(body.get("reason", ""))[:500], by="ui")
                except KeyError as ex:
                    return self._json({"error": str(ex)}, 404)
                return self._json({"ok": True, "veto": e})
            self._json({"error": "not found"}, 404)

    return H


def serve(s: Settings, port: int = 8377) -> None:
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(s, port))
    print(f"Peel UI on http://127.0.0.1:{port}  (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass

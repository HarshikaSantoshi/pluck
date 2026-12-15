"""The search page for the folder bank, served only to this computer (127.0.0.1)."""
import base64
import json
import mimetypes
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

PORT = 47321


def page_path():
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "public" / "index.html"


def make_handler(bank, save_fn):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _ok_host(self):
            # blocks other websites from reaching this page through DNS tricks
            return self.headers.get("Host", "") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

        def _json(self, code, data):
            body = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self._ok_host():
                return self._json(403, {"error": "Only this computer can open the bank."})
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path == "/":
                body = page_path().read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                return self.wfile.write(body)
            if u.path == "/api/items":
                items = bank.items()
                for i in items:
                    i["local"] = True
                return self._json(200, {"items": items, "folder": str(bank.folder)})
            if u.path == "/api/image":
                p = bank.image_path(q.get("id", ""))
                if not p:
                    return self._json(404, {"error": "No picture for that id."})
                body = p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", mimetypes.guess_type(p.name)[0] or "image/jpeg")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                return self.wfile.write(body)
            self._json(404, {"error": "Not found."})

        def do_DELETE(self):
            if not self._ok_host():
                return self._json(403, {"error": "Only this computer can open the bank."})
            u = urlparse(self.path)
            item_id = parse_qs(u.query).get("id", [""])[0]
            return self._json(200, {"ok": True}) if bank.delete(item_id) else self._json(404, {"error": "No item with that id."})

        def do_POST(self):
            if not self._ok_host() or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self._json(403, {"error": "Not allowed."})
            if urlparse(self.path).path != "/api/save":
                return self._json(404, {"error": "Not found."})
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))
            try:
                body = json.loads(raw or b"{}")
            except json.JSONDecodeError:
                return self._json(400, {"error": "Body must be JSON."})
            img = None
            m = re.match(r"^data:[\w/+.-]+;base64,(.*)$", body.get("image") or "", re.S)
            if m:
                img = base64.b64decode(m.group(1))
            if not img and not (body.get("text") or "").strip():
                return self._json(400, {"error": "Send text or an image."})
            item = save_fn(text=body.get("text", ""), image_bytes=img, note=body.get("note", ""), source="web")
            return self._json(200, {"ok": True, "item": item})

    return Handler


def start(bank, save_fn):
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), make_handler(bank, save_fn))
    except OSError:
        return None  # another Pluck is already serving it
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv

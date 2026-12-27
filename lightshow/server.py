"""The control panel: a small web server that only this PC can reach."""
import base64
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import demo, presets
from . import settings as store
from .colour import PALETTES, swatch
from .effects import EFFECTS


PORT = 47824
PAGE = Path(__file__).resolve().parent.parent / "web" / "index.html"


class PanelServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows, reuse would let two panels share the port

    def __init__(self, show, port=PORT):
        super().__init__(("127.0.0.1", port), Panel)
        self.show = show
        self.saving = threading.Lock()
        self.presets, self.presets_version = presets.load(), 1

    def handle_error(self, request, client_address):
        if not isinstance(sys.exception(), ConnectionError) and sys.stderr:  # closed tabs are fine
            super().handle_error(request, client_address)


class Panel(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    @property
    def show(self):
        return self.server.show

    def allowed(self):
        """Refuse other websites that try to reach the panel through the browser."""
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return (self.headers.get("Host") in hosts
                and (origin is None or origin.removeprefix("http://") in hosts))

    def reply(self, status, body=b"", kind="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def snapshot(self):
        show, song = self.show, self.show.song
        return {"page": PAGE.stat().st_mtime_ns // 1_000_000, "presets": self.server.presets_version,
                "state": show.state, "message": show.message, "lamp": show.lamp, "output": show.output,
                "quiet": show.quiet, "settings": show.settings, "effect": show.effect,
                "bpm": round(show.bpm), "meter": (show.meter * 100).round().astype(int).tolist(),
                "leds": ["#%02x%02x%02x" % tuple(led) for led in show.frame.tolist()],
                "song": {"title": song.title, "artist": song.artist, "version": song.version,
                         "cover": song.cover is not None, "colours": song.colours}}

    def presets(self):
        """The presets, each with a picture of what it does."""
        cover = self.show.song.colours
        pictures = (demo.preview({**self.show.settings, **preset}, cover) for preset in self.server.presets)
        return {"version": self.server.presets_version,
                "presets": [{**preset, "preview": base64.b64encode(p).decode()}
                          for preset, p in zip(self.server.presets, pictures)]}

    def status(self):
        """A short summary for scripts, such as an assistant that installs this for someone."""
        show = self.show
        return {"state": show.state, "message": show.message, "light": show.lamp,
                "leds": len(show.frame) if show.state == "running" else 0,
                "listening_to": show.output, "music_playing": not show.quiet}

    def page(self):
        options = {"effects": {key: {"name": e.name, "hint": e.hint} for key, e in EFFECTS.items()},
                   "palettes": {key: {**p, "swatch": swatch(p["colours"])} for key, p in PALETTES.items()},
                   "defaults": store.DEFAULTS, "limits": store.LIMITS,
                   "maxCustom": store.MAX_CUSTOM,
                   "presets": {"keys": presets.KEYS, "most": presets.MOST, "nameLength": store.NAME_LENGTH},
                   "preview": {"width": demo.PREVIEW_SECONDS * demo.PREVIEW_FPS, "height": demo.PREVIEW_LEDS}}
        return PAGE.read_text(encoding="utf-8").replace("/*OPTIONS*/null", json.dumps(options))

    def do_GET(self):
        path = self.path.partition("?")[0]
        if not self.allowed():
            self.reply(403)
        elif path == "/":
            self.reply(200, self.page().encode(), "text/html; charset=utf-8")
        elif path == "/status":
            self.reply(200, json.dumps(self.status(), indent=1).encode())
        elif path == "/previews":
            pictures = demo.previews(self.show.settings, self.show.song.colours)
            self.reply(200, json.dumps({k: base64.b64encode(v).decode() for k, v in pictures.items()}).encode())
        elif path == "/presets":
            self.reply(200, json.dumps(self.presets()).encode())
        elif path == "/cover" and self.show.song.cover:
            self.reply(200, self.show.song.cover, "image/jpeg")
        elif path == "/events":
            self.stream()
        else:
            self.reply(404)

    def stream(self):
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            while True:
                self.wfile.write(f"data: {json.dumps(self.snapshot())}\n\n".encode())
                time.sleep(0.04)
        except OSError:
            pass  # the tab was closed

    def do_POST(self):
        size = self.headers.get("Content-Length", "")
        if not self.allowed() or self.headers.get("Content-Type") != "application/json" \
                or not size.isdigit() or int(size) > 32768:
            self.close_connection = True
            return self.reply(403)
        try:
            body = json.loads(self.rfile.read(int(size)))
        except ValueError:
            return self.reply(400)
        show = self.show
        if self.path == "/settings" and isinstance(body, dict):
            with self.server.saving:
                show.settings = store.merged(show.settings, body)
                store.write(store.SETTINGS_FILE, show.settings)
        elif self.path == "/presets" and isinstance(body, dict) and isinstance(body.get("presets"), list):
            with self.server.saving:
                if body.get("version") != self.server.presets_version:
                    return self.reply(409)  # another tab changed them first
                self.server.presets = presets.save(body["presets"])
                self.server.presets_version += 1
            return self.reply(200, json.dumps(self.presets()).encode())
        elif self.path == "/start":
            show.start()
        elif self.path == "/stop":
            show.stop()
        elif self.path == "/test" and isinstance(body, dict):
            show.test_delay(body.get("on") is True)
        elif self.path == "/pair":
            show.pair()
        elif self.path == "/quit":
            show.stop()
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            return self.reply(404)
        self.reply(200, json.dumps(self.snapshot()).encode())

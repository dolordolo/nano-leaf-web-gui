"""The control panel: a small web server that only this PC can reach."""
import base64
import binascii
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from . import demo, presets
from . import settings as store
from .colour import PALETTES, from_picture, swatch
from .effects import EFFECTS
from .scenes import SCENES


PORT = 47824
PRESET_PATHS = {"/presets": "sound", "/presets/effects": "effects"}
PAGE = Path(__file__).resolve().parent.parent / "web" / "index.html"


class PanelServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows, reuse would let two panels share the port

    def __init__(self, show, port=PORT, patience=None):
        """Without an open page and a show, it ends after this many seconds, or never."""
        super().__init__(("127.0.0.1", port), Panel)
        self.show, self.patience = show, patience
        self.pages, self.counting = 0, threading.Lock()  # how many pages are open now
        self.used = time.monotonic()
        self.saving = threading.Lock()
        self.presets, self.presets_version = presets.load(), 1

    def service_actions(self):
        """Python calls this a few times a second. Nothing should take memory for days after the show ended."""
        if self.pages or self.show.state not in ("stopped", "error"):
            self.used = time.monotonic()
        elif self.patience and time.monotonic() - self.used > self.patience:
            self.end()

    def end(self):
        threading.Thread(target=self.shutdown, daemon=True).start()  # it waits for the loop that calls this

    def count(self, change):
        with self.counting:
            self.pages += change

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
                "state": show.state, "message": show.message, "on": show.on, "lamp": show.lamp, "output": show.output,
                "quiet": show.quiet, "settings": show.settings, "effect": show.effect,
                "bpm": round(show.bpm), "meter": (show.meter * 100).round().astype(int).tolist(),
                "leds": ["#%02x%02x%02x" % tuple(led) for led in show.frame.tolist()],
                "song": {"title": song.title, "artist": song.artist, "version": song.version,
                         "cover": song.cover is not None, "colours": song.colours}}

    def presets(self, page):
        """The presets of one page, each with a picture of what it does."""
        settings, cover = self.show.settings, self.show.song.colours
        mine = self.server.presets[page]
        pictures = (demo.preview({**settings, **preset}, cover) if page == "sound"
                    else demo.scene_preview({**settings["effects"], **preset}) for preset in mine)
        return {"version": self.server.presets_version,
                "presets": [{**preset, "preview": base64.b64encode(p).decode()} for preset, p in zip(mine, pictures)]}

    def status(self):
        """A short summary for scripts, such as an assistant that installs this for someone."""
        show = self.show
        return {"state": show.state, "message": show.message, "page": show.settings["source"], "light": show.lamp,
                "light_is_on": show.on,
                "leds": len(show.frame) if show.state == "running" else 0,
                "listening_to": show.output, "music_playing": not show.quiet}

    def page(self, page):
        """Both pages are the same file. They get their own effects, settings and presets."""
        effects = {key: {"name": e.name, "hint": e.hint, "still": getattr(e, "still", False),
                         "own": getattr(e, "own_colours", False)}
                   for key, e in (EFFECTS if page == "sound" else SCENES).items()}
        options = {"page": page, "effects": effects,
                   "palettes": {key: {**p, "swatch": swatch(p["colours"])} for key, p in PALETTES.items()},
                   "defaults": store.DEFAULTS if page == "sound" else store.DEFAULTS["effects"], "limits": store.LIMITS,
                   "maxCustom": store.MAX_CUSTOM,
                   "presets": {"keys": presets.KEYS[page], "most": presets.MOST, "nameLength": store.NAME_LENGTH},
                   "preview": {"width": demo.PREVIEW_SECONDS * demo.PREVIEW_FPS, "height": demo.PREVIEW_LEDS}}
        return (PAGE.read_text(encoding="utf-8").replace("<body>", f'<body class="page-{page}">')
                .replace("/*OPTIONS*/null", json.dumps(options)))

    def do_GET(self):
        self.server.used = time.monotonic()
        path = self.path.partition("?")[0]
        if not self.allowed():
            self.reply(403)
        elif path in ("/", "/sound", "/effects"):  # without a name, the page that drives the lamp now
            page = path[1:] or self.show.settings["source"]
            self.reply(200, self.page(page).encode(), "text/html; charset=utf-8")
        elif path == "/status":
            self.reply(200, json.dumps(self.status(), indent=1).encode())
        elif path in ("/previews", "/previews/effects"):
            settings = self.show.settings
            pictures = (demo.previews(settings, self.show.song.colours) if path == "/previews"
                        else demo.scene_previews(settings["effects"]))
            self.reply(200, json.dumps({k: base64.b64encode(v).decode() for k, v in pictures.items()}).encode())
        elif path in PRESET_PATHS:
            self.reply(200, json.dumps(self.presets(PRESET_PATHS[path])).encode())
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
        self.server.count(1)
        try:
            while True:
                self.show.glance()
                self.wfile.write(f"data: {json.dumps(self.snapshot())}\n\n".encode())
                time.sleep(0.04)
        except OSError:
            pass  # the tab was closed
        finally:
            self.server.count(-1)

    def do_POST(self):
        self.server.used = time.monotonic()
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
        elif self.path in PRESET_PATHS and isinstance(body, dict) and isinstance(body.get("presets"), list):
            page = PRESET_PATHS[self.path]
            with self.server.saving:
                if body.get("version") != self.server.presets_version:
                    return self.reply(409)  # another tab changed them first
                self.server.presets = {**self.server.presets, page: presets.cleaned(body["presets"], page)}
                presets.save(self.server.presets)
                self.server.presets_version += 1
            return self.reply(200, json.dumps(self.presets(page)).encode())
        elif self.path == "/picture" and isinstance(body, dict):  # a small copy of a picture, only to read its colours
            try:
                pixels = base64.b64decode(body.get("pixels", ""), validate=True)
            except (TypeError, ValueError, binascii.Error):
                pixels = b""
            if not pixels or len(pixels) % 3:
                return self.reply(400)
            colours = from_picture(np.frombuffer(pixels, np.uint8).reshape(-1, 3) / 255)
            return self.reply(200, json.dumps({"colours": colours[:store.MAX_CUSTOM]}).encode())
        elif self.path == "/start":
            show.start()
        elif self.path == "/stop":
            show.stop()
        elif self.path == "/power" and isinstance(body, dict) and isinstance(body.get("on"), bool):
            show.power(body["on"])
        elif self.path == "/test" and isinstance(body, dict):
            show.test_delay(body.get("on") is True)
        elif self.path == "/pair":
            show.pair()
        elif self.path == "/quit":
            show.stop()
            self.server.end()
        else:
            return self.reply(404)
        self.reply(200, json.dumps(self.snapshot()).encode())

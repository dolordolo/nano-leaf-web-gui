"""A simulated lamp and a way to run the real program against it. No real lamp or sound is used.

Build the program for testing first: cargo build --release --features testing --target-dir target/testing
"""
import http.client
import json
import os
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
PROGRAM = ROOT / "target" / "testing" / "release" / "lamp-control.exe"
HTTP_PORT, UDP_PORT = 16021, 60222
LED_DTYPE = np.dtype([("id", ">u2"), ("rgb", "u1", 3), ("white", "u1"), ("time", ">u2")])
WARM_WHITE = (255, 150, 70)
KEY = "TEST-KEY"
SERIAL = "N00X00TEST"
LAMP = f"127.8.{os.getpid() // 250 % 250}.{os.getpid() % 250 + 1}"  # its own address, so test runs can overlap


class FakeLamp(BaseHTTPRequestHandler):
    scene, pairing, on = "Cozy Glow", False, True
    answers = {}  # what this firmware answers instead, by the end of the path. A function gets the scene
    changes = []  # everything but GET requests

    def log_message(self, *args):
        pass

    def go(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "{}")
        status, out = 200, None
        special = next((end for end in FakeLamp.answers if self.path.endswith(end)), None)
        if self.command != "GET":
            FakeLamp.changes.append(body)
        if self.path == "/api/v1/new":
            status, out = (200, {"auth_token": KEY}) if FakeLamp.pairing else (403, None)
        elif f"/{KEY}/" not in self.path:
            status = 401
        elif self.command == "GET" and special:
            out = FakeLamp.answers[special]
            out = out(FakeLamp.scene) if callable(out) else out
            if isinstance(out, HTTPStatus):
                status, out = out, None
        elif self.path.endswith("/effects/select"):
            out = FakeLamp.scene
        elif self.path.endswith("/state/on"):
            out = {"on": {"value": FakeLamp.on}}
        elif self.path.endswith("/state"):
            status, FakeLamp.on = 204, body["on"]["value"]
        elif self.path.endswith("/length"):
            out = {"numLEDs": 24}
        elif self.command == "GET":
            out = {"name": "Fake lamp", "serialNo": SERIAL, "manufacturer": "Nanoleaf", "firmwareVersion": "5.2.0",
                   "model": "NL00K0"}
        else:
            status, FakeLamp.scene = 204, body.get("select", "*ExtControl*")
        raw = out if isinstance(out, bytes) else json.dumps(out).encode() if out is not None else b""
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_PUT = do_POST = go


def wrapped(scene):
    """Firmware 5.2 sends an object, with an empty name while a program controls the lamp live."""
    return {"select": "" if scene.startswith("*") else scene}


class AppTest(unittest.TestCase):
    """Runs the program in an empty folder, next to a simulated lamp."""

    @classmethod
    def setUpClass(cls):
        if not PROGRAM.exists():
            raise unittest.SkipTest("the program isn't built for testing")
        cls.fake = ThreadingHTTPServer((LAMP, HTTP_PORT), FakeLamp)
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()
        cls.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        cls.udp.bind((LAMP, UDP_PORT))
        cls.frames = []
        threading.Thread(target=cls.receive, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.fake.shutdown()
        cls.fake.server_close()

    @classmethod
    def receive(cls):
        while True:
            data = cls.udp.recv(4096)
            leds = np.frombuffer(data[2:], LED_DTYPE)
            assert int.from_bytes(data[:2], "big") == len(leds) == 24 and list(leds["id"]) == list(range(24))
            cls.frames.append((time.perf_counter(), leds["rgb"].astype(int)))

    def setUp(self):
        FakeLamp.scene, FakeLamp.pairing, FakeLamp.on = "Cozy Glow", False, True
        FakeLamp.answers, FakeLamp.changes = {}, []
        self.folder = Path(tempfile.mkdtemp())
        self.write("lamp.json", {"ip": LAMP, "token": KEY})
        self.write("settings.json", {"delay": 0, "mode": "pulse"})
        self.app = None

    def tearDown(self):
        if self.app:
            self.app.kill()
            self.app.wait()
            self.app.stdout.close()

    def write(self, name, values):
        (self.folder / name).write_text(json.dumps(values), encoding="utf-8")

    def read(self, name):
        return json.loads((self.folder / name).read_text(encoding="utf-8"))

    def run_app(self, *args, **more):
        env = {**os.environ, "LIGHTSHOW_NEIGHBOURS": LAMP}
        return subprocess.Popen([PROGRAM, *args, "--folder", self.folder], stdout=subprocess.PIPE, text=True, encoding="utf-8",
                                env={**env, **more})

    def begin(self, state="running", *args):
        """Starts the program, or the show in it."""
        if self.app:
            self.ask("POST", "/start")
        else:
            self.app = self.run_app("gui", "--no-browser", "--port", "0", *args)
            self.port = int(self.app.stdout.readline().rsplit(":", 1)[1].strip("/\n"))
        self.wait_for(state)

    def ask(self, method, path, body=None, raw=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=12)
        headers = {"Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in headers.items()}}
        conn.request(method, path, raw if raw is not None else json.dumps(body or {}) if method == "POST" else None, headers)
        reply = conn.getresponse()
        answer = reply.status, reply.read()
        conn.close()
        return answer

    def status(self):
        return json.loads(self.ask("GET", "/status")[1])

    def sound(self):
        return json.loads(self.ask("GET", "/testing")[1])

    def snapshot(self):
        """What an open page is told."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/events")
        event = json.loads(conn.getresponse().readline()[6:])
        conn.close()
        return event

    def wait_for(self, state, seconds=5):
        end = time.monotonic() + seconds
        while (now := self.status())["state"] != state and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual(now["state"], state, now["message"])

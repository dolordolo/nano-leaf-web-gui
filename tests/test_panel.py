"""The whole program against a simulated lamp on this PC. No real lamp or sound is used."""
import base64
import http.client
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from lightshow import lamp as lamps
from lightshow import presets, settings, show
from lightshow.audio import FFT_SIZE, Loopback
from lightshow.server import PanelServer

KEY = "TEST-KEY"
LAMP = f"127.7.{os.getpid() // 250 % 250}.{os.getpid() % 250 + 1}"  # its own address, so test runs can overlap


class FakeLamp(BaseHTTPRequestHandler):
    scene, pairing = "Cozy Glow", False

    def log_message(self, *args):
        pass

    def go(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "{}")
        status, out = 200, None
        if self.path == "/api/v1/new":
            status, out = (200, {"auth_token": KEY}) if FakeLamp.pairing else (403, None)
        elif f"/{KEY}/" not in self.path:
            status = 401
        elif self.path.endswith("/effects/select"):
            out = FakeLamp.scene
        elif self.path.endswith("/length"):
            out = {"numLEDs": 24}
        elif self.command == "GET":
            out = {"name": "Fake lamp"}
        else:
            status, FakeLamp.scene = 204, body.get("select", "*ExtControl*")
        raw = json.dumps(out).encode() if out is not None else b""
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_PUT = do_POST = go


class Drum(Loopback):
    """A kick drum exactly once a second, so the light's timing can be measured."""

    def open(self):
        changed, self.name, self.rate, self.channels = self.name != "Test drum", "Test drum", 48000, 1
        self.begin = self.filled = time.perf_counter()
        self.stop = threading.Event()
        threading.Thread(target=self._drum, daemon=True).start()
        return changed

    def close(self):
        if hasattr(self, "stop"):
            self.stop.set()

    def _drum(self):
        made = 0
        while not self.stop.wait(0.005):
            ready = int((time.perf_counter() - self.begin) * self.rate) // 480 * 480
            if ready > made:
                t = self.begin + np.arange(made, ready) / self.rate
                self._on_audio((0.6 * np.sin(2 * np.pi * 60 * (t % 1)) * np.exp(-(t % 1) / 0.06))
                               .astype(np.float32).tobytes(), 0, None, 0)
                made = ready

    def quiet_for(self):
        return 0.0


class Panel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(tempfile.mkdtemp())
        settings.LAMP_FILE, settings.SETTINGS_FILE = folder / "lamp.json", folder / "settings.json"
        presets.FILE = folder / "presets.json"
        show.Loopback = Drum
        lamps.own_address = lambda: LAMP
        lamps.neighbours = lambda ip: [LAMP]
        cls.fake = ThreadingHTTPServer((LAMP, lamps.HTTP_PORT), FakeLamp)
        threading.Thread(target=cls.fake.serve_forever, daemon=True).start()
        cls.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        cls.udp.bind((LAMP, lamps.UDP_PORT))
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
            leds = np.frombuffer(data[2:], lamps.LED_DTYPE)
            assert int.from_bytes(data[:2], "big") == len(leds) == 24 and list(leds["id"]) == list(range(24))
            cls.frames.append((time.perf_counter(), leds["rgb"].astype(int)))

    def setUp(self):
        FakeLamp.scene, FakeLamp.pairing = "Cozy Glow", False
        settings.write(settings.LAMP_FILE, {"ip": LAMP, "token": KEY})
        self.show = show.Show({**settings.DEFAULTS, "delay": 0, "mode": "pulse"})
        self.server = PanelServer(self.show, port=0)
        self.serving = threading.Thread(target=self.server.serve_forever, args=(0.05,))
        self.serving.start()

    def tearDown(self):
        self.server.shutdown()
        self.serving.join(5)
        self.show.close()
        self.server.server_close()

    def ask(self, method, path, body=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=12)
        headers = {"Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in headers.items()}}
        conn.request(method, path, json.dumps(body or {}) if method == "POST" else None, headers)
        reply = conn.getresponse()
        answer = reply.status, reply.read()
        conn.close()
        return answer

    def wait_for(self, state, seconds=5):
        end = time.monotonic() + seconds
        while self.show.state != state and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual(self.show.state, state, self.show.message)

    def begin(self):
        self.ask("POST", "/start")
        self.wait_for("running")

    def test_only_this_pcs_own_page_is_allowed(self):
        status, page = self.ask("GET", "/")
        self.assertEqual(status, 200)
        self.assertNotIn(b"/*OPTIONS*/", page)
        self.assertNotIn(KEY.encode(), page)
        self.assertEqual(self.ask("GET", "/", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/stop", Origin="http://evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/stop", Content_Type="text/plain")[0], 403)
        self.assertEqual(self.ask("POST", "/settings", [1])[0], 404)
        self.assertEqual(self.ask("GET", "/../lamp.json")[0], 404)

    def test_light_follows_the_beat_by_the_chosen_delay(self):
        def lag():
            self.frames.clear()
            time.sleep(4.2)
            values = [(t, rgb.max()) for t, rgb in list(self.frames)]
            hits = [t % 1 * 1000 for (_, a), (t, b) in zip(values, values[1:]) if b - a > 60]
            self.assertGreaterEqual(len(hits), 3)
            return float(np.median(hits))
        self.begin()
        time.sleep(1.2)
        early = lag()
        self.ask("POST", "/settings", {"delay": 150})
        time.sleep(0.4)
        late = lag()
        print(f"\nlight after beat: {early:.0f} ms, with a 150 ms delay {late:.0f} ms")
        self.assertLess(early, 60)
        self.assertTrue(110 < late - early < 190)

    def test_delay_test(self):
        """Only white flashes on the kicks, whatever is set, and back to normal if the page goes away."""
        self.ask("POST", "/settings", {"mode": "aurora", "palette": "blue", "brightness": 0.1, "smooth": 1, "delay": 40})
        self.begin()
        time.sleep(1.2)
        end = time.monotonic() + 4.2
        self.ask("POST", "/test", {"on": True})
        time.sleep(0.6)
        self.frames.clear()
        while time.monotonic() < end:
            self.ask("POST", "/test", {"on": True})
            time.sleep(0.5)
        values = [(t % 1, rgb) for t, rgb in list(self.frames)]
        lit = [t for t, rgb in values if rgb.max() > 200]
        self.assertTrue(all(0.04 < t < 0.25 for t in lit) and len(lit) >= 6, lit)
        self.assertGreater(min(rgb.min() for _, rgb in values if rgb.max() > 200), 170)  # white, not blue
        self.assertEqual(max(rgb.max() for t, rgb in values if 0.45 < t < 0.98), 0)  # dark in between
        self.assertEqual(self.show.settings["mode"], "aurora")
        time.sleep(3.6)  # the page stopped asking
        self.frames.clear()
        time.sleep(1)
        self.assertLess(max(rgb.max() for _, rgb in list(self.frames)), 40)

    def test_settings_change_the_light_live_and_are_saved(self):
        self.begin()
        self.ask("POST", "/settings", {"mode": "level", "palette": "blue", "drift": 0})
        time.sleep(1)
        self.frames.clear()
        time.sleep(1.2)
        seen = np.array([rgb for _, rgb in self.frames])
        self.assertGreater(seen[:, 0].sum(), seen[:, -1].sum())  # fills from the bottom
        self.assertGreater(seen[:, 0, 2].sum(), 3 * seen[:, 0, 0].sum())  # blue
        self.assertEqual(settings.load()["palette"], "blue")

    def test_soft_glow_when_the_music_stops(self):
        """Real silence detection: music, then only the faint noise a paused program sends, then music again."""
        class Player(Drum):
            playing = True
            quiet_for = Loopback.quiet_for

            def _on_audio(self, data, *rest):
                if not Player.playing:
                    data = np.full(len(data) // 4, 3e-5, np.float32).tobytes()
                return super()._on_audio(data, *rest)

        def brightest(seconds):
            self.frames.clear()
            time.sleep(seconds)
            return [rgb.max() for _, rgb in list(self.frames)]

        show.Loopback = Player
        self.addCleanup(setattr, show, "Loopback", Drum)
        self.ask("POST", "/settings", {"idle": "glow", "palette": "red"})
        self.begin()
        time.sleep(2)
        self.assertLess(min(brightest(1)), 30)  # dark between the beats
        Player.playing = False
        time.sleep(4.5)
        glow = brightest(1)
        self.assertGreater(min(glow), 70)
        self.assertLess(max(glow), 160)
        self.assertTrue(self.show.quiet)
        self.ask("POST", "/settings", {"idle": "dark"})
        time.sleep(1.5)
        self.assertLess(max(brightest(0.5)), 5)
        self.ask("POST", "/settings", {"idle": "glow"})
        Player.playing = True
        time.sleep(1.5)
        self.assertLess(min(brightest(1.2)), 30)  # the glow makes room for the music

    def test_effects_page_needs_no_sound(self):
        """It never opens the sound output, and the lamp can change page while it runs."""
        opened, works = [], [False]

        class Output(Drum):
            def open(self):
                opened.append(time.perf_counter())
                if not works[0]:
                    raise OSError("no sound output")
                return super().open()

        show.Loopback = Output
        self.addCleanup(setattr, show, "Loopback", Drum)
        self.assertIn(b'<body class="page-sound">', self.ask("GET", "/")[1])
        self.ask("POST", "/settings", {"source": "effects", "effects": {"mode": "tide", "palette": "blue", "drift": 0}})
        self.assertIn(b'<body class="page-effects">', self.ask("GET", "/")[1])  # opens the page in use
        self.assertIn(b'<body class="page-sound">', self.ask("GET", "/sound")[1])
        self.begin()
        time.sleep(1)
        self.assertEqual((opened, self.show.effect), ([], "tide"))
        seen = np.array([rgb for _, rgb in self.frames[-20:]])
        self.assertGreater(seen[:, 0, 2].min(), 80)  # blue at the bottom, steady, no beat in it
        self.assertEqual(json.loads(self.ask("GET", "/status")[1])["page"], "effects")

        works[0] = True
        self.ask("POST", "/settings", {"source": "sound", "mode": "pulse"})
        time.sleep(1.5)
        self.assertEqual((len(opened), self.show.effect, self.show.output), (1, "pulse", "Test drum"))
        listening = self.show.audio
        self.ask("POST", "/settings", {"source": "effects"})
        time.sleep(0.5)
        self.assertEqual((self.show.state, self.show.audio, self.show.effect), ("running", None, "tide"))
        self.assertTrue(listening.stop.is_set())  # it stopped listening
        self.ask("POST", "/stop")
        self.assertEqual(FakeLamp.scene, "Cozy Glow")

    def test_colours_from_a_picture(self):
        picture = np.zeros((48, 48, 3), np.uint8)
        picture[:24], picture[24:] = (230, 30, 20), (20, 60, 220)
        status, answer = self.ask("POST", "/picture", {"pixels": base64.b64encode(picture.tobytes()).decode()})
        colours = [[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in json.loads(answer)["colours"]]
        self.assertEqual(status, 200)
        self.assertTrue(any(r > 200 and b < 80 for r, g, b in colours) and any(b > 200 and r < 80 for r, g, b in colours), colours)
        for wrong in ({}, {"pixels": ""}, {"pixels": "AAA"}, {"pixels": "AAAAAA=="}, {"pixels": 5}, {"pixels": "é"}):
            self.assertEqual(self.ask("POST", "/picture", wrong)[0], 400, wrong)

    def test_events_and_status(self):
        self.begin()
        time.sleep(0.2)
        status = json.loads(self.ask("GET", "/status")[1])
        self.assertEqual(status, {"state": "running", "message": "", "page": "sound", "light": "Fake lamp", "leds": 24,
                                  "listening_to": "Test drum", "music_playing": True})
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        conn.request("GET", "/events")
        event = json.loads(conn.getresponse().readline()[6:])
        conn.close()
        self.assertEqual((event["state"], len(event["leds"]), len(event["meter"])), ("running", 24, 36))
        self.assertNotIn(KEY, json.dumps(event))

    def test_presets(self):
        first = json.loads(self.ask("GET", "/presets")[1])
        self.assertEqual(first["presets"], [])  # the person makes them all
        mine = {"name": "Mine", "mode": "ripple", "palette": "laser"}
        status, answer = self.ask("POST", "/presets", {"version": first["version"], "presets": [mine]})
        saved = json.loads(answer)
        self.assertEqual((status, [preset["name"] for preset in saved["presets"]]), (200, ["Mine"]))
        self.assertEqual(len(saved["presets"][0]["preview"]), 60 * 24 * 4)
        self.assertEqual(presets.load()["sound"][0]["mode"], "ripple")
        stale = self.ask("POST", "/presets", {"version": first["version"], "presets": []})
        self.assertEqual((stale[0], len(presets.load()["sound"])), (409, 1))  # an old tab can't wipe them
        other = json.loads(self.ask("GET", "/presets/effects")[1])
        self.assertEqual(other["presets"], [])  # each page has its own
        calm = {"name": "Mine", "mode": "tide", "speed": 0.5}
        self.assertEqual(self.ask("POST", "/presets/effects", {"version": other["version"], "presets": [calm]})[0], 200)
        self.assertEqual([presets.load()[page][0]["mode"] for page in ("sound", "effects")], ["ripple", "tide"])
        self.ask("POST", "/settings", {"preset": "Mine"})
        self.assertEqual(settings.load()["preset"], "Mine")

    def test_scene_comes_back_and_takeover_is_respected(self):
        self.begin()
        self.assertEqual(FakeLamp.scene, "*ExtControl*")
        self.ask("POST", "/stop")
        self.assertEqual(FakeLamp.scene, "Cozy Glow")
        self.begin()
        FakeLamp.scene = "Ocean Breeze"  # someone picks a scene in the app
        self.wait_for("stopped")
        self.assertIn("Ocean Breeze", self.show.message)
        self.assertEqual(FakeLamp.scene, "Ocean Breeze")
        self.begin()
        self.assertEqual(self.ask("POST", "/quit")[0], 200)
        self.serving.join(5)
        self.assertFalse(self.serving.is_alive())
        self.assertEqual(FakeLamp.scene, "Ocean Breeze")

    def test_pairing(self):
        settings.write(settings.LAMP_FILE, {"ip": LAMP, "token": "OLD"})
        self.ask("POST", "/start")
        self.wait_for("unpaired")
        self.assertIn("pair it again", self.show.message)
        self.ask("POST", "/pair")
        time.sleep(0.5)
        self.assertEqual(self.show.state, "pairing")
        self.ask("POST", "/stop")
        self.assertEqual(self.show.state, "unpaired")
        self.ask("POST", "/pair")
        time.sleep(0.3)
        FakeLamp.pairing = True  # the person taps Connect to API
        self.wait_for("running")
        self.assertEqual(settings.read(settings.LAMP_FILE)["token"], KEY)


if __name__ == "__main__":
    unittest.main()

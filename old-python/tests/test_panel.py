"""The whole program against a simulated lamp on this PC. No real lamp or sound is used."""
import base64
import contextlib
import http.client
import io
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import numpy as np

from lightshow import __main__ as commands
from lightshow import lamp as lamps
from lightshow import presets, settings, show
from lightshow.audio import FFT_SIZE, Loopback
from lightshow.server import PanelServer

KEY = "TEST-KEY"
SERIAL = "N00X00TEST"
LAMP = f"127.7.{os.getpid() // 250 % 250}.{os.getpid() % 250 + 1}"  # its own address, so test runs can overlap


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
        FakeLamp.scene, FakeLamp.pairing, FakeLamp.on = "Cozy Glow", False, True
        FakeLamp.answers, FakeLamp.changes = {}, []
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
        self.assertEqual(status, {"state": "running", "message": "", "page": "sound", "light": "Fake lamp",
                                  "light_is_on": True, "leds": 24, "listening_to": "Test drum", "music_playing": True})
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

    def test_scene_in_an_object(self):
        """The same as above on newer firmware, which used to stop the show before it began."""
        FakeLamp.answers = {"/effects/select": wrapped}
        self.begin()
        time.sleep(3.5)  # long enough to look for a takeover
        self.assertEqual((self.show.state, self.show.message), ("running", ""))
        self.ask("POST", "/stop")
        self.assertEqual(FakeLamp.scene, "Cozy Glow")
        self.assertEqual(settings.read(settings.LAMP_FILE)["scene"], "Cozy Glow")
        self.begin()
        FakeLamp.scene = "Ocean Breeze"
        self.wait_for("stopped")
        self.assertEqual(self.show.message, "The lamp was switched to Ocean Breeze. Press Start to take it back.")
        self.assertEqual(FakeLamp.scene, "Ocean Breeze")

    def test_scene_without_a_name(self):
        """The show runs anyway, isn't taken for a takeover, and ends in warm white."""
        for answer in ({"select": ""}, {"select": None}, {"select": {"id": 3}}, {"mode": "Cozy Glow"}, {}, [],
                       ["Cozy Glow"], 7, True, None, b"Cozy Glow", b"\xff", HTTPStatus.NOT_FOUND):
            with self.subTest(answer=answer):
                FakeLamp.answers, FakeLamp.changes = {"/effects/select": answer}, []
                self.begin()
                done = mock.Mock(**{"wait.side_effect": [False, False, True], "is_set.return_value": False})
                lamp = lamps.Lamp(LAMP, KEY)
                self.show._watch(lamp, done)
                lamp.close()
                self.assertEqual((done.wait.call_count, self.show.taken_over), (3, False))
                self.ask("POST", "/stop")
                self.assertEqual((self.show.state, self.show.message), ("stopped", ""))
                time.sleep(0.05)
                self.assertTrue((self.frames[-1][1] == lamps.WARM_WHITE).all())
                self.assertEqual([list(change) for change in FakeLamp.changes], [["write"]])  # no scene was picked
                self.assertEqual(settings.read(settings.LAMP_FILE)["scene"], "")

    def test_saved_scene_after_a_crash(self):
        """The lamp is still under live control, so the scene comes from lamp.json, if that makes sense."""
        for saved, picked in (("Cozy Glow", ["Cozy Glow"]), ({"select": "Cozy Glow"}, ["Cozy Glow"]),
                              ({"mode": 1}, []), (["Cozy Glow"], []), (5, []), (None, []), ("", [])):
            with self.subTest(saved=saved):
                FakeLamp.scene, FakeLamp.changes = "*ExtControl*", []
                settings.write(settings.LAMP_FILE, {"ip": LAMP, "token": KEY, "scene": saved})
                self.begin()
                self.ask("POST", "/stop")
                self.assertEqual((self.show.state, self.show.message), ("stopped", ""))
                self.assertEqual([change["select"] for change in FakeLamp.changes if "select" in change], picked)

    def test_other_answers(self):
        for answer in ({}, {"numLEDs": 0}, {"numLEDs": "24"}, [24], "24", None, b"24 LEDs", HTTPStatus.NOT_FOUND):
            with self.subTest(length=answer):  # never one lit LED without a word
                FakeLamp.answers = {"/length": answer}
                self.ask("POST", "/start")
                self.wait_for("error")
                self.assertIn("how many LEDs", self.show.message)
        self.assertEqual(FakeLamp.changes, [])
        FakeLamp.answers = {f"/{KEY}/": ["Fake lamp"], "/length": 24}
        self.begin()
        self.assertEqual((self.show.lamp, len(self.show.frame)), ("Lamp", 24))
        with mock.patch.object(lamps, "request", side_effect=[["no lamp"], "no lamp", {"auth_token": KEY}]):
            self.assertEqual(lamps.pair(["a", "b", "c"], 5), {"ip": "c", "token": KEY})

    def test_quits_when_nobody_uses_it(self):
        ended = lambda seconds: self.serving.join(seconds) or not self.serving.is_alive()
        page = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=12)
        page.request("GET", "/events")
        events = page.getresponse()
        events.readline()
        self.server.patience = 0.4
        self.assertFalse(ended(1), "quit although a page was open")
        self.begin()
        events.close()
        page.close()
        self.assertFalse(ended(1), "quit although the show was running")
        self.ask("POST", "/power", {"on": False})
        self.wait_for("off")
        self.assertFalse(ended(1), "quit although the lamp's button would resume the show")
        self.ask("POST", "/stop")
        for _ in range(5):
            self.assertFalse(ended(0.2), "quit although something still asked")
            self.ask("GET", "/status")
        self.assertTrue(ended(3), "still running")
        self.assertEqual(self.server.pages, 0)

    def test_what_the_lamp_answers(self):
        """The text people send to someone who helps. It must not tell whose lamp it is."""
        def output():
            text = io.StringIO()
            with mock.patch("sys.argv", ["lightshow", "lamp"]), contextlib.redirect_stdout(text):
                try:
                    commands.main()
                except SystemExit as stop:
                    print(stop)
            for private in (KEY, LAMP, SERIAL, "Fake lamp", "02:00:00:aa:bb:cc", "020000AABBCC", "fe80::", "secret"):
                self.assertNotIn(private.lower(), text.getvalue().lower())
            return text.getvalue()

        self.assertEqual(json.loads(output()), {"model": "NL00K0", "firmware": "5.2.0", "length": {"numLEDs": 24},
                                                "scene": "Cozy Glow"})
        FakeLamp.answers = {"/effects/select": wrapped}
        self.assertEqual(json.loads(output())["scene"], {"select": "Cozy Glow"})
        FakeLamp.answers = {"/length": HTTPStatus.NOT_FOUND, "/effects/select": {
            "select": f"Fake LAMP {KEY} {SERIAL.lower()} http://{LAMP}:16021", KEY: 1, "deviceId": "secret",
            "wifi": [{"mac": "secret", "is": "02:00:00:AA:BB:CC 020000aabbcc fe80::1:2:3:4"}], "animType": "plugin"}}
        answer = json.loads(output())
        self.assertIn("404", answer["length"])
        self.assertEqual(answer["scene"]["animType"], "plugin")
        self.assertEqual(answer["scene"]["deviceId"], "(hidden)")
        FakeLamp.answers = {"/effects/select": f"Cozy Glow, {KEY}".encode()}  # not JSON
        self.assertEqual(json.loads(output())["scene"], "Cozy Glow, (hidden)")

        for config in ({}, {"ip": LAMP, "token": "secret"}, {"ip": LAMP, "token": f"{KEY} secret"},
                       {"ip": 5, "token": KEY}):
            with self.subTest(config=config):
                settings.write(settings.LAMP_FILE, config)
                self.assertNotIn("{", output())
        lamps.neighbours, normal = lambda ip: [], lamps.neighbours
        self.addCleanup(setattr, lamps, "neighbours", normal)
        settings.write(settings.LAMP_FILE, {"ip": "127.0.0.2", "token": KEY})
        self.assertIn("Couldn't find the lamp", output())
        lamps.neighbours = normal  # the router gave the lamp a new address
        self.assertEqual(json.loads(output())["model"], "NL00K0")
        self.assertEqual(settings.read(settings.LAMP_FILE)["ip"], "127.0.0.2")  # it changes nothing
        self.assertEqual(FakeLamp.changes, [])

    def switch(self, on):
        self.assertEqual(self.ask("POST", "/power", {"on": on})[0], 200)

    def is_dark(self):
        """No light is sent any more, and the lamp and the panel both say off."""
        time.sleep(0.1)
        sent = len(self.frames)
        time.sleep(0.3)
        status = json.loads(self.ask("GET", "/status")[1])
        self.assertEqual((len(self.frames) - sent, FakeLamp.on, status["light_is_on"], self.show.audio),
                         (0, False, False, None))

    def is_playing(self):
        self.wait_for("running")
        sent = len(self.frames)
        time.sleep(0.4)
        self.assertGreater(len(self.frames) - sent, 5)
        self.assertEqual((FakeLamp.on, self.show.on, self.show.message), (True, True, ""))

    def test_on_and_off_during_a_show(self):
        for firmware, answers in (("4", {}), ("5.2", {"/effects/select": wrapped})):
            with self.subTest(firmware=firmware):
                FakeLamp.scene, FakeLamp.on, FakeLamp.answers = "Cozy Glow", True, answers
                self.begin()
                self.switch(False)
                self.wait_for("off")
                self.is_dark()
                self.switch(True)
                self.is_playing()
                self.switch(False)
                self.switch(True)  # right after each other
                self.is_playing()
                self.switch(False)
                self.wait_for("off")
                self.ask("POST", "/start")  # does the same as switching it on
                self.is_playing()

                FakeLamp.on = False  # the button on the cable
                self.wait_for("off", 7)
                self.is_dark()
                FakeLamp.on = True
                self.wait_for("running", 5)
                self.is_playing()

                self.switch(False)
                self.wait_for("off")
                FakeLamp.changes = []
                self.ask("POST", "/stop")
                self.assertEqual((self.show.state, FakeLamp.on, FakeLamp.changes), ("stopped", False, []))  # stays off
                self.begin()
                self.is_playing()
                self.ask("POST", "/stop")
                self.assertEqual((FakeLamp.on, FakeLamp.scene), (True, "Cozy Glow"))  # not forgotten while it was off

    def test_starting_lights_a_lamp_that_is_off(self):
        FakeLamp.on = False
        self.begin()
        self.is_playing()

    def test_scene_picked_while_off(self):
        self.begin()
        self.switch(False)
        self.wait_for("off")
        FakeLamp.changes = []
        FakeLamp.scene, FakeLamp.on = "Ocean Breeze", True  # in the Nanoleaf app
        self.wait_for("stopped")
        self.assertIn("Ocean Breeze", self.show.message)
        self.assertEqual((FakeLamp.scene, FakeLamp.changes, self.show.on), ("Ocean Breeze", [], True))

    def test_on_and_off_without_a_show(self):
        def settled(on):
            end = time.monotonic() + 7
            while (self.show.on, self.show.state) != (on, "stopped") and time.monotonic() < end:
                self.show.glance()  # an open page does this
                time.sleep(0.05)
            self.assertEqual((self.show.on, self.show.state, self.show.message), (on, "stopped", ""))

        settled(True)
        self.switch(False)
        settled(False)
        self.assertFalse(FakeLamp.on)
        FakeLamp.on = True  # the button on the cable
        settled(True)
        FakeLamp.on = False
        settled(False)
        self.switch(True)
        settled(True)
        self.assertEqual((FakeLamp.on, FakeLamp.scene), (True, "Cozy Glow"))
        self.assertNotIn("select", [key for change in FakeLamp.changes for key in change])  # its scene was still there

        for answers in {}, {"/effects/select": wrapped}:  # left under live control, so nothing would light it
            FakeLamp.scene, FakeLamp.on, FakeLamp.answers = "*ExtControl*", False, answers
            settings.write(settings.LAMP_FILE, {"ip": LAMP, "token": KEY, "scene": "Cozy Glow", "live": True})
            self.show.on = False
            self.switch(True)
            settled(True)
            self.assertEqual((FakeLamp.on, FakeLamp.scene), (True, "Cozy Glow"))
            self.assertFalse(settings.read(settings.LAMP_FILE)["live"])

        self.assertEqual(self.ask("POST", "/power", {"on": "yes"})[0], 404)
        self.assertEqual(self.ask("POST", "/power", {})[0], 404)
        self.assertEqual(self.ask("POST", "/power", {"on": False}, Origin="http://evil.example")[0], 403)
        self.assertTrue(FakeLamp.on)
        settings.write(settings.LAMP_FILE, {})
        self.switch(True)
        self.wait_for("unpaired")

    def test_lamp_that_does_not_say_if_it_is_on(self):
        for answer in ({}, None, [], {"on": 1}, {"on": {}}, b"on", HTTPStatus.NOT_FOUND):
            with self.subTest(answer=answer):
                FakeLamp.answers, FakeLamp.changes = {"/state/on": answer}, []
                self.begin()
                self.ask("POST", "/stop")
                self.assertEqual((self.show.state, self.show.message, FakeLamp.scene), ("stopped", "", "Cozy Glow"))
                self.assertEqual([list(change) for change in FakeLamp.changes], [["write"], ["select"]])
        lamp = lamps.Lamp(LAMP, KEY)
        self.addCleanup(lamp.close)
        FakeLamp.answers = {"/state/on": {"value": False}}
        self.assertIs(lamp.is_on(), False)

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

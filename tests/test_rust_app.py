"""The whole Rust program from the outside, against a simulated lamp on this PC. No real lamp or sound is used.

Build it first, in the rust folder: cargo build --release --features testing --target-dir target/testing
"""
import base64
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
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import numpy as np

from lightshow import lamp as lamps
from tests.test_panel import KEY, SERIAL, FakeLamp, wrapped

PROGRAM = Path(__file__).resolve().parent.parent / "rust" / "target" / "testing" / "release" / "lamp-control.exe"
LAMP = f"127.8.{os.getpid() // 250 % 250}.{os.getpid() % 250 + 1}"  # its own address, so test runs can overlap
NO_SOUND, DRUM, FAINT_NOISE = 0, 1, 2


class RustApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not PROGRAM.exists():
            raise unittest.SkipTest("the Rust version isn't built for testing")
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

    # ---------------------------------------------------------------- the panel

    def test_only_this_pcs_own_page_is_allowed(self):
        self.begin()
        status, page = self.ask("GET", "/")
        self.assertEqual(status, 200)
        self.assertNotIn(b"/*OPTIONS*/", page)
        self.assertNotIn(KEY.encode(), page)
        for reply in (self.ask("GET", "/", Host="evil.example"), self.ask("GET", "/events", Host="evil.example"),
                      self.ask("POST", "/stop", Origin="http://evil.example"), self.ask("POST", "/stop", Origin="null"),
                      self.ask("POST", "/stop", Origin=f"https://127.0.0.1:{self.port}"),
                      self.ask("POST", "/stop", Content_Type="text/plain"), self.ask("POST", "/settings", raw="x" * 40000)):
            self.assertEqual(reply[0], 403)
        self.assertEqual(self.ask("POST", "/stop", Origin=f"http://localhost:{self.port}", Host=f"localhost:{self.port}")[0], 200)
        self.assertEqual(self.ask("POST", "/settings", [1])[0], 404)
        self.assertEqual(self.ask("POST", "/settings", raw="{")[0], 400)
        for path in ("/../lamp.json", "/lamp.json", "//", "/settings", "/%2e%2e/lamp.json"):
            self.assertEqual(self.ask("GET", path)[0], 404, path)
        self.assertEqual(self.ask("DELETE", "/")[0], 404)

    def test_odd_requests(self):
        """Whatever another program sends, the panel goes on."""
        self.begin()
        for data in (b"", b"\r\n\r\n", b"GET\r\n\r\n", b"GET / HTTP/1.1\r\n\r\n", b"GET / HTTP/1.1\r\nno colon\r\n\r\n", b"\xff\xfe\r\n\r\n",
                     b"A" * 50000, b"POST /stop HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: -5\r\n\r\n",
                     f"POST /stop HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nContent-Type: application/json\r\nContent-Length: 50\r\n\r\n{{}}".encode(),
                     f"POST /stop HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nContent-Type: application/json\r\nContent-Length: 2\r\n"
                     "Transfer-Encoding: chunked\r\n\r\n{}".encode()):
            with self.subTest(data=data[:60]), socket.create_connection(("127.0.0.1", self.port), timeout=3) as s:
                s.sendall(data)
                s.shutdown(socket.SHUT_WR)
                try:
                    reply = s.recv(4096)
                except ConnectionError:
                    reply = b""
                self.assertIn(reply[9:12], (b"", b"400", b"403"))
        with socket.create_connection(("127.0.0.1", self.port), timeout=3) as s:  # two questions at once, one connection
            s.sendall(f"GET /x HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n\r\n".encode() * 2)
            time.sleep(0.2)
            self.assertEqual(s.recv(4096).count(b"404 Not Found"), 2)
        self.assertEqual(self.status()["state"], "running")

    def test_events_and_status(self):
        self.begin()
        time.sleep(1.2)  # the drum plays once a second
        self.assertEqual(self.status(), {"state": "running", "message": "", "page": "sound", "light": "Fake lamp",
                                         "light_is_on": True, "leds": 24, "listening_to": "Test drum", "music_playing": True})
        event = self.snapshot()
        self.assertEqual((event["state"], len(event["leds"]), len(event["meter"])), ("running", 24, 36))
        self.assertNotIn(KEY, json.dumps(event))

    def test_same_page_as_python(self):
        """What the page is told when it loads, and while it is open, has the same parts as in the Python version."""
        from lightshow import server, settings, show
        with mock.patch.object(show, "NowPlaying", return_value=mock.Mock(title="", artist="", cover=None, colours=None, version=0)):
            mine = server.PanelServer(show.Show(settings.DEFAULTS), port=0)
        panel = server.Panel.__new__(server.Panel)
        panel.server = mine
        self.write("settings.json", {})
        self.begin()
        for page in ("sound", "effects"):
            theirs = self.ask("GET", f"/{page}")[1].decode()
            options = [json.JSONDecoder().raw_decode(text, text.index('{"page"'))[0] for text in (panel.page(page), theirs)]
            if page == "sound":  # Python also sends these, but the page doesn't use them
                del options[0]["defaults"]["source"], options[0]["defaults"]["effects"]
            self.assertEqual(*options)
            self.assertEqual([list(o["effects"]) + list(o["palettes"]) for o in options][0], list(options[1]["effects"]) + list(options[1]["palettes"]))
        event, wanted = self.snapshot(), panel.snapshot()
        self.assertEqual(event.keys(), wanted.keys())
        self.assertEqual(event["settings"], wanted["settings"])
        self.assertEqual(event["song"].keys(), wanted["song"].keys())
        for path, pictures in (("/previews", 11), ("/previews/effects", 19)):
            found = json.loads(self.ask("GET", path)[1])
            self.assertEqual([len(found)] + [len(p) for p in found.values()], [pictures] + [60 * 24 * 4] * pictures)
        mine.server_close()

    def test_colours_from_a_picture(self):
        self.begin()
        picture = np.zeros((48, 48, 3), np.uint8)
        picture[:24], picture[24:] = (230, 30, 20), (20, 60, 220)
        status, answer = self.ask("POST", "/picture", {"pixels": base64.b64encode(picture.tobytes()).decode()})
        colours = [[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in json.loads(answer)["colours"]]
        self.assertEqual(status, 200)
        self.assertTrue(any(r > 200 and b < 80 for r, g, b in colours) and any(b > 200 and r < 80 for r, g, b in colours), colours)
        for wrong in ({}, {"pixels": ""}, {"pixels": "AAA"}, {"pixels": "AAAAAA=="}, {"pixels": 5}, {"pixels": "é"}):
            self.assertEqual(self.ask("POST", "/picture", wrong)[0], 400, wrong)

    def test_presets(self):
        self.begin()
        first = json.loads(self.ask("GET", "/presets")[1])
        self.assertEqual(first["presets"], [])  # the person makes them all
        mine = {"name": "Mine", "mode": "ripple", "palette": "laser"}
        status, answer = self.ask("POST", "/presets", {"version": first["version"], "presets": [mine]})
        saved = json.loads(answer)
        self.assertEqual((status, [preset["name"] for preset in saved["presets"]]), (200, ["Mine"]))
        self.assertEqual(len(saved["presets"][0]["preview"]), 60 * 24 * 4)
        self.assertEqual(self.read("presets.json")["presets"][0]["mode"], "ripple")
        stale = self.ask("POST", "/presets", {"version": first["version"], "presets": []})
        self.assertEqual((stale[0], len(self.read("presets.json")["presets"])), (409, 1))  # an old tab can't wipe them
        other = json.loads(self.ask("GET", "/presets/effects")[1])
        self.assertEqual(other["presets"], [])  # each page has its own
        calm = {"name": "Mine", "mode": "tide", "speed": 0.5}
        self.assertEqual(self.ask("POST", "/presets/effects", {"version": other["version"], "presets": [calm]})[0], 200)
        self.assertEqual([self.read("presets.json")[page][0]["mode"] for page in ("presets", "effects")], ["ripple", "tide"])
        self.ask("POST", "/settings", {"preset": "Mine"})
        self.assertEqual(self.read("settings.json")["preset"], "Mine")

    def test_quits_when_nobody_uses_it(self):
        self.begin("running", "--patience", "0.6")
        page = http.client.HTTPConnection("127.0.0.1", self.port, timeout=12)
        page.request("GET", "/events")
        events = page.getresponse()
        events.readline()
        self.assertEqual(self.sound()["pages"], 1)
        self.ask("POST", "/stop")
        time.sleep(1.5)
        self.assertIsNone(self.app.poll(), "quit although a page was open")
        self.begin()
        events.close()
        page.close()
        time.sleep(1.5)
        self.assertIsNone(self.app.poll(), "quit although the show was running")
        self.switch(False)
        self.wait_for("off")
        time.sleep(1.5)
        self.assertIsNone(self.app.poll(), "quit although the lamp's button would resume the show")
        self.assertEqual(self.sound()["pages"], 0)
        self.ask("POST", "/stop")
        for _ in range(6):
            time.sleep(0.2)
            self.status()  # fails if it quit although something still asked
        self.assertEqual(self.app.wait(3), 0)

    # ---------------------------------------------------------------- the light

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
        self.begin()
        self.ask("POST", "/settings", {"mode": "aurora", "palette": "blue", "brightness": 0.1, "smooth": 1, "delay": 40})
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
        self.assertEqual(self.read("settings.json")["mode"], "aurora")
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
        self.assertGreater(len(seen), 30)
        self.assertGreater(seen[:, 0].sum(), seen[:, -1].sum())  # fills from the bottom
        self.assertGreater(seen[:, 0, 2].sum(), 3 * seen[:, 0, 0].sum())  # blue
        self.assertEqual(self.read("settings.json")["palette"], "blue")

    def test_soft_glow_when_the_music_stops(self):
        """Real silence detection: music, then only the faint noise a paused program sends, then music again."""
        def brightest(seconds):
            self.frames.clear()
            time.sleep(seconds)
            return [rgb.max() for _, rgb in list(self.frames)]

        self.begin()
        self.ask("POST", "/settings", {"idle": "glow", "palette": "red"})
        time.sleep(2)
        self.assertLess(min(brightest(1)), 30)  # dark between the beats
        self.ask("POST", "/testing", {"sound": FAINT_NOISE})
        time.sleep(4.5)
        glow = brightest(1)
        self.assertGreater(min(glow), 70)
        self.assertLess(max(glow), 160)
        self.assertFalse(self.status()["music_playing"])
        self.ask("POST", "/settings", {"idle": "dark"})
        time.sleep(1.5)
        self.assertLess(max(brightest(0.5)), 5)
        self.ask("POST", "/settings", {"idle": "glow"})
        self.ask("POST", "/testing", {"sound": DRUM})
        time.sleep(1.5)
        self.assertLess(min(brightest(1.2)), 30)  # the glow makes room for the music

    def test_changing_everything_while_it_runs(self):
        """Every effect of both pages, one after another."""
        from lightshow.effects import EFFECTS
        from lightshow.scenes import SCENES
        self.begin()
        for sound, scene in zip([*EFFECTS, "auto"] * 2, [*SCENES, "painted"]):
            self.ask("POST", "/settings", {"source": "effects", "effects": {"mode": scene}})
            time.sleep(0.15)
            self.assertEqual((self.snapshot()["effect"], self.status()["message"]), (scene, ""))
            self.ask("POST", "/settings", {"source": "sound", "mode": sound, "palette": "cover", "smooth": 0.3})
            time.sleep(0.15)
            self.assertEqual((self.status()["state"], self.status()["message"]), ("running", ""))

    def test_sound_output_goes_away_and_comes_back(self):
        self.begin()
        self.ask("POST", "/testing", {"sound": FAINT_NOISE})
        time.sleep(1)
        self.ask("POST", "/testing", {"sound": NO_SOUND})
        time.sleep(6.5)
        now = self.status()
        self.assertEqual((now["state"], now["listening_to"]), ("running", "nothing, Windows has no sound output"))
        self.ask("POST", "/testing", {"sound": DRUM})
        time.sleep(6)
        now = self.status()
        self.assertEqual((now["listening_to"], now["music_playing"], self.sound()["open"]), ("Test drum", True, 1))

    def test_effects_page_needs_no_sound(self):
        """It never opens the sound output, and the lamp can change page while it runs."""
        self.write("settings.json", {"source": "effects", "mode": "pulse", "delay": 0, "effects": {"mode": "tide", "palette": "blue", "drift": 0}})
        self.begin()
        self.ask("POST", "/testing", {"sound": NO_SOUND})
        self.assertIn(b'<body class="page-effects">', self.ask("GET", "/")[1])  # opens the page in use
        self.assertIn(b'<body class="page-sound">', self.ask("GET", "/sound")[1])
        time.sleep(1)
        self.assertEqual((self.sound()["opened"], self.snapshot()["effect"]), (0, "tide"))
        seen = np.array([rgb for _, rgb in self.frames[-20:]])
        self.assertGreater(seen[:, 0, 2].min(), 80)  # blue at the bottom, steady, no beat in it
        self.assertEqual(self.status()["page"], "effects")

        self.ask("POST", "/testing", {"sound": DRUM})
        self.ask("POST", "/settings", {"source": "sound", "mode": "pulse"})
        time.sleep(1.5)
        now = self.snapshot()
        self.assertEqual((self.sound()["opened"], now["effect"], now["output"]), (1, "pulse", "Test drum"))
        self.assertIn(b'<body class="page-sound">', self.ask("GET", "/")[1])
        self.ask("POST", "/settings", {"source": "effects"})
        time.sleep(0.5)
        now = self.snapshot()
        self.assertEqual((now["state"], now["output"], now["effect"], self.sound()["open"]), ("running", "", "tide", 0))  # stopped listening
        self.ask("POST", "/stop")
        self.assertEqual(FakeLamp.scene, "Cozy Glow")

        self.ask("POST", "/testing", {"sound": NO_SOUND})
        self.ask("POST", "/settings", {"source": "sound"})
        self.begin("error")
        self.assertIn("no sound output", self.status()["message"])
        self.assertEqual(FakeLamp.scene, "Cozy Glow")  # the lamp was left alone

    # ---------------------------------------------------------------- the lamp's own scene

    def test_scene_comes_back_and_takeover_is_respected(self):
        self.begin()
        self.assertEqual(FakeLamp.scene, "*ExtControl*")
        self.ask("POST", "/stop")
        self.assertEqual(FakeLamp.scene, "Cozy Glow")
        self.begin()
        FakeLamp.scene = "Ocean Breeze"  # someone picks a scene in the app
        self.wait_for("stopped")
        self.assertEqual(self.status()["message"], "The lamp was switched to Ocean Breeze. Press Start to take it back.")
        self.assertEqual(FakeLamp.scene, "Ocean Breeze")
        self.begin()
        self.assertEqual(self.ask("POST", "/quit")[0], 200)
        self.assertEqual(self.app.wait(5), 0)
        self.assertEqual(FakeLamp.scene, "Ocean Breeze")

    def test_scene_in_an_object(self):
        """The same on newer firmware."""
        FakeLamp.answers = {"/effects/select": wrapped}
        self.begin()
        time.sleep(3.5)  # long enough to look for a takeover
        self.assertEqual((self.status()["state"], self.status()["message"]), ("running", ""))
        self.ask("POST", "/stop")
        self.assertEqual(FakeLamp.scene, "Cozy Glow")
        self.assertEqual(self.read("lamp.json")["scene"], "Cozy Glow")
        self.begin()
        FakeLamp.scene = "Ocean Breeze"
        self.wait_for("stopped")
        self.assertIn("Ocean Breeze", self.status()["message"])
        self.assertEqual(FakeLamp.scene, "Ocean Breeze")

    def test_scene_without_a_name(self):
        """The show runs anyway, and ends in warm white."""
        for answer in ({"select": ""}, {"select": None}, {"select": {"id": 3}}, {"mode": "Cozy Glow"}, {}, [],
                       ["Cozy Glow"], 7, True, None, b"Cozy Glow", b"\xff", HTTPStatus.NOT_FOUND):
            with self.subTest(answer=answer):
                FakeLamp.answers, FakeLamp.changes = {"/effects/select": answer}, []
                self.begin()
                self.ask("POST", "/stop")
                self.assertEqual((self.status()["state"], self.status()["message"]), ("stopped", ""))
                time.sleep(0.05)
                self.assertTrue((self.frames[-1][1] == lamps.WARM_WHITE).all())
                self.assertEqual([list(change) for change in FakeLamp.changes], [["write"]])  # no scene was picked
                self.assertEqual(self.read("lamp.json")["scene"], "")

    def test_answers_without_a_name_are_no_takeover(self):
        FakeLamp.answers = {"/effects/select": {"select": None}}
        self.begin()
        for answer in ({"select": {"id": 3}}, b"\xff"):
            FakeLamp.answers = {"/effects/select": answer}
            time.sleep(3.2)
            self.assertEqual((self.status()["state"], self.status()["message"]), ("running", ""))

    def test_saved_scene_after_a_crash(self):
        """The lamp is still under live control, so the scene comes from lamp.json, if that makes sense."""
        self.begin()
        self.ask("POST", "/stop")
        for saved, picked in (("Cozy Glow", ["Cozy Glow"]), ({"select": "Cozy Glow"}, ["Cozy Glow"]),
                              ({"mode": 1}, []), (["Cozy Glow"], []), (5, []), (None, []), ("", [])):
            with self.subTest(saved=saved):
                FakeLamp.scene, FakeLamp.changes = "*ExtControl*", []
                self.write("lamp.json", {"ip": LAMP, "token": KEY, "scene": saved})
                self.begin()
                self.ask("POST", "/stop")
                self.assertEqual((self.status()["state"], self.status()["message"]), ("stopped", ""))
                self.assertEqual([change["select"] for change in FakeLamp.changes if "select" in change], picked)

    def test_scene_after_a_real_crash(self):
        """The program is ended the hard way, as when the PC loses power."""
        self.begin()
        self.app.kill()
        self.app.wait()
        self.app.stdout.close()
        self.app = None
        self.assertEqual(FakeLamp.scene, "*ExtControl*")
        self.begin()
        self.ask("POST", "/stop")
        self.assertEqual(FakeLamp.scene, "Cozy Glow")

    def test_other_answers(self):
        self.begin()
        self.ask("POST", "/stop")
        FakeLamp.changes = []
        for answer in ({}, {"numLEDs": 0}, {"numLEDs": "24"}, {"numLEDs": 2.5}, {"numLEDs": 1e12}, [24], "24", None, b"24 LEDs",
                       HTTPStatus.NOT_FOUND):
            with self.subTest(length=answer):  # never one lit LED without a word
                FakeLamp.answers = {"/length": answer}
                self.begin("error")
                self.assertIn("how many LEDs", self.status()["message"])
        self.assertEqual(FakeLamp.changes, [])
        FakeLamp.answers = {f"/{KEY}/": ["Fake lamp"], "/length": 24}
        self.begin()
        self.assertEqual((self.status()["light"], self.status()["leds"]), ("Lamp", 24))

    def test_what_the_lamp_answers(self):
        """The text people send to someone who helps. It must not tell whose lamp it is."""
        def output(**more):
            app = self.run_app("lamp", **more)
            text = app.communicate(timeout=15)[0]
            for private in (KEY, LAMP, SERIAL, "Fake lamp", "02:00:00:aa:bb:cc", "020000AABBCC", "fe80::", "secret"):
                self.assertNotIn(private.lower(), text.lower())
            self.assertEqual(app.returncode, 0 if text.startswith("{") else 1)
            return text

        self.assertEqual(json.loads(output()), {"model": "NL00K0", "firmware": "5.2.0", "length": {"numLEDs": 24}, "scene": "Cozy Glow"})
        FakeLamp.answers = {"/effects/select": wrapped}
        self.assertEqual(json.loads(output())["scene"], {"select": "Cozy Glow"})
        FakeLamp.answers = {"/length": HTTPStatus.NOT_FOUND, "/effects/select": {
            "select": f"Fake LAMP {KEY} {SERIAL.lower()} http://{LAMP}:16021", KEY: 1, "deviceId": "secret",
            "wifi": [{"mac": "secret", "is": "02:00:00:AA:BB:CC 020000aabbcc fe80::1:2:3:4"}], "animType": "plugin"}}
        answer = json.loads(output())
        self.assertIn("404", answer["length"])
        self.assertEqual((answer["scene"]["animType"], answer["scene"]["deviceId"]), ("plugin", "(hidden)"))
        FakeLamp.answers = {"/effects/select": f"Cozy Glow, {KEY}".encode()}  # not JSON
        self.assertEqual(json.loads(output())["scene"], "Cozy Glow, (hidden)")
        for config in ({}, {"ip": LAMP, "token": "secret"}, {"ip": LAMP, "token": f"{KEY} secret"}, {"ip": LAMP, "token": f"{KEY}/\r\nX: y"},
                       {"ip": 5, "token": KEY}):
            with self.subTest(config=config):
                self.write("lamp.json", config)
                self.assertNotIn("{", output())
        self.write("lamp.json", {"ip": "127.0.0.2", "token": KEY})
        self.assertIn("Couldn't find the lamp", output(LIGHTSHOW_NEIGHBOURS=""))
        self.assertEqual(json.loads(output())["model"], "NL00K0")  # the router gave the lamp a new address
        self.assertEqual(self.read("lamp.json")["ip"], "127.0.0.2")  # it changes nothing
        self.assertEqual(FakeLamp.changes, [])

    def test_commands_without_the_panel(self):
        app = self.run_app("run", "--seconds", "1.5", "--mode", "ripple")
        text = app.communicate(timeout=10)[0]
        self.assertRegex(text, r"Fake lamp is listening to Test drum\. Press Ctrl\+C to stop\.\nStopped after \d\d+ frames and \d beats\.")
        self.assertEqual((app.returncode, FakeLamp.scene), (0, "Cozy Glow"))
        text = self.run_app("check", "--seconds", "1").communicate(timeout=10)[0]
        self.assertIn("Listening to: Test drum (48000 Hz)\nbass", text)
        for args, problem in ((["run", "--mode", "nope"], "There is no mode nope."), (["x"], "no command x"), (["run", "--x", "1"], "no option --x"),
                              (["run", "--fps", "fast"], "--fps needs a number"), (["run", "--fps"], "--fps needs a value")):
            app = subprocess.run([PROGRAM, *args], capture_output=True, text=True, timeout=10)
            self.assertEqual((app.returncode, problem in app.stdout), (1, True), app.stdout)
        self.write("lamp.json", {})
        self.assertIn("Not paired yet", self.run_app("run").communicate(timeout=10)[0])

    def test_new_address(self):
        self.write("lamp.json", {"ip": "127.0.0.2", "token": KEY, "note": "kept"})
        self.begin()
        self.assertEqual((self.read("lamp.json")["ip"], self.read("lamp.json")["note"]), (LAMP, "kept"))

    # ---------------------------------------------------------------- on and off

    def switch(self, on):
        self.assertEqual(self.ask("POST", "/power", {"on": on})[0], 200)

    def is_dark(self):
        """No light is sent any more, and the lamp and the panel both say off."""
        time.sleep(0.1)
        sent = len(self.frames)
        time.sleep(0.3)
        self.assertEqual((len(self.frames) - sent, FakeLamp.on, self.status()["light_is_on"], self.sound()["open"]), (0, False, False, 0))

    def is_playing(self):
        self.wait_for("running")
        sent = len(self.frames)
        time.sleep(0.4)
        self.assertGreater(len(self.frames) - sent, 5)
        self.assertEqual((FakeLamp.on, self.status()["light_is_on"], self.status()["message"]), (True, True, ""))

    def on_and_off(self, answers):
        FakeLamp.answers = answers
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
        self.assertEqual((self.status()["state"], FakeLamp.on, FakeLamp.changes), ("stopped", False, []))  # stays off
        self.begin()
        self.is_playing()
        self.ask("POST", "/stop")
        self.assertEqual((FakeLamp.on, FakeLamp.scene), (True, "Cozy Glow"))  # not forgotten while it was off

    def test_on_and_off_during_a_show(self):
        self.on_and_off({})

    def test_on_and_off_during_a_show_on_newer_firmware(self):
        self.on_and_off({"/effects/select": wrapped})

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
        self.assertIn("Ocean Breeze", self.status()["message"])
        self.assertEqual((FakeLamp.scene, FakeLamp.changes, self.status()["light_is_on"]), ("Ocean Breeze", [], True))

    def test_on_and_off_without_a_show(self):
        def settled(on):
            end = time.monotonic() + 7
            while ((now := self.snapshot())["on"], now["state"]) != (on, "stopped") and time.monotonic() < end:  # as an open page
                time.sleep(0.05)
            self.assertEqual((now["on"], now["state"], now["message"]), (on, "stopped", ""))

        self.begin()
        self.ask("POST", "/stop")
        FakeLamp.changes = []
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
            self.write("lamp.json", {"ip": LAMP, "token": KEY, "scene": "Cozy Glow", "live": True})
            settled(False)
            self.switch(True)
            settled(True)
            self.assertEqual((FakeLamp.on, FakeLamp.scene), (True, "Cozy Glow"))
            self.assertFalse(self.read("lamp.json")["live"])

        self.assertEqual(self.ask("POST", "/power", {"on": "yes"})[0], 404)
        self.assertEqual(self.ask("POST", "/power", {})[0], 404)
        self.assertEqual(self.ask("POST", "/power", {"on": False}, Origin="http://evil.example")[0], 403)
        self.assertTrue(FakeLamp.on)
        self.write("lamp.json", {})
        self.switch(True)
        self.wait_for("unpaired")

    def test_lamp_that_does_not_say_if_it_is_on(self):
        for answer in ({}, None, [], {"on": 1}, {"on": {}}, b"on", HTTPStatus.NOT_FOUND):
            with self.subTest(answer=answer):
                FakeLamp.answers, FakeLamp.changes, FakeLamp.scene = {"/state/on": answer}, [], "Cozy Glow"
                self.begin()
                self.ask("POST", "/stop")
                self.assertEqual((self.status()["state"], self.status()["message"], FakeLamp.scene), ("stopped", "", "Cozy Glow"))
                self.assertEqual([list(change) for change in FakeLamp.changes], [["write"], ["select"]])

    def test_lamp_goes_offline_and_returns(self):
        """A show survives some seconds without the lamp."""
        self.begin()
        FakeLamp.answers = {"/effects/select": HTTPStatus.SERVICE_UNAVAILABLE, "/state/on": HTTPStatus.SERVICE_UNAVAILABLE}
        time.sleep(4)
        self.assertEqual(self.status()["state"], "running")
        FakeLamp.answers = {}
        FakeLamp.scene = "Ocean Breeze"
        self.wait_for("stopped")

    def test_pairing(self):
        self.write("lamp.json", {"ip": LAMP, "token": "OLD"})
        self.begin("unpaired")
        self.assertIn("pair it again", self.status()["message"])
        self.ask("POST", "/pair")
        time.sleep(0.5)
        self.assertEqual(self.status()["state"], "pairing")
        self.ask("POST", "/stop")
        self.assertEqual(self.status()["state"], "unpaired")
        self.ask("POST", "/pair")
        time.sleep(0.3)
        FakeLamp.pairing = True  # the person taps Connect to API
        self.wait_for("running")
        self.assertEqual(self.read("lamp.json")["token"], KEY)


if __name__ == "__main__":
    unittest.main()

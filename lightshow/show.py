"""Plays the light show in its own thread."""
import threading
import time
from collections import deque

import numpy as np

from . import lamp as lamps
from . import settings as store
from .analysis import BANDS, Analyser
from .audio import Loopback
from .lamp import NETWORK_ERRORS, WARM_WHITE, LampError, Problem
from .media import NowPlaying
from .scenes import SILENCE
from .stage import DELAY_TEST, Stage, without_sound


class Show:
    """Change `settings` at any time to adjust the lights. Always replace it as a whole."""

    def __init__(self, settings, fps=30, leds=None):
        self.settings = settings
        self.fps = fps
        self.force_leds = leds
        self.lock = threading.Lock()
        self.thread = None
        self.stopping = threading.Event()
        self.state = "stopped"  # stopped, starting, running, pairing, unpaired or error
        self.message = ""
        self.lamp = self.output = ""
        self.song = NowPlaying()
        self.test_until = 0.0
        self.audio = None
        self._rest()
        self.frames = self.beats = 0

    def _rest(self):
        self.quiet = True
        self.frame = np.zeros((1, 3), np.uint8)
        self.meter = np.zeros(BANDS)
        self.bpm, self.effect = 0.0, ""

    def start(self):
        self._launch("starting", self._play)

    def pair(self, ip=None, wait=120):
        self._launch("pairing", lambda: self._pair(ip, wait))

    def stop(self):
        with self.lock:
            self.stopping.set()
            if self.thread:
                self.thread.join(10)

    def test_delay(self, on):
        """Flash white on every kick. The panel repeats this while its test is open, so it can't get stuck."""
        self.test_until = time.perf_counter() + 3 if on else 0.0

    @property
    def testing(self):
        return time.perf_counter() < self.test_until

    def close(self):
        self.stop()
        self.song.close()

    def _launch(self, state, job):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            self.stopping.clear()
            self.state, self.message = state, ""
            self.thread = threading.Thread(target=self._work, args=(job,), daemon=True)
            self.thread.start()

    def _work(self, job):
        try:
            job()
            if self.state != "unpaired":
                self.state = "stopped"
        except LampError as err:
            if err.status in (401, 403):
                self.state, self.message = "unpaired", "The lamp no longer accepts this PC, so pair it again."
            else:
                self.state, self.message = "error", f"Something went wrong: {err}."
        except Problem as err:
            self.state, self.message = "error", str(err)
        except Exception as err:
            self.state, self.message = "error", f"Something went wrong: {err}"
        finally:
            self._rest()

    def _pair(self, ip, wait):
        addresses = [ip] if ip else lamps.discover(lamps.own_address())
        if not addresses:
            self.state = "unpaired"
            self.message = "No Nanoleaf light answered. Check that it's on and uses the same Wi-Fi as this PC."
            return
        config = lamps.pair(addresses, wait, self.stopping.is_set)
        if config:
            store.write(store.LAMP_FILE, config)
            self.state = "starting"
            self._play()
        else:
            self.state = "unpaired"
            if not self.stopping.is_set():
                self.message = "The lamp never opened its pairing window. Try again and tap Connect to API."

    def _watch(self, lamp, done):
        """Notice when the Nanoleaf app or another program takes the lamp over."""
        while not done.wait(3):
            try:
                scene = lamp.scene()
            except NETWORK_ERRORS:
                continue
            if scene and not scene.startswith("*") and not done.is_set():
                self.taken_over = True
                self.message = f"The lamp was switched to {scene}. Press Start to take it back."
                self.stopping.set()
                return

    def _play(self):
        config = store.read(store.LAMP_FILE)
        if not config.get("ip") or not config.get("token"):
            self.state = "unpaired"
            return
        lamp, info = lamps.connect(config, lambda new: store.write(store.LAMP_FILE, new))
        done, live = threading.Event(), False
        self.taken_over = False
        try:
            scene = lamp.scene()
            if scene.startswith("*"):  # still under live control, for example after a crash
                scene = lamps.scene_name(config.get("scene"))
            elif scene:
                store.write(store.LAMP_FILE, {**config, "ip": lamp.ip, "scene": scene})
            leds = self.force_leds or lamp.led_count()
            self.lamp = info.get("name", "Lamp")
            if self.settings["source"] == "sound":
                self._listen()
            self.frame = np.zeros((leds, 3), np.uint8)
            lamp.take_control()
            live, self.state = True, "running"
            threading.Thread(target=self._watch, args=(lamp, done), daemon=True).start()
            self._loop(Stage(leds), lamp)
        finally:
            done.set()
            self._stop_listening()
            try:
                if live and not self.taken_over:
                    if scene:
                        lamp.show_scene(scene)
                    else:
                        lamp.send(np.tile(np.uint8(WARM_WHITE), (leds, 1)))
            finally:
                lamp.close()

    def _listen(self):
        try:
            self.audio = Loopback()
        except (OSError, LookupError):
            raise Problem("Windows has no sound output right now. Connect headphones or speakers.") from None
        self.output = self.audio.name

    def _stop_listening(self):
        if self.audio:
            self.audio.close()
        self.audio, self.output, self.quiet = None, "", True
        self.meter, self.bpm = np.zeros(BANDS), 0.0

    def _loop(self, stage, lamp):
        analyser = None
        waiting = deque()
        self.frames = self.beats = 0
        last = next_frame = last_reopen = time.perf_counter()
        while not self.stopping.is_set():
            next_frame += 1 / self.fps
            time.sleep(max(0, next_frame - time.perf_counter()))
            now = time.perf_counter()
            if now - next_frame > 0.25:
                next_frame = now  # don't try to catch up after a hiccup
            dt, last = now - last, now

            if self.settings["source"] == "effects":  # these run by themselves, so nothing listens
                if self.audio:
                    self._stop_listening()
                    analyser = None
                    waiting.clear()
                settings = self.settings
                self.frame = stage.draw(SILENCE, dt, without_sound(settings["effects"], settings["flip"]))
                self.effect = stage.key
                lamp.send(self.frame)
                self.frames += 1
                continue
            if not self.audio:
                self._listen()
            if not analyser:
                analyser, stage.kicks = Analyser(self.audio.rate), 0
            audio = self.audio

            # Silence can mean the output changed, for example headphones to speakers.
            quiet = audio.quiet_for()
            self.quiet = quiet > 1
            if quiet > 3 and now - last_reopen > 5:
                last_reopen = now
                try:
                    if audio.open():
                        self.output = audio.name
                        analyser = Analyser(audio.rate)
                        stage.kicks = 0
                except (OSError, LookupError):
                    self.output = "nothing, Windows has no sound output"

            settings = {**self.settings, **DELAY_TEST} if self.testing else self.settings
            analyser.sensitivity = settings["sensitivity"]
            analyser.advance(audio.windows(now))
            waiting.append((now, stage.draw(analyser, dt, settings, self.song.colours, quiet),
                            analyser.spectrum, analyser.tempo.bpm, stage.key))
            due = None
            while waiting and now - waiting[0][0] >= settings["delay"] / 1000 - 0.004:
                due = waiting.popleft()
            if due is not None:
                _, self.frame, self.meter, self.bpm, self.effect = due
                lamp.send(self.frame)
            self.frames += 1
            self.beats = analyser.kick.count

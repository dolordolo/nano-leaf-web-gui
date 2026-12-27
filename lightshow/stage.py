"""Runs the chosen effect and turns its picture into the bytes for each LED."""
import numpy as np

from .colour import PALETTES, Ink
from .effects import EFFECTS, Director, Flash, fade
from .scenes import SCENES

ALL = {**EFFECTS, **SCENES, "flash": Flash}
NO_COVER = PALETTES["sunset"]["colours"]  # used while a song has no cover
DELAY_TEST = {"mode": "flash", "palette": "white", "sensitivity": 1.0, "brightness": 1.0, "smooth": 0.0, "idle": "dark"}


def colours_for(settings, cover=None):
    if settings["palette"] == "custom":
        return settings["custom"]
    if settings["palette"] == "cover":
        return cover or NO_COVER
    return PALETTES[settings["palette"]]["colours"]


def without_sound(settings, flip=False):
    """Everything Stage.draw needs for an effect without sound."""
    return {"smooth": 0.0, "idle": "dark", **settings, "flip": flip}


class Stage:
    CROSSFADE = 0.4

    def __init__(self, leds, seed=None):
        self.leds, self.seed = leds, seed
        self.x = np.linspace(0, 1, leds) if leds > 1 else np.zeros(1)
        self.ink = Ink()
        self.ink.phase = 0.6
        self.director = Director(seed)
        self.key = self.effect = self.leaving = None
        self.blend = 1.0
        self.last = np.zeros((leds, 3))
        self.glow = 0.0
        self.time = 0.0
        self.kicks = 0

    def _switch(self, key):
        self.leaving, self.effect = self.effect, ALL[key](self.leds, self.seed)
        self.key, self.blend = key, 1.0 if self.leaving is None else 0.0

    def draw(self, a, dt, settings, cover=None, quiet=0.0):
        """a is the Analyser, quiet is how many seconds nothing has played."""
        ink = self.ink
        self.time += dt
        ink.use(colours_for(settings, cover), dt)
        pace = dt * settings.get("speed", 1.0)  # only effects without sound have a speed
        ink.spread, ink.painted = settings["spread"], settings.get("painted")
        key = self.director.choose(a, dt) if settings["mode"] == "auto" else settings["mode"]
        if key != self.key:
            self._switch(key)
        kicks, self.kicks = max(0, a.kick.count - self.kicks), a.kick.count
        jump = 0.18 * kicks * self.effect.colour_jump
        ink.phase = (ink.phase + settings["drift"] * (0.04 * pace + jump)) % 1

        rgb = np.clip(self.effect.draw(a, pace, ink), 0, 1)
        if self.blend < 1:
            self.blend = min(1.0, self.blend + dt / self.CROSSFADE)
            old = np.clip(self.leaving.draw(a, pace, ink), 0, 1)
            rgb = old + (rgb - old) * self.blend

        resting = settings["idle"] == "glow" and quiet > 2
        self.glow += (resting - self.glow) * (1 - fade(dt, 0.8 if resting else 0.2))
        if self.glow > 0.004:
            breath = 0.45 + 0.12 * np.sin(self.time * 0.9 + 2.5 * self.x)
            rgb = np.maximum(rgb, ink.paint(ink.spread * self.x) * breath[:, None] * self.glow)

        if settings["smooth"] > 0:
            seconds = np.where(rgb > self.last, 0.15, 0.5) * settings["smooth"]
            rgb = self.last + (rgb - self.last) * (1 - fade(dt, seconds))
        self.last = rgb
        out = (rgb * settings["brightness"] * 255 + 0.5).astype(np.uint8)
        return out[::-1] if settings["flip"] else out

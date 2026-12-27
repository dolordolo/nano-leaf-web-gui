"""Light effects that run by themselves. No sound is involved, only time.

They work like the ones in effects.py, except that the first argument of draw() is SILENCE and is ignored.
dt is already scaled by the speed setting. To add one, write a class and list it in SCENES.
"""
from types import SimpleNamespace

import numpy as np

from .analysis import BANDS
from .effects import Effect, Fire, bump, fade

_never = SimpleNamespace(count=0, level=0.0)
SILENCE = SimpleNamespace(kick=_never, snare=_never, hat=_never, levels=np.zeros(3), spectrum=np.zeros(BANDS),
                          tempo=SimpleNamespace(bpm=0, position=0.0), pitch=0.0, loudness=0.0, intensity=0.0, drops=0)
TURN = 2 * np.pi


class Scene(Effect):
    colour_jump = 0.0
    still = False  # nothing in it moves, so speed makes no difference

    def __init__(self, leds, seed=None):
        self.time = 0.0
        super().__init__(leds, seed)

    def draw(self, a, dt, ink):
        self.time += dt
        return np.clip(self.show(self.time, dt, ink), 0, 1)

    def show(self, t, dt, ink):
        raise NotImplementedError


class Steady(Scene):
    name, hint = "Steady", "Your colors, standing still"
    still = True

    def show(self, t, dt, ink):
        return ink.paint(ink.spread * self.x - ink.phase)  # without the phase, colours stay where they are


class Stream(Scene):
    name, hint = "Stream", "The colors stream up the lamp"

    def show(self, t, dt, ink):
        return ink.paint(1.4 * ink.spread * self.x - 0.11 * t)


class Fade(Scene):
    name, hint = "Fade", "The whole lamp drifts from color to color"

    def show(self, t, dt, ink):
        return ink.paint(np.full(self.n, 0.05 * t))


class Breathe(Scene):
    name, hint = "Breathe", "Swells and dims like slow breathing"
    SECONDS = 7

    def show(self, t, dt, ink):
        swell = 0.5 - 0.5 * np.cos(TURN * (t / self.SECONDS + 0.15))
        return ink.paint(ink.spread * self.x + 0.02 * t) * (0.05 + 0.95 * swell ** 1.7)


class Waves(Scene):
    name, hint = "Waves", "Soft waves of light roll up the lamp"

    def show(self, t, dt, ink):
        big = 0.5 + 0.5 * np.sin(TURN * (1.3 * self.x - t / 4.2))
        small = 0.5 + 0.5 * np.sin(TURN * (2.7 * self.x - t / 2.9) + 1)
        light = 0.07 + 0.78 * big ** 2.2 + 0.3 * small ** 3 * big
        return ink.paint(ink.spread * (self.x + 0.3 * big)) * light[:, None]


class Tide(Scene):
    name, hint = "Tide", "Light rises and sinks like the sea"

    def show(self, t, dt, ink):
        level = 0.52 + 0.36 * np.sin(TURN * t / 11) + 0.05 * np.sin(TURN * t / 3.1)
        depth = np.clip((level - self.x) * max(self.n, 6) / 3 + 0.5, 0, 1)
        shimmer = 0.62 + 0.2 * np.sin(8 * self.x + 1.3 * t) + 0.14 * np.sin(17 * self.x - 1.9 * t)
        foam = 0.55 * bump(self.x, level, 0.05)
        return ink.paint(1.3 * ink.spread * self.x) * (0.02 + depth * shimmer)[:, None] + foam[:, None]


class Lava(Scene):
    name, hint = "Lava", "Blobs rise, sink and melt together"

    def setup(self):
        self.pace = np.array([0.21, 0.16, 0.27, 0.12])
        self.start = self.random.random(4) * TURN
        self.size = np.array([0.11, 0.15, 0.09, 0.13])

    def show(self, t, dt, ink):
        places = 0.5 + 0.52 * np.sin(self.pace * t * 1.6 + self.start)
        field = sum(bump(self.x, place, size) for place, size in zip(places, self.size))
        light = 0.06 + np.clip(field, 0, 1.15) ** 1.6
        return ink.paint(ink.spread * (0.7 * self.x + 0.6 * np.clip(field, 0, 1))) * light[:, None]


class Northern(Scene):
    name, hint = "Northern lights", "Slow curtains of light"

    def setup(self):
        self.time = self.random.random() * 100

    def show(self, t, dt, ink):
        t, x = 0.7 * t, self.x
        veil = (np.sin(4.1 * x + 1.1 * t) + np.sin(7.3 * x - 1.7 * t + 1) + np.sin(2.3 * x + 0.6 * t + 4)) / 6 + 0.5
        sway = 0.25 * np.sin(1.9 * x - 0.5 * t) + 0.05 * t
        return ink.paint(ink.spread * (x + sway)) * (0.03 + 1.05 * veil ** 2)[:, None]


class Fireplace(Fire):
    name, hint = "Fireplace", "Flames that burn by themselves"
    still = False

    def setup(self):
        super().setup()
        self.time = self.random.random() * 100

    def draw(self, a, dt, ink):
        self.time += dt
        t = self.time
        fuel = 0.72 + 0.16 * np.sin(0.9 * t) + 0.12 * np.sin(2.3 * t + 1) + 0.08 * np.sin(5.1 * t + 2)
        return super().draw(SimpleNamespace(levels=(fuel, 0.5, 0.0), kick=_never, loudness=1.0), dt, ink)


class Comet(Scene):
    name, hint = "Comet", "A comet climbs with a glowing tail"
    SECONDS = 2.8  # from one comet to the next

    def show(self, t, dt, ink):
        rgb = ink.paint(ink.spread * self.x) * 0.03
        for number in (int(t / self.SECONDS) - 1, int(t / self.SECONDS)):  # the last tail is still fading
            behind = 1.25 * (t / self.SECONDS - number) - 0.08 - self.x
            light = np.where(behind > 0, np.exp(-behind / 0.24), np.exp(-(behind / 0.045) ** 2))
            head = 0.6 * bump(behind, 0, 0.05)
            colour = ink.paint(0.31 * number + 0.5 * ink.spread * behind)
            rgb = np.maximum(rgb, colour * light[:, None] * (number >= 0) + head[:, None] * (number >= 0))
        return rgb


class Stars(Scene):
    name, hint = "Stars", "Stars fade in and out"

    def setup(self):
        self.age = np.ones(self.n)  # 0 to 1 through a star's life, 1 is dark
        self.life = np.ones(self.n)
        self.tone = np.zeros(self.n)
        self.shine = np.zeros(self.n)

    def show(self, t, dt, ink):
        self.age = np.minimum(1, self.age + dt / self.life)
        born = (self.age >= 1) & (self.random.random(self.n) < 0.42 * dt)
        count = born.sum()
        if count:
            self.age[born], self.tone[born] = 0, self.random.random(count)
            self.life[born], self.shine[born] = 1.4 + 2.6 * self.random.random(count), 0.45 + 0.55 * self.random.random(count)
        light = np.sin(np.pi * self.age) ** 2 * self.shine
        white = 0.35 * light[:, None] ** 2
        star = (ink.paint(1.6 * ink.spread * self.tone) * (1 - white) + white) * light[:, None]
        return np.maximum(star, ink.paint(ink.spread * self.x) * 0.045)


class Rain(Scene):
    name, hint = "Rain", "Drops fall and splash at the bottom"

    def setup(self):
        self.drops = [[1.05, 0.9, 0.0]]  # height, speed, colour
        self.splash, self.tone = 0.0, 0.0

    def show(self, t, dt, ink):
        if self.random.random() < 1.5 * dt and len(self.drops) < 6:
            self.drops.append([1.05, 0.65 + 0.5 * self.random.random(), self.random.random()])
        rgb = ink.paint(ink.spread * self.x) * 0.035
        self.splash *= fade(dt, 0.22)
        for drop in self.drops:
            drop[0] -= drop[1] * dt
            above = self.x - drop[0]
            light = np.where(above > 0, np.exp(-above / 0.13), np.exp(-(above / 0.035) ** 2)) * min(1, 1 + 4 * drop[0])
            rgb = np.maximum(rgb, ink.paint(1.5 * ink.spread * drop[2]) * np.clip(light, 0, 1)[:, None])
            if drop[0] <= 0 < drop[0] + drop[1] * dt:
                self.splash, self.tone = 1.0, drop[2]
        self.drops = [drop for drop in self.drops if drop[0] > -0.25]
        spread = bump(self.x, 0, 0.05 + 0.16 * (1 - self.splash)) * self.splash
        return np.maximum(rgb, (0.75 * ink.paint(1.5 * ink.spread * self.tone) + 0.25) * spread[:, None])


SCENES = {cls.__name__.lower(): cls for cls in (
    Waves, Stream, Breathe, Fade, Northern, Lava, Tide, Fireplace, Comet, Stars, Rain, Steady)}

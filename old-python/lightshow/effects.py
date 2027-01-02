"""The light effects. Each one turns the analysed sound into a colour for every LED.

x runs from 0 at the bottom of the lamp to 1 at the top. draw() returns an (N, 3) array, 0 to 1.
To add an effect, write a class with a name and a hint, and list it in EFFECTS.
"""
import numpy as np


def bump(x, centre, width):
    return np.exp(-((x - centre) / width) ** 2)


def fade(dt, seconds):
    return np.exp(-dt / seconds)


class Effect:
    name = hint = ""
    colour_jump = 1.0  # how far a kick moves the palette along

    def __init__(self, leds, seed=None):
        self.n = leds
        self.x = np.linspace(0, 1, leds) if leds > 1 else np.zeros(1)
        self.random = np.random.default_rng(seed)
        self.counts = None
        self.setup()

    def setup(self):
        pass

    def new_hits(self, a):
        """Which of kick, snare and hi-hat were struck since the last frame."""
        now = (a.kick.count, a.snare.count, a.hat.count)
        before, self.counts = self.counts or now, now
        return [n != b for n, b in zip(now, before)]

    def spectrum(self, a):
        return np.interp(self.x, np.linspace(0, 1, len(a.spectrum)), a.spectrum)

    def draw(self, a, dt, ink):
        raise NotImplementedError


class Pulse(Effect):
    name, hint = "Pulse", "The whole lamp hits with the beat"

    def draw(self, a, dt, ink):
        bass, mid, high = a.levels
        v = 0.05 * (bass + mid > 0.02) + 0.45 * bass + 0.15 * mid + 0.45 * a.kick.level
        white = 0.35 * high
        rgb = ink.paint(ink.spread * self.x) * (1 - white) + white
        return rgb * min(v, 1.0) ** 1.3


class Fusion(Effect):
    name, hint = "Fusion", "Spectrum and Pulse in one"

    def setup(self):
        self.waves = []
        self.glint = np.zeros(self.n)

    def draw(self, a, dt, ink):
        kick, snare, hat = self.new_hits(a)
        if kick:
            self.waves.append([0.0, a.kick.level])
        for wave in self.waves:
            wave[0] += dt / 0.38
        self.waves = [w for w in self.waves if w[0] < 1.4][-4:]
        shape, beat = self.spectrum(a), a.kick.level * (a.kick.level > 0.02)

        # The spectrum sculpts the lamp, the kick lights all of it and sends a crest upwards.
        v = shape ** 1.7 * (0.75 + 0.25 * beat) + 0.6 * beat ** 1.4 * (1 - 0.4 * self.x)
        crest = np.zeros(self.n)
        for position, strength in self.waves:
            crest += strength * (1 - position / 1.4) * bump(self.x, position, 0.15)
        self.glint *= fade(dt, 0.07)
        if hat:
            self.glint[self.random.integers(self.n, size=max(1, self.n // 12))] = a.hat.level
        colour = ink.paint(ink.spread * (1.3 * self.x + 0.35 * shape) + 0.16 * np.clip(crest, 0, 1))
        white = np.clip(0.3 * crest + 0.7 * self.glint + 0.25 * a.snare.level * self.x, 0, 0.85)
        light = np.clip(v + 0.7 * crest + 0.5 * self.glint, 0, 1)
        return (colour * (1 - white[:, None]) + white[:, None]) * light[:, None]


class Spectrum(Effect):
    name, hint = "Spectrum", "Bass at the bottom, treble at the top"

    def setup(self):
        self.trail = np.zeros(self.n)

    def draw(self, a, dt, ink):
        shape = np.pad(self.spectrum(a), 1, mode="edge")
        peak = np.maximum(shape[1:-1], 0.85 * np.maximum(shape[:-2], shape[2:]))  # bolder bars
        shape = np.clip(1.1 * peak, 0, 1)
        self.trail = np.maximum(shape, self.trail * fade(dt, 0.6))
        # Loud bands shine and lean towards another colour, and each one leaves an afterglow.
        body = ink.paint(ink.spread * (1.8 * self.x + 0.5 * shape)) * (shape ** 1.25)[:, None]
        echo = ink.paint(ink.spread * 1.8 * self.x + 0.35) * (0.4 * self.trail ** 1.8)[:, None]
        flash = 0.8 * np.clip(shape - 0.75, 0, 1)[:, None]
        return np.maximum(body, echo) + flash


class Level(Effect):
    name, hint = "Level", "Fills up with loudness"

    def setup(self):
        self.cap = self.fall = 0.0

    def draw(self, a, dt, ink):
        bass, mid, high = a.levels
        loud = min(1.0, 0.55 * bass + 0.25 * mid + 0.1 * high + 0.2 * a.kick.level)
        if loud >= self.cap:
            self.cap, self.fall = loud, 0.0
        else:  # the marker hangs for a moment, then drops
            self.fall += 1.6 * dt
            self.cap = max(loud, self.cap - self.fall * dt)
        v = np.clip((loud - self.x) * self.n / 2 + 0.5, 0.03 * (loud > 0.02), 1) * (loud > 0.01)
        cap = np.clip(1 - np.abs(self.x - self.cap) * self.n / 1.6, 0, 1) * (self.cap > 0.04)
        rgb = ink.paint(ink.spread * 1.4 * self.x) * v[:, None]
        return np.maximum(rgb, cap[:, None] * (0.45 + 0.55 * ink.paint(ink.spread * 1.4 * self.cap + 0.4)))


class Burst(Effect):
    name, hint = "Burst", "Bursts out from the middle"

    def setup(self):
        self.size = 0.0

    def draw(self, a, dt, ink):
        target = min(1.0, 0.65 * a.levels[0] + 0.2 * a.levels[1] + 0.35 * a.kick.level)
        self.size = max(target, self.size * fade(dt, 0.18))
        away = np.abs(self.x - 0.5) * 2 if self.n > 1 else self.x
        v = np.clip((self.size - away) * self.n / 4 + 0.4, 0, 1) * (self.size > 0.02)
        core = bump(away, 0, 0.35) * a.snare.level * 0.5
        rgb = ink.paint(ink.spread * (1.5 * away - 0.5 * self.size)) * (v * (1 - 0.45 * away))[:, None]
        return rgb + core[:, None] * (v > 0)[:, None]


class Ripple(Effect):
    name, hint = "Ripple", "Kicks shoot up, snares fall down"

    def setup(self):
        self.waves = []  # position, direction, strength, colour

    def draw(self, a, dt, ink):
        kick, snare, _ = self.new_hits(a)
        if kick:
            self.waves.append([-0.05, 1, a.kick.level, self.random.random() * 0.5])
        if snare:
            self.waves.append([1.05, -1, 0.8 * a.snare.level, 0.5 + self.random.random() * 0.4])
        rgb = ink.paint(ink.spread * self.x) * (0.04 + 0.26 * a.levels[1]) * (a.loudness > 0.02)
        for wave in self.waves:
            wave[0] += wave[1] * dt / 0.5
            behind = (wave[0] - self.x) * wave[1]
            shape = np.where(behind > 0, np.exp(-behind / 0.2), np.exp(-(behind / 0.05) ** 2))
            left = 1 - 0.5 * (wave[0] if wave[1] > 0 else 1 - wave[0])
            rgb = np.maximum(rgb, ink.paint(wave[3] + 0.12 * behind) * np.clip(1.2 * shape * wave[2] * left, 0, 1)[:, None])
        self.waves = [w for w in self.waves if -0.9 < w[0] < 1.9][-8:]
        return rgb


class Flow(Effect):
    name, hint = "Flow", "Sound rises up the lamp like smoke"
    DETAIL = 4

    def setup(self):
        self.smoke = np.zeros((self.n * self.DETAIL, 3))
        self.owed = 0.0

    def draw(self, a, dt, ink):
        self.owed += dt / 0.9 * len(self.smoke) * (0.8 + 0.6 * a.intensity)
        steps = min(int(self.owed), len(self.smoke))
        self.owed -= int(self.owed)
        self.smoke *= fade(dt, 1.1)
        if steps:
            v = min(1.0, 0.75 * a.loudness ** 1.5 + 0.5 * a.kick.level ** 2)
            new = ink.paint(ink.spread * 2.2 * a.pitch) * (1 - 0.4 * a.hat.level) + 0.4 * a.hat.level
            self.smoke = np.vstack((np.tile(new * v, (steps, 1)), self.smoke[:-steps]))
        return self.smoke.reshape(self.n, self.DETAIL, 3).mean(axis=1)


class Fire(Effect):
    name, hint = "Fire", "Flames that the bass feeds"
    colour_jump = 0.0
    DETAIL = 2

    def setup(self):
        self.heat = np.zeros(self.n * self.DETAIL)
        self.owed = 0.0

    def draw(self, a, dt, ink):
        self.owed = min(self.owed + dt * 60, 6)
        size = len(self.heat)
        while self.owed >= 1:
            self.owed -= 1
            fuel = 0.7 * a.levels[0] + 0.5 * a.kick.level + 0.25 * a.levels[1]
            fuel = max(fuel, 0.35 * (a.loudness > 0.01))  # keep a small flame in quiet parts
            cooling = self.random.random(size) * (0.055 - 0.03 * min(fuel, 1)) * 24 / self.n
            heat = np.clip(self.heat - cooling, 0, 1)
            up = np.maximum(np.arange(size) - 1, 0)  # heat drifts upwards and spreads
            self.heat = 0.2 * heat + 0.45 * heat[up] + 0.35 * heat[np.maximum(up - 1, 0)]
            if self.random.random() < 0.25 + 0.75 * fuel:
                spot = self.random.integers(max(2, size // 8))
                self.heat[spot] = min(1.0, self.heat[spot] + fuel * (0.5 + 0.5 * self.random.random()))
        heat = self.heat.reshape(self.n, self.DETAIL).mean(axis=1)
        white = np.clip(heat - 0.8, 0, 0.2)[:, None]
        return ink.paint(ink.spread * 1.8 * heat) * (heat ** 1.4)[:, None] + white


class Sparks(Effect):
    name, hint = "Sparks", "Hi-hats glitter over a bass glow"

    def setup(self):
        self.light = np.zeros(self.n)
        self.tone = np.zeros(self.n)

    def draw(self, a, dt, ink):
        _, snare, hat = self.new_hits(a)
        self.light *= fade(dt, 0.22)
        wanted = a.levels[2] * dt * 14 + 1.5 * hat + 4 * snare
        for _ in range(min(self.random.poisson(wanted * self.n / 24), self.n)):
            spot = self.random.integers(self.n)
            self.light[spot] = 0.7 + 0.3 * self.random.random()
            self.tone[spot] = self.random.random()
        bed = ink.paint(ink.spread * self.x) * (0.4 * a.levels[0] ** 1.5 + 0.2 * a.kick.level)
        white = 0.45 * self.light[:, None] ** 2
        spark = (ink.paint(self.tone) * (1 - white) + white) * self.light[:, None] ** 1.5
        return np.maximum(bed * (1 - 0.35 * self.x[:, None]), spark)


class Bounce(Effect):
    name, hint = "Bounce", "A ball that lands on every beat"

    def setup(self):
        self.trail = np.zeros((self.n, 3))
        self.since = 0.0

    def draw(self, a, dt, ink):
        kick, _, _ = self.new_hits(a)
        self.since = 0.0 if kick else self.since + dt
        phase = a.tempo.position % 1 if a.tempo.bpm else min(self.since / 0.5, 1.0)
        height = 4 * phase * (1 - phase) * (0.4 + 0.6 * min(1.0, 1.3 * a.intensity))
        awake = min(1.0, 4 * a.intensity)
        ball = bump(self.x, 0.04 + 0.92 * height, 0.075)[:, None]
        rgb = ink.paint(ink.spread * 1.5 * height) * ball * awake
        self.trail = np.maximum(self.trail * fade(dt, 0.13), rgb)
        splash = bump(self.x, 0, 0.12 + 0.35 * a.kick.level)[:, None] * a.kick.level * 0.7
        return np.maximum(self.trail, ink.paint(0.45) * splash) + 0.3 * ball * awake * a.snare.level


class Aurora(Effect):
    name, hint = "Aurora", "Slow curtains of color for calm music"
    colour_jump = 0.0

    def setup(self):
        self.time = self.random.random() * 100

    def draw(self, a, dt, ink):
        self.time += dt * (0.35 + 0.9 * a.intensity)
        t, x = self.time, self.x
        veil = (np.sin(4.1 * x + 1.1 * t) + np.sin(7.3 * x - 1.7 * t + 1) + np.sin(2.3 * x + 0.6 * t + 4)) / 6 + 0.5
        life = min(1.0, 0.2 + 0.9 * a.levels[1] + 0.3 * a.levels[0]) * min(1.0, 6 * a.loudness)
        v = np.clip(veil ** 1.8 * life + 0.18 * a.kick.level * veil, 0, 1)
        sway = 0.25 * np.sin(1.9 * x - 0.5 * t) + 0.08 * t
        return ink.paint(ink.spread * (x + sway)) * v[:, None]


class Flash(Effect):
    """For the delay test: a short, hard flash on every kick and nothing else."""
    colour_jump = 0.0
    HOLD = 0.07

    def setup(self):
        self.since = 1.0

    def draw(self, a, dt, ink):
        self.since = 0.0 if self.new_hits(a)[0] else self.since + dt
        light = 1.0 if self.since < self.HOLD else np.exp((self.HOLD - self.since) / 0.03)
        return np.full((self.n, 3), light if light > 0.01 else 0.0) * ink.paint(np.zeros(self.n))


EFFECTS = {cls.__name__.lower(): cls for cls in (
    Pulse, Fusion, Spectrum, Level, Burst, Ripple, Flow, Fire, Sparks, Bounce, Aurora)}


class Director:
    """Picks an effect that suits the music and changes it on a beat now and then."""

    MOODS = (("aurora", "flow", "sparks"), ("fusion", "spectrum", "bounce", "level", "flow"),
             ("fusion", "ripple", "pulse", "burst", "fire"))

    def __init__(self, seed=None):
        self.random = np.random.default_rng(seed)
        self.current = "fusion"
        self.age = 0.0
        self.kicks = self.drops = 0

    def choose(self, a, dt):
        self.age += dt
        on_beat, self.kicks = a.kick.count != self.kicks, a.kick.count
        drop, self.drops = a.drops != self.drops, a.drops
        if (drop and self.age > 6) or (self.age > 25 and on_beat) or self.age > 45:
            mood = 2 if drop or a.intensity > 0.55 else 1 if a.intensity > 0.3 else 0
            self.current = str(self.random.choice([e for e in self.MOODS[mood] if e != self.current]))
            self.age = 0.0
        return self.current

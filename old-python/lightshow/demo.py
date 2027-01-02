"""A short made-up drum loop, used to draw the effect previews and by the tests."""
from functools import lru_cache
from types import SimpleNamespace

import numpy as np

from .analysis import Analyser
from .audio import FFT_SIZE, HOPS_PER_SECOND
from .effects import EFFECTS
from .scenes import SCENES, SILENCE
from .stage import Stage, without_sound

RATE = 48000
PREVIEW_SECONDS = 2
PREVIEW_FPS = 30
PREVIEW_LEDS = 24
SCENE_SECONDS = 8  # these move more slowly, so their picture covers more time


def beat(seconds, bpm=120, seed=1):
    """Kick on every beat, snare on two and four, hi-hats in between, over a bass and a chord."""
    random = np.random.default_rng(seed)
    t = np.arange(int(seconds * RATE)) / RATE
    length = 60 / bpm
    since = t % length
    kick = 0.7 * np.sin(2 * np.pi * (50 * since + 4 * (1 - np.exp(-since / 0.03)))) * np.exp(-since / 0.09)
    noise = random.standard_normal(len(t))
    bright = np.diff(noise, prepend=0)
    after_snare = (t - length) % (2 * length)
    snare = 0.22 * noise * np.exp(-after_snare / 0.05)
    hat = 0.07 * bright * np.exp(-((t - length / 2) % length) / 0.02)
    note = 2.0 ** (np.floor(t / length / 2) % 4 / 4)
    tones = 0.10 * np.sin(2 * np.pi * 82 * t) + sum(
        0.05 * np.sin(2 * np.pi * f * note * t) for f in (330, 495, 660, 990))
    return (kick + snare + hat + tones).astype(np.float32) * 0.7


def windows(sound, second, fps):
    """The windows a frame would get at this time, one for every 10 ms of sound."""
    hop = RATE // HOPS_PER_SECOND
    first, last = round((second - 1 / fps) * HOPS_PER_SECOND), round(second * HOPS_PER_SECOND)
    return [sound[i * hop:i * hop + FFT_SIZE] for i in range(first, last)]


class _Moment:
    """What an Analyser knew at one point in time."""

    def __init__(self, a):
        keep = lambda o: SimpleNamespace(**{k: v for k, v in vars(o).items() if not isinstance(v, np.ndarray)})
        self.kick, self.snare, self.hat, self.tempo = map(keep, (a.kick, a.snare, a.hat, a.tempo))
        self.tempo.bpm = a.tempo.bpm
        self.levels, self.spectrum = a.levels.copy(), a.spectrum.copy()
        self.pitch, self.loudness, self.intensity, self.drops = a.pitch, a.loudness, a.intensity, a.drops


@lru_cache(maxsize=1)
def _moments():
    seconds = 6
    sound = np.concatenate((np.zeros(FFT_SIZE, np.float32), beat(seconds)))
    analyser, result = Analyser(RATE), []
    for i in range(1, seconds * PREVIEW_FPS):
        analyser.advance(windows(sound, i / PREVIEW_FPS, PREVIEW_FPS))
        result.append(_Moment(analyser))
    return result


def preview(settings, cover=None):
    """A few seconds of an effect as raw RGB: one column per frame, top LED first."""
    mode = "fusion" if settings["mode"] == "auto" else settings["mode"]
    neutral = {**settings, "mode": mode, "flip": False, "brightness": 1.0, "idle": "dark"}
    stage = Stage(PREVIEW_LEDS, seed=4)
    frames = [stage.draw(m, 1 / PREVIEW_FPS, neutral, cover) for m in _moments()]
    return np.stack(frames[-PREVIEW_SECONDS * PREVIEW_FPS:], axis=1)[::-1].tobytes()


def previews(settings, cover=None):
    return {key: preview({**settings, "mode": key}, cover) for key in EFFECTS}


def scene_preview(settings):
    """The same kind of picture for an effect without sound."""
    neutral = {**without_sound(settings), "brightness": 1.0}
    stage = Stage(PREVIEW_LEDS, seed=4)
    columns, step = PREVIEW_SECONDS * PREVIEW_FPS, SCENE_SECONDS // PREVIEW_SECONDS
    frames = [stage.draw(SILENCE, 1 / PREVIEW_FPS, neutral) for _ in range((columns + 20) * step)]
    return np.stack(frames[-columns * step::step], axis=1)[::-1].tobytes()


def scene_previews(settings):
    return {key: scene_preview({**settings, "mode": key}) for key in SCENES}

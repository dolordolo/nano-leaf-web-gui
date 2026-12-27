"""Every effect on lights of different sizes, the colours and the settings."""
import unittest

import numpy as np

from lightshow import colour, demo, presets, settings
from lightshow.effects import EFFECTS, Director
from lightshow.stage import Stage


class Effects(unittest.TestCase):
    def play(self, leds=24, frames=150, quiet=0.0, **changes):
        stage = Stage(leds, seed=3)
        chosen = settings.merged(settings.DEFAULTS, changes)
        return np.array([stage.draw(m, 1 / 30, chosen, quiet=quiet) for m in demo._moments()[:frames]])

    def test_every_effect_on_every_size(self):
        for mode in EFFECTS:
            for leds in (1, 3, 24, 200):
                with self.subTest(mode=mode, leds=leds):
                    frames = self.play(leds, mode=mode)
                    self.assertEqual(frames.shape, (150, leds, 3))
                    self.assertGreater(frames.max(), 100 if leds > 1 else 50)  # it does light up
                    self.assertGreater(np.abs(np.diff(frames.astype(int), axis=0)).max(), 20)  # and moves

    def test_flip_and_brightness(self):
        normal, flipped = self.play(mode="level"), self.play(mode="level", flip=True)
        np.testing.assert_array_equal(normal, flipped[:, ::-1])
        self.assertLessEqual(self.play(brightness=0.2).max(), 52)

    def test_smooth_softens_flashes(self):
        jump = lambda frames: np.abs(np.diff(frames.astype(int), axis=0)).max()
        self.assertLess(jump(self.play(mode="pulse", smooth=1.0)), 0.5 * jump(self.play(mode="pulse")))

    def test_idle_glow(self):
        still = type("Still", (), {})()
        still.__dict__.update(vars(demo._moments()[0]))
        still.kick = still.snare = still.hat = type("Hit", (), {"count": 0, "level": 0.0})()
        still.levels, still.spectrum, still.loudness, still.intensity = np.zeros(3), np.zeros(36), 0.0, 0.0
        for idle, lowest, highest in (("dark", 0, 3), ("glow", 20, 90)):
            stage, chosen = Stage(24, seed=1), {**settings.DEFAULTS, "idle": idle}
            frames = [stage.draw(still, 1 / 30, chosen, quiet=10) for _ in range(300)]
            self.assertTrue(lowest <= frames[-1].max() <= highest, (idle, frames[-1].max()))

    def test_auto_changes_effect(self):
        director, seen = Director(seed=1), set()
        for moment in demo._moments() * 20:
            seen.add(director.choose(moment, 1 / 30))
        self.assertGreater(len(seen), 2)
        self.assertLessEqual(seen, set(EFFECTS))

    def test_previews(self):
        size = demo.PREVIEW_SECONDS * demo.PREVIEW_FPS * demo.PREVIEW_LEDS * 3
        pictures = demo.previews({**settings.DEFAULTS, "mode": "auto", "palette": "cover"})
        self.assertEqual({k: len(v) for k, v in pictures.items()}, dict.fromkeys(EFFECTS, size))


class Colours(unittest.TestCase):
    def test_gradients_hit_their_colours_and_stay_vivid(self):
        for key, palette in colour.PALETTES.items():
            with self.subTest(palette=key):
                self.assertTrue(all(map(colour.is_colour, palette["colours"])))
                table = colour.gradient(tuple(palette["colours"]))
                stops = colour.parse(palette["colours"])
                at = (np.arange(len(stops)) * colour.STEPS / len(stops)).round().astype(int)
                self.assertLess(np.abs(table[at] - stops).max(), 0.05)
                self.assertGreater(table.max(axis=1).min(), stops.max(axis=1).min() - 0.02)

    def test_picture_colours(self):
        random = np.random.default_rng(0)
        cover = np.vstack((np.tile((0.1, 0.1, 0.1), (1500, 1)), np.tile((0.8, 0.1, 0.1), (500, 1)),
                           np.tile((0.1, 0.2, 0.8), (300, 1)))) + random.normal(0, 0.01, (2300, 3))
        found = colour.parse(colour.from_picture(cover.clip(0, 1)))
        self.assertTrue(((found[:, 0] > 0.9) & (found[:, 2] < 0.3)).any(), "red")
        self.assertTrue(((found[:, 2] > 0.9) & (found[:, 0] < 0.3)).any(), "blue")
        self.assertEqual(len(colour.from_picture(np.full((100, 3), 0.5))), 3)  # a grey cover


class Settings(unittest.TestCase):
    def test_only_sensible_changes_count(self):
        base = settings.DEFAULTS
        self.assertEqual(settings.merged(base, {
            "delay": 9999, "mode": "nope", "palette": "ocean", "flip": 1, "brightness": float("nan"), "x": 1,
            "sensitivity": True, "idle": ["glow"], "custom": ["red"]}), {**base, "delay": 500, "palette": "ocean"})
        self.assertEqual(settings.merged(base, {"mode": "vu"})["mode"], "level")  # its old name
        self.assertEqual(settings.merged(base, {"custom": ["#FF0000"]})["custom"], ["#ff0000"])
        self.assertEqual(settings.merged(base, {"custom": ["#ff0000"] * 7}), base)


class Presets(unittest.TestCase):
    def test_only_well_formed_presets_are_kept(self):
        kept = presets.cleaned([{"name": "  My   preset "}, {"name": "my PRESET"}, {"name": ""}, "x", {"mode": "pulse"},
                                {"name": "B" * 99, "mode": "nope", "brightness": 5, "delay": 400}])
        self.assertEqual([preset["name"] for preset in kept], ["My preset", "B" * settings.NAME_LENGTH])
        self.assertEqual((kept[1]["mode"], kept[1]["brightness"]), (settings.DEFAULTS["mode"], 1.0))
        self.assertNotIn("delay", kept[1])  # found by ear, so it's not part of a preset
        self.assertEqual(len(presets.cleaned([{"name": str(n)} for n in range(99)])), presets.MOST)
        self.assertEqual(presets.cleaned({"name": "x"}), [])


if __name__ == "__main__":
    unittest.main()

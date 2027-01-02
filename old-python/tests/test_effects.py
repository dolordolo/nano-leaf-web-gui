"""Every effect on lights of different sizes, the colours and the settings."""
import unittest

import numpy as np

from lightshow import colour, demo, presets, settings
from lightshow.effects import EFFECTS, Director
from lightshow.scenes import SCENES, SILENCE
from lightshow.stage import Stage, without_sound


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
        for idle, lowest, highest in (("dark", 0, 3), ("glow", 80, 150)):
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


class EffectsWithoutSound(unittest.TestCase):
    def play(self, leds=24, seconds=12, fps=30, **changes):
        stage = Stage(leds, seed=3)
        chosen = without_sound(settings.merged(settings.DEFAULTS["effects"], changes, settings.EFFECT_CHOICES))
        return np.array([stage.draw(SILENCE, 1 / fps, chosen) for _ in range(seconds * fps)])

    def test_every_effect_on_every_size(self):
        for mode, scene in SCENES.items():
            for leds in (1, 3, 24, 200):
                with self.subTest(mode=mode, leds=leds):
                    frames = self.play(leds, mode=mode)
                    self.assertEqual(frames.shape, (360, leds, 3))
                    self.assertGreater(frames.max(), 100)
                    change = np.abs(frames.astype(int) - frames[0]).max()
                    self.assertLess(change, 1) if scene.still else self.assertGreater(change, 60)

    def test_no_harsh_flashing(self):
        """The whole lamp never jumps in brightness from one frame to the next."""
        for mode in SCENES:
            with self.subTest(mode=mode):
                light = self.play(mode=mode, seconds=30, speed=1.0).max(axis=2).mean(axis=1)
                self.assertLess(np.abs(np.diff(light)).max(), 45)

    def test_still_effects(self):
        whole = lambda **changes: self.play(seconds=1, **changes)[-1].astype(int)
        dark, light = 12, 200
        for mode, bright, dim in (("horizon", 0, 23), ("crown", 23, 0), ("halo", 12, 0), ("ends", 0, 12), ("beads", 1, 0)):
            with self.subTest(mode=mode):
                lamp = whole(mode=mode, palette="red").max(axis=1)
                self.assertGreater(lamp[bright], light)
                self.assertLess(lamp[dim], dark)
        colours = ["#ff0000", "#00ff00", "#0000ff"]
        blocks = whole(mode="blocks", palette="custom", custom=colours, spread=0.5)
        self.assertLess(np.abs(blocks - np.repeat(colour.parse(colours) * 255, 8, axis=0)).max(), 12)
        self.assertEqual(len(np.unique(whole(mode="blocks", palette="custom", custom=colours, spread=0), axis=0)), 1)

    def test_painted(self):
        painted = ["#ff0000"] * 12 + ["#000000"] * 11 + ["#0000ff"]
        for leds in (24, 48, 6, 1):  # a light with another number of LEDs shows the same picture
            with self.subTest(leds=leds):
                lamp = self.play(leds, seconds=1, mode="painted", painted=painted, palette="green")[-1]
                self.assertEqual(lamp[0].tolist(), [255, 0, 0])
                self.assertEqual(lamp[:, 1].max(), 0)  # the palette plays no part
        self.assertEqual(self.play(24, seconds=1, mode="painted", painted=painted)[-1][-1].tolist(), [0, 0, 255])

    def test_speed(self):
        slow, fast = self.play(mode="fade", speed=0.2), self.play(mode="fade", speed=3.0)
        travel = lambda frames: np.abs(np.diff(frames.astype(int), axis=0)).sum()
        self.assertGreater(travel(fast), 4 * travel(slow))

    def test_names_are_not_shared_with_the_sound_effects(self):
        self.assertFalse(set(SCENES) & {"auto", "flash", *EFFECTS})

    def test_previews(self):
        size = demo.PREVIEW_SECONDS * demo.PREVIEW_FPS * demo.PREVIEW_LEDS * 3
        pictures = demo.scene_previews(settings.DEFAULTS["effects"])
        self.assertEqual({k: len(v) for k, v in pictures.items()}, dict.fromkeys(SCENES, size))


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


class TwoPages(unittest.TestCase):
    def test_each_page_keeps_its_own_settings(self):
        changed = settings.merged(settings.DEFAULTS, {"mode": "fire", "speed": 2, "effects": {
            "mode": "lava", "speed": 9, "palette": "cover", "delay": 300, "brightness": 0.4}})
        self.assertEqual((changed["mode"], changed["brightness"]), ("fire", 1.0))
        self.assertNotIn("speed", changed)  # only the effects without sound have one
        effects = changed["effects"]
        self.assertEqual((effects["mode"], effects["speed"], effects["brightness"]), ("lava", 3.0, 0.4))
        self.assertEqual(effects["palette"], "sunset")  # an album cover belongs to what is playing
        self.assertNotIn("delay", effects)
        self.assertEqual(settings.merged(settings.DEFAULTS, {"mode": "lava"})["mode"], "fusion")
        self.assertEqual(settings.DEFAULTS["effects"]["mode"], "waves")

    def test_only_a_whole_painting_is_taken(self):
        before = settings.DEFAULTS["effects"]["painted"]
        self.assertEqual(len(before), settings.SPOTS)
        for wrong in (["#ff0000"] * 23, ["#ff0000"] * 23 + ["red"], "#ff0000", []):
            self.assertEqual(settings.merged(settings.DEFAULTS, {"effects": {"painted": wrong}})["effects"]["painted"], before)
        kept = settings.merged(settings.DEFAULTS, {"effects": {"painted": ["#FF0000"] * 24}, "painted": ["#ff0000"] * 24})
        self.assertEqual(kept["effects"]["painted"], ["#ff0000"] * 24)
        self.assertNotIn("painted", kept)  # the Sound page has nothing to paint
        self.assertEqual(presets.cleaned([{"name": "Old", "mode": "tide"}], "effects")[0]["painted"], before)

    def test_presets_of_the_effects_page(self):
        kept = presets.cleaned([{"name": "Calm", "mode": "tide", "speed": 0.5}, {"name": "Odd", "mode": "fusion"}], "effects")
        self.assertEqual([(p["mode"], p["speed"]) for p in kept], [("tide", 0.5), ("waves", 1.0)])
        self.assertNotIn("sensitivity", kept[0])


if __name__ == "__main__":
    unittest.main()

"""This program hears, draws and tells its page the same as the Python version, which is kept in old-python.

Build these first:
  cargo build --release --example draw
  cargo build --release --features testing --target-dir target/testing
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from tests.tools import ROOT, AppTest

sys.path.append(str(ROOT / "old-python"))
from lightshow import colour, demo, server, settings, show  # noqa: E402
from lightshow.analysis import Analyser  # noqa: E402
from lightshow.audio import FFT_SIZE  # noqa: E402
from lightshow.effects import EFFECTS  # noqa: E402
from lightshow.scenes import SCENES, SILENCE  # noqa: E402
from lightshow.stage import Stage, without_sound  # noqa: E402

DRAW = ROOT / "target" / "release" / "examples" / "draw.exe"
FPS = 30
SECONDS = 20


def song():
    """Drums that change, a loud part after a quiet one, and a pause."""
    parts = demo.beat(6, 120), 0.15 * demo.beat(5, 97, seed=2), demo.beat(6, 140, seed=3), np.zeros(demo.RATE * 3, np.float32)
    return np.concatenate(parts)


def listen(sound):
    padded, analyser = np.concatenate((np.zeros(FFT_SIZE, np.float32), sound)), Analyser(demo.RATE)
    for i in range(1, SECONDS * FPS):
        analyser.advance(demo.windows(padded, i / FPS, FPS))
        yield demo._Moment(analyser), [
            analyser.kick.count, analyser.snare.count, analyser.hat.count, analyser.kick.level, analyser.snare.level,
            analyser.hat.level, analyser.tempo.bpm, analyser.tempo.position, analyser.pitch, analyser.loudness,
            analyser.intensity, analyser.drops, *analyser.levels, *analyser.spectrum]


def jobs():
    for mode in ("auto", *EFFECTS):
        for leds in (24, 1, 7, 30 if mode == "sparks" else 200):  # numpy throws dice in another way for many sparks
            yield {"page": "sound", "look": {"mode": mode, "palette": "aurora"}, "leds": leds, "frames": 590}
    for mode in SCENES:
        for leds in (24, 1, 7, 200):
            yield {"page": "effects", "look": {"mode": mode, "palette": "neon", "speed": 1.7}, "leds": leds, "frames": 400}
    yield {"page": "sound", "look": {"mode": "pulse", "smooth": 0.6, "brightness": 0.4}, "flip": True, "frames": 300}
    yield {"page": "sound", "look": {"mode": "fusion", "idle": "glow", "palette": "red"}, "quiet": 5, "frames": 300}
    yield {"page": "sound", "look": {"mode": "ripple", "palette": "cover", "spread": 1, "drift": 1}, "frames": 300}
    yield {"page": "sound", "look": {"mode": "fire"}, "then": {"mode": "sparks", "palette": "ocean"}, "frames": 300}
    yield {"page": "effects", "look": {"mode": "blocks", "palette": "custom", "custom": ["#ff0000", "#00ff00"]},
           "then": {"mode": "stars", "spread": 0.9, "drift": 1}, "frames": 300}


class SamePicture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not DRAW.exists():
            raise unittest.SkipTest("the drawing tool isn't built")
        sound = song()
        cls.moments, heard = zip(*listen(sound))
        cls.heard = np.array(heard)
        cls.jobs = [{"leds": 24, "seed": 3 + i, "dt": 1 / FPS, "quiet": 0, "cover": ["#ff2200", "#0044ff"], **job}
                    for i, job in enumerate(jobs())]
        random = np.random.default_rng(5)
        cls.pictures = [random.integers(0, 256, (400, 3)), np.repeat(random.integers(0, 256, (4, 3)), 100, axis=0),
                        np.full((50, 3), 90), np.clip(random.normal((200, 60, 30), 25, (400, 3)), 0, 255).astype(int)]
        with tempfile.TemporaryDirectory() as folder:
            files = [str(Path(folder) / name) for name in ("jobs.json", "sound.f32", "out.bin")]
            pictures = [{"pixels": ["#%02x%02x%02x" % tuple(p) for p in picture.tolist()]} for picture in cls.pictures]
            Path(files[0]).write_text(json.dumps({"moments": len(cls.moments), "jobs": cls.jobs, "pictures": pictures}))
            sound.astype("<f4").tofile(files[1])
            subprocess.run([DRAW, *files], check=True, timeout=60)
            cls.out = Path(files[2]).read_bytes()
        cls.at = 0

    def floats(self, *shape):
        count = int(np.prod(shape))
        values = np.frombuffer(self.out, "<f8", count, SamePicture.at).reshape(shape)
        SamePicture.at += count * 8
        return values

    def test_everything(self):
        found = self.floats(*self.heard.shape)
        np.testing.assert_array_equal(found[:, [0, 1, 2, 11]], self.heard[:, [0, 1, 2, 11]], "hits and drops")
        print(f"\nhits {self.heard[-1, :3].astype(int).tolist()}, largest difference in what is heard "
              f"{np.abs(found - self.heard).max():.1e}")
        np.testing.assert_allclose(found, self.heard, atol=2e-4)
        for key, palette in colour.PALETTES.items():
            np.testing.assert_allclose(self.floats(colour.STEPS, 3), colour.gradient(tuple(palette["colours"])), atol=1e-9, err_msg=key)
            mine = [list(bytes.fromhex(c[1:])) for c in colour.swatch(palette["colours"])]
            self.assertEqual(self.floats(len(mine), 3).tolist(), mine, key)
        for picture in self.pictures:
            mine = [list(bytes.fromhex(c[1:])) for c in colour.from_picture(picture / 255)]
            found = self.floats(16)
            np.testing.assert_allclose(found[1:1 + 3 * int(found[0])].reshape(-1, 3), mine, atol=1)
        worst, slightly = {}, 0
        for job in self.jobs:
            leds, frames, sound = job["leds"], job["frames"], job["page"] == "sound"
            theirs = np.frombuffer(self.out, np.uint8, leds * frames * 3, SamePicture.at).reshape(frames, leds, 3)
            SamePicture.at += theirs.size
            base, choices = (settings.DEFAULTS, settings.CHOICES) if sound else (settings.DEFAULTS["effects"], settings.EFFECT_CHOICES)
            look, stage = settings.merged(base, job["look"], choices), Stage(leds, seed=job["seed"])
            mine = []
            for i in range(frames):
                if "then" in job and i == frames // 2:
                    look = settings.merged(look, job["then"], choices)
                chosen = {**look, "flip": job.get("flip", False)} if sound else without_sound(look, job.get("flip", False))
                mine.append(stage.draw(self.moments[i % len(self.moments)] if sound else SILENCE, job["dt"], chosen,
                                       job["cover"], job["quiet"]))
            off = np.abs(np.array(mine).astype(int) - theirs)
            slightly += int((off > 0).sum())
            name = job["look"]["mode"] + ("+" + job["then"]["mode"] if "then" in job else "")
            worst[f"{name} on {leds}"] = int(off.max()), float((off > 1).mean())
        self.assertEqual(SamePicture.at, len(self.out))
        values = sum(j["leds"] * j["frames"] * 3 for j in self.jobs)
        print(f"{len(self.jobs)} runs, {values:,} color values, {slightly} differ, by {max(w[0] for w in worst.values())} of 255 at most")
        self.assertEqual({k: w for k, w in worst.items() if w[1] > 0}, {})


class SamePage(AppTest):
    def test_what_the_page_is_told(self):
        """What the page is told when it loads, and while it is open, has the same parts."""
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


if __name__ == "__main__":
    unittest.main()

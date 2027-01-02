"""Beat and tempo detection on a made-up drum loop, and silence."""
import unittest

import numpy as np

from lightshow import demo
from lightshow.analysis import Analyser, Tempo
from lightshow.audio import FFT_SIZE, Loopback


class Listening(unittest.TestCase):
    def listen(self, sound, seconds, sensitivity=1.0):
        sound = np.concatenate((np.zeros(FFT_SIZE, np.float32), sound))
        analyser, kicks, seen = Analyser(demo.RATE, sensitivity), [], 0
        for i in range(1, int(seconds * 100)):
            analyser.advance(demo.windows(sound, i / 100, 100))
            if analyser.kick.count != seen:
                seen = analyser.kick.count
                kicks.append(i / 100)
        return analyser, np.array(kicks)

    def test_kicks_and_tempo(self):
        for bpm in (60, 90, 120, 140, 174):
            with self.subTest(bpm=bpm):
                length = 60 / bpm
                analyser, kicks = self.listen(demo.beat(12, bpm), 12)
                late = (kicks + length / 2) % length - length / 2
                self.assertAlmostEqual(len(kicks), 12 / length, delta=2)
                self.assertLess(np.abs(late).max(), 0.05)
                found = analyser.tempo.bpm  # fast music may be counted in half time
                self.assertAlmostEqual(found * 2 if bpm > 150 and found < 100 else found, bpm, delta=1)

    def test_tempo_never_breaks(self):
        random = np.random.default_rng(0)
        for _ in range(60):
            tempo = Tempo()
            every = random.integers(20, 160)
            for i in range(900):
                tempo.update(float(i % every == 0) + random.random() * random.choice((0, 0.3, 3)))
            self.assertTrue(32 <= tempo.period <= 109.5, tempo.period)

    def test_quiet_music_reacts_like_loud_music(self):
        for volume in (1.0, 0.03):
            _, kicks = self.listen(demo.beat(8) * volume, 8)
            self.assertAlmostEqual(len(kicks), 16, delta=2)

    def test_silence_goes_dark(self):
        sound = np.concatenate((demo.beat(4), np.zeros(3 * demo.RATE, np.float32)))
        analyser, kicks = self.listen(sound, 7)
        self.assertLess(kicks.max(), 4.1)
        self.assertLess(analyser.levels.max(), 0.01)
        self.assertLess(analyser.spectrum.max(), 0.01)

    def test_steady_tone_is_not_a_beat(self):
        t = np.arange(6 * demo.RATE) / demo.RATE
        _, kicks = self.listen((0.3 * np.sin(2 * np.pi * 80 * t)).astype(np.float32), 6)
        self.assertLessEqual(len(kicks), 1)  # only its start


class Windows(unittest.TestCase):
    """The recorder hands out every bit of sound once, in order."""

    def test_windows_follow_each_other(self):
        audio = Loopback.__new__(Loopback)
        audio.lock = __import__("threading").Lock()
        audio.rate, audio.channels = 48000, 1
        audio.ring, audio.total, audio.used = np.zeros(FFT_SIZE + 12000, np.float32), 0, 0
        audio.heard = audio.silent_since = 0.0
        ends, sent = [], 1
        for size in (480, 700, 260, 1500, 480, 1000):
            audio._on_audio(np.arange(sent, sent + size, dtype=np.float32).tobytes(), 0, None, 0)
            sent += size
            ends += [int(w[-1]) for w in audio.windows(0.0)]
        self.assertEqual(ends, list(range(480, sent, 480)))


if __name__ == "__main__":
    unittest.main()

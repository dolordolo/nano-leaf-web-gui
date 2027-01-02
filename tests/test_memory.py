"""The app runs for hours next to other programs, so it should stay small. No lamp or sound is used."""
import asyncio
import io
import json
import subprocess
import sys
import tracemalloc
import unittest
from pathlib import Path

import numpy as np

# Runs in a fresh Python, because the tests themselves load much more.
WORK = """
import ctypes, json, sys
from lightshow import __main__, demo, settings, show

player = show.Show(settings.load({}))  # as the Effects page does it
player.settings = {**player.settings, "source": "effects"}
drawn = demo.previews(player.settings), demo.scene_previews(player.settings["effects"])
numbers = (ctypes.c_size_t * 10)(80)  # PROCESS_MEMORY_COUNTERS_EX, the last one is the private memory
handle = ctypes.c_void_p(-1)  # this process
ctypes.windll.psapi.GetProcessMemoryInfo(handle, numbers, 80)
print(json.dumps({"private": numbers[9] / 2 ** 20, "loaded": [m for m in ("asyncio", "PIL", "winrt") if m in sys.modules]}))
"""


class Memory(unittest.TestCase):
    def test_app_stays_small(self):
        out = subprocess.run([sys.executable, "-c", WORK], cwd=Path(__file__).resolve().parent.parent,
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        found = json.loads(out.stdout)
        print(f"\nmemory on the Effects page: {found['private']:.0f} MB")
        self.assertGreater(found["private"], 5)  # or the number is wrong
        self.assertLess(found["private"], 60)  # one matrix product through numpy's library adds 30
        self.assertEqual(found["loaded"], [])  # only for the song on the Sound page


class Cover(unittest.TestCase):
    def setUp(self):
        try:
            from PIL import Image

            from lightshow import song
        except ImportError:
            self.skipTest("the packages for album covers aren't installed")
        self.song = song
        blocks = np.zeros((3000, 3000, 3), np.uint8)
        blocks[:1500], blocks[1500:] = (255, 30, 0), (0, 60, 255)
        self.files = {}
        for kind in ("JPEG", "PNG"):
            out = io.BytesIO()
            Image.fromarray(blocks).save(out, kind)
            self.files[kind] = out.getvalue()
        self.Image = Image

    def test_cover_and_colours(self):
        for kind, data in self.files.items():
            with self.subTest(kind):
                small, colours = self.song.read_cover(data)
                self.assertEqual(self.Image.open(io.BytesIO(small)).size, (160, 160))
                red, blue = (any(int(c[a:a + 2], 16) > 200 > 90 > int(c[b:b + 2], 16) for c in colours)
                             for a, b in ((1, 5), (5, 1)))
                self.assertTrue(red and blue, colours)

    def test_reading_from_windows(self):
        """The bytes come through Windows unchanged, and reading them for hours keeps nothing."""
        from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream, RandomAccessStreamReference
        data = self.files["JPEG"]

        async def read(times):
            memory = InMemoryRandomAccessStream()
            writer = DataWriter(memory)
            writer.write_bytes(data)
            await writer.store_async()
            reference = RandomAccessStreamReference.create_from_stream(memory)
            return [hash(await self.song.thumbnail(reference)) for _ in range(times)]

        tracemalloc.start()
        try:
            self.assertEqual(set(asyncio.run(read(50))), {hash(data)})
            self.assertLess(tracemalloc.get_traced_memory()[0], len(data) * 3)
        finally:
            tracemalloc.stop()


if __name__ == "__main__":
    unittest.main()

"""Reads the current song and its cover from Windows, the same source as the volume pop-up."""
import asyncio
import io
import threading

import numpy as np

from . import colour

try:
    from PIL import Image
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Sessions
    from winrt.windows.storage.streams import Buffer, InputStreamOptions
except ImportError:  # optional, the light show works without it
    Sessions = None


class NowPlaying:
    def __init__(self):
        self.title = self.artist = ""
        self.cover = None    # a small JPEG
        self.colours = None  # picked from the cover
        self.version = 0     # goes up when the cover changes
        self.closing = threading.Event()
        if Sessions:
            threading.Thread(target=lambda: asyncio.run(self._follow()), daemon=True).start()

    def close(self):
        self.closing.set()

    async def _follow(self):
        song = raw = None
        while not self.closing.is_set():
            try:
                manager = await Sessions.request_async()
                session = manager.get_current_session()
                about = await session.try_get_media_properties_async() if session else None
                self.title, self.artist = (about.title, about.artist) if about else ("", "")
                # Players often add the cover a moment after the title, so keep looking.
                data = await self._thumbnail(about.thumbnail) if about and about.thumbnail else None
                if (self.title, self.artist) != song or data != raw:
                    song, raw = (self.title, self.artist), data
                    self._use(data)
            except (OSError, RuntimeError, ValueError):
                pass  # the player closed or is changing songs
            await asyncio.sleep(1.5)

    @staticmethod
    async def _thumbnail(reference):
        stream = await reference.open_read_async()
        if not 0 < stream.size < 20_000_000:
            return None
        buffer = Buffer(stream.size)
        await stream.read_async(buffer, buffer.capacity, InputStreamOptions.READ_AHEAD)
        return bytes(buffer)

    def _use(self, data):
        cover = colours = None
        if data:
            picture = Image.open(io.BytesIO(data)).convert("RGB")
            picture.thumbnail((160, 160))
            out = io.BytesIO()
            picture.save(out, "JPEG", quality=85)
            cover = out.getvalue()
            small = np.asarray(picture.resize((48, 48))).reshape(-1, 3) / 255
            colours = colour.from_picture(small)
        self.cover, self.colours = cover, colours
        self.version += 1

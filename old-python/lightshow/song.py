"""Reads the current song and its cover from Windows, the same source as the volume pop-up.

Only media.py loads this, and only once it is needed.
"""
import asyncio
import io

import numpy as np
from PIL import Image
from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Sessions
from winrt.windows.storage.streams import Buffer, InputStreamOptions

from . import colour


def follow(playing):
    """Keep a NowPlaying up to date until it is closed."""
    asyncio.run(_follow(playing))


async def _follow(playing):
    last = manager = None
    while not playing.closing.is_set():
        try:
            manager = manager or await Sessions.request_async()  # Windows loses some memory with every new one
            session = manager.get_current_session()
            about = await session.try_get_media_properties_async() if session else None
            playing.title, playing.artist = (about.title, about.artist) if about else ("", "")
            # Players often add the cover a moment after the title, so keep looking.
            data = await thumbnail(about.thumbnail) if about and about.thumbnail else None
            now = playing.title, playing.artist, hash(data)
            if now != last:
                last = now
                playing.cover, playing.colours = read_cover(data) if data else (None, None)
                playing.version += 1
        except (OSError, RuntimeError, ValueError):
            manager = None  # the player closed or is changing songs
        await asyncio.sleep(1.5)


async def thumbnail(reference):
    stream = await reference.open_read_async()
    try:
        if not 0 < stream.size < 20_000_000:
            return None
        buffer = Buffer(stream.size)
        await stream.read_async(buffer, buffer.capacity, InputStreamOptions.READ_AHEAD)
        return bytes(buffer)
    finally:
        stream.close()


def read_cover(data):
    """A small JPEG of the cover and its colours."""
    picture = Image.open(io.BytesIO(data))
    picture.draft("RGB", (320, 320))  # a JPEG can be opened smaller, at full size it can take 100 MB
    picture = picture.convert("RGB")
    picture.thumbnail((160, 160))
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=85)
    small = np.asarray(picture.resize((48, 48))).reshape(-1, 3) / 255
    return out.getvalue(), colour.from_picture(small)

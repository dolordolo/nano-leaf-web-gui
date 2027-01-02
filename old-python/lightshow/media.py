"""The song that plays now and the colours of its cover."""
import threading


class NowPlaying:
    """Starts to look once wanted() is true, because what it needs for that takes about 10 MB."""

    def __init__(self, wanted=lambda: True):
        self.title = self.artist = ""
        self.cover = None    # a small JPEG
        self.colours = None  # picked from the cover
        self.version = 0     # goes up when the cover changes
        self.closing = threading.Event()
        threading.Thread(target=self._look, args=(wanted,), daemon=True).start()

    def close(self):
        self.closing.set()

    def _look(self, wanted):
        while not wanted():
            if self.closing.wait(0.5):
                return
        try:
            from .song import follow
        except ImportError:  # optional, the light show works without it
            return
        follow(self)

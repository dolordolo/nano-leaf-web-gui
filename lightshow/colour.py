"""Palettes and the colour maths behind smooth, vivid gradients."""
import re
from functools import lru_cache

import numpy as np

STEPS = 512

# group, key, name, colours
PALETTES = {key: {"group": group, "name": name, "colours": colours.split()} for group, key, name, colours in (
    ("Vivid", "rainbow", "Rainbow", "#ff0000 #ffb000 #30ff00 #00ffd0 #0040ff #d000ff"),
    ("Vivid", "neon", "Neon", "#ff00c8 #5a00ff #00e5ff"),
    ("Vivid", "vaporwave", "Vaporwave", "#ff4fd8 #a04bff #21d4fd #ff8a5c"),
    ("Vivid", "arcade", "Arcade", "#ffee00 #ff0055 #00c8ff #7a00ff"),
    ("Vivid", "laser", "Laser", "#00ff66 #00e5ff #ff00aa"),
    ("Vivid", "acid", "Acid", "#c8ff00 #00ff6a #ffe600"),
    ("Vivid", "carnival", "Carnival", "#ff1e3c #ffc400 #00d26a #007bff"),
    ("Vivid", "cyberpunk", "Cyberpunk", "#fcee0a #ff003c #00f0ff"),
    ("Vivid", "candy", "Candy", "#ff2d95 #ffd500 #25e0ff"),
    ("Vivid", "festival", "Festival", "#ff0084 #7d00ff #00ff9d #ffb700"),
    ("Warm", "ember", "Ember", "#ff1e00 #ff6a00 #ffb034"),
    ("Warm", "sunset", "Sunset", "#ff2a00 #ff8a00 #ff1466 #8a00ff"),
    ("Warm", "lava", "Lava", "#b00000 #ff1a00 #ff7a00 #ffd000"),
    ("Warm", "gold", "Gold", "#ff8c00 #ffc83c #ffe9a0"),
    ("Warm", "peach", "Peach", "#ff5f45 #ff9a6b #ffcf9e"),
    ("Warm", "autumn", "Autumn", "#8f1d00 #e25100 #ffa726 #7a8f00"),
    ("Warm", "rosewood", "Rosewood", "#ff0037 #a3003f #ff6f61"),
    ("Warm", "copper", "Copper", "#c2410c #ff8a4c #7a2e0e"),
    ("Warm", "mango", "Mango", "#ffb800 #ff6b00 #ff3d6e"),
    ("Warm", "cocoa", "Cocoa", "#a34a12 #ffb980 #ffe2c4"),
    ("Cool", "ocean", "Ocean", "#0038ff #00b4ff #00ffb0"),
    ("Cool", "arctic", "Arctic", "#0077ff #7fe0ff #ffffff"),
    ("Cool", "aurora", "Aurora", "#00ff87 #00c2ff #7b2cff #00ffc8"),
    ("Cool", "deepsea", "Deep sea", "#001aff #0050c8 #00a0a0"),
    ("Cool", "twilight", "Twilight", "#1b1bff #6a1bff #d13cff #ff6fb5"),
    ("Cool", "mermaid", "Mermaid", "#00ffc3 #00a2ff #b46bff"),
    ("Cool", "galaxy", "Galaxy", "#3a00ff #9d00ff #ff2fa0 #00d0ff"),
    ("Cool", "glacier", "Glacier", "#00e5ff #5aa8ff #d9f3ff"),
    ("Cool", "midnight", "Midnight", "#0a1fff #3d00b8 #007bff"),
    ("Cool", "peacock", "Peacock", "#00b39b #0057ff #6a00ff"),
    ("Nature", "forest", "Forest", "#00ff3c #b4ff00 #00ffa0"),
    ("Nature", "meadow", "Meadow", "#3cff00 #ffe14d #ff7ab8"),
    ("Nature", "blossom", "Cherry blossom", "#ff2f6e #ff9ec4 #ffe3ee"),
    ("Nature", "tropical", "Tropical", "#ff3d7f #ffb300 #00d9a3"),
    ("Nature", "desert", "Desert", "#ff5a1f #ffb066 #c04bff"),
    ("Nature", "storm", "Storm", "#2338ff #8fa8ff #e8f0ff #4a2bff"),
    ("Nature", "watermelon", "Watermelon", "#ff1f4b #ff6b81 #1fd15b"),
    ("Nature", "coral", "Coral reef", "#ff6a4d #00d5c8 #ff9fb2 #0089ff"),
    ("Nature", "jungle", "Jungle", "#0b8f2a #7dff00 #ffc800"),
    ("Nature", "sunrise", "Sunrise", "#ff4d6d #ff9e2c #ffe08a #7fb8ff"),
    ("Unusual", "toxic", "Toxic", "#b6ff00 #6a00ff #00ff66"),
    ("Unusual", "infrared", "Infrared", "#3a00a8 #e6005c #ff9500 #fff3b0"),
    ("Unusual", "oilslick", "Oil slick", "#7b2cff #00e0a8 #ff3ea5 #2b5bff"),
    ("Unusual", "ultraviolet", "Ultraviolet", "#4b00ff #b300ff #1a00a8"),
    ("Unusual", "fireice", "Fire and ice", "#ff3b00 #ffd0a0 #00c8ff"),
    ("Unusual", "ghost", "Ghost", "#b7fff1 #5b7cff #e9e4ff"),
    ("Unusual", "terminal", "Terminal", "#00ff41 #007a14 #d8ffe0"),
    ("Unusual", "siren", "Siren", "#ff0018 #0030ff"),
    ("Unusual", "bloodmoon", "Blood moon", "#6e000f #ff2b00 #ffb199"),
    ("Unusual", "nebula", "Nebula", "#ff3fd0 #3b1dff #00ffd5 #ff9a3c"),
    ("Themes", "christmas", "Christmas", "#ff0f1e #00c23a #ffd27a"),
    ("Themes", "champagne", "Champagne", "#ffcf6b #fff6e0 #ff9fb8"),
    ("Themes", "valentine", "Valentine", "#ff0044 #ff5c9a #b1003f"),
    ("Themes", "halloween", "Halloween", "#ff6a00 #6b00c9 #35ff2e"),
    ("Themes", "royal", "Royal", "#4b00c8 #ffb21a #b0003a"),
    ("Themes", "emerald", "Emerald and gold", "#00a86b #00ff9c #ffc83c"),
    ("Themes", "flamingo", "Flamingo", "#ff5f9e #ffd6c2 #00d1c1"),
    ("Themes", "bubblegum", "Bubblegum", "#ff6ec7 #7afcff #feff9c"),
    ("Themes", "duel", "Duel", "#00aaff #ffffff #ff0022"),
    ("Themes", "popsicle", "Popsicle", "#ff2e4d #ff9d00 #b4f000 #00b7ff"),
    ("Soft", "candle", "Candle", "#ff7a1a #ffb35c #ff8f2e"),
    ("Soft", "cotton", "Cotton candy", "#ff9ad5 #a7c7ff #d7b2ff"),
    ("Soft", "lavender", "Lavender", "#8f6bff #c9b0ff #ff9fe0"),
    ("Soft", "mint", "Mint", "#4dffb8 #b8ffe6 #7de8ff"),
    ("Soft", "moonlight", "Moonlight", "#7fa8ff #dfe9ff #a9b8ff"),
    ("Soft", "sherbet", "Sherbet", "#ffb347 #ff7f8e #c58bff"),
    ("Soft", "cream", "Vanilla", "#ffd9a0 #ffefd0 #ffc48a"),
    ("Soft", "sky", "Clear sky", "#66b8ff #cfe9ff #9ad0ff"),
    ("Soft", "dusk", "Dusk", "#b58cff #ff9bb0 #ffc79a"),
    ("Soft", "macaron", "Macaron", "#ffb3c7 #b8f0c8 #ffe3a3 #c3b5ff"),
    ("One color", "red", "Red", "#ff0a00"),
    ("One color", "orange", "Orange", "#ff5a00"),
    ("One color", "amber", "Amber", "#ffa000"),
    ("One color", "yellow", "Yellow", "#ffd800"),
    ("One color", "lime", "Lime", "#9dff00"),
    ("One color", "green", "Green", "#00ff2a"),
    ("One color", "teal", "Teal", "#00ffb4"),
    ("One color", "cyan", "Cyan", "#00d9ff"),
    ("One color", "azure", "Azure", "#0088ff"),
    ("One color", "blue", "Blue", "#0030ff"),
    ("One color", "violet", "Violet", "#8000ff"),
    ("One color", "magenta", "Magenta", "#ff00d4"),
    ("One color", "pink", "Pink", "#ff1f8f"),
    ("One color", "warmwhite", "Warm white", "#ffb46b"),
    ("One color", "white", "White", "#fff4ea"),
)}


# The next two do what @ and np.linalg.inv do, without the 30 MB those reserve.

def _times(rows, matrix):
    """Every row multiplied by a 3 by 3 matrix."""
    return np.einsum("...j,ij->...i", rows, matrix)


def _inverse(m):
    sides = np.stack((np.cross(m[1], m[2]), np.cross(m[2], m[0]), np.cross(m[0], m[1])), axis=1)
    return sides / (m[0] * sides[:, 0]).sum()


# Linear sRGB to OKLab and back, by Björn Ottosson (public domain).
TO_LMS = np.array([[0.4122214708, 0.5363325363, 0.0514459929],
                   [0.2119034982, 0.6806995451, 0.1073969566],
                   [0.0883024619, 0.2817188376, 0.6299787005]])
TO_LAB = np.array([[0.2104542553, 0.7936177850, -0.0040720468],
                   [1.9779984951, -2.4285922050, 0.4505937099],
                   [0.0259040371, 0.7827717662, -0.8086757660]])
FROM_LAB, FROM_LMS = _inverse(TO_LAB), _inverse(TO_LMS)


def to_oklab(rgb):
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    return _times(np.cbrt(_times(linear, TO_LMS)), TO_LAB)


def from_oklab(lab):
    linear = np.clip(_times(_times(lab, FROM_LAB) ** 3, FROM_LMS), 0, 1)
    return np.where(linear <= 0.0031308, linear * 12.92, 1.055 * linear ** (1 / 2.4) - 0.055)


def parse(colours):
    return np.array([[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in colours]) / 255


def swatch(colours, steps=24):
    """A few colours along the palette, from its first to its last, for showing it on screen."""
    if len(colours) == 1:
        return list(colours)
    at = np.linspace(0, (len(colours) - 1) / len(colours) * STEPS, steps).astype(int)
    return ["#%02x%02x%02x" % tuple(c) for c in (_loop(colours)[at] * 255).round().astype(int).tolist()]


def is_colour(text):
    return isinstance(text, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", text) is not None


@lru_cache(maxsize=32)
def gradient(colours):
    """The loop of a palette, kept for the next frame."""
    return _loop(colours)


def _loop(colours):
    """STEPS colours (0 to 1) that run through the palette and loop back to its start.

    Mixing in OKLab keeps the hues between two colours natural. It also greys them a little, which
    looks washed out on LEDs, so most of the saturation is put back. Opposite colours still pass
    through a pale mix, because forcing a hue there would jump through unrelated colours.
    """
    stops = parse((*colours, colours[0]))
    at = np.linspace(0, len(colours), STEPS, endpoint=False)
    mix = lambda values: np.stack([np.interp(at, np.arange(len(stops)), v) for v in values.T], axis=1)
    rgb = from_oklab(mix(to_oklab(stops)))
    high, low = rgb.max(axis=1, keepdims=True), rgb.min(axis=1, keepdims=True)
    top, bottom = stops.max(axis=1, keepdims=True), stops.min(axis=1, keepdims=True)
    value, saturation = mix(np.hstack((top, (top - bottom) / np.maximum(top, 1e-6)))).T[:, :, None]
    saturation = np.minimum(saturation, 1.8 * (high - low) / np.maximum(high, 1e-6))
    hue = (rgb - low) / np.maximum(high - low, 1e-3)  # 0 to 1 across the three channels
    return np.clip(value * (1 - saturation * (1 - hue)), 0, 1)


class Ink:
    """Hands out palette colours. New palettes fade in instead of jumping."""

    def __init__(self):
        self.table = None
        self.phase = 0.0
        self.spread = 0.35
        self.count = 1       # how many colours the palette has
        self.painted = None  # the colours of the lamp the person painted, bottom to top

    def use(self, colours, dt):
        target, self.count = gradient(tuple(colours)), len(colours)
        if self.table is None:
            self.table = target
        elif self.table is not target:
            self.table = self.table + (target - self.table) * (1 - np.exp(-dt / 0.25))
            if np.abs(self.table - target).max() < 0.004:
                self.table = target

    def paint(self, position):
        """Colours for positions along the palette, where one whole loop is 1."""
        return self.table[((self.phase + np.asarray(position)) % 1 * STEPS).astype(int) % STEPS]


def from_picture(pixels, count=5):
    """The most striking colours in an (N, 3) list of pixels (0 to 1), by weighted k-means."""
    lab = to_oklab(pixels)
    chroma = np.hypot(lab[:, 1], lab[:, 2])
    weight = chroma ** 1.5 * np.clip(lab[:, 0] * 2, 0, 1) + 1e-5
    if np.quantile(chroma, 0.97) < 0.035:  # a black and white cover
        return ["#ffb46b", "#fff4ea", "#7fa8ff"]
    centres = lab[[weight.argmax()]]
    while len(centres) < count:  # start from colours that are far apart
        distance = ((lab[:, None] - centres) ** 2).sum(axis=2).min(axis=1)
        centres = np.vstack((centres, lab[(distance * weight).argmax()]))
    for _ in range(12):
        nearest = ((lab[:, None] - centres) ** 2).sum(axis=2).argmin(axis=1)
        for i in range(count):
            mine = nearest == i
            if mine.any():
                centres[i] = np.average(lab[mine], axis=0, weights=weight[mine])
    share = np.array([weight[nearest == i].sum() for i in range(count)])
    centres = centres[share > 0.03 * share.sum()]
    centres = centres[np.argsort(np.arctan2(centres[:, 2], centres[:, 1]))]  # neighbours blend well
    rgb = from_oklab(centres)
    high, low = rgb.max(axis=1, keepdims=True), rgb.min(axis=1, keepdims=True)
    hue = (rgb - low) / np.maximum(high - low, 1e-3)
    saturation = np.clip((high - low) / np.maximum(high, 1e-3) * 1.5, 0, 1)  # LEDs wash colours out
    rgb = 1 - saturation * (1 - hue)
    return ["#%02x%02x%02x" % tuple(c) for c in (rgb * 255).round().astype(int).tolist()]

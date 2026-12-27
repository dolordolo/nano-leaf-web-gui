"""Remembers the lamp's access key and how the light show is set up."""
import json
from pathlib import Path

from .colour import PALETTES, is_colour
from .effects import EFFECTS

FOLDER = Path(__file__).resolve().parent.parent
LAMP_FILE = FOLDER / "lamp.json"  # holds the access key, keep it private
SETTINGS_FILE = FOLDER / "settings.json"

DEFAULTS = {
    "mode": "fusion",       # an effect, or "auto" to let the music choose
    "palette": "rainbow",   # a palette, "cover" for the album cover or "custom"
    "custom": ["#ff1e00", "#ff8a00", "#8a00ff"],
    "delay": 40,            # ms to hold the light back, for Bluetooth headphones
    "sensitivity": 1.0,
    "brightness": 1.0,
    "smooth": 0.0,          # 0 is snappy, 1 is soft
    "spread": 0.35,         # how much of the palette is on the lamp at once
    "drift": 0.5,           # how fast the colours move along
    "idle": "dark",         # or "glow", when nothing is playing
    "flip": False,
    "preset": "",           # name of the preset in use
}
LIMITS = {"delay": (0, 500), "sensitivity": (0.4, 2.0), "brightness": (0.05, 1.0),
          "smooth": (0.0, 1.0), "spread": (0.0, 1.0), "drift": (0.0, 1.0)}
CHOICES = {"mode": {"auto", *EFFECTS}, "palette": {"cover", "custom", *PALETTES}, "idle": {"dark", "glow"}}
RENAMED = {"vu": "level"}
MAX_CUSTOM = 6
NAME_LENGTH = 30


def merged(settings, changes):
    """Return settings with the valid changes applied, ignoring anything that makes no sense."""
    result = dict(settings)
    for key, value in changes.items():
        if key in LIMITS and isinstance(value, (int, float)) and not isinstance(value, bool) and value == value:
            low, high = LIMITS[key]
            result[key] = min(max(value, low), high)
        elif key in CHOICES and isinstance(value, str) and RENAMED.get(value, value) in CHOICES[key]:
            result[key] = RENAMED.get(value, value)
        elif key == "flip" and isinstance(value, bool):
            result[key] = value
        elif key == "preset" and isinstance(value, str):
            result[key] = value[:NAME_LENGTH]
        elif (key == "custom" and isinstance(value, list) and 1 <= len(value) <= MAX_CUSTOM
              and all(is_colour(c) for c in value)):
            result[key] = [c.lower() for c in value]
    return result


def read(path):
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def write(path, values):
    path.write_text(json.dumps(values, indent=2), encoding="utf-8")


def load(overrides=None):
    return merged(merged(DEFAULTS, read(SETTINGS_FILE)), overrides or {})

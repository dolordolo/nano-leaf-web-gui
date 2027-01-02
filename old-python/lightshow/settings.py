"""Remembers the lamp's access key and how the light show is set up."""
import json
from pathlib import Path

from .colour import PALETTES, is_colour, swatch
from .effects import EFFECTS
from .scenes import SCENES

FOLDER = Path(__file__).resolve().parent.parent.parent  # shared with the Rust version, so the lamp stays paired
LAMP_FILE = FOLDER / "lamp.json"  # holds the access key, keep it private
SETTINGS_FILE = FOLDER / "settings.json"
SPOTS = 24  # places to paint on the lamp, whatever its number of LEDs

DEFAULTS = {
    "source": "sound",      # what drives the lamp: "sound", or "effects" that run by themselves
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
    "effects": {            # the same for the effects without sound
        "mode": "waves",
        "palette": "sunset",
        "custom": ["#ff1e00", "#ff8a00", "#8a00ff"],
        "brightness": 1.0,
        "speed": 1.0,
        "spread": 0.5,
        "drift": 0.3,
        "painted": swatch(PALETTES["sunset"]["colours"], SPOTS),  # bottom to top
        "preset": "",
    },
}
LIMITS = {"delay": (0, 500), "sensitivity": (0.4, 2.0), "brightness": (0.05, 1.0),
          "smooth": (0.0, 1.0), "spread": (0.0, 1.0), "drift": (0.0, 1.0), "speed": (0.1, 3.0)}
CHOICES = {"mode": {"auto", *EFFECTS}, "palette": {"cover", "custom", *PALETTES}, "idle": {"dark", "glow"},
           "source": {"sound", "effects"}}
EFFECT_CHOICES = {"mode": set(SCENES), "palette": {"custom", *PALETTES}}
RENAMED = {"vu": "level"}
MAX_CUSTOM = 6
NAME_LENGTH = 30


def merged(settings, changes, choices=CHOICES):
    """Return settings with the valid changes applied, ignoring anything that makes no sense."""
    result = dict(settings)
    for key, value in changes.items():
        if key not in settings:
            continue
        if key == "effects" and isinstance(value, dict):
            result[key] = merged(settings[key], value, EFFECT_CHOICES)
        elif key in LIMITS and isinstance(value, (int, float)) and not isinstance(value, bool) and value == value:
            low, high = LIMITS[key]
            result[key] = min(max(value, low), high)
        elif key in choices and isinstance(value, str) and RENAMED.get(value, value) in choices[key]:
            result[key] = RENAMED.get(value, value)
        elif key == "flip" and isinstance(value, bool):
            result[key] = value
        elif key == "preset" and isinstance(value, str):
            result[key] = value[:NAME_LENGTH]
        elif (key in ("custom", "painted") and isinstance(value, list) and all(is_colour(c) for c in value)
              and (1 <= len(value) <= MAX_CUSTOM if key == "custom" else len(value) == SPOTS)):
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

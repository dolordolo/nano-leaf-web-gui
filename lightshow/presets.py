"""Presets the person makes: an effect with its colours and tuning under one name. Each page has its own."""
from . import settings as store

FILE = store.FOLDER / "presets.json"
KEYS = {"sound": ("mode", "palette", "custom", "sensitivity", "brightness", "smooth", "spread", "drift"),
        "effects": ("mode", "palette", "custom", "brightness", "speed", "spread", "drift", "painted")}
MOST = 30


def cleaned(presets, page="sound"):
    """Only well-formed presets, each with a name of its own and every setting filled in."""
    result, taken = [], set()
    defaults, choices = ((store.DEFAULTS, store.CHOICES) if page == "sound"
                         else (store.DEFAULTS["effects"], store.EFFECT_CHOICES))
    for preset in presets if isinstance(presets, list) else []:
        name = preset.get("name") if isinstance(preset, dict) else None
        name = " ".join(name.split())[:store.NAME_LENGTH].strip() if isinstance(name, str) else ""
        if name and name.casefold() not in taken and len(result) < MOST:
            taken.add(name.casefold())
            chosen = store.merged(defaults, {key: preset[key] for key in KEYS[page] if key in preset}, choices)
            result.append({"name": name, **{key: chosen[key] for key in KEYS[page]}})
    return result


def load():
    saved = store.read(FILE)
    return {"sound": cleaned(saved.get("presets")), "effects": cleaned(saved.get("effects"), "effects")}


def save(presets):
    store.write(FILE, {"presets": presets["sound"], "effects": presets["effects"]})

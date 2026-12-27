"""Presets the person makes: an effect with its colours and tuning under one name."""
from . import settings as store

FILE = store.FOLDER / "presets.json"
KEYS = ("mode", "palette", "custom", "sensitivity", "brightness", "smooth", "spread", "drift")
MOST = 30


def cleaned(presets):
    """Only well-formed presets, each with a name of its own and every setting filled in."""
    result, taken = [], set()
    for preset in presets if isinstance(presets, list) else []:
        name = preset.get("name") if isinstance(preset, dict) else None
        name = " ".join(name.split())[:store.NAME_LENGTH].strip() if isinstance(name, str) else ""
        if name and name.casefold() not in taken and len(result) < MOST:
            taken.add(name.casefold())
            chosen = store.merged(store.DEFAULTS, {key: preset[key] for key in KEYS if key in preset})
            result.append({"name": name, **{key: chosen[key] for key in KEYS}})
    return result


def load():
    return cleaned(store.read(FILE).get("presets"))


def save(presets):
    presets = cleaned(presets)
    store.write(FILE, {"presets": presets})
    return presets

# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Feature switches: interface features that are off in normal Atelier until the person
turns them on in Settings > Behaviour & motion > Try new features.

Standard library only. Choices are kept in `<data>/_preferences/settings.json` (section
"features", see atelier/kept_settings.py), so Reset data does not undo them. Only choices the
person made are stored; everything else follows the feature's default.

To add a switch:

1. Call `register("my-feature", "Title in British English", "One sentence on what changes.")`
   below. Names are lower-case words joined by hyphens. Keep `default=False`: a switch is for
   trying something out, and normal Atelier must behave as before.
2. In the interface, check `window.atelierFeature('my-feature')` (gui/features.js). It returns
   the value loaded at startup, so a change applies when Atelier restarts. In Python, check
   `features.enabled("my-feature", data_root)`.
3. When the feature is finished, delete the switch and its checks together.

Prefer a switch to an experimental build for small interface ideas; keep experimental builds
for changes to projects, exports or native tools (docs/EXPERIMENTAL_BUILDS.md).
"""
import re
from dataclasses import asdict, dataclass

from atelier import kept_settings

SECTION = "features"
_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


@dataclass(frozen=True)
class Feature:
    name: str
    title: str
    description: str
    default: bool = False


FEATURES = {}


def register(name, title, description, default=False):
    if not _NAME.fullmatch(name) or len(name) > 64:
        raise ValueError(f"Feature names are lower-case words joined by hyphens: {name!r}")
    if name in FEATURES:
        raise ValueError(f"Feature already registered: {name}")
    FEATURES[name] = Feature(name, title, description, bool(default))
    return FEATURES[name]


register(
    "report-screenshots-annotate",
    "Draw on screenshots in problem reports",
    "Mark up a screenshot with a pen and arrows before you attach it to a problem report.",
)


def _choices(data_root):
    stored = kept_settings.read(data_root, SECTION)
    return {name: value for name, value in stored.items() if name in FEATURES and isinstance(value, bool)}


def states(data_root, defaults=()):
    """Every switch with its current value. `defaults` names switches on by default here
    (an experimental build can turn its own feature on); the person's choice still wins."""
    choices = _choices(data_root)
    rows = []
    for feature in FEATURES.values():
        default = feature.default or feature.name in defaults
        row = asdict(feature) | {"default": default}
        row["enabled"] = choices.get(feature.name, default)
        rows.append(row)
    return rows


def enabled(name, data_root, defaults=()):
    if name not in FEATURES:
        return False
    return next(row["enabled"] for row in states(data_root, defaults) if row["name"] == name)


def set_enabled(name, value, data_root):
    if name not in FEATURES:
        raise KeyError(name)
    if not isinstance(value, bool):
        raise ValueError("A feature switch is on or off.")
    stored = kept_settings.read(data_root, SECTION)
    stored[name] = value
    kept_settings.write(data_root, SECTION, stored)
    return value

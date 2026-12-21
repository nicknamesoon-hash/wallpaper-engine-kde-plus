"""Per-wallpaper settings: the "properties" a wallpaper author declares in project.json.

The user's values are stored in the plugin's own per-wallpaper config,
$XDG_CONFIG_HOME/wekde/wallpaper/<wallpaper folder>.json, under "user_properties".
Only values that differ from the author's defaults are kept.
"""
from __future__ import annotations

import html
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import we_backend as be

KEY = "user_properties"
# types with an editor; "group"/"text" are only shown, "usershortcut" can't work here
EDITABLE = ("bool", "slider", "color", "combo", "textinput", "scenetexture", "file", "directory")


@dataclass
class Prop:
    name: str
    type: str
    label: str
    default: object = None
    condition: str = ""
    minimum: float = 0.0
    maximum: float = 1.0
    step: float = 0.0
    decimals: int = 0
    options: list[tuple[str, object]] = field(default_factory=list)
    file_type: str = ""


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "wekde/wallpaper"


def config_file(wp: be.Wallpaper) -> Path:
    return config_dir() / f"{wp.path.name}.json"


# ---------------------------------------------------------------- labels
@lru_cache(maxsize=4)
def _engine_locale(lang: str) -> dict:
    """Wallpaper Engine's own translations of the "ui_*" labels."""
    out = {}
    for lib in be.steam_libraries():
        for part in ("core", "ui"):
            f = lib / f"steamapps/common/wallpaper_engine/locale/{part}_{lang}.json"
            try:
                data = json.loads(f.read_text(encoding="utf-8-sig", errors="ignore"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                out.update({k: v for k, v in data.items() if isinstance(v, str)})
    return out


def _clean(text: str) -> str:
    """Labels may hold HTML (links, remote images): keep only the words."""
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", text)
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|h\d|li|center)>", "\n", text)
    text = html.unescape(re.sub(r"(?s)<[^>]*>", "", text))
    text = re.sub(r"[\u200e\u200f\u200b\ufeff]", "", text).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _translator(general: dict):
    loc = general.get("localization")
    loc = loc if isinstance(loc, dict) else {}

    def tr(key) -> str:
        key = str(key if key is not None else "")
        for table in (loc.get("uk-ua"), _engine_locale("uk-ua"), loc.get("en-us"), _engine_locale("en-us")):
            if isinstance(table, dict) and isinstance(table.get(key), str):
                return _clean(table[key])
        m = re.fullmatch(r"ui_(?:editor_properties|browse_properties)_(\w+)", key)
        return m.group(1).replace("_", " ").capitalize() if m else _clean(key)
    return tr


# ---------------------------------------------------------------- reading
def _num(v, default: float) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def load_properties(wp: be.Wallpaper) -> list[Prop]:
    try:
        proj = json.loads((wp.path / "project.json").read_text(encoding="utf-8-sig", errors="ignore"))
    except (OSError, ValueError):
        return []
    general = proj.get("general") if isinstance(proj, dict) else None
    raw = general.get("properties") if isinstance(general, dict) else None
    if not isinstance(raw, dict):
        return []
    tr = _translator(general)
    out = []
    items = [(k, p) for k, p in raw.items() if isinstance(p, dict)]
    items.sort(key=lambda kp: _num(kp[1].get("order"), 0))
    for name, p in items:
        ptype = str(p.get("type") or "text").lower()
        if ptype not in EDITABLE and ptype not in ("group", "text"):
            continue
        prop = Prop(name, ptype, tr(p.get("text")), p.get("value"), str(p.get("condition") or ""))
        if ptype in ("group", "text") and not prop.label:
            continue
        if ptype in EDITABLE and not prop.label:
            prop.label = name
        if ptype == "slider":
            prop.minimum, prop.maximum = _num(p.get("min"), 0.0), _num(p.get("max"), 1.0)
            prop.maximum = max(prop.maximum, prop.minimum)
            prop.step = _num(p.get("step"), 0.0)
            if p.get("fraction"):
                prop.decimals = min(4, max(1, int(_num(p.get("precision"), 2))))
            if isinstance(prop.default, float) and not prop.default.is_integer():
                prop.decimals = max(prop.decimals, 2)
            if prop.step <= 0:
                prop.step = 10 ** -prop.decimals
        elif ptype == "combo":
            for o in p.get("options") or []:
                if isinstance(o, dict):
                    prop.options.append((tr(o.get("label")) or str(o.get("value")), o.get("value")))
        elif ptype in ("file", "directory"):
            prop.file_type = str(p.get("fileType") or "")
        out.append(prop)
    return out


def has_settings(wp: be.Wallpaper) -> bool:
    """True if there is something to change besides the generic scheme colour."""
    return any(p.type in EDITABLE and p.name != "schemecolor" for p in load_properties(wp))


def _read_config(wp: be.Wallpaper) -> dict:
    try:
        cfg = json.loads(config_file(wp).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return cfg if isinstance(cfg, dict) else {}


def read_values(wp: be.Wallpaper) -> dict:
    v = _read_config(wp).get(KEY)
    return v if isinstance(v, dict) else {}


# ---------------------------------------------------------------- writing
def same_value(a, b) -> bool:
    num = (int, float)
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, num) and isinstance(b, num):
        return abs(a - b) < 1e-6
    return (a or "") == (b or "") if a is None or b is None else a == b


def write_values(wp: be.Wallpaper, values: dict) -> None:
    """Store the changed values, keeping the plugin's other per-wallpaper options."""
    cfg = _read_config(wp)
    if values:
        cfg[KEY] = values
    else:
        cfg.pop(KEY, None)
    f = config_file(wp)
    if not cfg:
        f.unlink(missing_ok=True)
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=f.parent, prefix=".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as h:
            json.dump(cfg, h, ensure_ascii=False)
        os.replace(tmp, f)
    except OSError:
        Path(tmp).unlink(missing_ok=True)
        raise


def notify_plugin() -> tuple[bool, str]:
    """Make the running plugin re-read the per-wallpaper config."""
    return be._eval_plasma(f"""
var ds = desktops();
for (var i = 0; i < ds.length; i++) {{
    var d = ds[i];
    if (d.wallpaperPlugin != "{be.PLUGIN_ID}") continue;
    d.currentConfigGroup = ["Wallpaper", "{be.PLUGIN_ID}", "General"];
    var v = d.readConfig("PerOptChanged");
    d.writeConfig("PerOptChanged", !(v === true || v === "true"));
    d.reloadConfig();
}}
""")


# ---------------------------------------------------------------- conditions
class Conditions:
    """Evaluates the authors' visibility conditions, e.g. `mode.value == 2 && fog.value`."""

    def __init__(self):
        from PySide6.QtQml import QJSEngine
        self._engine = QJSEngine()

    def visible(self, props: list[Prop], values: dict) -> dict[str, bool]:
        eng = self._engine
        scope = json.dumps({p.name: {"value": values.get(p.name, p.default)} for p in props})
        fn = eng.evaluate("""(function (scopeJson, conds) {
            const scope = JSON.parse(scopeJson), list = JSON.parse(conds), names = Object.keys(scope)
                .filter(n => /^[A-Za-z_$][\\w$]*$/.test(n));
            const vals = names.map(n => scope[n]);
            return JSON.stringify(list.map(c => {
                // a broken condition must not hide the setting
                try { return !!(new Function(...names, 'return (' + c + '\\n);'))(...vals); }
                catch (e) { return true; }
            }));
        })""")
        conds = [p for p in props if p.condition]
        res = fn.call([scope, json.dumps([p.condition for p in conds])])
        out = {p.name: True for p in props}
        try:
            out.update(zip((p.name for p in conds), json.loads(res.toString())))
        except ValueError:
            pass
        return out

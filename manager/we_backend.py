"""Backend for the Wallpaper Engine manager: scanning, compatibility, applying."""
from __future__ import annotations

import json
import os
import re
import struct
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

APP_ID = "431960"
PLUGIN_ID = "com.github.catsout.wallpaperEngineKde"
APPLETSRC = Path.home() / ".config/plasma-org.kde.plasma.desktop-appletsrc"

# Compatibility levels
COMPAT_GOOD = "good"        # video / web: should work well
COMPAT_PARTIAL = "partial"  # scene without scripts: most effects work
COMPAT_RISKY = "risky"      # scene with scripts / unsupported features
COMPAT_NONE = "none"        # application wallpapers: not supported


@dataclass
class Wallpaper:
    wid: str
    path: Path
    title: str
    type: str
    file: str
    preview: Path | None
    rating: str = ""
    tags: list[str] = field(default_factory=list)
    mtime: float = 0.0
    compat: str = COMPAT_PARTIAL
    compat_notes: list[str] = field(default_factory=list)

    @property
    def source(self) -> str:
        return f"file://{self.path}/{self.file}+{self.type}"

    @property
    def is_mature(self) -> bool:
        return self.rating.lower() in ("mature", "questionable")


# ---------------------------------------------------------------- steam paths
def steam_roots() -> list[Path]:
    roots = []
    for p in ("~/.local/share/Steam", "~/.steam/steam",
              "~/.var/app/com.valvesoftware.Steam/.local/share/Steam"):
        rp = Path(p).expanduser()
        if rp.is_dir() and rp.resolve() not in [r.resolve() for r in roots]:
            roots.append(rp)
    return roots


def steam_libraries() -> list[Path]:
    libs: list[Path] = []
    for root in steam_roots():
        vdf = root / "steamapps/libraryfolders.vdf"
        cands = [root]
        if vdf.is_file():
            cands += [Path(m) for m in re.findall(r'"path"\s+"([^"]+)"',
                                                  vdf.read_text(errors="ignore"))]
        for c in cands:
            if c.is_dir() and c.resolve() not in [l.resolve() for l in libs]:
                libs.append(c)
    return libs


def workshop_dirs(libs: list[Path] | None = None) -> list[Path]:
    libs = steam_libraries() if libs is None else libs
    return [d for d in (l / "steamapps/workshop/content" / APP_ID for l in libs) if d.is_dir()]


def library_for(path: Path) -> Path:
    # .../<lib>/steamapps/workshop/content/431960/<id>
    return path.parents[4]


# ---------------------------------------------------------------- scene.pkg
def read_pkg_entry(pkg: Path, name: str) -> bytes | None:
    """Read one file from a Wallpaper Engine scene.pkg archive."""
    try:
        with open(pkg, "rb") as f:
            (hlen,) = struct.unpack("<I", f.read(4))
            f.read(hlen)  # "PKGV00xx"
            (count,) = struct.unpack("<I", f.read(4))
            entries = []
            for _ in range(count):
                (nlen,) = struct.unpack("<I", f.read(4))
                ename = f.read(nlen).decode("utf-8", "replace")
                off, size = struct.unpack("<II", f.read(8))
                entries.append((ename, off, size))
            base = f.tell()
            for ename, off, size in entries:
                if ename == name:
                    f.seek(base + off)
                    return f.read(size)
    except (OSError, struct.error):
        pass
    return None


def scene_json_text(wp_dir: Path, file: str) -> str | None:
    p = wp_dir / file
    if p.is_file():
        return p.read_text(errors="ignore")
    pkg = wp_dir / "scene.pkg"
    if pkg.is_file():
        data = read_pkg_entry(pkg, file) or read_pkg_entry(pkg, "scene.json")
        if data:
            return data.decode("utf-8", "ignore")
    return None


def analyse_scene(text: str) -> tuple[str, list[str]]:
    notes = []
    risky = False
    if re.search(r'"script"\s*:\s*"', text) or '"scriptproperties"' in text:
        notes.append("містить скрипти (годинник, реакція на звук, інтерактив) — не підтримуються")
        risky = True
    if '"puppet"' in text or ".mdl" in text:
        notes.append("3D-модель / анімація скелета — може відображатися неправильно")
    if "shadow" in text.lower():
        notes.append("тіні не підтримуються")
    if '"audioprocessing"' in text.replace(" ", "") or "audioresponsive" in text.lower():
        notes.append("реакція на звук може не працювати")
    if not notes:
        notes.append("сцена без скриптів — більшість ефектів має працювати")
    return (COMPAT_RISKY if risky else COMPAT_PARTIAL), notes


# ---------------------------------------------------------------- scanning
def load_wallpaper(d: Path) -> Wallpaper | None:
    pj = d / "project.json"
    if not pj.is_file():
        return None
    try:
        proj = json.loads(pj.read_text(encoding="utf-8-sig", errors="ignore"))
    except (json.JSONDecodeError, OSError):
        return None
    wtype = str(proj.get("type", "")).lower()
    file = str(proj.get("file", ""))
    if not wtype or not file:
        return None
    prev = proj.get("preview")
    preview = d / prev if prev and (d / prev).is_file() else None
    if preview is None:
        for n in ("preview.gif", "preview.jpg", "preview.png"):
            if (d / n).is_file():
                preview = d / n
                break
    wp = Wallpaper(
        wid=str(proj.get("workshopid") or d.name),
        path=d,
        title=str(proj.get("title") or d.name).strip(),
        type=wtype,
        file=file,
        preview=preview,
        rating=str(proj.get("contentrating", "")),
        tags=[str(t) for t in proj.get("tags", []) if t],
        mtime=pj.stat().st_mtime,
    )
    if wtype == "video":
        wp.compat, wp.compat_notes = COMPAT_GOOD, ["відео — працює найкраще"]
    elif wtype == "web":
        wp.compat, wp.compat_notes = COMPAT_GOOD, ["веб-шпалери — зазвичай працюють"]
    elif wtype == "scene":
        text = scene_json_text(d, file)
        if text is None:
            wp.compat, wp.compat_notes = COMPAT_PARTIAL, ["не вдалося прочитати сцену"]
        else:
            wp.compat, wp.compat_notes = analyse_scene(text)
    else:
        wp.compat, wp.compat_notes = COMPAT_NONE, [f"тип «{wtype}» не підтримується"]
    return wp


def scan(dirs: list[Path] | None = None) -> list[Wallpaper]:
    out = []
    for wd in (workshop_dirs() if dirs is None else dirs):
        for d in sorted(wd.iterdir()):
            if d.is_dir():
                wp = load_wallpaper(d)
                if wp:
                    out.append(wp)
    return out


# ---------------------------------------------------------------- plasma
def _js_str(s: str) -> str:
    return json.dumps(s)


def _eval_plasma(script: str) -> tuple[bool, str]:
    for exe in ("qdbus6", "qdbus"):
        try:
            r = subprocess.run([exe, "org.kde.plasmashell", "/PlasmaShell",
                                "org.kde.PlasmaShell.evaluateScript", script],
                               capture_output=True, text=True, timeout=20)
        except FileNotFoundError:
            continue
        except subprocess.TimeoutExpired:
            return False, "Plasma не відповідає"
        if r.returncode == 0:
            return True, r.stdout.strip()
        return False, (r.stderr or r.stdout).strip()
    return False, "не знайдено qdbus6"


def apply_wallpaper(wp: Wallpaper) -> tuple[bool, str]:
    lib = library_for(wp.path)
    script = f"""
var ds = desktops();
for (var i = 0; i < ds.length; i++) {{
    var d = ds[i];
    d.wallpaperPlugin = "{PLUGIN_ID}";
    d.currentConfigGroup = ["Wallpaper", "{PLUGIN_ID}", "General"];
    d.writeConfig("SteamLibraryPath", {_js_str("file://" + str(lib))});
    d.writeConfig("WallpaperWorkShopId", {_js_str(wp.wid)});
    d.writeConfig("WallpaperSource", {_js_str(wp.source)});
    d.reloadConfig();
}}
"""
    return _eval_plasma(script)


def apply_static_image(image: Path) -> tuple[bool, str]:
    script = f"""
var ds = desktops();
for (var i = 0; i < ds.length; i++) {{
    var d = ds[i];
    d.wallpaperPlugin = "org.kde.image";
    d.currentConfigGroup = ["Wallpaper", "org.kde.image", "General"];
    d.writeConfig("Image", {_js_str("file://" + str(image))});
    d.reloadConfig();
}}
"""
    return _eval_plasma(script)


def current_wallpaper_id() -> str | None:
    """Workshop id the desktop currently uses (if the plugin is active)."""
    try:
        text = APPLETSRC.read_text(errors="ignore")
    except OSError:
        return None
    groups = re.split(r"^\[", text, flags=re.M)
    active_cont = set()
    for g in groups:
        m = re.match(r"Containments\]\[(\d+)\]\n", g)
        if m and re.search(rf"^wallpaperplugin={re.escape(PLUGIN_ID)}$", g, re.M):
            active_cont.add(m.group(1))
    for g in groups:
        m = re.match(rf"Containments\]\[(\d+)\]\[Wallpaper\]\[{re.escape(PLUGIN_ID)}\]\[General\]", g)
        if m and m.group(1) in active_cont:
            w = re.search(r"^WallpaperWorkShopId=(.+)$", g, re.M)
            if w:
                return w.group(1).strip()
    return None


# ---------------------------------------------------------------- steam
WORKSHOP_ID_RE = re.compile(r"(?:[?&]id=|^)(\d{6,12})(?:\D|$)")


def parse_workshop_id(text: str) -> str | None:
    m = WORKSHOP_ID_RE.search(text.strip())
    return m.group(1) if m else None


def _open_url(url: str) -> bool:
    try:
        subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except FileNotFoundError:
        return False


def open_item_in_steam(wid: str) -> bool:
    return _open_url(f"steam://url/CommunityFilePage/{wid}")


def open_workshop_in_steam() -> bool:
    return _open_url(f"steam://url/SteamWorkshopPage/{APP_ID}")


def open_workshop_in_browser() -> bool:
    return _open_url(f"https://steamcommunity.com/app/{APP_ID}/workshop/")


def open_folder(p: Path) -> bool:
    return _open_url(f"file://{p}")


# ---------------------------------------------------------------- licence check
@dataclass
class SteamLicense:
    installed: bool = False          # appmanifest present and fully installed
    library: Path | None = None
    assets_ok: bool = False          # assets folder needed for scenes
    owner_matches: bool | None = None  # licence belongs to an account logged in on this PC
    persona: str | None = None
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.installed and self.assets_ok


def _vdf_value(text: str, key: str) -> str | None:
    m = re.search(rf'"{re.escape(key)}"\s+"([^"]*)"', text)
    return m.group(1) if m else None


def check_license() -> SteamLicense:
    """Steam installs only apps the account owns, so an installed copy proves the purchase."""
    lic = SteamLicense()
    for lib in steam_libraries():
        mf = lib / "steamapps" / f"appmanifest_{APP_ID}.acf"
        if not mf.is_file():
            continue
        text = mf.read_text(errors="ignore")
        lic.library = lib
        flags = int(_vdf_value(text, "StateFlags") or 0)
        lic.installed = bool(flags & 4)
        lic.assets_ok = (lib / "steamapps/common/wallpaper_engine/assets").is_dir()
        owner = _vdf_value(text, "LastOwner")
        if owner:
            for root in steam_roots():
                lu = root / "config/loginusers.vdf"
                if lu.is_file():
                    lt = lu.read_text(errors="ignore")
                    m = re.search(rf'"{owner}"\s*\{{(.*?)\}}', lt, re.S)
                    lic.owner_matches = bool(m)
                    if m:
                        lic.persona = _vdf_value(m.group(1), "PersonaName")
                    break
        if not lic.installed:
            lic.detail = "Wallpaper Engine ще встановлюється або оновлюється в Steam"
        elif not lic.assets_ok:
            lic.detail = "немає теки assets — сцени не працюватимуть; перевірте цілісність файлів у Steam"
        break
    if lic.library is None:
        lic.detail = "Wallpaper Engine не встановлено в Steam"
    return lic


def open_install_in_steam() -> bool:
    return _open_url(f"steam://install/{APP_ID}")


def open_store_page() -> bool:
    return _open_url(f"steam://store/{APP_ID}")


# ---------------------------------------------------------------- plugin settings
# key: (kind, default)
PLUGIN_SETTINGS = {
    "Fps": ("int", 15),
    "Speed": ("float", 1.0),
    "DisplayMode": ("int", 1),          # 0 fit, 1 crop/fill (WE default), 2 stretch
    "Rotation": ("int", 0),
    "VideoBackend": ("int", 0),         # 0 QtMultimedia, 1 mpv
    "MouseInput": ("bool", True),
    "MuteAudio": ("bool", False),
    "Volume": ("int", 100),
    "PauseMode": ("int", 0),            # 0 never,1 any,2 max,3 focus,4 focus|max,5 fullscreen
    "PauseFilterByScreen": ("bool", True),
    "PauseOnBatPower": ("bool", False),
    "PauseOnLock": ("bool", True),
    "ExperimentalScripts": ("bool", False),
    "PauseBatPercent": ("int", 0),
    "ResumeTime": ("int", 300),
    "RandomizeWallpaper": ("bool", False),
    "SwitchTimer": ("int", 120),
    "NoRandomWhilePaused": ("bool", False),
    "BackgroundColor": ("str", "black"),
}


def _conv(kind, raw, default):
    if raw in (None, ""):
        return default
    try:
        if kind == "int":
            return int(float(raw))
        if kind == "float":
            return float(raw)
        if kind == "bool":
            return str(raw).lower() in ("true", "1")
    except ValueError:
        return default
    return str(raw)


def read_plugin_settings() -> dict:
    keys = json.dumps(list(PLUGIN_SETTINGS))
    script = f"""
var d = desktops()[0];
d.currentConfigGroup = ["Wallpaper", "{PLUGIN_ID}", "General"];
var o = {{}};
{keys}.forEach(function (k) {{ o[k] = d.readConfig(k); }});
print(JSON.stringify(o));
"""
    ok, out = _eval_plasma(script)
    raw = {}
    if ok:
        try:
            raw = json.loads(out.strip().splitlines()[-1])
        except (json.JSONDecodeError, IndexError):
            raw = {}
    return {k: _conv(kind, raw.get(k), dflt) for k, (kind, dflt) in PLUGIN_SETTINGS.items()}


def write_plugin_settings(values: dict) -> tuple[bool, str]:
    lines = []
    for k, v in values.items():
        if k not in PLUGIN_SETTINGS:
            continue
        kind = PLUGIN_SETTINGS[k][0]
        js = ("true" if v else "false") if kind == "bool" else json.dumps(v)
        lines.append(f'    d.writeConfig("{k}", {js});')
    body = "\n".join(lines)
    script = f"""
var ds = desktops();
for (var i = 0; i < ds.length; i++) {{
    var d = ds[i];
    d.currentConfigGroup = ["Wallpaper", "{PLUGIN_ID}", "General"];
{body}
    d.reloadConfig();
}}
"""
    return _eval_plasma(script)


# ---------------------------------------------------------------- GPU selection
GPU_AUTO = "auto"
GPU_NVIDIA = "nvidia"
GPU_DROPIN = Path.home() / ".config/systemd/user/plasma-plasmashell.service.d/we-manager-gpu.conf"
NVIDIA_ENV = {
    "__NV_PRIME_RENDER_OFFLOAD": "1",
    "__VK_LAYER_NV_optimus": "NVIDIA_only",
    "__GLX_VENDOR_LIBRARY_NAME": "nvidia",
    "__EGL_VENDOR_LIBRARY_FILENAMES": "/usr/share/glvnd/egl_vendor.d/10_nvidia.json",
}


def _pci_name(slot: str) -> str:
    try:
        r = subprocess.run(["lspci", "-s", slot, "-mm"], capture_output=True, text=True, timeout=5)
        parts = re.findall(r'"([^"]*)"', r.stdout)
        if len(parts) >= 3:
            return parts[2]
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return slot


def list_gpus() -> list[tuple[str, str]]:
    """[(mode, human name)] available for the desktop."""
    out = [(GPU_AUTO, "Інтегрована (автоматично, економить батарею)")]
    nv = Path("/sys/bus/pci/drivers/nvidia")
    if nv.is_dir():
        slots = [p.name for p in nv.iterdir() if re.match(r"[0-9a-f]{4}:", p.name)]
        if slots:
            out.append((GPU_NVIDIA, f"NVIDIA {_pci_name(slots[0])} (дискретна)"))
    return out


def current_gpu_mode() -> str:
    return GPU_NVIDIA if GPU_DROPIN.is_file() else GPU_AUTO


def current_render_device() -> str | None:
    """Vulkan device the scene renderer reported since plasmashell last started."""
    try:
        ts = subprocess.run(["systemctl", "--user", "show", "plasma-plasmashell",
                             "-p", "ActiveEnterTimestamp", "--value"],
                            capture_output=True, text=True, timeout=5).stdout.strip()
        args = ["journalctl", "--user", "-u", "plasma-plasmashell", "-o", "cat", "--no-pager"]
        if ts:
            args += ["--since", ts]
        r = subprocess.run(args, capture_output=True, text=True, timeout=10)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    found = re.findall(r"vulkan device: (.+)", r.stdout)
    return found[-1].strip() if found else None


def _systemctl(*args) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=60)


def _plasma_healthy(wait_s: float = 15.0) -> bool:
    import time
    deadline = time.monotonic() + wait_s
    start_pid = None
    while time.monotonic() < deadline:
        r = subprocess.run(["systemctl", "--user", "show", "plasma-plasmashell",
                            "-p", "ActiveState", "-p", "MainPID", "-p", "NRestarts"],
                           capture_output=True, text=True)
        props = dict(l.split("=", 1) for l in r.stdout.strip().splitlines() if "=" in l)
        if props.get("ActiveState") == "failed":
            return False
        pid = props.get("MainPID")
        if start_pid is None:
            start_pid = pid
        elif pid != start_pid:  # crashed and was restarted
            return False
        time.sleep(1)
    return _systemctl("is-active", "plasma-plasmashell").stdout.strip() == "active"


def set_gpu_mode(mode: str) -> tuple[bool, str]:
    """Write (or remove) the plasmashell drop-in and restart Plasma; roll back on failure."""
    previous = GPU_DROPIN.read_text() if GPU_DROPIN.is_file() else None
    if mode == GPU_NVIDIA:
        GPU_DROPIN.parent.mkdir(parents=True, exist_ok=True)
        GPU_DROPIN.write_text(
            "# Created by Wallpaper Engine Manager: render Plasma on the NVIDIA GPU\n[Service]\n"
            + "".join(f"Environment={k}={v}\n" for k, v in NVIDIA_ENV.items()))
    elif GPU_DROPIN.is_file():
        GPU_DROPIN.unlink()
    _systemctl("daemon-reload")
    _systemctl("reset-failed", "plasma-plasmashell")
    _systemctl("restart", "plasma-plasmashell")
    if _plasma_healthy():
        return True, "Plasma перезапущено"
    # roll back
    if previous is None:
        GPU_DROPIN.unlink(missing_ok=True)
    else:
        GPU_DROPIN.write_text(previous)
    _systemctl("daemon-reload")
    _systemctl("reset-failed", "plasma-plasmashell")
    _systemctl("restart", "plasma-plasmashell")
    return False, "Plasma не запустилася з цією відеокартою — попередній вибір відновлено"

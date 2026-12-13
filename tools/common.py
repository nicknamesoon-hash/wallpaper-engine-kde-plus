"""Shared helpers for the developer tools: locate Steam data and the viewer."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "manager"))
import we_backend as backend  # noqa: E402

# Render on the discrete NVIDIA GPU (PRIME offload). Override with WE_TOOLS_NO_PRIME=1.
PRIME_ENV = {
    "__NV_PRIME_RENDER_OFFLOAD": "1",
    "__VK_LAYER_NV_optimus": "NVIDIA_only",
    "__GLX_VENDOR_LIBRARY_NAME": "nvidia",
    "__EGL_VENDOR_LIBRARY_FILENAMES": "/usr/share/glvnd/egl_vendor.d/10_nvidia.json",
}


def env(**extra) -> dict:
    e = dict(os.environ)
    if not os.environ.get("WE_TOOLS_NO_PRIME"):
        e.update(PRIME_ENV)
    e.update(extra)
    return e


def assets_dir() -> Path:
    for lib in backend.steam_libraries():
        a = lib / "steamapps/common/wallpaper_engine/assets"
        if a.is_dir():
            return a
    sys.exit("Wallpaper Engine assets folder not found in any Steam library")


def viewer(arg: str | None) -> str:
    v = arg or os.environ.get("WE_VIEWER") or str(ROOT / "build-viewer/sceneviewer-qml")
    if not os.access(v, os.X_OK):
        sys.exit(f"viewer not found: {v} (run tools/build-viewer.sh or set WE_VIEWER)")
    return v


def scenes():
    return [w for w in backend.scan() if w.type == "scene"]

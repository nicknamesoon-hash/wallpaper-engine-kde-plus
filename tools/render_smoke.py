#!/usr/bin/env python3
"""Render every installed scene for ~25 s and report crashes, device loss or hangs.

usage: render_smoke.py LOG_DIR [VIEWER]
A healthy run is killed by the timeout (exit 124) after logging "render graph compiled".
"""
import subprocess
import sys

import common

out, sv = sys.argv[1], common.viewer(sys.argv[2] if len(sys.argv) > 2 else None)
assets = common.assets_dir()
n, bad = 0, []
for w in common.scenes():
    log = f"{out}/smoke_{w.wid}.log"
    with open(log, "w") as f:
        p = subprocess.run(["timeout", "-s", "INT", "-k", "5", "25", sv, str(assets), str(w.path / "scene.json"), "--fps", "15"],
                           stdout=f, stderr=subprocess.STDOUT, env=common.env())
    t = open(log, errors="ignore").read()
    compiled = "render graph compiled" in t
    flags = [k for k in ("DEVICE_LOST", "terminate called", "Segmentation") if k in t]
    if p.returncode != 124 or flags or not compiled:
        bad.append((w.wid, p.returncode, compiled, flags))
    n += 1
print("scenes", n, "problems", bad)

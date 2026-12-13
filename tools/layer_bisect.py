#!/usr/bin/env python3
"""Find the scene object that turns a scene black, by drawing growing prefixes of its objects.

usage: layer_bisect.py WORKSHOP_ID SHOT_PNG [VIEWER]   (needs PySide6)
"""
import json
import os
import subprocess
import sys

from PySide6.QtGui import QImage

import common

wid, shot = sys.argv[1], sys.argv[2]
sv = common.viewer(sys.argv[3] if len(sys.argv) > 3 else None)
assets = common.assets_dir()
d = next(w.path for w in common.scenes() if w.wid == wid)
j = json.loads(common.backend.scene_json_text(d, "scene.json"))
ids = [str(o["id"]) for o in j["objects"] if "id" in o]


def lit(only):
    e = common.env(WE_DEBUG_ONLY=",".join(only) if only else "-1", WE_SHOT=shot, WE_SHOT_MS="9000")
    if os.path.exists(shot):
        os.remove(shot)
    subprocess.run(["timeout", "35", sv, str(assets), str(d / "scene.json"), "--fps", "30"],
                   env=e, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    im = QImage(shot)
    return sum((im.pixel(x, y) & 0xFFFFFF) != 0 for x in range(0, 1280, 32) for y in range(0, 720, 24))


base = None
for k in range(1, len(ids) + 1, max(1, len(ids) // 8)):
    n = lit(ids[:k])
    print("first", k, "->", n, flush=True)
    if n > 50:
        base = k
        break
if base is None:
    sys.exit("nothing renders even partially")
lo, hi = base, len(ids)
if lit(ids[:hi]) > 50:
    sys.exit("full scene renders")
while hi - lo > 1:
    mid = (lo + hi) // 2
    n = lit(ids[:mid])
    print("prefix", mid, "->", n, flush=True)
    lo, hi = (mid, hi) if n > 50 else (lo, mid)
c = ids[hi - 1]
print("CULPRIT", c)
for o in j["objects"]:
    if str(o.get("id")) == c:
        print(json.dumps({k: v if not isinstance(v, (dict, list)) else str(v)[:200] for k, v in o.items()}, ensure_ascii=False)[:1800])

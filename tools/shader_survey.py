#!/usr/bin/env python3
"""Parse every installed scene (no rendering) and summarise shader compile failures.

usage: shader_survey.py LOG_DIR [VIEWER]
"""
import collections
import re
import subprocess
import sys

import common

out, sv = sys.argv[1], common.viewer(sys.argv[2] if len(sys.argv) > 2 else None)
assets = common.assets_dir()
errs = collections.Counter()
fail = rep = scenes_fail = 0
bad = []
for w in common.scenes():
    log = f"{out}/survey_{w.wid}.log"
    with open(log, "w") as f:
        p = subprocess.run(["timeout", "-k", "5", "90", sv, str(assets), str(w.path / "scene.json"), "--fps", "15"],
                           stdout=f, stderr=subprocess.STDOUT, env=common.env(WE_EXIT_AFTER_PARSE="1"))
    t = open(log, errors="ignore").read()
    nf = t.count("--- shader compile failed ---")
    fail += nf
    rep += len(re.findall(r"shader repaired after", t))
    scenes_fail += nf > 0
    for m in re.findall(r"ERROR: 0:\d+: ('[^']*' : [^\n]{0,90})", t):
        errs[re.sub(r"\d+", "N", m)] += 1
    if p.returncode != 0 or "WE_EXIT_AFTER_PARSE" not in t:
        bad.append((w.wid, p.returncode))
print("remaining failures", fail, "in scenes", scenes_fail, "| repaired", rep, "| abnormal runs", bad)
for k, v in errs.most_common(25):
    print(v, k)

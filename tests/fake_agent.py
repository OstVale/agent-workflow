#!/usr/bin/env python3
import json
import os
import subprocess
import sys
import time
from pathlib import Path

args = sys.argv[1:]
tree = Path(args[args.index("-C") + 1])
report = Path(args[args.index("-o") + 1])
print(json.dumps({"args": args, "prompt": sys.stdin.read()}))
print("fake log", file=sys.stderr)
action = os.environ.get("ACTION")
if action == "sleep":
    start = time.monotonic()
    report.write_text("running")
    time.sleep(0.5)
    report.write_text(json.dumps([start, time.monotonic()]))
elif action != "silent":
    report.write_text("Review complete")

if action == "edit" or args[args.index("--sandbox") + 1] == "workspace-write":
    if action != "empty":
        (tree / "change").write_text("new")
    if action != "missing":
        (tree / "COMMIT_MSG.txt").write_text("Add change\n")
if action == "stage":
    subprocess.run(["git", "-C", tree, "add", "COMMIT_MSG.txt"], check=True)
if action == "switch":
    subprocess.run(["git", "-C", tree, "switch", "--detach", "HEAD^"], check=True)
if action == "fail":
    sys.exit(7)

#!/usr/bin/env python3
import json
import os
import signal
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
if action in ("hold", "ignore-term"):
    if action == "ignore-term":
        signal.signal(signal.SIGTERM, lambda *_: (report.parent / "term").touch())
    (report.parent / "ready").write_text(str(os.getpid()))
    deadline = time.monotonic() + 8
    while not (report.parent / "release").exists():
        if time.monotonic() > deadline:
            sys.exit(2)
        time.sleep(0.01)
if action != "silent":
    report.write_text("Review complete")

if action == "edit" or args[args.index("--sandbox") + 1] == "workspace-write":
    if action != "empty":
        (tree / "change").write_text("new")
    if action != "missing":
        (tree / "COMMIT_MSG.txt").write_text("Add change\n")


def git(*args):
    subprocess.run(["git", "-C", tree, *args], check=True)


if action == "stage":
    git("add", "COMMIT_MSG.txt")
if action == "switch":
    git("switch", "--detach", "HEAD^")
if action == "branch":
    git("switch", "-c", "other")
if action in ("commit", "commit-fail"):
    git("commit", "--allow-empty", "-m", "Agent commit")
if action == "unignore":
    (tree / ".gitignore").unlink()
if action == "force":
    git("add", "-f", "private\nfile")
if action in ("fail", "commit-fail"):
    sys.exit(7)

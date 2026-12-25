#!/bin/bash
set -eu

fail() { echo "$*" >&2; exit 1; }
[ "$#" -eq 4 ] || fail "Usage: run-agent.sh <name> <worktree> <task.md> <write|review>"
name=$1
task=$3
mode=$4
valid_name() {
    local LC_ALL=C
    case "$name" in ''|[.-]*|*[!A-Za-z0-9._-]*) fail "Invalid name" ;; esac
}
valid_name
case "$mode" in
    write) sandbox=workspace-write
           instruction="Make the changes. Leave the commit message in COMMIT_MSG.txt. Do not commit." ;;
    review) sandbox=read-only
            instruction="Review HEAD against the task. Change no files. Return the full MUST, SHOULD and OK report." ;;
    *) fail "Invalid mode" ;;
esac
[ -f "$task" ] && [ -r "$task" ] || fail "Cannot read task"
[ -d "$2" ] || fail "Expected a worktree directory"
tree=$(git -C "$2" rev-parse --show-toplevel) || fail "Expected a git worktree"
repo=$(cd "$(dirname "$0")/.." && pwd -P)
logs=${LOG_DIR:-$repo/logs}
limit=${MAX_PARALLEL:-12}
[[ "$limit" =~ ^[1-9][0-9]*$ ]] || fail "Invalid MAX_PARALLEL"

in_tree() { git -C "$tree" "$@"; }
status() { in_tree status --porcelain=v1 --untracked-files=all; }
if [ "$mode" = write ]; then
    git_dir=$(in_tree rev-parse --absolute-git-dir)
    common=$(in_tree rev-parse --path-format=absolute --git-common-dir)
    [ ! "$git_dir" -ef "$common" ] || fail "Refusing to write in the primary checkout"
fi
rules=$(cat "$repo/RULES.md")
body=$(cat < "$task")
mkdir -p "$logs/slots"
logs=$(cd "$logs" && pwd -P)
base=$logs/$name
report=$base.last.md

# Serialize PID checks and mkdir so two waiters cannot reclaim the same slot.
# The kernel drops the lock even if a runner dies during setup.
slot() {
    python3 - "$logs" "$limit" "$$" "$1" <<'PY'
import fcntl
import os
import sys
from pathlib import Path

root, limit, pid, action = sys.argv[1:]
with open(Path(root) / ".slots.lock", "a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    for number in range(1, int(limit) + 1):
        directory = Path(root) / "slots" / str(number)
        owner = directory / "pid"
        if directory.exists():
            current = owner.read_text().strip() if owner.exists() else ""
            if action == "release":
                if current != pid:
                    continue
            elif current:
                try:
                    os.kill(int(current), 0)
                except ProcessLookupError:
                    pass
                except PermissionError:
                    continue
                else:
                    continue
            owner.unlink(missing_ok=True)
            directory.rmdir()
        if action == "take":
            directory.mkdir()
            owner.write_text(pid + "\n")
            break
    else:
        if action == "take":
            print("busy")
PY
}

log() {
    printf '%s %s %s %s %ss\n' "$(date -u +%FT%TZ)" "$name" "$mode" "$1" "$SECONDS" >> "$logs/runs.log"
}
child=
started=
finish() {
    result=$?
    trap '' HUP INT TERM
    if [ -n "$child" ]; then
        kill "$child" 2>/dev/null || true
        wait "$child" || true
    fi
    slot release
    if [ -n "$started" ]; then log "finish=$result"; fi
}
trap finish EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
while true; do
    state=$(slot take)
    [ "$state" = busy ] || break
    sleep "${SLOT_WAIT_S:-5}"
done

before=$(status)
message=$tree/COMMIT_MSG.txt
if [ "$mode" = write ]; then
    [ -z "$before" ] || fail "Refusing to write in a dirty worktree"
    [ ! -e "$message" ] && [ ! -L "$message" ] || fail "Commit message already exists"
else
    head=$(in_tree rev-parse HEAD)
fi
SECONDS=0
log start
started=yes
: > "$report"
args=(exec --json -C "$tree" --sandbox "$sandbox" -c "model_reasoning_effort=${AGENT_EFFORT:-medium}")
if [ -n "${AGENT_MODEL:-}" ]; then args+=(-m "$AGENT_MODEL"); fi
"${AGENT_BIN:-codex}" "${args[@]}" -o "$report" - <<< "$rules

$body

$instruction" > "$base.jsonl" 2> "$base.err" &
child=$!
code=0
wait "$child" || code=$?
child=

if [ "$mode" = review ]; then
    echo "$report"
    after=$(status)
    new_head=$(in_tree rev-parse HEAD)
    [ "$head" = "$new_head" ] && [ "$before" = "$after" ] || fail "Review changed HEAD or git status!"
    [ "$code" = 0 ] || fail "Review agent failed ($code)"
    grep -q '[^[:space:]]' "$report" || fail "Missing or empty review report"
else
    [ "$code" = 0 ] || fail "Agent failed ($code). Changes left for manual review."
    [ -f "$message" ] && [ ! -L "$message" ] && grep -q '[^[:space:]]' "$message" ||
        fail "Missing or empty COMMIT_MSG.txt. Changes left for manual review."
    commit_text=$(cat "$message")
    rm "$message"
    in_tree add -A
    if in_tree diff --cached --quiet; then fail "No changes to commit"; fi
    in_tree commit -m "$commit_text"
fi

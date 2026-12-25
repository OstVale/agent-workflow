#!/bin/bash
set -eu
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR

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
branch() { in_tree symbolic-ref -q HEAD || [ "$?" = 1 ]; }
check_operation() {
    local marker
    for marker in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD; do
        [ ! -e "$git_dir/$marker" ] || fail "Git operation in progress: $marker"
    done
}
git_dir=$(in_tree rev-parse --absolute-git-dir)
[ -d "$git_dir" ] || fail "Cannot resolve git directory"
if [ "$mode" = write ]; then
    common=$(in_tree rev-parse --git-common-dir) || fail "Cannot resolve common git directory"
    case "$common" in
        '') fail "Cannot resolve common git directory" ;;
        /*) ;;
        *) common=$tree/$common ;;
    esac
    [ -d "$common" ] || fail "Cannot resolve common git directory"
    [ ! "$git_dir" -ef "$common" ] || fail "Refusing to write in the primary checkout"
fi
rules=$(cat "$repo/RULES.md")
body=$(cat < "$task")
mkdir -p "$logs/slots"
logs=$(cd "$logs" && pwd -P)
base=$logs/$name
report=$base.last.md

# Bash and the agent keep the same open file descriptions after Python exits.
lock() {
    python3 - "$1" <<'PY'
import fcntl
import sys

try:
    fcntl.flock(int(sys.argv[1]), fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit(75)
PY
}

exec 7>>"$logs/slots/name-$name"
lock 7 || fail "Run name busy or unavailable"
exec 8>>"$git_dir/run-agent.lock"
lock 8 || fail "Worktree busy or unavailable"

log() {
    printf '%s %s %s %s %ss\n' "$(date -u +%FT%TZ)" "$name" "$mode" "$1" "$SECONDS" >> "$logs/runs.log"
}
child=
started=
ignored=
finish() {
    result=$?
    trap '' HUP INT TERM
    if [ -n "$child" ]; then
        kill "$child" 2>/dev/null || true
        for ((remaining=20; remaining>0; remaining--)); do
            kill -0 "$child" 2>/dev/null || break
            sleep 0.05
        done
        if [ "$remaining" = 0 ]; then kill -KILL "$child" 2>/dev/null || true; fi
        wait "$child" 2>/dev/null || true
    fi
    if [ -n "$ignored" ]; then rm -f "$ignored"; fi
    if [ -n "$started" ]; then log "finish=$result"; fi
}
trap finish EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
while true; do
    for ((i=1; i<=limit; i++)); do
        exec 9>>"$logs/slots/slot-$i"
        lock 9 && break 2
        [ "$?" = 75 ] || fail "Cannot lock slot"
    done
    sleep "${SLOT_WAIT_S:-5}"
done

before=$(status)
[ -z "$before" ] || fail "Refusing to $mode in a dirty worktree"
head=$(in_tree rev-parse --verify HEAD)
ref=$(branch)
message=$tree/COMMIT_MSG.txt
if [ "$mode" = write ]; then
    check_operation
    [ -n "$ref" ] || fail "Refusing to write with detached HEAD"
    [ ! -e "$message" ] && [ ! -L "$message" ] || fail "Commit message already exists"
    ignored=$(mktemp "$logs/slots/ignored.XXXXXXXX")
    in_tree ls-files --others --ignored --exclude-standard -z > "$ignored"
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

if [ "$mode" = review ]; then echo "$report"; fi
if [ "$code" != 0 ]; then echo "Agent failed ($code)" >&2; fi
new_head=$(in_tree rev-parse --verify HEAD) && new_ref=$(branch) &&
    [ "$head" = "$new_head" ] && [ "$ref" = "$new_ref" ] ||
    fail "Agent changed HEAD or branch, or verification failed. Check manually."

if [ "$mode" = review ]; then
    after=$(status)
    [ "$before" = "$after" ] || fail "Review changed git status!"
    [ "$code" = 0 ] || exit 1
    grep -q '[^[:space:]]' "$report" || fail "Missing or empty review report"
else
    in_tree reset -q HEAD -- COMMIT_MSG.txt
    [ "$code" = 0 ] || fail "Changes left for manual review."
    [ -f "$message" ] && [ ! -L "$message" ] && grep -q '[^[:space:]]' "$message" ||
        fail "Missing or empty COMMIT_MSG.txt. Changes left for manual review."
    in_tree add -A -- . ':!COMMIT_MSG.txt'
    if [ -s "$ignored" ]; then
        python3 - "$tree" "$ignored" <<'PY'
import subprocess
import sys

staged = subprocess.check_output(["git", "-C", sys.argv[1], "diff", "--cached",
                                  "--no-renames", "--name-only", "-z"])
with open(sys.argv[2], "rb") as paths:
    if set(paths.read().split(b"\0")[:-1]).intersection(staged.split(b"\0")):
        sys.exit("Refusing to commit previously ignored files")
PY
    fi
    if in_tree diff --cached --quiet; then fail "No changes to commit"; fi
    check_operation
    in_tree commit -F "$message"
    rm "$message"
fi

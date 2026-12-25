"""Remind the agent to save project state before compaction."""

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

TAIL = 400 * 1024
TOKENS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def context_size(path):
    with open(path, "rb") as stream:
        size = stream.seek(0, os.SEEK_END)
        stream.seek(max(0, size - TAIL))
        lines = stream.read(TAIL).splitlines()

    for line in reversed(lines):
        try:
            entry = json.loads(line)
            if entry.get("subtype") == "compact_boundary":
                return 0
            if entry.get("type") == "assistant":
                usage = entry["message"]["usage"]
                if not any(key in usage for key in TOKENS):
                    continue
                return sum(int(usage.get(key, 0)) for key in TOKENS)
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            continue
    return None


def reminder(data):
    event = data["hook_event_name"]
    key = hashlib.sha256(data["session_id"].encode()).hexdigest()
    state = Path(tempfile.gettempdir()) / ("context-guard-" + key)

    if event == "SessionStart":
        state.unlink(missing_ok=True)
        if data.get("source") == "compact":
            return ("Read your project state files again before the next step. "
                    "If the summary and the files disagree, trust the files.")
        return
    if event not in ("UserPromptSubmit", "PostToolUse"):
        return

    count = context_size(data["transcript_path"])
    if count is None:
        return
    warn = int(os.getenv("CONTEXT_GUARD_WARN", "320000"))
    step = int(os.getenv("CONTEXT_GUARD_STEP", "50000"))
    try:
        last = int(state.read_text())
    except (FileNotFoundError, ValueError):
        last = None
    if last is not None and count < last:
        state.unlink(missing_ok=True)
        last = None
    if count < warn:
        return
    if event == "PostToolUse":
        if last is not None and count < last + step:
            return
        # Publish a complete counter even if another hook reads it at once.
        with tempfile.NamedTemporaryFile(mode="w", delete=False) as counter:
            counter.write(str(count))
        os.replace(counter.name, state)

    return (f"Context is {count // 1000} k tokens. Compaction may be close. "
            "Write the current step, decisions, open questions and what you "
            "are waiting for to project files.")


if __name__ == "__main__":
    try:
        payload = json.load(sys.stdin)
        message = reminder(payload)
        if message:
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": payload["hook_event_name"],
                "additionalContext": message,
            }}))
    except Exception:
        # A reminder must never interrupt the session.
        pass

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "hooks/context_guard.py"


class ContextGuardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "chat.jsonl"
        self.env = dict(os.environ, TMPDIR=temp.name)
        for key in ("CONTEXT_GUARD_WARN", "CONTEXT_GUARD_STEP"):
            self.env.pop(key, None)

    def call(self, raw):
        result = subprocess.run([sys.executable, HOOK], input=raw, text=True,
                                env=self.env, capture_output=True, timeout=5, check=True)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def hook(self, event="PostToolUse", source="", session="../test"):
        output = self.call(json.dumps(dict(hook_event_name=event, source=source,
                                           session_id=session, transcript_path=str(self.path))))
        if output:
            info = json.loads(output)["hookSpecificOutput"]
            self.assertEqual(info["hookEventName"], event)
            return info["additionalContext"]

    def append(self, line):
        with self.path.open("a") as stream:
            stream.write(line + "\n")

    def usage(self, tokens):
        usage = dict(input_tokens=tokens - 3000, cache_creation_input_tokens=1000,
                     cache_read_input_tokens=2000, output_tokens=10000)
        self.append(json.dumps(dict(type="assistant", message=dict(usage=usage))))

    def test_threshold(self):
        self.usage(319999)
        self.assertIsNone(self.hook())
        self.usage(320000)
        message = self.hook()
        for part in ("320 k", "Compaction may be close", "current step", "decisions", "open questions", "waiting for"):
            self.assertIn(part, message)

    def test_step_and_reset(self):
        for count, expected in [(320000, True), (320001, False), (369999, False),
                                (370000, True), (370000, False), (330000, True),
                                (310000, False), (330000, True)]:
            self.usage(count)
            self.assertEqual(bool(self.hook()), expected, count)

    def test_custom_limits(self):
        self.env.update(CONTEXT_GUARD_WARN="8000", CONTEXT_GUARD_STEP="1000")
        self.usage(7999)
        self.assertIsNone(self.hook())
        self.usage(8000)
        self.assertTrue(self.hook())
        self.usage(8999)
        self.assertIsNone(self.hook())
        self.usage(9000)
        self.assertTrue(self.hook())

    def test_prompt_always(self):
        self.usage(320000)
        self.assertTrue(self.hook("UserPromptSubmit"))
        self.assertTrue(self.hook("UserPromptSubmit"))
        self.assertTrue(self.hook())
        self.assertIsNone(self.hook())
        self.assertTrue(self.hook("UserPromptSubmit"))

    def test_boundary(self):
        self.usage(320000)
        self.assertTrue(self.hook())
        self.append('{"type":"system","subtype":"compact_boundary"}')
        self.assertIsNone(self.hook())
        self.usage(320000)
        self.assertTrue(self.hook())

    def test_session_start(self):
        self.usage(320000)
        self.assertTrue(self.hook())
        self.assertTrue(self.hook(session="other"))
        message = self.hook("SessionStart", "compact")
        self.assertIn("trust the files", message)
        self.assertTrue(self.hook())
        self.assertIsNone(self.hook(session="other"))
        self.assertIsNone(self.hook("SessionStart", "startup"))
        self.assertTrue(self.hook())

    def test_bad_input(self):
        for raw in ("", "{", "null", "[]", "{}"):
            self.assertEqual(self.call(raw), "")
        self.assertIsNone(self.hook())
        self.append("broken")
        self.assertIsNone(self.hook())

    def test_cache_counters(self):
        for key in ("cache_creation_input_tokens", "cache_read_input_tokens"):
            for count in (319999, 320000):
                self.append(json.dumps(dict(type="assistant", message=dict(usage={key: count}))))
                self.assertEqual(bool(self.hook("UserPromptSubmit")), count == 320000)

    def test_empty_usage(self):
        self.usage(320000)
        self.append('{"type":"assistant","message":{"usage":{}}}')
        self.assertTrue(self.hook())
        self.path.write_text('{"type":"assistant","message":{"usage":{"output_tokens":1}}}\n')
        self.assertIsNone(self.hook())
        self.usage(320000)
        self.assertIsNone(self.hook())

    def test_tail_limit(self):
        self.usage(320000)
        self.append("x" * (400 * 1024 - self.path.stat().st_size - 1))
        self.assertTrue(self.hook("UserPromptSubmit"))
        with self.path.open("a") as stream:
            stream.write("x")
        self.assertIsNone(self.hook("UserPromptSubmit"))

    def test_tail(self):
        self.usage(350000)
        self.append("x" * 500000)
        self.assertIsNone(self.hook())
        self.usage(330000)
        self.append('{"type":"assistant","message":{}}')
        self.append("broken")
        self.assertIn("330 k", self.hook())

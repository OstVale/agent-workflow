import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "bin/run-agent.sh"


class RunnerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.tree = self.root / "linked tree"
        self.main = self.root / "main"
        self.logs = self.root / "logs"
        self.task = self.root / "task.md"
        self.task.write_text("Check the sample.")
        self.env = dict(os.environ, AGENT_BIN=str(ROOT / "tests/fake_agent.py"),
                        AGENT_MODEL="sample", AGENT_EFFORT="high", LOG_DIR=str(self.logs),
                        MAX_PARALLEL="1", SLOT_WAIT_S="0.05", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_CONFIG_NOSYSTEM="1")
        self.main.mkdir()
        self.git("init", cwd=self.main)
        self.git("config", "user.name", "Test", cwd=self.main)
        self.git("config", "user.email", "test@example.invalid", cwd=self.main)
        self.git("commit", "--allow-empty", "-m", "Base", cwd=self.main)
        self.git("worktree", "add", "-b", "task", str(self.tree), cwd=self.main)
        self.head = self.git("rev-parse", "HEAD")

    def git(self, *args, cwd=None):
        return subprocess.check_output(["git", *args], cwd=cwd or self.tree,
                                       env=self.env, stderr=subprocess.PIPE, text=True).strip()

    def start(self, mode="review", action="", name="job", tree=None):
        proc = subprocess.Popen([RUNNER, name, tree or self.tree, self.task, mode],
                                env=dict(self.env, ACTION=action), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop, proc)
        return proc

    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            proc.kill()
            proc.communicate()

    def finish(self, proc, ok=True):
        out, err = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode == 0, ok, out + err)
        return out + err

    def check_call(self, sandbox):
        data = json.loads((self.logs / "job.jsonl").read_text())
        args = data["args"]
        self.assertEqual(args[:2], ["exec", "--json"])
        for flag, expected in [("-C", str(self.tree)), ("--sandbox", sandbox),
                               ("-m", "sample"), ("-c", "model_reasoning_effort=high")]:
            self.assertEqual(args[args.index(flag) + 1], expected)
        self.assertIn((ROOT / "RULES.md").read_text().strip(), data["prompt"])
        self.assertIn(self.task.read_text(), data["prompt"])
        self.assertIn("fake log", (self.logs / "job.err").read_text())

    def test_write(self):
        self.finish(self.start("write"))
        self.check_call("workspace-write")
        self.assertEqual(self.git("log", "-1", "--format=%s"), "Add change")
        self.assertEqual(self.git("diff", "--name-only", self.head, "HEAD"), "change")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertFalse((self.tree / "COMMIT_MSG.txt").exists())
        lines = (self.logs / "runs.log").read_text().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("Z job write start ", lines[0])
        self.assertIn("Z job write finish=0 ", lines[1])

    def test_staged_message(self):
        self.finish(self.start("write", "stage"))
        self.assertEqual(self.git("diff", "--name-only", self.head, "HEAD"), "change")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_failed_write(self):
        self.finish(self.start("write", "fail"), False)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
        self.assertTrue((self.tree / "change").exists())

    def test_missing_message(self):
        self.finish(self.start("write", "missing"), False)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
        self.assertTrue((self.tree / "change").exists())

    def test_no_changes(self):
        self.assertIn("No changes", self.finish(self.start("write", "empty"), False))
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_primary(self):
        self.finish(self.start("write", tree=self.main), False)
        self.assertFalse((self.logs / "job.jsonl").exists())

    def test_dirty(self):
        (self.tree / "local").touch()
        self.finish(self.start("write"), False)
        self.assertFalse((self.logs / "job.jsonl").exists())

    def test_invalid_inputs(self):
        for name in ("", "../bad", ".bad", "-bad", "a/b", "two words"):
            self.finish(self.start(name=name), False)
        self.finish(self.start("other"), False)
        self.finish(self.start(tree=self.root), False)
        self.task.unlink()
        self.finish(self.start(), False)

    def test_review(self):
        out = self.finish(self.start())
        self.check_call("read-only")
        report = self.logs / "job.last.md"
        self.assertIn(str(report), out)
        self.assertEqual(report.read_text(), "Review complete")

    def test_stale_report(self):
        self.finish(self.start())
        self.finish(self.start(action="silent"), False)

    def test_review_edit(self):
        self.assertIn("changed", self.finish(self.start(action="edit"), False))

    def test_review_head_change(self):
        self.git("commit", "--allow-empty", "-m", "Next")
        self.assertIn("changed", self.finish(self.start(action="switch"), False))
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_dead_slot(self):
        slot = self.logs / "slots/1"
        slot.mkdir(parents=True)
        dead = subprocess.Popen(["true"])
        dead.wait()
        (slot / "pid").write_text(str(dead.pid))
        self.finish(self.start())
        self.assertFalse(slot.exists())

    def test_slot_limit(self):
        jobs = [self.start(action="sleep", name=name) for name in ("one", "two")]
        for job in jobs:
            self.finish(job)
        first, second = sorted(json.loads(path.read_text())
                               for path in self.logs.glob("*.last.md"))
        self.assertLessEqual(first[1], second[0])

    def test_signal_releases_slot(self):
        job = self.start(action="sleep")
        report = self.logs / "job.last.md"
        for _ in range(200):
            if report.exists() and report.read_text() == "running":
                break
            time.sleep(0.01)
        else:
            self.fail("Agent did not start")
        job.terminate()
        self.finish(job, False)
        self.assertFalse((self.logs / "slots/1").exists())

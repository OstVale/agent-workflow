import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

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
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
            self.env.pop(key, None)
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
            proc.terminate()
        proc.communicate(timeout=5)

    def finish(self, proc, ok=True):
        out, err = proc.communicate(timeout=5)
        self.assertEqual(proc.returncode == 0, ok, out + err)
        return out + err

    def refused(self, reason, *args, **kwargs):
        self.assertIn(reason, self.finish(self.start(*args, **kwargs), False))

    def shim(self, command, script):
        path = self.root / command
        path.write_text(f"#!/bin/sh\n{script}\nexec {shutil.which(command)} \"$@\"\n")
        path.chmod(0o755)
        self.env["PATH"] = str(self.root) + os.pathsep + self.env["PATH"]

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

    def outer_env(self):
        git_dir = self.main / ".git"
        return dict(self.env, GIT_DIR=str(git_dir), GIT_WORK_TREE=str(self.main),
                    GIT_INDEX_FILE=str(git_dir / "index"), GIT_COMMON_DIR=str(git_dir))

    def test_runner_ignores_git_env(self):
        with patch.object(self, "env", self.outer_env()):
            self.finish(self.start("write", "stage"))
        self.check_call("workspace-write")
        self.assertEqual(self.git("log", "-1", "--format=%s"), "Add change")
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.main), self.head)

    def test_setup_ignores_git_env(self):
        self.git("config", "user.name", "Outer", cwd=self.main)
        config = self.main / ".git/config"
        before = config.read_bytes()
        result = subprocess.run([sys.executable, "-m", "unittest", "test_runner.RunnerTests.test_review"],
                                cwd=ROOT / "tests", env=self.outer_env(), capture_output=True, text=True)
        self.assertEqual(config.read_bytes(), before)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.main), self.head)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_pending_merge(self):
        self.git("commit", "--allow-empty", "-m", "Next", cwd=self.main)
        target = self.git("rev-parse", "HEAD", cwd=self.main)
        self.git("merge", "--no-commit", "--no-ff", "-s", "ours", target)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.refused("MERGE_HEAD", "write")
        self.assertFalse((self.logs / "job.jsonl").exists())

    def test_pending_revert(self):
        marker = Path(self.git("rev-parse", "--absolute-git-dir")) / "REVERT_HEAD"
        marker.write_text(self.head + "\n")
        self.refused("REVERT_HEAD", "write")
        self.finish(self.start())

    def test_operation_before_commit(self):
        job = self.hold("write")
        marker = Path(self.git("rev-parse", "--absolute-git-dir")) / "CHERRY_PICK_HEAD"
        marker.write_text(self.head + "\n")
        (self.logs / "release").touch()
        self.assertIn("CHERRY_PICK_HEAD", self.finish(job, False))
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_staged_message(self):
        self.finish(self.start("write", "stage"))
        self.assertEqual(self.git("diff", "--name-only", self.head, "HEAD"), "change")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_failed_write(self):
        self.refused("failed (7)", "write", "fail")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
        self.assertTrue((self.tree / "change").exists())

    def test_missing_message(self):
        self.refused("Missing or empty COMMIT_MSG", "write", "missing")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
        self.assertTrue((self.tree / "change").exists())

    def test_no_changes(self):
        self.assertIn("No changes", self.finish(self.start("write", "empty"), False))
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_rejected_commit(self):
        hook = self.main / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\necho rejected >&2\nexit 1\n")
        hook.chmod(0o755)
        self.refused("rejected", "write", "stage")
        self.assertTrue((self.tree / "COMMIT_MSG.txt").is_file())
        self.assertEqual((self.tree / "COMMIT_MSG.txt").read_text(), "Add change\n")
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "change")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_self_commit(self):
        self.refused("changed HEAD", "write", "commit")
        self.assertEqual(self.git("log", "-1", "--format=%s"), "Agent commit")
        self.assertTrue((self.tree / "COMMIT_MSG.txt").exists())

    def test_failed_self_commit(self):
        output = self.finish(self.start("write", "commit-fail"), False)
        self.assertIn("changed HEAD", output)
        self.assertIn("failed (7)", output)

    def test_write_branch(self):
        self.refused("branch", "write", "branch")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
        self.assertEqual(self.git("symbolic-ref", "HEAD"), "refs/heads/other")

    def test_detached(self):
        self.git("switch", "--detach")
        self.refused("detached HEAD", "write")
        self.assertFalse((self.logs / "job.jsonl").exists())
        self.finish(self.start())

    def check_ignored(self, action):
        (self.tree / ".gitignore").write_text("private*\n")
        self.git("add", ".gitignore")
        self.git("commit", "-m", "Ignore private files")
        (self.tree / "private\nfile").touch()
        self.refused("previously ignored", "write", action)
        self.assertEqual(self.git("log", "-1", "--format=%s"), "Ignore private files")

    def test_removed_ignore(self):
        self.check_ignored("unignore")

    def test_force_ignored(self):
        self.check_ignored("force")

    def test_primary(self):
        self.shim("git", 'case "$*" in *--path-format*) exit 2 ;; esac')
        self.refused("primary checkout", "write", tree=self.main)
        self.assertFalse((self.logs / "job.jsonl").exists())

    def test_unknown_common_dir(self):
        self.shim("git", 'case "$*" in *--git-common-dir*) echo missing; exit ;; esac')
        self.refused("Cannot resolve common", "write")
        self.assertFalse((self.logs / "job.jsonl").exists())

    def test_dirty(self):
        (self.tree / "local").touch()
        for mode in ("write", "review"):
            self.refused("dirty worktree", mode)
        self.assertFalse((self.logs / "job.jsonl").exists())

    def test_invalid_inputs(self):
        for name in ("", "../bad", ".bad", "-bad", "a/b", "two words"):
            self.refused("Invalid name", name=name)
        self.refused("Invalid mode", "other")
        self.refused("Expected a git worktree", tree=self.root)
        self.refused("Expected a worktree directory", tree=self.task)
        self.env["MAX_PARALLEL"] = "0"
        self.refused("Invalid MAX_PARALLEL")
        self.task.unlink()
        self.refused("Cannot read task")

    def test_review(self):
        out = self.finish(self.start())
        self.check_call("read-only")
        report = self.logs / "job.last.md"
        self.assertIn(str(report), out)
        self.assertEqual(report.read_text(), "Review complete")

    def test_stale_report(self):
        self.finish(self.start())
        self.refused("Missing or empty review report", action="silent")

    def test_review_edit(self):
        self.assertIn("changed", self.finish(self.start(action="edit"), False))

    def test_review_head_change(self):
        self.refused("changed HEAD", action="commit")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("symbolic-ref", "HEAD"), "refs/heads/task")
        self.assertNotEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_review_branch(self):
        self.refused("branch", action="branch")

    def wait_file(self, name):
        path = self.logs / name
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            if path.exists() and path.stat().st_size:
                return path.read_text()
            time.sleep(0.01)
        self.fail(f"Timed out waiting for {name}")

    def hold(self, mode="review", action="hold"):
        job = self.start(mode, action)
        self.wait_file("ready")
        self.addCleanup((self.logs / "release").touch)
        return job

    def test_two_writers(self):
        self.env["MAX_PARALLEL"] = "2"
        job = self.hold("write")
        self.refused("Worktree busy", "write", name="other")
        self.finish(self.start(name="other", tree=self.main))
        (self.logs / "release").touch()
        self.finish(job)

    def test_same_name(self):
        self.env["MAX_PARALLEL"] = "2"
        job = self.hold()
        self.refused("Run name busy", tree=self.main)
        (self.logs / "release").touch()
        self.finish(job)

    def test_slot_after_kill(self):
        self.shim("sleep", 'echo waiting > "$LOG_DIR/waiting"')
        job = self.hold()
        job.kill()
        self.finish(job, False)
        second = self.start(name="other", tree=self.main)
        self.wait_file("waiting")
        self.assertFalse((self.logs / "other.last.md").exists())
        (self.logs / "release").touch()
        self.finish(second)
        self.finish(self.start())

    def test_signal_releases_slot(self):
        job = self.hold(action="ignore-term")
        pid = int(self.wait_file("ready"))
        job.terminate()
        self.finish(job, False)
        self.assertEqual(job.returncode, 143)
        self.assertTrue((self.logs / "term").exists())
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.finish(self.start())

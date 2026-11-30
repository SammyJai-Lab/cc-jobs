"""Tests for the ccj session manager."""

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

import ccj  # noqa: E402


def tmux_available():
    return shutil.which("tmux") is not None


class PureTests(unittest.TestCase):
    def test_validate_name(self):
        for name in ("demo", "demo-1", "1demo", "a_b"):
            self.assertTrue(ccj.validate_name(name)[0], name)
        for name in ("", "demo.1", "demo:1", "-demo", "a" * 65, "with space"):
            self.assertFalse(ccj.validate_name(name)[0], name)

    def test_worktree_base(self):
        self.assertEqual(ccj.worktree_base("/private/tmp/ccjob-demo-fix/src"), "demo-fix")
        self.assertEqual(ccj.worktree_base("/private/tmp/ccjob-demo-fix"), "demo-fix")
        self.assertIsNone(ccj.worktree_base("/private/tmp/plain"))

    def test_age_text(self):
        now = int(time.time())
        self.assertTrue(ccj.age_text(now - 30).endswith("s"))
        self.assertTrue(ccj.age_text(now - 120).endswith("m"))
        self.assertTrue(ccj.age_text(now - 7200).endswith("h"))
        self.assertEqual(ccj.age_text(0), "-")

    def test_current_session_socket_guard(self):
        old_tmux = os.environ.get("TMUX")
        old_socket = os.environ.get("CCJ_TMUX_SOCKET")
        try:
            os.environ["TMUX"] = "/tmp/tmux-501/default,123,7"
            os.environ["CCJ_TMUX_SOCKET"] = "other"
            self.assertIsNone(ccj.current_session_id())
            os.environ["CCJ_TMUX_SOCKET"] = "default"
            self.assertEqual(ccj.current_session_id(), "$7")
        finally:
            if old_tmux is None:
                os.environ.pop("TMUX", None)
            else:
                os.environ["TMUX"] = old_tmux
            if old_socket is None:
                os.environ.pop("CCJ_TMUX_SOCKET", None)
            else:
                os.environ["CCJ_TMUX_SOCKET"] = old_socket

    def test_session_state(self):
        shell_pane = ccj.Pane("$1", 0, 0, True, True, "zsh", "/tmp", "/tmp")
        claude_pane = ccj.Pane("$1", 0, 0, True, True, "2.1.311", "/tmp", "/tmp")
        plain = ccj.Session("$1", "plain", 0, 1, 1, 1, "zsh", "/tmp", "/tmp", [shell_pane])
        self.assertEqual(ccj.session_state(plain), "shell")
        plain.panes = [claude_pane]
        plain.command = "2.1.311"
        self.assertEqual(ccj.session_state(plain), "running")
        job = ccj.Session("$2", "job-demo-fix", 0, 1, 1, 1, "zsh", "/tmp", "/tmp", [shell_pane])
        job.job = ccj.Job("demo-fix", Path("/tmp/job"), None, "finished", "Ops", "", None)
        self.assertEqual(ccj.session_state(job), "finished")
        job.job.status = "failed (exit 1)"
        self.assertEqual(ccj.session_state(job), "failed")


class JobLookupTests(unittest.TestCase):
    def setUp(self):
        self.old_home = os.environ.get("CCJOB_HOME")
        self.home = Path(tempfile.mkdtemp(prefix="ccj-test-home-"))
        os.environ["CCJOB_HOME"] = str(self.home)
        self.job_dir = self.home / "runs" / "demo-fix-tabs-20261130-142501"
        self.job_dir.mkdir(parents=True)
        (self.job_dir / "brief.txt").write_text("Fix the tabs.\n", encoding="utf-8")
        (self.job_dir / "manager.txt").write_text("Ops\n", encoding="utf-8")
        (self.job_dir / "status.txt").write_text("finished\n", encoding="utf-8")
        self.worktree = self.home / "ccjob-demo-fix-tabs"
        self.worktree.mkdir()
        (self.worktree / "SUMMARY.md").write_text("Fixed.\n", encoding="utf-8")

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("CCJOB_HOME", None)
        else:
            os.environ["CCJOB_HOME"] = self.old_home
        shutil.rmtree(self.home, ignore_errors=True)

    def test_find_job_by_name(self):
        session = ccj.Session(
            "$1", "job-demo-fix-tabs", 0, 1, 1, 1, "zsh",
            str(self.worktree), str(self.worktree),
        )
        job = ccj.find_job(session)
        self.assertIsNotNone(job)
        self.assertEqual(job.base, "demo-fix-tabs")
        self.assertEqual(job.manager, "Ops")
        self.assertEqual(job.summary, self.worktree / "SUMMARY.md")

    def test_find_job_after_rename(self):
        session = ccj.Session(
            "$1", "renamed-job", 0, 1, 1, 1, "zsh",
            str(self.worktree), str(self.worktree),
        )
        job = ccj.find_job(session)
        self.assertIsNotNone(job)
        self.assertEqual(job.base, "demo-fix-tabs")


@unittest.skipUnless(tmux_available(), "tmux is not installed")
class TmuxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_socket = os.environ.get("CCJ_TMUX_SOCKET")
        cls.old_tmux = os.environ.pop("TMUX", None)
        cls.old_home = os.environ.get("CCJOB_HOME")
        cls.socket = f"ccj-test-{os.getpid()}-{int(time.time())}"
        os.environ["CCJ_TMUX_SOCKET"] = cls.socket
        cls.home = Path(tempfile.mkdtemp(prefix="ccj-test-tmux-"))
        os.environ["CCJOB_HOME"] = str(cls.home)
        cls.job_dir = cls.home / "runs" / "demo-fix-tabs-20261130-142501"
        cls.job_dir.mkdir(parents=True)
        (cls.job_dir / "brief.txt").write_text("Fix the tabs.\n", encoding="utf-8")
        (cls.job_dir / "manager.txt").write_text("Ops\n", encoding="utf-8")
        (cls.job_dir / "status.txt").write_text("finished\n", encoding="utf-8")
        cls.worktree = cls.home / "ccjob-demo-fix-tabs"
        cls.worktree.mkdir()

    @classmethod
    def tearDownClass(cls):
        subprocess.run(["tmux", "-L", cls.socket, "kill-server"], capture_output=True)
        if cls.old_socket is None:
            os.environ.pop("CCJ_TMUX_SOCKET", None)
        else:
            os.environ["CCJ_TMUX_SOCKET"] = cls.old_socket
        if cls.old_tmux is not None:
            os.environ["TMUX"] = cls.old_tmux
        if cls.old_home is None:
            os.environ.pop("CCJOB_HOME", None)
        else:
            os.environ["CCJOB_HOME"] = cls.old_home
        shutil.rmtree(cls.home, ignore_errors=True)

    def setUp(self):
        subprocess.run(["tmux", "-L", self.socket, "kill-server"], capture_output=True)
        self.start("alpha", self.home)
        self.start("foo", self.home)
        self.start("foobar", self.home)
        self.start("job-demo-fix-tabs", self.worktree)
        time.sleep(0.2)

    def start(self, name, path):
        process = subprocess.run(
            ["tmux", "-L", self.socket, "new-session", "-d", "-s", name, "-c", str(path), "sleep 120"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(process.returncode, 0, process.stderr)

    def test_list_all_sessions_and_job(self):
        sessions = ccj.list_sessions()
        names = {session.name for session in sessions}
        self.assertEqual(names, {"alpha", "foo", "foobar", "job-demo-fix-tabs"})
        job_session = next(session for session in sessions if session.name == "job-demo-fix-tabs")
        self.assertIsNotNone(job_session.job)
        self.assertEqual(job_session.job.manager, "Ops")

    def test_exact_name_match(self):
        self.assertEqual([session.name for session in ccj.resolve_exact("foo")], ["foo"])
        self.assertEqual(ccj.resolve_exact("fo"), [])

    def test_rename_and_close(self):
        target = ccj.resolve_exact("alpha")[0]
        ok, error = ccj.rename_session(target.id, "beta")
        self.assertTrue(ok, error)
        self.assertEqual([session.name for session in ccj.resolve_exact("beta")], ["beta"])
        ok, error = ccj.kill_session(ccj.resolve_exact("beta")[0].id)
        self.assertTrue(ok, error)
        self.assertEqual(ccj.resolve_exact("beta"), [])

    def test_clean_finished_job_only(self):
        with contextlib.redirect_stdout(io.StringIO()):
            code = ccj.clean_sessions(dry_run=True)
        self.assertEqual(code, 0)
        self.assertEqual([session.name for session in ccj.resolve_exact("job-demo-fix-tabs")], ["job-demo-fix-tabs"])
        with contextlib.redirect_stdout(io.StringIO()):
            code = ccj.clean_sessions()
        self.assertEqual(code, 0)
        self.assertEqual(ccj.resolve_exact("job-demo-fix-tabs"), [])
        self.assertEqual([session.name for session in ccj.resolve_exact("alpha")], ["alpha"])

    def test_tui_starts_and_quits(self):
        command = (
            f"CCJ_TMUX_SOCKET={self.socket} CCJOB_HOME={self.home} "
            f"{ROOT / 'bin' / 'ccj'}"
        )
        process = subprocess.run(
            ["tmux", "-L", self.socket, "new-session", "-d", "-s", "tui", "-x", "120", "-y", "30", command],
            capture_output=True,
            text=True,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        time.sleep(1.0)
        capture = subprocess.run(
            ["tmux", "-L", self.socket, "capture-pane", "-p", "-t", "tui"],
            capture_output=True,
            text=True,
        )
        self.assertIn("ccj  tmux sessions", capture.stdout)
        self.assertIn("alpha", capture.stdout)
        subprocess.run(["tmux", "-L", self.socket, "send-keys", "-t", "tui", "q"], capture_output=True)
        deadline = time.time() + 3
        while time.time() < deadline:
            check = subprocess.run(
                ["tmux", "-L", self.socket, "has-session", "-t", "=tui"],
                capture_output=True,
            )
            if check.returncode != 0:
                return
            time.sleep(0.1)
        self.fail("the TUI did not exit after q")


if __name__ == "__main__":
    unittest.main()

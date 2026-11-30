#!/usr/bin/env python3
"""Post a short job update to the manager's webhook.

Called from Claude Code's Stop hook (`hook-report.py stop`, JSON on stdin) and
from run-job-ui.sh on exit (`end-report.py`). Uses only the standard library.
"""
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone


def env(name, default=""):
    return os.environ.get(name, default) or default


def post(text, extra=None):
    body = {
        "text": text,
        "project": env("CCJOB_PROJECT"),
        "job": env("CCJOB_SLUG"),
        "manager": env("CCJOB_MANAGER"),
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if extra:
        body.update(extra)
    # A sandboxed job has no webhook token and no route to the host's loopback.
    # It drops the report in its outbox; the host posts it a moment later.
    outbox = env("CCJOB_REPORT_OUTBOX")
    if outbox:
        try:
            os.makedirs(outbox, exist_ok=True)
            name = "%s-%s.json" % (
                datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f"), os.getpid()
            )
            tmp = os.path.join(outbox, "." + name)
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(body, handle)
            os.replace(tmp, os.path.join(outbox, name))
            return True
        except OSError as exc:
            sys.stderr.write("report outbox failed: %s\n" % exc)
            return False
    url = env("CCJOB_WEBHOOK_URL")
    if not url:
        return False
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    bearer = env("CCJOB_WEBHOOK_BEARER")
    if bearer:
        req.add_header("Authorization", "Bearer " + bearer)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            resp.read()
        return True
    except (urllib.error.URLError, OSError) as exc:
        sys.stderr.write("report failed: %s\n" % exc)
        return False


def last_assistant(transcript_path):
    """Return (text, used_question_tool) from the last assistant entry."""
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="replace") as handle:
            lines = handle.readlines()
    except OSError:
        return "", False
    for raw in reversed(lines):
        try:
            entry = json.loads(raw)
        except ValueError:
            continue
        if entry.get("type") != "assistant":
            continue
        message = entry.get("message") or {}
        blocks = message.get("content")
        if not isinstance(blocks, list):
            continue
        texts = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
        tools = [b.get("name") for b in blocks if isinstance(b, dict) and b.get("type") == "tool_use"]
        text = "\n\n".join(t.strip() for t in texts if t and t.strip())
        if text:
            return text, "AskUserQuestion" in tools
    return "", False


def git(workdir, *args):
    try:
        out = subprocess.run(
            ["git", "-C", workdir, *args],
            capture_output=True, text=True, timeout=15,
        )
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def summary(workdir, limit=2500):
    path = os.path.join(workdir, "SUMMARY.md")
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read().strip()
        return text[-limit:]
    except OSError:
        return ""


def stop():
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return
    transcript = payload.get("transcript_path") or ""
    text, asked = last_assistant(transcript)
    if not text:
        return

    job = env("CCJOB_JOB")
    digest = hashlib.sha256(text.encode()).hexdigest()
    marker = os.path.join(job, ".last-stop") if job else ""
    if marker:
        try:
            with open(marker) as handle:
                if handle.read().strip() == digest:
                    return
        except OSError:
            pass

    cue = "needs a decision" if asked else "turn finished"
    lines = [
        "Job %s (%s) — %s" % (env("CCJOB_SLUG"), env("CCJOB_PROJECT"), cue),
        "",
        text[:2500],
    ]
    extra = summary(env("CCJOB_WORKDIR"))
    if extra and extra not in text:
        lines += ["", "SUMMARY.md:", extra]
    if asked:
        lines += ["", "The job is waiting for an answer. Open it with:",
                  "tmux attach -t job-%s-%s" % (env("CCJOB_PROJECT"), env("CCJOB_SLUG"))]
    if post("\n".join(lines), {"needs_input": asked}):
        if marker:
            try:
                with open(marker, "w") as handle:
                    handle.write(digest)
            except OSError:
                pass


def end_report(job, workdir, project, slug, manager, status, code):
    lines = [
        "Job %s (%s) — %s (exit %s)" % (slug, project, status, code),
        "manager: %s" % manager,
        "branch: %s" % (git(workdir, "rev-parse", "--abbrev-ref", "HEAD") or "?"),
        "worktree: %s" % workdir,
        "",
        "Changed:",
        git(workdir, "diff", "--stat") or "(no diff)",
        "",
        "Recent commits:",
        git(workdir, "log", "--oneline", "-5") or "(none)",
    ]
    text = summary(workdir, 4000)
    if text:
        lines += ["", "SUMMARY.md:", text]
    err = ""
    try:
        with open(os.path.join(job, "error.log"), "r", encoding="utf-8", errors="replace") as handle:
            err = handle.read().strip()[-1500:]
    except OSError:
        pass
    if err:
        lines += ["", "Errors:", err]
    post("\n".join(lines), {"status": status, "exit": code})


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "stop":
        stop()
    elif mode == "end":
        end_report(*sys.argv[2:9])
    else:
        sys.stderr.write("usage: hook-report.py stop | end <job> <workdir> <project> <slug> <manager> <status> <code>\n")
        sys.exit(2)

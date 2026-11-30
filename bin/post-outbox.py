#!/usr/bin/env python3
"""Post reports that sandboxed jobs left in their outbox.

A job inside the sandbox cannot reach the host loopback and is not given the
webhook token, so hook-report.py writes the finished report to
  <job>/outbox/*.json
instead. This script runs on the host, finds those files, posts each one to the
manager's webhook, and files it under <job>/posted/.
"""
import json
import os
import shutil
import sys
import urllib.error
import urllib.request

CCJ = os.environ.get("CCJOB_HOME") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = os.path.join(CCJ, "runs")


def slugify(value):
    out = []
    for ch in value.lower():
        if ch.isalnum():
            out.append(ch)
        elif ch in " -_":
            out.append("-")
    return "".join(out).strip("-")


def read_env_file(path):
    values = {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, raw = line.partition("=")
                raw = raw.strip()
                if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
                    raw = raw[1:-1]
                values[key.strip()] = raw
    except OSError:
        return {}
    return values


def hook_for(project, manager):
    for name in ("%s.env" % slugify(manager), "%s.env" % slugify(manager).replace("-manager", "")):
        path = os.path.join(CCJ, "hooks", "managers", name)
        if os.path.isfile(path):
            return read_env_file(path)
    path = os.path.join(CCJ, "hooks", "%s.env" % project)
    if os.path.isfile(path):
        return read_env_file(path)
    return read_env_file(os.path.join(CCJ, ".webhook"))


def send(url, bearer, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    if bearer:
        req.add_header("Authorization", "Bearer " + bearer)
    with urllib.request.urlopen(req, timeout=20) as resp:
        resp.read()


def main():
    if not os.path.isdir(RUNS):
        return 0
    sent = failed = 0
    for run in sorted(os.listdir(RUNS)):
        outbox = os.path.join(RUNS, run, "outbox")
        if not os.path.isdir(outbox):
            continue
        posted = os.path.join(RUNS, run, "posted")
        for name in sorted(os.listdir(outbox)):
            path = os.path.join(outbox, name)
            if name.startswith(".") or not name.endswith(".json") or not os.path.isfile(path):
                continue
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    body = json.load(handle)
            except (OSError, ValueError) as exc:
                sys.stderr.write("skip %s: %s\n" % (path, exc))
                continue
            hook = hook_for(body.get("project", ""), body.get("manager", ""))
            url = hook.get("CCJOB_WEBHOOK_URL", "")
            if not url:
                sys.stderr.write("no webhook for %s\n" % name)
                failed += 1
                continue
            try:
                send(url, hook.get("CCJOB_WEBHOOK_BEARER", ""), body)
            except (urllib.error.URLError, OSError) as exc:
                sys.stderr.write("post failed for %s: %s\n" % (name, exc))
                failed += 1
                continue
            os.makedirs(posted, exist_ok=True)
            shutil.move(path, os.path.join(posted, name))
            sent += 1
    if sent or failed:
        sys.stderr.write("outbox: %d sent, %d pending\n" % (sent, failed))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Turn a Claude Code stream-json run into a few readable lines on screen, and
save the final result the job reporter expects.

Usage: claude ... --output-format stream-json --verbose | pretty.py <job-dir>
"""
import json
import os
import sys

job = sys.argv[1] if len(sys.argv) > 1 else None


def emit(line):
    print(line, flush=True)


def short(value, limit):
    return " ".join(str(value).split())[:limit]


for raw in sys.stdin:
    raw = raw.strip()
    if not raw:
        continue
    try:
        event = json.loads(raw)
    except Exception:
        continue

    kind = event.get("type")

    if kind == "system" and event.get("subtype") == "init":
        emit("· started")

    elif kind == "assistant":
        for block in (event.get("message", {}).get("content") or []):
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and block.get("text", "").strip():
                emit("says: " + short(block["text"], 300))
            elif block.get("type") == "tool_use":
                name = block.get("name", "tool")
                data = block.get("input") or {}
                hint = (
                    data.get("file_path")
                    or data.get("command")
                    or data.get("pattern")
                    or data.get("description")
                    or data.get("path")
                    or data.get("prompt")
                    or ""
                )
                emit("  " + name + " " + short(hint, 140))

    elif kind == "result":
        cost = event.get("total_cost_usd")
        if isinstance(cost, (int, float)):
            emit("· finished (%d cents)" % round(cost * 100))
        else:
            emit("· finished")
        if job:
            try:
                with open(os.path.join(job, "result.json"), "w") as handle:
                    json.dump(event, handle)
            except Exception as exc:
                emit("· could not save the result: %s" % exc)

#!/usr/bin/env python3
"""On-exit job report: wrapper around hook-report.py end."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "hook-report.py")
if not os.path.isfile(HOOK):
    HOOK = os.path.join(os.path.dirname(HERE), "bin", "hook-report.py")
sys.exit(subprocess.call([sys.executable, HOOK, "end", *sys.argv[1:]]))

#!/usr/bin/python3 -I
"""Use the installed payload. No elevated setup or system service at first launch."""

import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
os.umask(0o077)
args = sys.argv[1:] or ["commands"]
data = Path(__file__).resolve().parents[1] / "lib" / "mining-fleet"

import runpy

if args[0] in (
    "commands",
    "mcp",
    "call",
    "schema",
    "capabilities",
    "model-list",
    "model-answer",
    "model-summary",
):
    args.insert(0, "--cli")
entry = data / "fleet.py"
sys.argv = [str(entry), *args]
sys.path.insert(0, str(data))
runpy.run_path(str(entry), run_name="__main__")

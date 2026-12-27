#!/usr/bin/env python3
"""Sandbox entrypoint for the steady-state perps entry.

The grader runs this file offline with no secrets. Its single job is
to hand the bind receipt to the scorer: copy PREDICTED.json, which
sits beside this file in the repository, into /output/. The live
trading loop is bot.py and runs on our own infrastructure instead.
"""
from pathlib import Path
import shutil
import sys

RECEIPT_NAME = "PREDICTED.json"
OUTPUT_DIR = Path("/output")


def receipt_source() -> Path:
    return Path(__file__).resolve().parent / RECEIPT_NAME


def deliver_receipt() -> int:
    source = receipt_source()
    if not source.is_file():
        print(f"missing {RECEIPT_NAME}; run bind.py first", file=sys.stderr)
        return 1
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    destination = OUTPUT_DIR / RECEIPT_NAME
    shutil.copyfile(source, destination)
    print(f"receipt delivered to {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(deliver_receipt())

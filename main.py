#!/usr/bin/env python3
"""Grader entrypoint: copy PREDICTED.json to /output/PREDICTED.json.

The live bot is bot.py; the grader sandbox runs with no network and no
secrets, so this entrypoint only hands over the bind receipt.
"""
import os
import shutil
import sys


def main():
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "PREDICTED.json")
    if not os.path.exists(src):
        print("PREDICTED.json missing; run bind.py first")
        return 1
    os.makedirs("/output", exist_ok=True)
    shutil.copyfile(src, "/output/PREDICTED.json")
    print("copied PREDICTED.json to /output/PREDICTED.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())

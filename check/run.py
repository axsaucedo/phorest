#!/usr/bin/env python3
"""Runs the checks: python3 check/run.py [WORD]. With a word, only those whose name or sentence holds it."""

import importlib
import sys
import time
import traceback
from pathlib import Path

import lib

word = sys.argv[1].lower() if len(sys.argv) > 1 else ""
for f in sorted(Path(__file__).parent.glob("*.py")):
    if f.stem not in ("lib", "run"):
        importlib.import_module(f.stem)
chosen = [c for c in lib.CHECKS if word in f"{c[2].__name__} {c[1]}".lower()]
if not chosen:
    sys.exit(f"no check matches {word!r}")

start, failed, count = time.time(), 0, dict.fromkeys(lib.SOURCES, 0)
lib.setup()
try:
    for source, what, f in chosen:
        t = time.time()
        try:
            f()
            mark = "ok  "
        except Exception as e:
            failed += 1
            mark = "FAIL"
            where = [x.lineno for x in traceback.extract_tb(e.__traceback__) if x.filename == f.__code__.co_filename]
            failure = f"line {where[-1] if where else '?'}: {type(e).__name__}: {e}"
        print(f"{mark} {source:9} {what}  ({f.__name__}, {time.time() - t:.1f} s)", flush=True)
        if mark == "FAIL":
            print("    " + failure, flush=True)
        count[source] += 1
finally:
    lib.cleanup()
print(f"\n{len(chosen)} checks, {failed} failed, {time.time() - start:.0f} s. Answers from: " + ", ".join(f"{k} {n}" for k, n in count.items()))
sys.exit(failed > 0)

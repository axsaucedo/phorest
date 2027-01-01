#!/usr/bin/env python3
"""Runs the checks: python3 check/run.py [WORD]. With a word, only those whose name or sentence holds it. =NAME runs that one check here.

Each check runs in a process of its own, and so in a folder of its own, JOBS at a time (8): most of their time is waiting. One that
measures time runs alone at the end. So does one that was red beside the others, once more, and red there is red. TIMED=1 runs only those
that measure time, and TIMED=0 all others: make test-all has them after the holdouts."""

import importlib
import os
import subprocess
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import lib

# The longest first, or the end waits for one of them.
LONG = ("nothing_lost", "land_ctrl_c_anywhere", "land_killed", "land_settings", "kill_remove", "restore_parts", "blockers")
ALONE = ("screen_motion",)

word = sys.argv[1].lower() if len(sys.argv) > 1 else ""
for f in sorted(Path(__file__).parent.glob("*.py")):
    if f.stem not in ("lib", "run"):
        importlib.import_module(f.stem)


def one(source, what, f):
    """Runs a check in this process and says how it went."""
    t, failure = time.time(), ""
    lib.setup()
    try:
        f()
    except Exception as e:
        where = [x.lineno for x in traceback.extract_tb(e.__traceback__) if x.filename == f.__code__.co_filename]
        failure = f"\n    line {where[-1] if where else '?'}: {type(e).__name__}: {e}"
    finally:
        lib.cleanup()
    print(f"{'FAIL' if failure else 'ok  '} {source:9} {what}  ({f.__name__}, {time.time() - t:.1f} s){failure}", flush=True)
    return not failure


def apart(c):
    """The same in a process of its own. A crash of that is red too."""
    r = subprocess.run([sys.executable, __file__, f"={c[2].__name__}"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    print(r.stdout.rstrip() or f"FAIL {c[2].__name__} said nothing", flush=True)
    return r.returncode == 0


if word.startswith("="):
    sys.exit(not one(*next(c for c in lib.CHECKS if c[2].__name__ == word[1:])))
names = [c[2].__name__ for c in lib.CHECKS]
assert len(set(names)) == len(names), "two checks with one name, and =NAME would run only the first"
chosen = [c for c in lib.CHECKS if word in f"{c[2].__name__} {c[1]}".lower()]
if "TIMED" in os.environ:
    chosen = [c for c in chosen if (c[2].__name__ in ALONE) == (os.environ["TIMED"] == "1")]
if not chosen:
    sys.exit(f"no check matches {word!r}")

start = time.time()
beside = [c for c in chosen if c[2].__name__ not in ALONE]
beside.sort(key=lambda c: LONG.index(c[2].__name__) if c[2].__name__ in LONG else len(LONG))
with ThreadPoolExecutor(int(os.environ.get("JOBS", 8))) as pool:
    red = [c for c, good in zip(beside, pool.map(apart, beside)) if not good]
failed = [c for c in chosen if c not in beside and not apart(c)]
if red:
    print(f"\n{len(red)} were red beside the others, once more alone:", flush=True)
failed += [c for c in red if not apart(c)]
count = {s: sum(c[0] == s for c in chosen) for s in lib.SOURCES}
print(f"\n{len(chosen)} checks, {len(failed)} failed, {time.time() - start:.0f} s. Answers from: " + ", ".join(f"{k} {n}" for k, n in count.items()))
for c in failed:
    print(f"failed: {c[2].__name__}")
sys.exit(bool(failed))

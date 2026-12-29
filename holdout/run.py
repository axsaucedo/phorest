"""Holdout checks for phorest, written from the intents and the ADRs by a worker who never sees src/.

python3 holdout/run.py [WORD]          WORD is a command: remove, clean, restore, list, land, generated, screen, ...
  --only TEXT                          only checks whose name holds TEXT
  --count N, --seed N                  sequences and seed of the generated checks
The program is taken from the variable PHOREST, else target/release/phorest.
"""
import argparse, collections, importlib, os, random, sys, time, traceback

sys.dont_write_bytecode = True
import lib

for part in ("lost", "generated", "facts", "effects", "screen"):
    if (lib.HERE / "holdout" / f"{part}.py").exists():
        importlib.import_module(part)

def main():
    p = argparse.ArgumentParser(usage=__doc__)
    p.add_argument("word", nargs="?")
    p.add_argument("--only", default="")
    p.add_argument("--count", type=int, default=40)
    p.add_argument("--seed", type=int, default=random.randrange(10**6))
    lib.OPTIONS = p.parse_args()
    chosen = [c for c in lib.CHECKS if lib.OPTIONS.word in (None, c[0]) and lib.OPTIONS.only in c[2]]
    if not chosen:
        sys.exit("no check with that name, the commands are: " + " ".join(dict.fromkeys(c[0] for c in lib.CHECKS)))
    if not os.access(lib.PHOREST, os.X_OK):
        sys.exit(f"there is no program at {lib.PHOREST}, so all {len(chosen)} checks fail")
    print(f"{len(chosen)} checks, seed {lib.OPTIONS.seed}", flush=True)
    sources, commands, failed = collections.Counter(), collections.defaultdict(lambda: [0, 0]), 0
    lib.TMP.mkdir(parents=True)
    try:
        for number, (command, source, name, fn) in enumerate(chosen):
            world, start, fault = None, time.time(), None
            try:
                world = lib.World(f"{number:03}")
                fn(world)
            except lib.Wrong as e:
                fault = f"FAIL {command}: {name} ({source})\n  {e}"
            except Exception:
                fault = f"BROKEN CHECK {command}: {name} ({source})\n{traceback.format_exc()}"
            finally:
                if world:
                    world.close()
            sources[source] += 1
            commands[command][bool(fault)] += 1
            if fault:
                failed += 1
                print(fault, flush=True)
            elif time.time() - start > 20:
                print(f"slow: {name}, {time.time() - start:.0f} s", flush=True)
    finally:
        lib.wipe(lib.TMP)
    print("sources:  " + ", ".join(f"{k} {v}" for k, v in sorted(sources.items())))
    print("commands: " + ", ".join(f"{k} {good} passed {bad} failed" for k, (good, bad) in commands.items()))
    sys.exit(1 if failed else 0)

main()

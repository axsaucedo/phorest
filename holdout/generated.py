"""ADR-001 again, with random contents, histories and commands, against our own model of what must exist.

'generated' makes and lands branches with plain git, so it needs only remove, clean, restore and trash.
'generated-all' uses wtt new and wtt land as well."""
import random
from types import SimpleNamespace

import lib
import lost
from lib import World, check, put, same, true

FILL = {"changed": (lost.edited, lost.staged, lost.deleted, lost.only_in_the_index, lost.edited_in_ignored_folder),
        "untracked": (lost.untracked, lost.untracked_odd_name), "hidden": (lost.assume_unchanged,),
        "ignored": (lost.ignored, lost.ignored_folder, lost.ignored_beside_tracked, lost.link_with_a_cache_name),
        "": (lost.caches,)}
STEPS = "new new new fill fill fill commit commit commit merge merge squash remove remove force force force clean clean restore restore restore purge".split()

class Model:
    def __init__(self, world, rng, full):
        self.world, self.rng, self.full = world, rng, full
        self.r = world.repo()
        self.live, self.trash, self.commits, self.n, self.log = {}, {}, {}, 0, []

    def kinds(self, w):
        return w.kinds | ({"commits"} if w.own and not w.landed else set())

    def refused(self, w, *command):
        """The refusal names what the model knows. After a restore a landed branch may have lost its proof."""
        got = lost.kinds(self.world.wtt(*command, code=1)["blockers"])
        true(self.kinds(w) <= got <= self.kinds(w) | ({"commits"} if w.own and w.fog else set()),
             f"the kinds {sorted(self.kinds(w))} are named", got)

    def into_trash(self, w, t):
        same((lib.nfc(t["path"]), t["branch"], t["head"]), (lib.nfc(w.path), w.name, w.head), "what was removed")
        true(t["id"] not in self.trash, "every trash has its own id", t)
        self.trash[t["id"]] = self.live.pop(w.name)

    def new(self, w):
        name = self.rng.choice([n for n in ("ant", "bee", "cat", "dog") if n not in self.live] or [None])
        if not name:
            return
        self.n += 1
        if self.full:
            path = self.r.path / ".github/worktrees" / name
            same(self.world.wtt("new", name, "--repo", self.r.path)["path"], str(path), "the path of the new worktree")
        else:
            path = self.r.wt(name)
        self.live[name] = SimpleNamespace(name=name, path=path, kinds=set(), used=set(), own=False, landed=None, fog=False, fresh=self.full)

    def fill(self, w):
        kind = self.rng.choice([k for k in FILL])
        fn = self.rng.choice(FILL[kind])
        # Two fillings of the same file would undo each other, so one change of a.txt is enough.
        slot = "a.txt" if fn in (lost.edited, lost.deleted, lost.only_in_the_index, lost.assume_unchanged) else \
            "target" if fn in (lost.caches, lost.link_with_a_cache_name) else fn.__name__
        if slot not in w.used:
            w.used.add(slot)
            fn(self.r, w.path)
            w.kinds |= {kind} - {""}

    def commit(self, w):
        """Commits one new file and nothing else, sometimes with an amended commit before it."""
        self.n += 1
        file = f"{w.name}-{self.n}.txt"
        self.r.tick += 1
        for amend in ([], ["--amend"])[:self.rng.randint(1, 2)]:
            put(w.path / file, f"{amend}\n")
            self.r.git("add", file, cwd=w.path)
            self.r.git("commit", "-q", *amend, "-m", file, "--only", file, cwd=w.path)
            self.commits[self.r.git("rev-parse", "HEAD", cwd=w.path)] = w
        w.own, w.landed = True, None

    def merge(self, w):
        if w.own and w.landed != "merged":
            self.r.tick += 1
            if self.full and w.landed is None:
                if w.kinds:
                    return self.refused_land(w)
                old = self.r.git("rev-parse", "main")
                a = self.world.wtt("land", w.name)
                same(self.r.git("log", "-1", "--format=%P", "main"), f"{old} {w.head}", "the parents of the landed commit")
                w.landed = "merged"
                return self.into_trash(w, a["removed"])
            self.r.git("merge", "-q", "--no-ff", "-m", "merge", w.name)
            w.landed = "merged"

    def refused_land(self, w):
        same(lost.kinds(self.world.wtt("land", w.name, code=1)["blockers"]), w.kinds, "the kinds that stop a landing")

    def squash(self, w):
        if w.own and not w.landed:
            self.r.squash(w.name)
            w.landed = "squashed"

    def remove(self, w):
        if self.kinds(w) or (w.fog and w.landed == "squashed"):
            if self.kinds(w):
                self.refused(w, "remove", w.name)
        else:
            self.into_trash(w, self.world.wtt("remove", w.name)["removed"])

    def force(self, w):
        a = self.world.wtt("remove", w.name, "--force")
        got = lost.kinds(a["forced"])
        true(self.kinds(w) <= got <= self.kinds(w) | ({"commits"} if w.own and w.fog else set()), "what was forced is named", got)
        self.into_trash(w, a["removed"])

    def clean(self, w):
        may = {n for n, w in self.live.items() if w.landed and not w.kinds}
        must = {n for n in may if not self.live[n].fog and not self.live[n].fresh}
        a = self.world.wtt("clean", "--yes")
        gone = {t["branch"]: t for t in a["removed"]}
        true(must <= set(gone) <= may, f"clean removes at least {must} and at most {may}", set(gone))
        for name, t in gone.items():
            self.into_trash(self.live[name], t)

    def restore(self, w):
        if not self.trash:
            return
        i = self.rng.choice(list(self.trash))
        w = self.trash[i]
        if w.name in self.live:
            self.world.wtt("restore", i, code=1)
        else:
            self.world.wtt("restore", i)
            self.live[w.name] = self.trash.pop(i)
            w.fog = True

    def purge(self, w):
        a = self.world.wtt("trash", "--purge", "--days", "0")
        same({t["id"] for t in a["purged"]}, set(self.trash), "what the purge names")
        dead = [id(w) for w in self.trash.values()]
        self.commits = {c: w for c, w in self.commits.items() if id(w) not in dead}
        self.trash.clear()

    def look(self):
        """What the model says exists must exist, and be the same."""
        same(set(lost.trash_ids(self.world)), set(self.trash), "what is in the trash")
        same(set(self.r.refs()), {"refs/heads/main"} | {f"refs/heads/{n}" for n in self.live}, "the branches")
        for w in self.live.values():
            same(self.r.state(w.path), w.state, f"the live worktree {w.name}")
        same(self.r.git("status", "--porcelain"), "", "the main checkout is clean")

    def step(self):
        what = self.rng.choice(STEPS if self.live else ["new", "new", "restore", "purge"])
        w = self.rng.choice(list(self.live.values())) if self.live else None
        self.log.append(f"{what} {w.name if w else ''}")
        getattr(self, what)(w)
        # Our own changes and new worktrees are taken as they are, everything else must be as before.
        if what in ("new", "fill", "commit"):
            touched = w if what != "new" else list(self.live.values())[-1]
            touched.state = self.r.state(touched.path)
            touched.head = self.r.git("rev-parse", "HEAD", cwd=touched.path)
        self.look()

    def end(self):
        self.log.append("the end")
        self.r.git("worktree", "prune")
        self.r.git("gc", "-q", "--prune=now")
        for c in self.commits:
            true(self.r.git("cat-file", "-t", c, ok=False) == "0 commit\n", f"the commit {c} is still there")
        for i, w in list(self.trash.items()):
            if w.name in self.live:
                self.r.git("worktree", "remove", "-f", "-f", self.live[w.name].path)
                self.r.git("branch", "-q", "-D", w.name)
            self.world.wtt("restore", i)
            same(self.r.state(w.path), w.state, f"{w.name}, restored at the end")
            self.live[w.name] = w

def sequences(world, full):
    for i in range(lib.OPTIONS.count):
        seed = f"{lib.OPTIONS.seed}-{i}"
        one = World(f"{world.dir.name}-{i}")
        m = Model(one, random.Random(seed), full)
        try:
            for _ in range(8):
                m.step()
            m.end()
        except lib.Wrong as e:
            raise lib.Wrong(f"sequence {seed}, steps: {', '.join(m.log)}\n  {e}")
        except Exception as e:
            raise RuntimeError(f"sequence {seed}, steps: {', '.join(m.log)}") from e
        finally:
            one.close()

@check("generated", "rule")
def nothing_is_lost_in_random_sequences(world): sequences(world, False)

@check("generated-all", "rule")
def nothing_is_lost_with_new_and_land(world): sequences(world, True)

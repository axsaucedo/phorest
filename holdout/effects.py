"""Intents 3, 9, 10: new, update, land, against plain git in a twin repository and against the remote itself."""
import os, random, socket

import lib
import lost
from lib import World, check, nfc, put, same, true

def move_origin(r, other, **changes):
    """Somebody else pushes to main of the remote."""
    head = r.commit(other, "elsewhere", **(changes or {"far__txt": "far\n"}))
    r.git("push", "-q", "origin", "main", cwd=other)
    return head

def main_of(r):
    return r.git("rev-parse", "refs/heads/main")

@check("new", "live")
def new_makes_what_git_makes(world):
    """The twin is made by git fetch, git merge --ff-only and git worktree add."""
    r, twin = world.repo("a"), World(world.dir.name + "-twin").repo("a")
    try:
        for x in (r, twin):
            bare, other = x.origin()
            move_origin(x, other)
        twin.git("fetch", "-q")
        twin.git("merge", "-q", "--ff-only", "origin/main")
        path = twin.wt("fix/one")
        a = world.phorest("new", "fix/one", "--repo", r.path)
        mine = r.path / ".github/worktrees/fix/one"
        same((nfc(a["path"]), a["branch"], a["update"]), (nfc(mine), "fix/one", "updated"), "the answer")
        same(r.refs(), twin.refs(), "the branches")
        seen, want = r.state(mine), twin.state(path)
        for part in ("index", "branch", "head", "status"):
            same(seen[part], want[part], f"{part} of the new worktree")
        same({k: v[:2] for k, v in seen["files"].items() if k != ".git"}, {k: v[:2] for k, v in want["files"].items() if k != ".git"}, "the files")
        same(r.git("status", "--porcelain"), "", "the main checkout is clean")
    finally:
        twin.world.close()

@check("new", "rule", "main folder", "subfolder", "worktree")
def new_goes_to_the_main_checkout(world, start):
    r, w = lost.one(world)
    cwd = {"main folder": r.path, "subfolder": r.path / "dir", "worktree": w}[start]
    world.phorest("new", "one", cwd=cwd)
    true((r.path / ".github/worktrees/one/a.txt").is_file(), "the worktree lies in the main checkout")

@check("new", "rule")
def new_excludes_its_folder_once(world):
    r = world.repo()
    exclude = r.path / ".git/info/exclude"
    exclude.write_text("mine.txt")
    for name in ("one", "two"):
        world.phorest("new", name, cwd=r.path)
    put(r.path / "mine.txt", "m\n")
    same(r.git("status", "--porcelain"), "", "main shows neither the worktrees nor what was excluded before")
    same(len(exclude.read_text().splitlines()), 2, "the exclude file has one more line")
    covered = world.repo("covered")
    covered.commit(__gitignore=".github/worktrees/\n")
    (covered.path / ".git/info/exclude").write_text("")
    world.phorest("new", "one", cwd=covered.path)
    same((covered.path / ".git/info/exclude").read_text(), "", "nothing is added when .gitignore covers the folder")

@check("new", "rule", "branch here", "branch on origin", "folder with files", "empty folder", "file", "diverged", "main blocked")
def new_refuses(world, why):
    r = world.repo()
    _, other = r.origin()
    if why == "branch here":
        r.git("branch", "one", r.commit(cwd=r.wt("w"), x__txt="x\n"))
    elif why == "branch on origin":
        r.git("push", "-q", "origin", "main:one", cwd=other)
    elif why == "folder with files":
        put(r.path / ".github/worktrees/one/mine.txt", "mine\n")
    elif why == "empty folder":
        (r.path / ".github/worktrees/one").mkdir(parents=True)
    elif why == "file":
        put(r.path / ".github/worktrees/one", "mine\n")
    else:
        move_origin(r, other)
        if why == "diverged":
            r.commit(near__txt="near\n")
        else:
            put(r.path / "far.txt", "mine\n")
    r.git("fetch", "-q")
    before, place = r.everything(), lib.files(r.path / ".github")
    world.phorest("new", "one", cwd=r.path, code=1)
    same(r.everything(), before, "a refusal changes nothing")
    same(lib.files(r.path / ".github"), place, "what is at the place stays")

@check("new", "rule", "no-remote", "unreachable", "ahead", "current")
def new_goes_on(world, state):
    r = world.repo()
    if state != "no-remote":
        r.origin()
    if state == "unreachable":
        r.git("remote", "set-url", "origin", world.dir / "nowhere.git")
    if state == "ahead":
        r.commit(near__txt="near\n")
    a = world.phorest("new", "one", cwd=r.path)
    same(a["update"], state, "the state of main")
    same(r.git("rev-parse", "refs/heads/one"), main_of(r), "the branch starts at main")

def u_updated(r, other): move_origin(r, other)
def u_current(r, other): pass
def u_ahead(r, other): r.commit(near__txt="near\n")
def u_unreachable(r, other): r.git("remote", "set-url", "origin", r.world.dir / "nowhere.git")

def u_diverged(r, other):
    move_origin(r, other)
    r.commit(near__txt="near\n")

def u_updated_beside_an_edit(r, other):
    move_origin(r, other)
    lost.add_text(r.path / "b.txt")

def u_updated_in_a_worktree(r, other):
    u_updated(r, other)
    r.git("checkout", "-q", "-b", "side")
    r.git("worktree", "add", "-q", r.path / ".github/worktrees/m", "main")

def u_updated_checked_out_nowhere(r, other):
    u_updated(r, other)
    r.git("checkout", "-q", "-b", "side")

def u_blocked_by_an_untracked_file(r, other):
    move_origin(r, other)
    put(r.path / "far.txt", "mine\n")

def u_blocked_by_an_ignored_file(r, other):
    put(other / ".gitignore", "")
    move_origin(r, other, data__local="theirs\n")
    put(r.path / "data.local", "mine\n")

def u_blocked_by_an_ignored_folder(r, other):
    put(other / ".gitignore", "")
    move_origin(r, other, data="a file\n")
    put(r.path / "data/run.txt", "mine\n")

def u_blocked_by_an_edit(r, other):
    r.git("config", "merge.autoStash", "true")
    move_origin(r, other, b__txt="theirs\n")
    lost.add_text(r.path / "b.txt")

def u_blocked_by_a_rebase(r, other):
    r.commit(near__txt="near\n")
    r.git("push", "-q", "origin", "main")
    r.git("pull", "-q", cwd=other)
    r.git("-c", "sequence.editor=sed -i.bak s/^pick/edit/", "rebase", "-q", "-i", "HEAD~1")
    move_origin(r, other)

UPDATES = {k[2:]: v for k, v in list(globals().items()) if k.startswith("u_")}

@check("update", "live", *UPDATES)
def update_result(world, case):
    r = world.repo()
    bare, other = r.origin()
    UPDATES[case](r, other)
    result = case.split("_")[0]
    before, old = r.everything(), main_of(r)
    remote = r.git("for-each-ref", cwd=bare)
    top = r.git("rev-parse", "main", cwd=bare)
    a = world.phorest("update", code=1 if result in ("unreachable", "diverged", "blocked") else 0)
    same([(x["repo"], x["main"], x["result"]) for x in a["repos"]], [(str(r.path), "main", result)], "the answer")
    same(main_of(r), top if result == "updated" else old, "main, against the remote itself")
    same(r.git("for-each-ref", cwd=bare), remote, "nothing is pushed")
    after = r.everything()
    if result != "updated":
        for d in (before, after):
            d["refs"] = {k: v for k, v in d["refs"].items() if "/remotes/" not in k}
        return same(after, before, "nothing but the copy of the remote has changed")
    for path, entry in r.registered().items():
        edits = " M b.txt" if case.endswith("edit") else ""
        same(r.git("status", "--porcelain", cwd=path).rstrip(), edits, f"the checkout moved with its branch: {path}")

@check("update", "rule")
def update_does_every_repository(world):
    repos = {n: world.repo(n) for n in ("one", "two", "none", "bad")}
    for n in ("one", "two", "bad"):
        _, other = repos[n].origin()
        (u_diverged if n == "bad" else u_updated)(repos[n], other)
    a = world.phorest("update", code=1)
    same({os.path.basename(x["repo"]): x["result"] for x in a["repos"]}, {"one": "updated", "two": "updated", "none": "no-remote", "bad": "diverged"}, "all results")
    a = world.phorest("update", "--repo", repos["one"].path)
    same([(x["repo"], x["result"]) for x in a["repos"]], [(str(repos["one"].path), "current")], "one repository")

@check("update", "rule")
def a_remote_that_hangs_is_given_up(world):
    r = world.repo()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        r.git("remote", "add", "origin", f"git://127.0.0.1:{s.getsockname()[1]}/x")
        same(world.phorest("update", code=1)["repos"][0]["result"], "unreachable", "the result, after 30 seconds")

def twins(world, prepare):
    """The same repository twice. Commit ids are the same, since the dates are set."""
    other = World(world.dir.name + "-twin")
    pair = [world.repo("a"), other.repo("a")]
    for r in pair:
        prepare(r, r.wt("w"))
    same(pair[0].refs(), pair[1].refs(), "fixture: the twins are the same")
    return pair

def l_plain(r, w):
    r.commit(w, x__txt="x\n")
    r.commit(w, a__txt="other\n")

def l_main_moved_on(r, w):
    l_plain(r, w)
    r.commit(y__txt="y\n")

def l_same_file_both_sides(r, w):
    text = (w / "a.txt").read_text()
    r.commit(w, a__txt="first\n" + text)
    r.commit(a__txt=text + "last\n")

def l_deleted_and_renamed(r, w):
    (w / "b.txt").unlink()
    r.git("mv", "dir/c.txt", "moved.txt", cwd=w)
    r.commit(w)

def l_ignored_files_in_main(r, w):
    l_plain(r, w)
    for name in (".env", "data/run.txt", "x.local"):
        put(r.path / name, "mine\n")

def l_edit_beside_it(r, w):
    l_plain(r, w)
    lost.add_text(r.path / "b.txt")
    put(r.path / "u.txt", "mine\n")

LANDS = {k[2:]: v for k, v in list(globals().items()) if k.startswith("l_")}

@check("land", "live", *LANDS)
def land_is_a_merge_commit(world, case):
    """The twin is made by git merge --no-ff."""
    r, twin = twins(world, LANDS[case])
    try:
        w = r.path / ".github/worktrees/w"
        before, old = r.state(w), main_of(r)
        twin.git("merge", "-q", "--no-ff", "-m", "twin", "w")
        a = world.phorest("land", "w")
        same(a["commit"], main_of(r), "the commit is main")
        for what in ("%T", "%P"):
            same(r.git("log", "-1", f"--format={what}", "main"), twin.git("log", "-1", f"--format={what}", "main"), f"tree and parents, {what}")
        same(r.git("log", "-1", "--format=%P", "main").split()[0], old, "the first parent is the old main")
        mine, theirs = r.state(r.path), twin.state(twin.path)
        for part in ("index", "branch"):
            same(mine[part], theirs[part], f"{part} of the main checkout")
        same(r.git("status", "--porcelain"), twin.git("status", "--porcelain"), "the status of the main checkout")
        same({k: v[:2] for k, v in mine["files"].items()}, {k: v[:2] for k, v in theirs["files"].items()}, "the files of the main checkout")
        lost.is_gone(world, r, w, a["removed"])
        world.phorest("restore", a["removed"]["id"])
        same(r.state(w), before, "the landed worktree after a restore")
    finally:
        twin.world.close()

def s_conflict(r, w):
    lost.in_conflict(r, w, "status")

def s_ignored_file_in_the_way(r, w):
    put(w / ".gitignore", "")
    r.commit(w, data__local="theirs\n")
    put(r.path / "data.local", "mine\n")

def s_untracked_file_in_the_way(r, w):
    r.commit(w, x__txt="theirs\n")
    put(r.path / "x.txt", "mine\n")

def s_edit_in_the_way(r, w):
    r.git("config", "merge.autoStash", "true")
    r.commit(w, b__txt="theirs\n")
    lost.add_text(r.path / "b.txt")

def s_new(r, w): pass

def s_squashed(r, w): lost.finished_by_squash(r, w)

def s_detached(r, w): lost.detached_commits(r, w)

def s_unknown_main(r, w):
    r.commit(w, x__txt="x\n")
    r.git("branch", "-m", "main", "trunk")

def s_diverged(r, w):
    _, other = r.origin()
    u_diverged(r, other)
    r.git("fetch", "-q")
    r.commit(w, x__txt="x\n")

def s_main_in_a_rebase(r, w):
    r.commit(w, x__txt="x\n")
    r.commit(near__txt="near\n")
    r.git("-c", "sequence.editor=sed -i.bak s/^pick/edit/", "rebase", "-q", "-i", "HEAD~1")

STOPS = {k[2:]: v for k, v in list(globals().items()) if k.startswith("s_")}

@check("land", "rule", *STOPS)
def land_stops(world, case):
    r, w = lost.one(world)
    STOPS[case](r, w)
    if case == "conflict":
        true(r.git("merge-tree", "--write-tree", "main", "w", ok=False)[0] == "1", "fixture: git sees a conflict")
    before = r.everything()
    world.phorest("land", w, code=1)
    same(r.everything(), before, "a landing that stops changes nothing")

BLOCKS = ("untracked", "ignored", "assume_unchanged", "locked", "open_file_of_a_program", "many_together", "nested")

@check("land", "rule", *BLOCKS)
def land_is_blocked(world, name):
    """Everything that blocks a removal, but commits, stops the landing first."""
    wanted, names, extra, _, setup = lost.CASES[name]
    r, w = lost.one(world)
    r.commit(w, first__txt="first\n")
    setup(r, w)
    if name == "many_together":
        r.git("checkout", "-q", "-B", "w", cwd=w)
    before = r.everything()
    lost.named(world.phorest("land", w, code=1)["blockers"], wanted - {"commits"}, extra, names)
    same(r.everything(), before, "a blocked landing changes nothing")

@check("land", "rule")
def a_landed_one_is_only_removed(world):
    r = world.repo()
    w = r.merged("w")
    before, old = r.state(w), main_of(r)
    a = world.phorest("land", "w")
    same((a["commit"], main_of(r)), (None, old), "no second merge")
    lost.is_gone(world, r, w, a["removed"])
    world.phorest("restore", a["removed"]["id"])
    same(r.state(w), before, "the worktree after a restore")

@check("land", "live")
def a_killed_landing_goes_on_when_run_again(world):
    """git log is asked for the merges: there must be one, whatever moment the kill hits."""
    usual, rng = lib.LIMIT, random.Random(lib.OPTIONS.seed)
    for i in range(6):
        r = world.repo(f"r{i}")
        w = r.wt(f"w{i}", own=True)
        before, old, tip = r.state(w), main_of(r), r.git("rev-parse", f"w{i}")
        delay = usual * rng.uniform(0.02, 1) if i else lib.LIMIT
        took = lost.attempt(world, delay, "land", f"w{i}")
        usual = usual if i else took
        where = f"landing {i}, killed after {delay:.3f} of {usual:.3f} s"
        if w.exists():
            world.phorest("land", f"w{i}")
        same(r.git("log", "--merges", "--format=%P", "main"), f"{old} {tip}", f"{where}: one merge commit")
        same(r.git("status", "--porcelain"), "", f"{where}: the main checkout is clean")
        t, = [t for t in world.phorest("trash")["trash"] if t["repo"] == str(r.path)]
        world.phorest("restore", t["id"])
        same(r.state(w), before, f"{where}: the worktree after a restore")

@check("land", "live", "nowhere", "in another worktree")
def land_when_main_is_checked_out(world, where):
    r, w = lost.one(world)
    r.commit(w, x__txt="x\n")
    tip, old = r.git("rev-parse", "w"), main_of(r)
    r.git("checkout", "-q", "-b", "side")
    m = r.path / ".github/worktrees/m"
    if where != "nowhere":
        r.git("worktree", "add", "-q", m, "main")
    world.phorest("land", "w", cwd=r.path)
    same(r.git("log", "-1", "--format=%P", "refs/heads/main"), f"{old} {tip}", "the parents")
    same(r.git("symbolic-ref", "HEAD"), "refs/heads/side", "the main checkout stays on its branch")
    for path in [r.path] + ([m] if m.exists() else []):
        same(r.git("status", "--porcelain", cwd=path), "", f"a clean checkout: {path}")

@check("land", "live")
def land_brings_main_up_to_date_first(world):
    r, w = lost.one(world)
    bare, other = r.origin()
    r.commit(w, x__txt="x\n")
    far, tip = move_origin(r, other), r.git("rev-parse", "w")
    world.phorest("land", "w")
    same(r.git("log", "-1", "--format=%P", "main"), f"{far} {tip}", "the first parent is the new main of the remote")
    same(r.git("rev-parse", "main", cwd=bare), far, "nothing is pushed")

@check("land", "rule")
def land_goes_on_without_the_remote(world):
    r, w = lost.one(world)
    r.origin()
    r.commit(w, x__txt="x\n")
    u_unreachable(r, None)
    same(world.phorest("land", "w")["commit"], main_of(r), "main is the merge commit")

@check("land", "rule")
def land_purges_old_trash(world):
    r = world.repo()
    old, young = lost.aged(world, r, 15, 13).values()
    r.wt("w", own=True)
    a = world.phorest("land", "w")
    same([t["id"] for t in a["purged"]], [old], "what the purge names")
    same(set(lost.trash_ids(world)), {young, a["removed"]["id"]}, "what is left in the trash")

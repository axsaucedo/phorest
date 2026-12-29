"""Intents 1, 2, 4, 7, 8, 12, 13: list, go, diff, shell, and the JSON and exit codes of every command.

git is asked here in plain ways: sets of commits from git log, status without options of ours, files read by hand."""
import json, os

import lib
import lost
from lib import check, nfc, put, same, true

def listed(world, *flags, **more):
    return {nfc(w["path"]): w for w in world.phorest("list", *flags, **more)["worktrees"]}

def commits(r, *refs):
    return set(r.git("log", "--format=%H", *refs).split())

@check("list", "live")
def facts_are_what_git_says(world):
    """The reference is shown right first: the counts we made by hand are what plain git counts."""
    r = world.repo()
    w = r.wt("work")
    for i in range(3):
        r.commit(w, f"{i}", x__txt=f"{i}\n")
    for i in range(2):
        r.commit(message=f"m{i}", y__txt=f"{i}\n")
    lost.edited(r, w)
    lost.staged(r, w)
    lost.untracked(r, w)
    lost.untracked_odd_name(r, w)
    lost.untracked_folder(r, w)
    lost.ignored(r, w)
    lost.caches(r, w)
    status = [line[:2] for line in r.git("status", "--porcelain", "--ignored", "-uall", cwd=w).splitlines()]
    ahead, behind = commits(r, "work") - commits(r, "main"), commits(r, "main") - commits(r, "work")
    same((len(ahead), len(behind), status.count("??"), status.count("!!")), (3, 2, 4, 1 + 4), "fixture: git counts what we made")
    seen = listed(world)[nfc(w)]
    same({k: seen[k] for k in ("repo", "name", "branch", "head", "main_checkout", "committed", "ahead", "behind", "changed", "untracked", "ignored", "size")},
         {"repo": str(r.path), "name": "work", "branch": "work", "head": r.git("rev-parse", "HEAD", cwd=w), "main_checkout": False,
          "committed": int(r.git("log", "-1", "--format=%ct", cwd=w)), "ahead": 3, "behind": 2, "changed": 2, "untracked": 4, "ignored": 1, "size": None},
         "the facts of a worktree")

@check("list", "live")
def every_worktree_of_every_repository(world):
    """git's own list of each repository, over odd names, places outside and states."""
    a, b, far = world.repo("a"), world.repo("deep/er/b"), world.repo("far", world.dir)
    world.repo("node_modules/hidden").wt("not-seen")
    (world.root / "link").symlink_to(far.path)
    for name in ("plain", "fix/one", "über"):
        a.wt(name)
    for i, folder in enumerate(("sp ace", 'quo"te', "new\nline")):
        a.wt(f"odd{i}", at=folder)
    b.wt("outside", path=world.dir / "elsewhere")
    d = b.wt("d")
    b.git("checkout", "-q", "--detach", cwd=d)
    b.git("worktree", "lock", "--reason", "two\nlines", d)
    inside = far.wt("inside")
    want = {nfc(p) for r in (a, b) for p in list(r.registered())[1:]}
    same(len(want), 8, "fixture: git lists what we made")
    seen = listed(world)
    same(set(seen), want, "the linked worktrees")
    same(seen[nfc(d)]["branch"], None, "the branch of a detached worktree")
    names = {w["name"] for w in seen.values()}
    same({nfc(n) for n in names}, {nfc(n) for n in ("plain", "fix/one", "über", "sp ace", 'quo"te', "new\nline", "elsewhere", "d")}, "the names")
    every = listed(world, "--all")
    same(set(every), want | {nfc(a.path), nfc(b.path)}, "with the main checkouts")
    same((every[nfc(b.path)]["name"], every[nfc(b.path)]["main_checkout"]), ("b", True), "a main checkout")
    same(set(listed(world, "--repo", b.path)), {nfc(p) for p in list(b.registered())[1:]}, "one repository")
    same(set(listed(world, cwd=far.path)), want | {nfc(inside)}, "the repository of the current folder is added")
    world.extra = {"PHOREST_ROOT": f"{a.path}:{far.path}"}
    same(set(listed(world)), {nfc(p) for r in (a, far) for p in list(r.registered())[1:]}, "two folders in PHOREST_ROOT")

@check("list", "rule")
def a_lost_folder_does_not_break_the_list(world):
    r = world.repo()
    gone, clone, fine = r.wt("gone"), r.wt("clone"), r.wt("fine")
    lost.folder_gone(r, gone)
    lost.replaced_by_a_clone(r, clone)
    seen = listed(world)
    same(set(seen), {nfc(p) for p in (gone, clone, fine)}, "all are listed")
    for p in (gone, clone):
        same(lost.kinds(seen[nfc(p)]["blockers"]), {"missing"}, "the folder is missing")
        same([seen[nfc(p)][k] for k in ("changed", "untracked", "ignored")], [None] * 3, "what cannot be known is null")

@check("clean", "rule")
def a_look_at_what_is_finished_writes_nothing(world): writes_nothing(world, ["clean"], ["trash"])

@check("list", "rule")
def list_writes_nothing(world): writes_nothing(world, ["list", "--all", "--size"], ["go", "w"])

def writes_nothing(world, *commands):
    r = world.repo()
    w = r.wt("w", own=True)
    r.wt("squashed", own=True)
    r.squash("squashed")
    # A new time on a file makes a plain git status write the index.
    os.utime(w / "a.txt", (lib.DATE, lib.DATE))
    # Without times: git sets a new one on an object it finds again.
    look = lambda: {k: v[:2] for k, v in lib.files(r.path).items()}
    before = look()
    for command in commands:
        world.phorest(*command)
    same(look(), before, "every file of the repository, its git folder too")

@check("list", "live")
def busy_names_the_program(world):
    r = world.repo()
    used, free = r.wt("used"), r.wt("used-2")
    p, q = world.hold(used), world.hold(world.home, used / "a.txt")
    seen = listed(world)
    same({b["pid"] for b in seen[nfc(used)]["busy"]}, {p.pid, q.pid}, "the programs inside")
    same(seen[nfc(free)]["busy"], [], "nobody in the folder next to it")

@check("list", "live")
def size_is_what_du_says(world):
    r = world.repo()
    big, small = r.wt("big"), r.wt("small")
    put(big / "target/x", "x" * 5_000_000)
    os.link(big / "target/x", big / "target/y")
    true(5_000_000 < lib.du(big) < 6_000_000, "fixture: du counts a file with two names once", lib.du(big))
    seen = listed(world, "--size")
    for p in (big, small):
        true(abs(seen[nfc(p)]["size"] - lib.du(p)) <= 1024, f"the size, du says {lib.du(p)}", seen[nfc(p)]["size"])

def later(r, n=1):
    r.commit(message="later", **{f"later{n}__txt": "l\n"})

def h_merge_commit(r, w):
    r.commit(w, x__txt="x\n")
    r.git("merge", "-q", "--no-ff", "-m", "m", "w")
    return "merged"

def h_fast_forward(r, w):
    r.commit(w, x__txt="x\n")
    r.git("merge", "-q", "--ff-only", "w")
    return "merged"

def h_merged_then_same_lines_again(r, w):
    h_merge_commit(r, w)
    r.commit(x__txt="again\n")
    return "merged"

def h_merged_then_reverted(r, w):
    h_merge_commit(r, w)
    r.git("revert", "--no-edit", "-m", "1", "HEAD")
    return "merged"

def h_merged_on_origin_only(r, w):
    r.origin()
    r.commit(w, x__txt="x\n")
    r.git("push", "-q", "origin", "w:main", cwd=w)
    return "merged"

def h_squash(r, w):
    r.commit(w, x__txt="x\n")
    r.commit(w, y__txt="y\n")
    r.squash("w")
    return "squashed"

def h_squash_main_moved_on(r, w):
    h_squash(r, w)
    later(r)
    return "squashed"

def h_rebased(r, w):
    r.commit(w, x__txt="x\n")
    r.commit(w, y__txt="y\n")
    later(r)
    r.git("cherry-pick", "main..w")
    return "squashed"

def h_squash_reverted(r, w):
    h_squash(r, w)
    r.git("revert", "--no-edit", "HEAD")
    return "open"

def h_squash_then_more_work(r, w):
    h_squash(r, w)
    r.commit(w, z__txt="z\n")
    return "open"

def h_squash_same_lines_again(r, w):
    h_squash(r, w)
    r.commit(x__txt="again\n")
    return "open"

def h_squash_in_a_diverged_main(r, w):
    _, other = r.origin()
    r.commit(other, o__txt="o\n")
    r.git("push", "-q", cwd=other)
    r.git("fetch", "-q")
    h_squash(r, w)
    return "open"

def h_one_of_two_picked(r, w):
    r.commit(w, x__txt="x\n")
    r.commit(w, y__txt="y\n")
    r.git("cherry-pick", "w~1")
    return "open"

def h_not_merged(r, w):
    r.commit(w, x__txt="x\n")
    return "open"

def h_not_merged_with_a_tag_of_its_name(r, w):
    r.git("tag", "w", "main")
    r.git("tag", "main", r.commit(w, x__txt="x\n"))
    return "open"

def h_empty_commit(r, w):
    r.commit(w)
    return "open"

def h_work_taken_back(r, w):
    r.commit(w, x__txt="x\n")
    r.git("revert", "--no-edit", "HEAD", cwd=w)
    return "open"

def h_conflict(r, w):
    r.commit(w, a__txt="ours\n")
    r.commit(a__txt="theirs\n")
    return "open"

def h_driver_that_keeps_main(r, w):
    put(r.path / ".git/info/attributes", "* merge=ours\n")
    r.git("config", "merge.ours.driver", "true")
    return h_conflict(r, w)

def h_rebase_in_progress(r, w):
    lost.rebase_stopped(r, w)
    return "open"

def h_new(r, w):
    return "new"

def h_new_main_moved_on(r, w):
    later(r)
    return "new"

def h_new_and_forwarded(r, w):
    later(r)
    r.git("merge", "-q", "--ff-only", "main", cwd=w)
    return "new"

def h_new_from_a_merged_branch(r, w):
    r.merged("before")
    r.git("worktree", "remove", w)
    r.wt("fresh", start="before", path=w)
    return "new"

def h_detached(r, w):
    r.git("checkout", "-q", "--detach", cwd=w)
    return "detached"

def h_main(r, w):
    r.git("checkout", "-q", "-b", "side")
    r.git("checkout", "-q", "main", cwd=w)
    return "main"

def h_no_main(r, w):
    r.git("branch", "-m", "main", "trunk")
    return "unknown"

def h_origin_calls_it_trunk(r, w):
    bare, _ = r.origin()
    r.commit(w, x__txt="x\n")
    r.git("push", "-q", "origin", "w:trunk", cwd=w)
    r.git("fetch", "-q")
    r.git("remote", "set-head", "origin", "trunk")
    return "merged"

HISTORIES = {k[2:]: v for k, v in list(globals().items()) if k.startswith("h_")}

@check("list", "rule", *HISTORIES)
def state_after(world, history):
    r, w = lost.one(world)
    want = HISTORIES[history](r, w)
    if want == "squashed":
        true(commits(r, "refs/heads/w") - commits(r, "refs/heads/main"), "fixture: main does not hold the commits")
        same([r.git("show", f"refs/heads/main:{f}.txt") for f in "xy"], ["x", "y"], "fixture: main holds the work")
    if want == "merged" and history not in ("merged_on_origin_only", "origin_calls_it_trunk"):
        same(commits(r, "refs/heads/w") - commits(r, "refs/heads/main"), set(), "fixture: main holds the commits")
    seen = listed(world)[nfc(w)]
    same((seen["state"], seen["finished"]), (want, want in ("merged", "squashed")), "state and finished")
    if history == "rebase_in_progress":
        same(seen["branch"], "w", "the branch the rebase began on")
    if seen["finished"]:
        same([b for b in seen["blockers"] if b["kind"] == "commits"], [], "a finished one has no commits of its own")

PARTS = {"fix": "fix", "two": "fix-two", "sEARCH": "Search", "other": "other", "topic/pay": "other", "bank/": "other", "bank/o": "other",
         "PAY": "other", "shop/fix-": "fix-two", "bank": "main of bank"}

def shop_and_bank(world):
    a, b = world.repo("shop"), world.repo("bank")
    paths = {n: a.wt(n) for n in ("fix", "fix-two", "Search")}
    paths["other"] = b.wt("topic/pay", at="other")
    paths["main of bank"] = b.path
    return paths

@check("go", "rule", *PARTS)
def go_finds_the_one_with(world, part):
    want = nfc(shop_and_bank(world)[PARTS[part]])
    code, out, _ = world.run([lib.PHOREST, "go", part])
    same((code, nfc(out)), (0, want + "\n"), "the path and nothing else")
    same(nfc(world.phorest("go", part)["path"]), want, "the same with --json")

@check("go", "rule")
def go_does_not_guess(world):
    paths = shop_and_bank(world)
    many = world.phorest("go", "shop/", code=1)
    same({nfc(p) for p in many["matches"]}, {nfc(paths[n]) for n in ("fix", "fix-two", "Search")}, "all that match")
    same(world.phorest("go", "nothing-like-it", code=1)["matches"], [], "no match")
    code, out, _ = world.run([lib.PHOREST, "go", "shop/"])
    same((code, out), (1, ""), "without --json a failure prints nothing on stdout, or a shell would enter it")

@check("shell", "rule")
def the_shell_function_changes_the_folder(world):
    r, w = lost.one(world)
    script = f'eval "$({lib.PHOREST} shell)"; phorest go w; print -r -- "at $PWD"; phorest go nothing-like-it; print -r -- "at $PWD"'
    world.path = f"{os.path.dirname(lib.PHOREST)}:{lib.PATH}"
    _, out, err = world.run(["/bin/zsh", "-f", "-c", script])
    same([line for line in out.splitlines() if line.startswith("at ")], [f"at {w}"] * 2, f"the folder after phorest go {err}")

@check("diff", "live")
def diff_is_what_git_says(world):
    r = world.repo()
    r.commit(gone__txt="1\n2\n")
    w = r.wt("w")
    start = r.git("rev-parse", "main")
    first, second = r.commit(w, "one", x__txt="x1\nx2\n"), r.commit(w, "two: ü", a__txt="short\n")
    (w / "bin").write_bytes(b"\0\1\2")
    (w / "gone.txt").unlink()
    r.git("mv", "dir/c.txt", "moved.txt", cwd=w)
    r.commit(w, "three")
    r.commit(message="main moves on", later__txt="l\n")
    lost.add_text(w / "b.txt")
    lost.staged(r, w)
    lost.untracked_odd_name(r, w)
    lost.ignored(r, w)
    before = r.everything()
    a = world.phorest("diff", "w")
    same(r.everything(), before, "a diff changes nothing")
    same(a["base"], start, "the base is where the branch left main")
    log = dict(line.split(" ", 1) for line in r.git("log", "--format=%H %s", "main..w").splitlines())
    true(len(log) == 3 and first in log and second in log, "fixture: git counts our three commits")
    same({c["commit"]: c["subject"] for c in a["commits"]}, log, "the commits")
    want = {}
    for line in r.git("diff", "-M", "--numstat", start, cwd=w).splitlines():
        added, deleted, path = line.split("\t")
        want[path.split(" => ")[-1]] = [None if n == "-" else int(n) for n in (added, deleted)]
    same(want, {"a.txt": [1, 9], "b.txt": [1, 0], "bin": [None, None], "gone.txt": [0, 2], "moved.txt": [0, 0], "n.txt": [1, 0], "x.txt": [2, 0]}, "fixture: git counts our lines")
    files = {nfc(f["path"]): f for f in a["files"]}
    odd = nfc('sp ace "é".txt')
    same({p: f["status"] for p, f in files.items()}, {"a.txt": "M", "b.txt": "M", "bin": "A", "gone.txt": "D", "moved.txt": "R", "n.txt": "A", "x.txt": "A", odd: "?"}, "the files")
    same({p: [files[p]["added"], files[p]["deleted"]] for p in want}, want, "the lines")

@check("diff", "live")
def the_patch_makes_the_same_files(world):
    """git apply is the judge: the patch turns the start of the branch into the worktree."""
    r, w = lost.one(world)
    r.commit(w, a__txt="short\n", x__txt="x\n")
    r.git("mv", "dir/c.txt", "moved.txt", cwd=w)
    lost.add_text(w / "b.txt")
    lost.untracked_folder(r, w)
    code, out, err = world.run([lib.PHOREST, "diff", "w", "--patch"])
    same(code, 0, f"exit code {err}")
    look = lambda path: {k: v[:2] for k, v in lib.files(path).items() if k != ".git" and v[1] != "folder"}
    for name, patch in {"text": out, "json": world.phorest("diff", "w", "--patch")["patch"]}.items():
        other = r.wt(name)
        r.git("apply", put(world.dir / name, patch), cwd=other)
        same(look(other), look(w), f"the files after git apply, {name}")

COMMANDS = {"go": ["go", "nobody"], "diff": ["diff", "nobody"], "remove": ["remove", "nobody"], "restore": ["restore", "nobody"], "land": ["land", "nobody"]}

@check("json", "rule", *COMMANDS)
def failure_is_one_document(world, command):
    lost.one(world)
    world.phorest(*COMMANDS[command], code=1)

@check("json", "rule", "wrong-word", "list --wrong", "remove", "go", "new", "land", "diff", "restore", "trash --purge --days soon", "trash --days 3", "clean w")
def wrong_usage_is_exit_2(world, line):
    r, _ = lost.one(world)
    before = r.everything()
    world.phorest(*line.split(), code=2)
    same(world.run([lib.PHOREST, *line.split()])[0], 2, "without --json the exit code is the same")
    same(r.everything(), before, "wrong usage changes nothing")

@check("json", "rule")
def nothing_to_show_is_still_a_document(world):
    same(world.phorest("list"), {"worktrees": []}, "list without a repository")
    same(world.phorest("trash"), {"trash": [], "purged": []}, "trash without a repository")
    same(world.phorest("clean"), {"finished": [], "kept": [], "removed": [], "purged": []}, "clean without a repository")
    same(world.phorest("update"), {"repos": []}, "update without a repository")

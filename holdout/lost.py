"""ADR-001: nothing goes away unnamed, and what went away comes back. Commands remove, clean, trash, restore, purge."""
import os, random, shutil, signal, subprocess, time
from pathlib import Path

import lib
from lib import DAY, NOW, World, check, files, nfc, put, same, true

@check("remove", "rule")
def a_real_program_then_a_real_kill(world):
    """The ordinary bad day, before any made up case: a program sits in the folder, and later phorest itself is killed."""
    r = world.repo()
    w = r.merged("w")
    put(w / "data/run.log", "a week\n")
    tail = subprocess.Popen(["/usr/bin/tail", "-f", "data/run.log"], cwd=w, env=world.env(), stdout=subprocess.PIPE)
    world.procs.append(tail)
    true(tail.stdout.readline() == b"a week\n", "fixture: tail runs")
    before = r.everything()
    for command in (["remove", "w"], ["remove", "w", "--force"]):
        true("busy" in kinds(world.phorest(*command, code=1)["blockers"]), f"{command} is refused as busy")
    same(world.phorest("clean", "--yes")["removed"], [], "clean leaves it alone")
    same(r.everything(), before, "nothing changed while the program runs")
    tail.kill()
    tail.wait()
    attempt(world, 0.3, "remove", "w", "--force")
    if r.everything() != before:
        ids = trash_ids(world) or [world.phorest("remove", w, "--force")["removed"]["id"]]
        world.phorest("restore", ids[0])
    same(r.everything(), before, "all is there after a kill and a restore")
    comes_back(world, r, remove(world, r, w, "--force")["removed"], before)

CASES = {}

def case(kinds, names=(), extra=(), force=True):
    """A worktree w in a repo r that must be refused for exactly these kinds. 'extra' may be named as well."""
    def add(fn):
        CASES[fn.__name__] = (set(kinds.split()), names, set(extra), force, fn)
        return fn
    return add

def add_text(path, text="more\n"):
    with open(path, "a") as f:
        f.write(text)

@case("changed", ["a.txt"])
def edited(r, w): add_text(w / "a.txt")

@case("changed", ["n.txt"])
def staged(r, w):
    put(w / "n.txt", "new\n")
    r.git("add", "n.txt", cwd=w)

@case("changed", ["a.txt"])
def only_in_the_index(r, w):
    before = (w / "a.txt").read_text()
    add_text(w / "a.txt")
    r.git("add", "a.txt", cwd=w)
    (w / "a.txt").write_text(before)

@case("changed", ["a.txt"])
def deleted(r, w): (w / "a.txt").unlink()

@case("changed", ["b.txt"])
def mode_git_is_told_to_ignore(r, w):
    r.git("config", "core.fileMode", "false")
    (w / "b.txt").chmod(0o755)

@case("changed", ["logs/kept.txt"])
def edited_in_ignored_folder(r, w): add_text(w / "logs/kept.txt")

@case("untracked", ["u.txt"])
def untracked(r, w): put(w / "u.txt", "u\n")

@case("untracked", ["new/one.txt", "new/deep/two.txt"])
def untracked_folder(r, w):
    put(w / "new/one.txt", "1\n")
    put(w / "new/deep/two.txt", "2\n")

@case("untracked", ["u.txt"])
def untracked_hidden_by_a_setting(r, w):
    r.git("config", "status.showUntrackedFiles", "no")
    put(w / "u.txt", "u\n")

@case("untracked", ['sp ace "é".txt'])
def untracked_odd_name(r, w): put(w / 'sp ace "é".txt', "u\n")

@case("untracked", ["nest"])
def untracked_repository(r, w):
    r.git("init", "-q", w / "nest")
    r.commit(w / "nest", a__txt="only here\n")

@case("untracked", ["__pycache__"])
def cache_name_git_does_not_ignore(r, w): put(w / "__pycache__/x", "x\n")

@case("ignored", [".env"])
def ignored(r, w): put(w / ".env", "test value\n")

@case("ignored", ["data"])
def ignored_folder(r, w): put(w / "data/deep/run.txt", "a week\n")

@case("ignored", ["data"])
def cache_in_ignored_folder(r, w): put(w / "data/node_modules/x.js", "x\n")

@case("ignored", ["logs"])
def ignored_beside_tracked(r, w): put(w / "logs/run.txt", "a week\n")

@case("ignored", ["notes.md"])
def ignored_by_exclude(r, w):
    add_text(r.path / ".git/info/exclude", "notes.md\n")
    put(w / "notes.md", "n\n")

@case("ignored", ["notes.md"])
def ignored_by_the_owners_settings(r, w):
    put(r.world.dir / "excludes", "notes.md\n")
    add_text(r.world.config, f"[core]\nexcludesFile={r.world.dir / 'excludes'}\n")
    put(w / "notes.md", "n\n")

@case("ignored", ["target"])
def link_with_a_cache_name(r, w): (w / "target").symlink_to(r.world.home)

@case("ignored", ["target"])
def file_with_a_cache_name(r, w): put(w / "target", "a file\n")

@case("ignored", ["data"])
def repository_in_ignored_folder(r, w):
    r.git("init", "-q", w / "data/nest")
    r.commit(w / "data/nest", a__txt="only here\n")

@case("hidden", ["a.txt"])
def skip_worktree(r, w):
    r.git("update-index", "--skip-worktree", "a.txt", cwd=w)
    add_text(w / "a.txt")

@case("hidden", ["a.txt"])
def assume_unchanged(r, w):
    r.git("update-index", "--assume-unchanged", "a.txt", cwd=w)
    add_text(w / "a.txt")

@case("commits")
def own_commits(r, w): r.commit(w, own__txt="own\n")

@case("commits")
def own_commits_pushed(r, w):
    r.origin()
    r.commit(w, own__txt="own\n")
    r.git("push", "-q", "-u", "origin", "w", cwd=w)

@case("commits")
def detached_commits(r, w):
    r.git("checkout", "-q", "--detach", cwd=w)
    r.commit(w, own__txt="own\n")

@case("commits")
def commit_on_a_ref_of_its_own(r, w):
    r.git("update-ref", "refs/worktree/keep", r.git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "own"), cwd=w)

@case("operation", extra=["commits"])
def rebase_stopped(r, w):
    r.commit(w, one__txt="1\n")
    r.commit(w, two__txt="2\n")
    r.git("-c", "sequence.editor=sed -i.bak s/^pick/edit/", "rebase", "-q", "-i", "HEAD~2", cwd=w)

def in_conflict(r, w, *command):
    """main and w change the same line, then the command stops half way."""
    text = (w / "a.txt").read_text()
    r.commit(w, a__txt=text.replace("line 1\n", "ours\n"))
    r.commit(a__txt=text.replace("line 1\n", "theirs\n"))
    r.git(*command, cwd=w, ok=False)

@case("operation changed", ["a.txt"], ["commits"])
def merge_conflict(r, w): in_conflict(r, w, "merge", "main")

@case("operation", extra=["commits"])
def am_stopped(r, w):
    in_conflict(r, w, "status")
    patch = put(r.world.dir / "patch", r.git("format-patch", "-1", "--stdout", "main") + "\n")
    true(r.git("am", "-q", patch, cwd=w, ok=False)[0] != "0", "fixture: git am stops")

@case("operation changed", ["a.txt"], ["commits"])
def cherry_pick_conflict(r, w): in_conflict(r, w, "cherry-pick", "main")

@case("operation changed", ["a.txt"], ["commits"])
def rebase_conflict(r, w): in_conflict(r, w, "rebase", "main")

@case("operation", extra=["changed", "commits"])
def revert_in_progress(r, w):
    r.commit(w, a__txt="other\n")
    r.git("revert", "--no-commit", "HEAD", cwd=w)
    true(r.git("rev-parse", "-q", "--verify", "REVERT_HEAD", cwd=w), "fixture: a revert is in progress")

@case("operation")
def bisect(r, w):
    for i in range(4):
        r.commit(x__txt=f"{i}\n")
    r.git("merge", "-q", "--ff-only", "main", cwd=w)
    r.git("bisect", "start", "HEAD", "HEAD~4", cwd=w)

def with_submodule(r, w):
    sub = r.world.repo("sub", r.world.dir)
    r.git("submodule", "--quiet", "add", sub.path, "sub", cwd=w)
    r.commit(w)
    r.git("merge", "-q", "--ff-only", "w")

@case("submodule", ["sub"])
def submodule_clean(r, w): with_submodule(r, w)

@case("submodule", ["sub"], ["changed"])
def submodule_with_own_work(r, w):
    with_submodule(r, w)
    r.git("config", "submodule.sub.ignore", "all")
    put(w / "sub/.env", "test value\n")
    r.commit(w / "sub", own__txt="own\n")

@case("changed untracked ignored hidden commits", ["a.txt", "u.txt", ".env", "b.txt"])
def many_together(r, w):
    r.git("checkout", "-q", "--detach", cwd=w)
    own_commits(r, w)
    r.git("update-index", "--skip-worktree", "b.txt", cwd=w)
    for f in ("a.txt", "b.txt"):
        add_text(w / f)
    put(w / "u.txt", "u\n")
    put(w / ".env", "test value\n")

@case("busy", force=False)
def folder_of_a_program(r, w): r.world.hold(w / "dir")

@case("busy", force=False)
def open_file_of_a_program(r, w): r.world.hold(r.world.home, w / "a.txt")

@case("busy untracked", ["u.txt"], force=False)
def busy_and_untracked(r, w):
    put(w / "u.txt", "u\n")
    r.world.hold(w)

@case("locked", force=False)
def locked(r, w): r.git("worktree", "lock", "--reason", 'mine\n"trash"', w)

@case("nested", extra=["untracked", "ignored"], force=False)
def nested(r, w): r.wt("inner", path=w / "in")

@case("nested ignored", ["data"], force=False)
def nested_in_ignored_folder(r, w): r.wt("inner", path=w / "data/in")

@case("main nested", [".github/worktrees/w"], ["ignored"], force=False)
def main_checkout(r, w): return r.path

@case("main", force=False)
def branch_main_elsewhere(r, w):
    r.git("checkout", "-q", "-b", "side")
    r.git("checkout", "-q", "main", cwd=w)

@case("missing", force=False)
def folder_gone(r, w):
    shutil.rmtree(w)
    return "w"

@case("missing", force=False)
def replaced_by_a_folder(r, w):
    shutil.rmtree(w)
    put(w / "other.txt", "not a worktree\n")

@case("missing", force=False)
def replaced_by_a_clone(r, w):
    shutil.rmtree(w)
    r.git("clone", "-q", r.path, w)

@case("unknown", force=False)
def lsof_fails(r, w):
    fake = put(r.world.dir / "bin/lsof", f"#!/bin/sh\ntouch {r.world.dir}/asked\nexit 1\n")
    fake.chmod(0o755)
    r.world.path = f"{fake.parent}:{lib.PATH}"

def kinds(blockers):
    return {b["kind"] for b in blockers}

def named(blockers, wanted, allowed, names):
    got = kinds(blockers)
    true(wanted <= got <= wanted | allowed, f"the kinds {sorted(wanted)} are named, and no others", blockers)
    every = [nfc(n) for b in blockers for n in b["names"]]
    for name in names:
        true(any(name in n for n in every), f"{name} is named", blockers)

def refused(world, r, target, wanted, allowed=set(), names=(), flags=()):
    before = r.everything()
    a = world.phorest("remove", target, *flags, code=1)
    named(a["blockers"], wanted, allowed, names)
    same(r.everything(), before, "a refusal changes nothing")

def trash_ids(world):
    return [t["id"] for t in world.phorest("trash")["trash"]]

def is_gone(world, r, path, t):
    """The worktree left its place, its branch is deleted, and it is in the trash."""
    true(not os.path.lexists(path), f"{path} is gone after a removal")
    true(f"refs/heads/{t['branch']}" not in r.refs(), f"the branch {t['branch']} is deleted")
    true(t["id"] in trash_ids(world), "the removed worktree is in the trash")

def remove(world, r, path, *flags, target=None):
    a = world.phorest("remove", target or path, *flags)
    is_gone(world, r, path, a["removed"])
    return a

def comes_back(world, r, t, before):
    a = world.phorest("restore", t["id"])
    same(nfc(a["path"]), nfc(t["path"]), "the path of the restored worktree")
    same(a["branch"], t["branch"], "the branch of the restored worktree")
    same(r.everything(), before, "the repository after a restore is as it was before the removal")

def one(world):
    r = world.repo()
    return r, r.wt("w")

@check("remove", "rule", *CASES)
def blocked(world, name):
    wanted, names, extra, force, setup = CASES[name]
    r, w = one(world)
    target = setup(r, w) or w
    refused(world, r, target, wanted, extra, names)
    if name == "lsof_fails":
        true((world.dir / "asked").exists(), "lsof is run from PATH, else this check says nothing")
    if not force:
        return refused(world, r, target, wanted, extra, names, ["--force"])
    before = r.everything()
    a = remove(world, r, w, "--force")
    named(a["forced"], wanted, extra, names)
    comes_back(world, r, a["removed"], before)

@check("remove", "rule")
def callers_own_shell_blocks(world):
    r, w = one(world)
    before = r.everything()
    code, out, _ = world.run(["/bin/sh", "-c", f"'{lib.PHOREST}' remove w --force --json; exit $?"], cwd=w)
    true(code == 1 and '"busy"' in out, "a removal from a shell inside the worktree is refused as busy", out)
    same(r.everything(), before, "a refusal changes nothing")

def caches(r, w):
    for name in ("target/debug/x", "node_modules/m/i.js", ".venv/bin/p", "dir/target/x"):
        put(w / name, "cache\n")

def sparse(r, w):
    r.git("sparse-checkout", "set", "--no-cone", "/*", "!/dir/", cwd=w)
    true(not (w / "dir").exists(), "fixture: the folder is left out")

def commit_on_other_branch(r, w):
    r.commit(w, own__txt="own\n")
    r.git("branch", "keep", "w")

def commit_with_a_tag(r, w):
    r.git("checkout", "-q", "--detach", cwd=w)
    r.git("tag", "keep", r.commit(w, own__txt="own\n"))

def venv_that_ignores_itself(r, w):
    r.commit(w, __gitignore="")
    r.git("merge", "-q", "--ff-only", "w")
    put(w / ".venv/.gitignore", "*\n")
    put(w / ".venv/bin/python", "x\n")

def finished_by_squash(r, w):
    r.commit(w, own__txt="own\n")
    r.squash("w")

def merged_on_origin_only(r, w):
    _, other = r.origin()
    r.commit(w, own__txt="own\n")
    r.git("push", "-q", "origin", "w:main", cwd=w)

FREE = {f.__name__: f for f in (caches, sparse, commit_on_other_branch, commit_with_a_tag, venv_that_ignores_itself,
                                finished_by_squash, merged_on_origin_only)}

@check("remove", "rule", *FREE)
def not_blocked(world, name):
    r, w = one(world)
    FREE[name](r, w)
    before = r.everything()
    a = remove(world, r, w)
    same(a["forced"], [], "nothing had to be forced")
    comes_back(world, r, a["removed"], before)

@check("remove", "rule", "folder", "branch", "repo/name", "path")
def name_of_a_worktree(world, how):
    r, w = one(world)
    r.git("branch", "-m", "w", "topic/w")
    other = world.repo("other").wt("else")
    before = r.everything()
    a = remove(world, r, w, target={"folder": "w", "branch": "topic/w", "repo/name": "repo/w", "path": w}[how])
    same((nfc(a["removed"]["path"]), a["removed"]["branch"]), (nfc(w), "topic/w"), "what was removed")
    comes_back(world, r, a["removed"], before)

FORMS = {"option first": "remove --force w", "json first": "--json remove w --force", "relative path": "remove .github/worktrees/w --force",
         "dot path": "remove ./dir/../.github/worktrees/w --force", "trailing slash": "remove {w}/ --force", "through a link": "remove {link}/w --force",
         "a link to it": "remove {link}/w-link --force", "a folder inside it": "remove {w}/dir --force", "two dashes": "remove --force -- w",
         "name in another case": "remove W --force", "branch in another case": "remove TOPIC/w --force", "path in another case": "remove {link}/W --force"}

@check("remove", "rule", *FORMS)
def form_of_use(world, form):
    """A folder inside a worktree is not the worktree. Letter case counts in names and branches, in a path the file system decides."""
    r, w = one(world)
    r.git("branch", "-m", "w", "topic/w")
    r.wt("w2")
    put(w / ".env", "test value\n")
    link = world.dir / "link"
    link.symlink_to(w.parent)
    (w.parent / "w-link").symlink_to(w)
    wrong = "inside" in form or "case" in form and not (form.startswith("path") and (link / "W").exists())
    before = r.everything()
    args = [a.format(w=w, link=link) for a in FORMS[form].split()]
    code, out, err = world.run([lib.PHOREST, "--json", *(a for a in args if a != "--json")], cwd=r.path)
    same(code, 1 if wrong else 0, f"the exit code of {form}: {out}{err}")
    true(link.is_symlink() and (w.parent / "w-link").is_symlink(), "the links stay")
    if code:
        return same(r.everything(), before, "a refused form changes nothing")
    t, = world.phorest("trash")["trash"]
    is_gone(world, r, w, t)
    comes_back(world, r, t, before)

@check("remove", "rule", "subfolder of main", "another worktree", "outside")
def remove_and_restore_from(world, place):
    r, w = one(world)
    other = r.wt("other")
    cwd = {"subfolder of main": r.path / "dir", "another worktree": other / "dir", "outside": world.home}[place]
    before = r.everything()
    t = world.phorest("remove", "w", cwd=cwd)["removed"]
    is_gone(world, r, w, t)
    world.phorest("restore", t["id"], cwd=cwd)
    same(r.everything(), before, "the repository after both")

@check("purge", "rule")
def wrong_days_delete_nothing(world):
    r = world.repo()
    i = aged(world, r, 100)[100]
    for line in ("--days 0", "--purge --days -1", "--purge --days 1.5", "--purge --days soon"):
        world.phorest("trash", *line.split(), code=2)
        same(trash_ids(world), [i], f"{line} is wrong usage and deletes nothing")

@check("remove", "rule")
def name_of_two_worktrees(world):
    repos = [world.repo("one"), world.repo("two")]
    for r in repos:
        r.wt("same")
    before = [r.everything() for r in repos]
    world.phorest("remove", "same", "--force", code=1)
    world.phorest("remove", "sam", "--force", code=1)
    same([r.everything() for r in repos], before, "an unclear or partial name changes nothing")

@check("remove", "rule")
def a_removal_leaves_the_rest_alone(world):
    r, w = one(world)
    side = r.wt("side", own=True)
    put(side / ".env", "test value\n")
    put(r.path / "u.txt", "u\n")
    add_text(r.path / "a.txt")
    r.git("stash", "push", "-q", "--", "a.txt")
    add_text(r.path / "b.txt")
    before = r.everything()
    remove(world, r, w)
    after = r.everything()
    for d in (before, after):
        d["worktrees"] = {p: d["worktrees"][p] for p in (str(r.path), str(side))}
    before["refs"].pop("refs/heads/w")
    before["reflogs"].pop("w")
    before.pop(str(w))
    main = before[str(r.path)]
    main["status"] = main["status"].replace("! .github/worktrees/w/\0", "")
    after = {k: v for k, v in after.items() if "worktree-trash" not in k}
    same(after, before, "everything but the removed worktree")

def finished_mix(world):
    """Finished ones that may go, finished ones that must stay, and one that is not finished."""
    r = world.repo()
    w = {n: r.merged(n) for n in ("plain", "dirty", "recent", "locked", "busy")}
    w["squashed"] = r.wt("squashed", own=True)
    r.squash("squashed")
    w["open"], w["new"] = r.wt("open", own=True), r.wt("new")
    put(w["dirty"] / ".env", "test value\n")
    r.commit(w["recent"], "now", date=NOW, now__txt="n\n")
    r.git("merge", "-q", "--no-ff", "-m", "again", "recent")
    r.git("worktree", "lock", w["locked"])
    world.hold(w["busy"])
    return r, w

@check("clean", "rule")
def clean_lists_and_changes_nothing(world):
    r, w = finished_mix(world)
    before = r.everything()
    a = world.phorest("clean")
    same(sorted(x["name"] for x in a["finished"]), ["plain", "squashed"], "the finished ones that may go")
    seen = {x["name"]: kinds(x["blockers"]) for x in a["kept"]}
    same(seen, {"dirty": {"ignored"}, "recent": {"recent"}, "locked": {"locked"}, "busy": {"busy"}}, "the finished ones that stay")
    same(a["removed"], [], "nothing is removed without --yes")
    same(r.everything(), before, "clean without --yes changes nothing")

@check("clean", "rule")
def clean_removes_only_what_may_go(world):
    r, w = finished_mix(world)
    before = {n: r.state(p) for n, p in w.items()}
    gone = {t["branch"]: t for t in world.phorest("clean", "--yes")["removed"]}
    same(sorted(gone), ["plain", "squashed"], "what was removed")
    for name, path in w.items():
        if name in gone:
            is_gone(world, r, path, gone[name])
            world.phorest("restore", gone[name]["id"])
        same(r.state(path), before[name], f"{name} after the clean-up, and a restore where it was removed")

@check("trash", "rule")
def trash_tells_what_it_holds(world):
    r, w = one(world)
    put(w / "u.txt", "u" * 300000)
    d = r.wt("d")
    r.git("checkout", "-q", "--detach", cwd=d)
    heads = {p: r.git("rev-parse", "HEAD", cwd=p) for p in (w, d)}
    for p in (w, d):
        a = world.phorest("remove", p, "--force")
        same(a["removed"]["size"], None, "size is null outside of trash")
    listed = {nfc(t["path"]): t for t in world.phorest("trash")["trash"]}
    same(set(listed), {nfc(w), nfc(d)}, "the paths in the trash")
    for p, branch in ((w, "w"), (d, None)):
        t = listed[nfc(p)]
        same((nfc(t["repo"]), t["branch"], t["head"]), (nfc(r.path), branch, heads[p]), "repo, branch and head")
        folder = r.path / ".git/worktree-trash" / str(t["id"])
        true(folder.is_dir(), "the folder lies in worktree-trash/ID of the git folder", os.listdir(r.path / ".git"))
        true(abs(t["size"] - lib.du(folder)) <= 1024, f"the size is what du counts, {lib.du(folder)}", t["size"])
    seen = [x["path"] for x in world.phorest("list", "--all")["worktrees"]]
    same([nfc(p) for p in seen], [nfc(r.path)], "the list does not show the trash")
    same(r.git("status", "--porcelain"), "", "the trash does not show in the status of main")

ATTACKS = {"prune": [["worktree", "prune"]], "gc": [["gc", "-q", "--prune=now"]], "clean": [["clean", "-ffdxq"]],
           "prune and gc": [["worktree", "prune", "--expire=now"], ["gc", "-q", "--prune=now"]]}

@check("restore", "rule", *ATTACKS, "same names used again")
def restore_after_an_attack(world, attack):
    r, w = one(world)
    r.commit(w, own__txt="first\n")
    amended = r.git("rev-parse", "HEAD", cwd=w)
    put(w / "own.txt", "second\n")
    r.git("commit", "-q", "--amend", "-am", "amended", cwd=w)
    many_together(r, w)
    only_in_the_index(r, w)
    (w / "run.sh").chmod(0o700)
    (w / "dangling").symlink_to("nowhere")
    (w / "empty").mkdir()
    put(w / "data/sealed/x", "x\n")
    (w / "data/sealed").chmod(0o500)
    r.git("checkout", "-q", "-B", "w", cwd=w)
    before = r.everything()
    t = remove(world, r, w, "--force")["removed"]
    for command in ATTACKS.get(attack, []):
        r.git(*command)
    if attack not in ATTACKS:
        r.wt("w", own=True)
        now = r.everything()
        world.phorest("restore", t["id"], code=1)
        same(r.everything(), now, "a refused restore changes nothing")
        r.git("worktree", "remove", "--force", w)
        r.git("branch", "-q", "-D", "w")
    comes_back(world, r, t, before)
    r.git("gc", "-q", "--prune=now")
    r.git("cat-file", "-e", amended)
    same(trash_ids(world), [], "the trash after the restore")

def a_file(r, w): put(w, "mine\n")
def a_folder(r, w): put(w / "mine.txt", "mine\n")
def an_empty_folder(r, w): w.mkdir()
def a_dangling_link(r, w): w.symlink_to("nowhere")
def the_branch(r, w): r.git("branch", "w", r.commit(z__txt="z\n"))

TAKEN = {f.__name__: f for f in (a_file, a_folder, an_empty_folder, a_dangling_link, the_branch)}

@check("restore", "rule", *TAKEN)
def restore_refuses_when_taken_by(world, what):
    r, w = one(world)
    own_commits(r, w)
    before = r.state(w)
    t = remove(world, r, w, "--force")["removed"]
    TAKEN[what](r, w)
    now, place = r.everything(), files(w.parent)
    world.phorest("restore", t["id"], code=1)
    same(r.everything(), now, "a refused restore changes nothing")
    same(files(w.parent), place, "what is at the place stays")
    if what == "the_branch":
        r.git("branch", "-q", "-D", "w")
    elif w.is_symlink() or w.is_file():
        w.unlink()
    else:
        shutil.rmtree(w)
    world.phorest("restore", t["id"])
    same(r.state(w), before, "the worktree, once the place is free")

@check("restore", "rule")
def restore_when_the_branch_is_back_at_the_same_commit(world):
    r, w = one(world)
    before = r.everything()
    t = remove(world, r, w)["removed"]
    r.git("branch", "w", t["head"])
    world.phorest("restore", t["id"])
    after = r.everything()
    # Whose reflog a branch made by hand keeps is not said.
    for d in (before, after):
        d.pop("reflogs")
    same(after, before, "the repository after the restore")

@check("restore", "rule", "merged", "squashed")
def a_finished_one_is_finished_again(world, how):
    r = world.repo()
    w = r.merged("w") if how == "merged" else r.wt("w", own=True)
    if how == "squashed":
        r.squash("w")
    before = r.everything()
    for _ in range(2):
        t = remove(world, r, w)["removed"]
        comes_back(world, r, t, before)
        same([(x["state"], x["finished"]) for x in world.phorest("list")["worktrees"]], [(how, True)], "the state after a restore")

@check("restore", "live")
def a_rebase_goes_on_after_a_restore(world):
    r, w = one(world)
    rebase_stopped(r, w)
    tree = r.git("rev-parse", "refs/heads/w^{tree}")
    t = world.phorest("remove", w, "--force")["removed"]
    world.phorest("restore", t["id"])
    r.git("rebase", "--continue", cwd=w)
    r.git("rebase", "--continue", cwd=w)
    same(r.git("symbolic-ref", "HEAD", cwd=w), "refs/heads/w", "git ends the rebase on its branch")
    same(r.git("rev-parse", "HEAD^{tree}", cwd=w), tree, "git rebases to the same tree")

def reason_file(r, t):
    """git's file with the lock reason of a trashed worktree, found through the folder it is registered with."""
    for entry in (r.path / ".git/worktrees").iterdir():
        if f"worktree-trash/{t['id']}/" in (entry / "gitdir").read_text():
            return entry / "locked"
    raise lib.Wrong(f"no registered worktree for the trash {t['id']}")

def older(text, t, days):
    """The lock reason with its time moved back. The time may be in seconds or finer."""
    stamp = str(t["time"])
    true(stamp in text, f"the lock reason holds the time {stamp}", text)
    second = 10 ** max(0, len(stamp.split(".")[0]) - 10)
    return text.replace(stamp, str(int(float(stamp)) - days * DAY * second))

def aged(world, r, *ages):
    """Trash of these ages in days. All are removed before the first is aged, since every removal purges."""
    made = {days: world.phorest("remove", r.wt(f"d{days}"))["removed"] for days in ages}
    for days, t in made.items():
        f = reason_file(r, t)
        f.write_text(older(f.read_text(), t, days))
    return {days: t["id"] for days, t in made.items()}

@check("purge", "rule", "default", "--days 6", "--days 0", "after remove", "after clean")
def purge_takes_only_old_trash(world, how):
    r, other = world.repo(), world.repo("other")
    ids = aged(world, r, 1, 5, 13, 15, 40)
    far = aged(world, other, 30)[30]
    live = {p: r.state(p) for p in (r.wt("live", own=True), r.wt("mine"))}
    r.git("worktree", "lock", r.path / ".github/worktrees/mine")
    lost = r.wt("lost")
    shutil.rmtree(lost)
    stray = put(r.path / ".git/worktree-trash/not-ours/x", "x\n")
    limit = {"--days 6": 6, "--days 0": 0}.get(how, 14)
    if how == "after remove":
        a = world.phorest("remove", r.wt("one-more"))
    elif how == "after clean":
        r.merged("one-more")
        a = world.phorest("clean", "--yes")
    else:
        a = world.phorest("trash", "--purge", *([] if how == "default" else how.split()))
        ids["far"] = far
    gone = {i for n, i in ids.items() if n == "far" or n > limit}
    same({t["id"] for t in a["purged"]}, gone, "what the purge names")
    left = set(trash_ids(world))
    true(not left & gone, "the old trash is gone", left)
    true({i for i in ids.values()} - gone <= left, "the young trash stays", left)
    same(far in left, "far" not in ids, "trash of a repository that was not touched stays")
    for i in gone - {far}:
        true(not (r.path / ".git/worktree-trash" / str(i)).exists(), "the folder of old trash is deleted")
    same({p: r.state(p) for p in live}, live, "live worktrees after a purge")
    true(stray.exists(), "a folder in the trash that is not ours stays")
    true(str(lost) in r.registered(), "a missing worktree stays registered")

@check("purge", "rule")
def purge_takes_a_sealed_folder(world):
    r, w = one(world)
    put(w / "data/sealed/x", "x\n")
    (w / "data/sealed").chmod(0o500)
    t = remove(world, r, w, "--force")["removed"]
    same([x["id"] for x in world.phorest("trash", "--purge", "--days", "0")["purged"]], [t["id"]], "what the purge names")
    true(not (r.path / ".git/worktree-trash" / str(t["id"])).exists(), "the folder is deleted")
    same(list(r.registered()), [str(r.path)], "git's list after the purge")

@check("trash", "rule")
def trash_without_purge_deletes_nothing(world):
    r = world.repo()
    i = aged(world, r, 100)[100]
    for _ in range(2):
        a = world.phorest("trash")
        same(([t["id"] for t in a["trash"]], a["purged"]), ([i], []), "old trash is listed and stays")

def cut_off(world):
    """A removal that died after its lock, long ago: our reason, an old time, the folder at its place."""
    r, w = one(world)
    own_commits(r, w)
    put(w / ".env", "test value\n")
    t = remove(world, r, w, "--force")["removed"]
    text = older(reason_file(r, t).read_text(), t, 40)
    world.phorest("restore", t["id"])
    before = r.everything()
    put(r.path / ".git/worktrees/w/locked", text)
    return r, w, t, before

@check("purge", "rule", "default", "--days 0", "after remove")
def purge_never_takes_a_cut_off_removal(world, how):
    r, w, t, _ = cut_off(world)
    now = r.state(w)
    a = world.phorest("remove", r.wt("x")) if how == "after remove" else world.phorest("trash", "--purge", *how.split()[how == "default":])
    same(a["purged"], [], "nothing is purged")
    same(r.state(w), now, "the live worktree stays")
    same(trash_ids(world), [] if how != "after remove" else [a["removed"]["id"]], "it is not trash")
    true("w" in [x["name"] for x in world.phorest("list")["worktrees"]], "it is listed")

@check("remove", "rule")
def a_cut_off_removal_is_removed_again(world):
    r, w, _, before = cut_off(world)
    refused(world, r, w, {"commits", "ignored"}, names=[".env"])
    a = remove(world, r, w, "--force")
    same(a["purged"], [], "the old time does not get it purged")
    world.phorest("trash", "--purge")
    comes_back(world, r, a["removed"], before)

@check("restore", "rule", "removal, by its ID", "removal, by its name", "restore, by its name")
def a_cut_off_step_is_restored(world, what):
    r, w, t, before = cut_off(world)
    if what.startswith("restore"):
        t = remove(world, r, w, "--force")["removed"]
        os.rename(r.path / ".git/worktree-trash" / str(t["id"]), w)
        r.git("worktree", "repair", w)
    comes_back(world, r, t if "ID" in what else {**t, "id": "w"}, before)

def attempt(world, delay, *args):
    """Runs phorest, kills it alone after a while, and waits for the git it may have started. Gives the time it took."""
    start = time.time()
    p = subprocess.Popen([lib.PHOREST, *map(str, args), "--json"], cwd=world.root, env=world.env(), stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        p.wait(delay)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
    took = time.time() - start
    while time.time() - start < lib.LIMIT:
        try:
            os.killpg(p.pid, 0)
        except (ProcessLookupError, PermissionError):
            break
        time.sleep(0.02)
    return took

@check("remove", "rule")
def killed_at_any_moment_during_remove(world): killed(world, "remove")

@check("restore", "rule")
def killed_at_any_moment_during_restore(world): killed(world, "restore")

def killed(world, what):
    r, w = one(world)
    many_together(r, w)
    only_in_the_index(r, w)
    r.git("checkout", "-q", "-B", "w", cwd=w)
    before = r.everything()
    trashed = lambda: world.phorest("remove", w, "--force")["removed"]["id"]
    step = lambda: ("remove", w, "--force") if what == "remove" else ("restore", trashed())
    again = lambda: ids[0] if ids else command[1] if what == "restore" else "w"
    usual = attempt(world, lib.LIMIT, *step())
    rng = random.Random(lib.OPTIONS.seed)
    for i in range(10):
        for t in world.phorest("trash")["trash"]:
            world.phorest("restore", t["id"])
        same(r.everything(), before, f"{what} {i}: the start")
        delay = usual * rng.uniform(0.02, 1.1)
        command = step()
        attempt(world, delay, *command)
        r.git("worktree", "prune")
        r.git("gc", "-q", "--prune=now")
        where = f"{what} {i}, killed after {delay:.3f} of {usual:.3f} s"
        ids = trash_ids(world)
        if not ids:
            true(w.is_dir(), f"{where}: the worktree is in place or in the trash")
            now = r.state(w)
            for part in ("files", "index", "head", "operation"):
                same(now[part], before[str(w)][part], f"{where}: {part} in place")
        # What a dead step left open, the same command run again must close.
        if ids or r.everything() != before:
            true(len(ids) < 2, f"{where}: one entry in the trash", ids)
            world.phorest("restore", again())
        same(r.everything(), before, f"{where}: afterwards")

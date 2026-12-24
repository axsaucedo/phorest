#!/usr/bin/env python3
"""Spike 6: how long does listing every worktree take? Run: python3 06-speed.py [folder of real repositories, only read]"""
import os, shutil, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

T = Path(__file__).resolve().parents[5] / "tmp" / "speed"
ENV = dict(PATH=os.environ["PATH"], HOME=str(T), GIT_CONFIG_GLOBAL=str(T / "gitconfig"), GIT_CONFIG_NOSYSTEM="1",
           GIT_CEILING_DIRECTORIES=str(T), GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", LC_ALL="C")
SKIP = {"node_modules", "target", ".venv", "venv", "__pycache__", "Library", ".cache", ".pixi"}
# fsmonitor could start a daemon and the lfs filter could write files, so both are off
SAFE = ["--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "filter.lfs.clean=", "-c", "filter.lfs.process=", "-c", "filter.lfs.required=false"]
PLAIN = ["status", "--porcelain=v2", "--branch", "-z"]
FULL = PLAIN + ["--untracked-files=all", "--ignored=matching"]
REPOS, OWNERS, LINKED = 40, 6, 38        # the shape of 170 repositories, 25 with 160 linked worktrees, divided by 4.25


def git(cwd, *a):
    """Output or None on failure, and the seconds it took."""
    t = time.time()
    try:
        r = subprocess.run(["git", *SAFE, "-C", str(cwd), *a], capture_output=True, env=ENV, timeout=60)
        return (r.stdout.decode(errors="replace") if r.returncode == 0 else None), time.time() - t
    except subprocess.TimeoutExpired:
        return None, time.time() - t


def must(cwd, *a):
    assert git(cwd, *a)[0] is not None, a


def generate():
    one = T / "template"; one.mkdir(parents=True)
    (T / "gitconfig").write_text("[user]\nname=t\nemail=t@t\n[gc]\nauto=0\n")
    must(one, "init", "-qb", "main"); (one / ".gitignore").write_text(".github/worktrees/\nout/\n")
    for i in range(300):
        p = one / f"d{i % 20}"; p.mkdir(exist_ok=True); (p / f"f{i}").write_text(f"{i}\n" * 20)
    must(one, "add", "."); must(one, "commit", "-qm", "base")
    for i in range(5):
        must(one, "commit", "-q", "--allow-empty", "-m", str(i))
    for i in range(REPOS):
        r = T / "repos" / f"g{i % 10}" / f"r{i}"; r.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(one, r)
        for j in range(LINKED // OWNERS + (i < LINKED % OWNERS) if i < OWNERS else 0):
            w = r / f".github/worktrees/w{j}"
            must(r, "worktree", "add", "-q", "-b", f"b{j}", str(w), "main~3")
            (w / "out").mkdir(); (w / "out/log").write_text("x\n")
            if j % 3 == 0:
                (w / "d0/f0").write_text("changed\n")


def walk(top):
    """Every folder with a .git in it. Does not go into a repository, a link or a known heavy folder."""
    found, todo, seen = [], [(str(top), 0)], 0
    while todo:
        d, depth = todo.pop()
        try:
            es = list(os.scandir(d))
        except OSError:
            continue
        seen += 1
        if any(e.name == ".git" for e in es):
            found.append((d, depth, os.path.isdir(d + "/.git")))
            continue
        todo += [(e.path, depth + 1) for e in es if e.is_dir(follow_symlinks=False) and e.name not in SKIP]
    return found, seen


def worktrees(r):
    blocks = (git(r, "worktree", "list", "--porcelain", "-z")[0] or "").split("\0\0")
    ps = [b.strip("\0").split("\0") for b in blocks if b.strip("\0")]
    return [(r, b[0].removeprefix("worktree ")) for b in ps if "bare" not in b and not any(l.startswith("prunable") for l in b)]


def counts(r):
    """Ahead and behind of every branch against main, in one call once main is known."""
    names = (git(r, "for-each-ref", "--format=%(refname)", "refs/heads/main", "refs/heads/master")[0] or "").split()
    return git(r, "for-each-ref", f"--format=%(refname) %(ahead-behind:{names[0]})", "refs/heads")[0] if names else None


def row(*c): print("| " + " | ".join(map(str, c)) + " |", flush=True)


def timed(name, n, f, items):
    t = time.time()
    with ThreadPoolExecutor(n) as ex:
        res = list(ex.map(f, items))
    dt = time.time() - t
    row(name, n, len(items), f"{dt:.2f}", f"{1000 * dt / max(1, len(items)):.0f}")
    return res


def measure(top, threads):
    for i in range(2):
        t = time.time(); found, seen = walk(top)
        print(f"walk {i + 1}: {time.time() - t:.2f} s, {seen} folders read, {len(found)} places with .git\n")
    depth = {}
    for _, d, _ in found: depth[d] = depth.get(d, 0) + 1
    repos = [d for d, _, real in found if real]
    linked = [r for r in repos if os.path.isdir(r + "/.git/worktrees") and os.listdir(r + "/.git/worktrees")]
    print(f"depth: count = {dict(sorted(depth.items()))}\n")
    print(f"{len(repos)} repositories, {len(linked)} with linked worktrees, {len(found) - len(repos)} places where .git is a file; load {os.getloadavg()[0]:.0f}\n")
    row("call", "threads", "items", "seconds", "ms per item"); row(*["---"] * 5)
    for n in threads:
        ws = [x for l in timed("worktree list, every repository", n, worktrees, repos) for x in l]
        timed("worktree list, only those with linked ones", n, worktrees, linked)
        cs = timed("for-each-ref with ahead-behind, every repository", n, counts, repos)

        def both(ix):          # plain and full back to back, taking turns to go first, so the disk cache favours neither
            i, (_, w) = ix
            got = {k: git(w, *(PLAIN if k == "plain" else FULL)) for k in (("plain", "full") if i % 2 else ("full", "plain"))}
            return got["plain"], got["full"]
        st = timed("both kinds of status, every worktree", n, both, list(enumerate(ws)))
    print(f"\n{len(ws)} worktrees with the main ones, {sum(os.path.realpath(r) != os.path.realpath(w) for r, w in ws)} linked, {sum(c is None for c in cs)} repositories without a count\n")
    print(f"load {os.getloadavg()[0]:.0f}. Seconds inside one status call, {n} at a time:\n")
    row("status", "sum", "median", "slowest", "failed or over 60 s", "output, KB"); row(*["---"] * 6)
    for name, k in (("plain", 0), ("untracked all, ignored matching", 1)):
        s = sorted(x[k][1] for x in st)
        row(name, f"{sum(s):.1f}", f"{s[len(s) // 2]:.3f}", f"{s[-1]:.2f}", sum(x[k][0] is None for x in st), sum(len(x[k][0] or "") for x in st) // 1024)
    kinds = [{l[:1] for l in (x[1][0] or "").split("\0") if l[1:2] == " "} for x in st]
    print(f"\n{sum(bool(k & set('12u?')) for k in kinds)} worktrees not clean, {sum('!' in k for k in kinds)} with ignored files")


def main():
    shutil.rmtree(T, ignore_errors=True)
    t = time.time(); generate(); print(f"generated in {time.time() - t:.0f} s\n\n## Generated\n")
    measure(T / "repos", [1, 2])
    if len(sys.argv) > 1:
        print("\n## Real, only read\n")
        measure(Path(sys.argv[1]).expanduser(), [2])


try:
    main()
finally:
    shutil.rmtree(T, ignore_errors=True)

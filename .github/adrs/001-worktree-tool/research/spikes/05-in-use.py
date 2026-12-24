#!/usr/bin/env python3
"""Spike 5: what does lsof say about who uses a folder? Run: python3 05-in-use.py"""
import os, shutil, signal, subprocess, sys, time
from pathlib import Path

T = Path(__file__).resolve().parents[5] / "tmp" / "in-use"
W, ODD = T / "w", T / "odd é\nname"
ENV = dict(PATH=os.environ["PATH"], HOME=str(T), LC_ALL="en_US.UTF-8")
ME = os.getuid()
ALL = ["lsof", "-nP", "-w", "-F", "pcLfn"]
procs = []


def run(cmd, env=ENV):
    t = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, errors="replace")
    return r, time.time() - t


def start(cmd, cwd):
    """Each process says ready once it is in place. On a loaded machine a fixed wait is not enough."""
    p = subprocess.Popen(cmd, cwd=cwd, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True)
    procs.append(p)
    assert p.stdout.readline() == "ready\n", cmd
    return p.pid


def sh(line):
    return ["/bin/sh", "-c", line + "; echo ready; sleep 300 & wait"]


def processes():
    rows = (map(int, l.split()) for l in run(["ps", "-axo", "pid=,uid=,pgid="])[0].stdout.splitlines())
    return {p: (u, g) for p, u, g in rows}


def parse(text):
    """One tuple per open thing: pid, command, user, descriptor, path."""
    pid = cmd = user = fd = None
    for l in text.splitlines():
        k, v = l[:1], l[1:]
        if k == "p": pid, cmd, user = int(v), None, None
        elif k == "c": cmd = v
        elif k == "L": user = v
        elif k == "f": fd = v
        elif k == "n": yield pid, cmd, user, fd, v


def inside(rows, folder):
    f = os.path.realpath(folder)
    return [x for x in rows if x[4] == f or x[4].startswith(f + "/")]


def row(*c):
    print("| " + " | ".join(str(x).replace(str(T), "T").replace("\n", "<newline>") for x in c) + " |", flush=True)


def main():
    shutil.rmtree(T, ignore_errors=True)
    for d in (W / "sub", T / "w2", ODD, T / "empty", T / "big"):
        d.mkdir(parents=True)
    (W / "file").write_text("x\n"); (T / "link").symlink_to(W)
    (W / "job.sh").write_text("echo ready; sleep 300 & wait\n")
    for i in range(20000):
        p = T / "big" / str(i % 200); p.mkdir(exist_ok=True); (p / str(i)).touch()
    editor = "editor: absolute paths, open, write, close"
    who = {
        "shell whose folder is inside": start(sh(":"), W / "sub"),
        "same, entered through a link": start(sh(f"cd '{T}/link'"), T),
        "open file, folder outside": start(sh(f"exec 3< '{W}/file'"), T),
        "script inside, folder outside": start(["/bin/sh", str(W / "job.sh")], T),
        editor: start([sys.executable, "-c",
            f"import time\nprint('ready', flush=True)\nwhile 1:\n open({str(W / 'edited')!r},'a').write('x')\n time.sleep(.2)"], T),
        "shell in the sibling folder w2": start(sh(":"), T / "w2"),
    }
    odd = start(sh(":"), ODD)
    before = processes()

    r, _ = run(ALL); rows = list(parse(r.stdout)); hit = inside(rows, W)
    after = processes(); group = {p: g for p, (u, g) in after.items()}
    print("\n## Who is seen\n"); row("process", "seen as"); row("---", "---")
    for name, pid in who.items():
        row(name, ", ".join(sorted({f"{x[1]} {x[3]} {x[4]}" for x in hit if pid == group.get(x[0])})) or "not seen")
    seen = sum(any(x[0] == who[editor] for x in inside(parse(run(ALL)[0].stdout), W)) for _ in range(10))
    row("the editor again, 10 looks", f"seen {seen} times")
    row("folder named 'odd é<newline>name', UTF-8 locale", [x[4] for x in rows if x[0] == odd and x[3] == "cwd"])
    c, _ = run(ALL, ENV | {"LC_ALL": "C"})
    row("the same, C locale", [x[4] for x in parse(c.stdout) if x[0] == odd and x[3] == "cwd"])
    row("asked through the link, not resolved", len([x for x in rows if x[4].startswith(str(T / "link"))]))
    row("/tmp resolves to", os.path.realpath("/tmp"))

    print("\n## Other users\n"); row("processes of", "in ps", "in lsof", "in lsof with a folder"); row("---", "---", "---", "---")
    owner = {p: u for p, (u, g) in after.items() if p in before}      # alive during the whole call
    pids, cwd = {x[0] for x in rows}, {x[0] for x in rows if x[3] == "cwd" and x[4].startswith("/")}
    for name, mine in (("me", True), ("others", False)):
        s = {p for p, u in owner.items() if (u == ME) == mine}
        row(name, len(s), len(s & pids), len(s & cwd))
    one, _ = run(["lsof", "-nP", "-p", "1"])
    row("asking for pid 1 by name", f"exit {one.returncode}, stdout {len(one.stdout)} bytes, stderr {len(one.stderr)} bytes", "-", "-")

    print("\n## Exit codes\n"); row("call", "exit", "stdout lines", "first line of stderr"); row("---", "---", "---", "---")
    for name, cmd in {
        "+D, folder in use": ["lsof", "-nP", "+D", str(W)],
        "+D, nobody there": ["lsof", "-nP", "+D", str(T / "empty")],
        "+D, no such folder": ["lsof", "-nP", "+D", str(T / "missing")],
        "+D, no such folder, -w": ["lsof", "-nP", "-w", "+D", str(T / "missing")],
        "bad option": ["lsof", "--nonsense"],
        "no such pid": ["lsof", "-p", "999999"],
        "everything": ALL,
    }.items():
        r, _ = run(cmd)
        row(name, r.returncode, len(r.stdout.splitlines()), (r.stderr.splitlines() or [""])[0])
    row("our own process is in the full list", "-", os.getpid() in pids, "-")

    print("\n## Time, seconds, three runs, load", int(os.getloadavg()[0]), "\n"); row("call", "times"); row("---", "---")
    for name, cmd in {
        "everything": ALL,
        "only my processes, -u": ["lsof", "-nP", "-w", "-u", str(ME), "-F", "pcfn"],
        "only folders, -d cwd": ["lsof", "-nP", "-w", "-d", "cwd", "-F", "pcfn"],
        "+D, 3 files": ["lsof", "-nP", "+D", str(W)],
        "+D, 20,000 files": ["lsof", "-nP", "+D", str(T / "big")],
    }.items():
        row(name, ", ".join(f"{run(cmd)[1]:.2f}" for _ in range(3)))

    print("\n## After the folder is renamed under them\n"); row("process", "seen as"); row("---", "---")
    os.rename(W, T / "trashed")
    rows = list(parse(run(ALL)[0].stdout))
    for name in ("shell whose folder is inside", "open file, folder outside"):
        row(name, sorted({x[4] for x in rows if who[name] == group.get(x[0]) and x[4].startswith(str(T) + "/")}))


try:
    main()
finally:
    for p in procs:                       # each has its own process group, so its sleeping child stops too
        if p.poll() is None:              # the editor ends by itself when its folder is renamed
            os.killpg(p.pid, signal.SIGKILL); p.wait()
    shutil.rmtree(T, ignore_errors=True)

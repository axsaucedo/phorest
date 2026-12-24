"""The look of phase 1: what list, diff and go draw on a terminal. ADR-002, "The look", holds the numbers of phactory."""

import subprocess

import lib
from lib import cells, check, commit, git, on_terminal, place, repo, same, worktree, write, wtt

NEON, DEEP = (184, 44, 255), (55, 13, 77)
STOPS = (168, 112, 255), (0, 176, 255), (255, 94, 135)
AMBER, GREEN, RED, DIM = (251, 183, 41), (41, 201, 121), (255, 92, 92), (138, 138, 138)
FRAME = "╭╮╰╯├┤│─"
LONG = "a-very-long-name-that-goes-on-and-on-until-nobody-reads-it"


def scene(name):
    """Two repositories with a finished, an open, a blocked and a new worktree."""
    p = place(name)
    r, s = repo(p / "shop"), repo(p / "work/factory")
    done = worktree(r, "cart")
    commit(done, "c"), git(r, "merge", "-q", "--no-ff", "--no-edit", "cart")
    login = worktree(r, "login", "-b", "feat/login")
    commit(login, "x"), write(login / "a.txt", "edit\n"), write(login / "new")
    worktree(r, "日本", "-b", "japan")
    commit(s, "y")  # the template may be minutes old by now, and its age must not change between two looks
    worktree(s, LONG, "-b", f"feature/{LONG}")
    return p


def near(a, b, by):
    return max(abs(x - y) for x, y in zip(a, b)) <= by


def turn(x, y):
    """The colour of a place outside of ph: three stops, one turn in 56 cells."""
    at = (x + y) / 56 % 1 * 3
    i = int(at)
    return tuple(a + (b - a) * (at - i) for a, b in zip(STOPS[i], STOPS[(i + 1) % 3]))


def word(line, text):
    """The cells of a word in a line."""
    letters = "".join(c[0] or "\0" for c in line)
    at = letters.index(text)
    return line[at : at + len(text)]


def line_with(lines, text):
    return next(l for l in lines if text in "".join(c[0] for c in l))


@check("published", "in a ph pane what glows has phactory's two neon colours, and no other colour comes near them")
def look_in_ph():
    p = scene("look_in_ph")
    for args in (["list"], ["diff", "login"], ["go", "a"]):
        lines = cells(on_terminal(p, *args, env={"PH_PANE": "x"}))
        used = {c[1] for l in lines for c in l if c[0] in FRAME and c[0]}
        same(used, {NEON}, f"{args}: the line")
        same({c[2] for l in lines for c in l} - {None}, {DEEP}, f"{args}: the ground, under the title")
        colours = {x for l in lines for c in l for x in c[1:] if x}
        same([c for c in colours if c not in (NEON, DEEP) and (near(c, NEON, 10) or near(c, DEEP, 10))], [], args)
    lines = cells(on_terminal(p, "list", env={"PH_PANE": "x"}))
    same({c[1] for c in word(line_with(lines, "feat/login"), "login")}, {NEON}, "a name one can go to")


@check("published", "outside of ph the same things turn through purple, blue and hot pink by their place")
def look_outside():
    p = scene("look_outside")
    for args in (["list"], ["diff", "login"], ["go", "a"]):
        lines = cells(on_terminal(p, *args))
        seen = 0
        for y, l in enumerate(lines):
            for x, (letter, colour, ground) in enumerate(l):
                if letter and letter in FRAME:
                    seen += 1
                    assert near(colour, turn(x, y), 1), (args, x, y, colour, turn(x, y))
                assert ground is None or near(ground, [c * 0.3 for c in STOPS[0]], 1), ground
        assert seen > 60, (args, seen)
        assert any(c[2] for c in lines[0]), "the title stands on a ground"


@check("published", "green is only for finished, amber only for a blocker, red only for an error, the rest is dim or plain")
def look_meaning():
    p = scene("look_meaning")
    for env in ({"PH_PANE": "x"}, {}):
        lines = cells(on_terminal(p, "list", env=env, columns=250))  # wide, so that nothing is cut
        text = lambda colour: {"".join(c[0] for c in l if c[1] == colour).strip() for l in lines} - {""}
        same(text(GREEN), {"merged"})
        same(text(RED), set())
        amber = " ".join(text(AMBER))
        assert all(x in amber for x in ("1 changed", "1 untracked", "1 commit")), amber
        same({c[1] for c in word(line_with(lines, "feat/login"), "open")}, {None})
        same({c[1] for c in word(line_with(lines, "feat/login"), "now")}, {DIM})
        diff = cells(on_terminal(p, "diff", "login", "--patch", env=env))
        same({c[1] for l in diff for c in l} & {GREEN, AMBER, RED}, set(), "a line that is added is not finished")
        failed = cells(on_terminal(p, "go", "nowhere", env=env))
        assert RED in {c[1] for c in failed[0]}


@check("rule", "a pipe, --json and NO_COLOR get no escape byte, and the same text without the frame")
def look_plain():
    p = scene("look_plain")
    for args in (["list"], ["list", "--size"], ["diff", "login", "--patch"], ["go", "a"], ["go", "nowhere"], ["shell"], ["--help"], ["nonsense"]):
        piped = wtt(p, *args, env={"PH_PANE": "x"})
        piped = piped.stdout + piped.stderr
        assert piped and b"\x1b" not in piped, args
        same(on_terminal(p, *args, env={"NO_COLOR": "1", "PH_PANE": "x"}), piped, args)
        out = on_terminal(p, *args, "--json")
        assert out and b"\x1b" not in out, args
        if args[0] == "shell":
            continue
        assert b"\x1b" in on_terminal(p, *args, env={"NO_COLOR": ""}), f"{args}: an empty NO_COLOR is none"
        drawn = "\n".join("".join(c[0] for c in l) for l in cells(on_terminal(p, *args, columns=400)))
        words = lambda t: [w for w in t.translate({ord(c): " " for c in FRAME}).split()]
        same(words(drawn), words(piped.decode()), args)


@check("rule", "the frame closes and fits the terminal at any width, and long names lose their middle")
def look_fits():
    p = scene("look_fits")
    write(p / f"shop/.github/worktrees/login/{'long/' * 30}file"), write(p / "shop/.github/worktrees/login/red\x1b[31m\tname")
    for columns in (30, 47, 80, 100, 250):
        for args in (["list", "--size", "--all"], ["diff", "login"], ["go", "a"]):
            lines = cells(on_terminal(p, *args, columns=columns))
            widths = {len(l) for l in lines}
            assert len(widths) == 1 and max(widths) <= columns, (columns, args, sorted(widths))
            edges = {(l[0][0], l[-1][0]) for l in lines}
            assert edges <= {("╭", "╮"), ("│", "│"), ("├", "┤"), ("╰", "╯")}, edges
            same((lines[0][0][0], lines[-1][0][0]), ("╭", "╰"))
            assert all(l[1][0] == " " and l[-2][0] == " " for l in lines if l[0][0] == "│"), "one blank inside the line"
            same([l for l in lines if not "".join(c[0] for c in l).strip("│ ")], [], "no blank rows")
    lines = cells(on_terminal(p, "list", columns=100))
    name = "".join(c[0] for c in line_with(lines, "a-very")).split()[1]
    head, tail = name.split("…")
    assert LONG.startswith(head) and LONG.endswith(tail) and head and tail, name
    foot = "".join(c[0] for c in lines[-1])
    assert "4 worktrees" in foot and "1 finished" in foot, foot
    starts = {"".join(c[0] or "\0" for c in l).index(w) for l, w in ((line_with(lines, "cart"), "merged"), (line_with(lines, "feat/login"), "open"), (line_with(lines, "japan"), "new"))}
    same(len(starts), 1, "columns line up, also after wide letters")


@check("published", "an agent that ph knows has its mark in the colour of its state")
def look_agents():
    p = place("look_agents")
    w = worktree(repo(p / "r"), "w")
    write(p / "bin/ph", f"#!/bin/sh\ncat '{p}/panes.json'\n"), (p / "bin/ph").chmod(0o755)
    env = {"PATH": f"{p}/bin:{lib.ENV['PATH']}", "PH_SOCK": "/nowhere", "PH_PANE": "x"}
    marks = {"working": ("◐", (79, 163, 255)), "blocked": ("▲", AMBER), "done": ("●", GREEN), "idle": ("○", DIM), "error": ("✕", RED), "unknown": ("?", (180, 140, 255))}
    sleeper = subprocess.Popen(["/bin/sleep", "300"], cwd=w)
    try:
        for state, (mark, colour) in marks.items():
            write(p / "panes.json", '[{"pane": "p1", "folder": "%s", "state": "%s"}]' % (w, state))
            line = line_with(cells(on_terminal(p, "list", env=env)), "busy")
            same([c[:2] for c in line if c[0] == mark], [(mark, colour)], state)
        write(p / "panes.json", '[{"pane": "p1", "folder": "%s", "state": "none"}]' % w)
        text = "".join(c[0] for c in line_with(cells(on_terminal(p, "list", env=env)), "busy"))
        assert not any(m in text for m, _ in marks.values()), text
    finally:
        sleeper.kill(), sleeper.wait()

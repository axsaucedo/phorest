#!/usr/bin/env python3
"""Pictures of the screen for a person to judge: python3 check/picture.py [NAME]. They go to ./tmp/pictures as SVG.

It builds a small world of repositories below ./tmp, drives the real screen in it and draws what pyte has read. This is
the look outside of ph. In a ph pane the shader of ph does the light, and no picture of ours can show that.
"""

import html
import os
import sys
import time

import lib
from lib import commit, executable, git, place, repo, sleeper, worktree, write
from screen import DOWN, ENTER, ESCAPE, Terminal, squashed

W, H = 9, 18  # one cell in pixels
OUT = lib.ROOT / "tmp/pictures"
# What other programs name instead of an exact colour, git for example. pyte calls yellow brown.
NAMED = dict(black="#5c5c66", red="#e05561", green="#3fb950", brown="#d4a72c", blue="#5c9dff", magenta="#c77dff", cyan="#39c5cf", white="#e5e5e5")


def svg(screen):
    """The cells as rectangles and letters. Each letter gets its own place, so no font can move the columns."""
    colour = lambda c, plain: plain if c == "default" else NAMED.get(c.removeprefix("bright")) or f"#{c}"
    ground, letters = [], []
    for y in range(screen.lines):
        for x in range(screen.columns):
            c = screen.buffer[y][x]
            if c.bg != "default":
                ground.append(f'<rect x="{x * W}" y="{y * H}" width="{W + 0.5}" height="{H + 0.5}" fill="{colour(c.bg, "")}"/>')
            if c.data.strip():
                bold = ' font-weight="bold"' if c.bold else ""
                letters.append(f'<text x="{x * W}" y="{y * H + 14}" fill="{colour(c.fg, "#e5e5e5")}"{bold}>{html.escape(c.data)}</text>')
    if not screen.cursor.hidden:
        ground.append(f'<rect x="{screen.cursor.x * W}" y="{screen.cursor.y * H}" width="{W}" height="{H}" fill="#777"/>')
    w, h = screen.columns * W, screen.lines * H
    head = f'<svg xmlns="http://www.w3.org/2000/svg" width="{w + 24}" height="{h + 24}" viewBox="-12 -12 {w + 24} {h + 24}">'
    style = "<style>text{font:15px Menlo,monospace;white-space:pre}</style>"
    return f'{head}{style}<rect x="-12" y="-12" width="100%" height="100%" fill="#0b0a10"/>{"".join(ground)}{"".join(letters)}</svg>'


def world():
    p = place("Programming")
    old = lambda days: {k: f"{int(time.time()) - days * 86400} +0000" for k in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE")}
    lib.ENV.update(old(40))
    shop, factory, site = repo(p / "shop"), repo(p / "work/factory"), repo(p / "site")
    lib.ENV.update(old(12))
    squashed(shop, "login", "feat/login")
    cart = worktree(shop, "cart")
    commit(cart, "cart.txt"), git(shop, "merge", "-q", "--no-ff", "--no-edit", "cart")
    lib.ENV.update(old(3))
    pay = worktree(shop, "checkout-with-every-payment-provider-we-have", "-b", "feat/checkout-with-every-payment-provider-we-have")
    commit(pay, "pay.txt", lib.LINES, "pay with a card"), commit(pay, "a.txt", "less\n", "shorter")
    write(pay / "a.txt", "edited\n"), write(pay / "notes.md"), write(pay / ".env")
    belt = worktree(factory, "belt", "-b", "fix/belt-speed")
    commit(belt, "belt.txt")
    worktree(factory, "日本語", "-b", "docs/japanese")
    agent = worktree(factory, "robot-arm", "-b", "feat/robot-arm")
    commit(agent, "arm.txt"), write(agent / "target/big", "x" * 9_000_000)
    lib.ENV.update(old(0))
    for n in ("header", "footer", "dark-mode"):
        commit(worktree(site, n), n)
    git(site, "worktree", "lock", "--reason", "on the demo laptop", ".github/worktrees/footer")
    git(site, "merge", "-q", "--no-ff", "--no-edit", "header")
    executable(p / "../bin/ph", f"#!/bin/sh\necho '[{{\"pane\": \"p7\", \"folder\": \"{agent}\", \"state\": \"working\"}}]'\n")
    return p, agent


# What a person presses. A longer text is what the screen has to show before it goes on.
SCENES = {
    "list": [],
    "diff": [DOWN, "d", "pay with a card"],
    "refused": [DOWN, "x", "remove checkout", "y", "stays where it is"],
    "clean": ["c", "clean up 2"],
    "land": [DOWN, DOWN, DOWN, "l", "land dark-mode"],
    "trash": ["t", "trash is empty"],
    "filter": ["/", "f", "e", "a", "t"],
    "keys": ["?", "leaves"],
    "new": ["n", "c", "o", "u", "p", "o", "n", "s"],
}


def main():
    lib.setup()
    try:
        p, agent = world()
        OUT.mkdir(parents=True, exist_ok=True)
        env = {"PATH": f"{p.parent}/bin:{lib.ENV['PATH']}", "PH_SOCK": "/nowhere", "HOME": str(p.parent)}
        program = sleeper(agent)
        try:
            for name, steps in SCENES.items():
                if sys.argv[1:] and name not in sys.argv[1:]:
                    continue
                for size in ((120, 35), (80, 24), (40, 10)):
                    with Terminal(p, size=size, env=env, cwd=p / "shop") as t:
                        t.until(lambda: "reading" not in t.text() and t.line("cart"))
                        for step in steps:
                            t.until(step) if len(step) > 3 else t.press(step)
                        end = time.time() + 0.4
                        while time.time() < end:
                            t.read(0.05)
                        f = OUT / f"{name}-{size[0]}x{size[1]}.svg"
                        f.write_text(svg(t.screen))
                        print(f)
        finally:
            program.kill(), program.wait()
    finally:
        lib.cleanup()


if __name__ == "__main__":
    main()

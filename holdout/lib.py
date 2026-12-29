"""What every holdout check shares: a clean environment, fixtures, comparing states, the list of checks."""
import hashlib, json, os, shutil, signal, stat, subprocess, sys, time, unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
TMP = HERE / "tmp" / f"holdout-{os.getpid()}"
PHOREST = os.path.abspath(os.environ.get("PHOREST") or HERE / "target/release/phorest")
NOW = int(time.time())
DAY = 86400
# Old enough not to be 'recent', young enough that a gc keeps the reflog.
DATE = NOW - 3 * DAY
LIMIT = 60
PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
CHECKS = []

class Wrong(AssertionError):
    """The product gave a wrong answer. Any other exception is a fault of the check."""

class Doc(dict):
    def __missing__(self, key):
        raise Wrong(f"the field '{key}' is missing\n  seen: {short(dict(self))}")

def check(command, source, *cases):
    """Registers a check, or one per case, under a command and a source of truth."""
    assert source in ("live", "recorded", "published", "rule")

    def add(fn):
        for case in cases or [None]:
            name = fn.__name__ + (f" {case}" if case is not None else "")
            CHECKS.append((command, source, name, (lambda w, c=case: fn(w, c)) if case is not None else fn))
        return fn
    return add

def short(value):
    text = value if isinstance(value, str) else repr(value)
    return text if len(text) < 900 else text[:900] + " ..."

def same(seen, expected, what):
    if seen == expected:
        return
    if isinstance(seen, dict) and isinstance(expected, dict):
        keys = [k for k in {**expected, **seen} if seen.get(k, "absent") != expected.get(k, "absent")]
        if len(keys) == 1:
            return same(seen.get(keys[0], "absent"), expected.get(keys[0], "absent"), f"{what}: {keys[0]}")
        seen, expected = ({k: d.get(k, "absent") for k in keys[:6]} for d in (seen, expected))
    raise Wrong(f"{what}\n  expected: {short(expected)}\n  seen:     {short(seen)}")

def true(answer, what, seen=""):
    if not answer:
        raise Wrong(f"{what}\n  seen: {short(seen)}")

def nfc(path):
    """git on macOS joins split accents, so paths are compared joined."""
    return unicodedata.normalize("NFC", str(path))

def files(top, skip=()):
    """Every entry below a folder: kind, mode, content or link target, time."""
    found = {}
    for folder, dirs, names in os.walk(top):
        dirs[:] = [d for d in dirs if os.path.relpath(os.path.join(folder, d), top) not in skip]
        for name in dirs + names:
            path = os.path.join(folder, name)
            rel, info = os.path.relpath(path, top), os.lstat(path)
            if stat.S_ISLNK(info.st_mode):
                what = "link " + os.readlink(path)
            elif stat.S_ISREG(info.st_mode):
                what = hashlib.sha256(Path(path).read_bytes()).hexdigest()
            else:
                what = "folder" if stat.S_ISDIR(info.st_mode) else "other"
            # git may write the .git file again when a worktree moves, its text must come back the same.
            found[rel] = (oct(info.st_mode), what, 0 if rel == ".git" else info.st_mtime_ns)
    return found

class World:
    """One check's own folder, with its own home, git settings and repositories."""

    def __init__(self, name):
        self.dir = TMP / name
        self.root, self.home = self.dir / "root", self.dir / "home"
        self.root.mkdir(parents=True)
        self.home.mkdir()
        self.procs, self.path, self.extra = [], PATH, {}
        self.config = self.dir / "gitconfig"
        self.config.write_text("[user]\nname=Holdout\nemail=holdout@example.invalid\n[init]\ndefaultBranch=main\n"
                               "[protocol \"file\"]\nallow=always\n[gc]\nauto=0\n[maintenance]\nauto=false\n[advice]\ndetachedHead=false\n")

    def env(self, **more):
        ceiling = ":".join(str(p) for p in (self.root, self.dir, TMP, TMP.parent))
        return {"PATH": self.path, "HOME": str(self.home), "LC_ALL": "en_US.UTF-8", "GIT_CONFIG_GLOBAL": str(self.config),
                "GIT_CONFIG_NOSYSTEM": "1", "GIT_CEILING_DIRECTORIES": ceiling, "PHOREST_ROOT": str(self.root), "PHOREST_JOBS": "2",
                "GIT_AUTHOR_NAME": "Holdout", "GIT_AUTHOR_EMAIL": "holdout@example.invalid",
                "GIT_COMMITTER_NAME": "Holdout", "GIT_COMMITTER_EMAIL": "holdout@example.invalid", **self.extra, **more}

    def run(self, argv, cwd=None):
        """Runs one program to its end and gives (exit code, stdout, stderr)."""
        p = subprocess.Popen([str(a) for a in argv], cwd=cwd or self.root, env=self.env(), stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        try:
            out, err = p.communicate(timeout=LIMIT)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
            raise Wrong(f"no answer in {LIMIT} s from {argv}, suspect the load of the machine first")
        return p.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")

    def phorest(self, *args, code=0, cwd=None):
        """Runs phorest with --json. The exit code must be right and stdout exactly one document."""
        got, out, err = self.run([PHOREST, *args, "--json"], cwd)
        what = "phorest " + " ".join(str(a) for a in args)
        true(got == code, f"{what}: exit {code} expected, {got} seen", out + err)
        try:
            doc = json.loads(out, object_hook=Doc)
        except ValueError:
            raise Wrong(f"{what}: stdout is not exactly one JSON document\n  seen: {short(out)}")
        true(isinstance(doc, dict), f"{what}: the document is no object", out)
        if code:
            true(isinstance(doc["error"], str) and doc["error"], f"{what}: a failure needs an error text", out)
        return doc

    def repo(self, name="repo", folder=None):
        return Repo(self, (folder or self.root) / name)

    def hold(self, cwd, opened=None):
        """Starts a program whose folder, or an open file, is where we say, and waits until it is ready."""
        code = "import sys; f = open(sys.argv[1]) if sys.argv[1:] else 0; print('ready', flush=True); sys.stdin.read()"
        p = subprocess.Popen([sys.executable, "-I", "-c", code] + ([str(opened)] if opened else []), cwd=cwd,
                             env=self.env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.procs.append(p)
        assert p.stdout.readline() == b"ready\n"
        return p

    def close(self):
        for p in self.procs:
            p.kill()
            p.communicate()
        wipe(self.dir)

def wipe(folder):
    for top, dirs, _ in os.walk(folder):
        for d in dirs:
            if not os.path.islink(os.path.join(top, d)):
                os.chmod(os.path.join(top, d), 0o700)
    shutil.rmtree(folder, ignore_errors=True)

class Repo:
    """A main checkout with a few commits. Commits get set dates, so twins have the same ids."""

    def __init__(self, world, path):
        self.world, self.path, self.tick = world, path, 0
        template = TMP / "template"
        if not template.exists():
            self.path = template
            self.build()
            self.path = path
        shutil.copytree(template, path, symlinks=True)
        self.tick = 10

    def build(self):
        self.path.mkdir()
        self.git("init", "-q")
        with open(self.path / ".git/info/exclude", "a") as f:
            f.write("/.github/worktrees/\n")
        put(self.path / ".gitignore", ".env\n*.log\nlogs/\ndata/\n*.local\ntarget\nnode_modules/\n.venv/\n")
        put(self.path / "a.txt", "".join(f"line {i}\n" for i in range(1, 10)))
        put(self.path / "b.txt", "b\n")
        put(self.path / "dir/c.txt", "c\n")
        put(self.path / "logs/kept.txt", "tracked in an ignored folder\n")
        put(self.path / "run.sh", "#!/bin/sh\n").chmod(0o755)
        (self.path / "link").symlink_to("a.txt")
        self.git("add", "-f", ".")
        self.git("commit", "-qm", "first")

    def git(self, *args, cwd=None, date=None, ok=True):
        """Plain git. With ok=False the exit code is part of the answer."""
        date = f"{date or DATE + self.tick} +0000"
        env = self.world.env(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date, GIT_OPTIONAL_LOCKS="0", GIT_EDITOR="true", PATH=PATH)
        p = subprocess.run(["git", *(str(a) for a in args)], cwd=cwd or self.path, env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=LIMIT)
        out = p.stdout.decode("utf-8", "replace")
        if not ok:
            return f"{p.returncode} {out}"
        if p.returncode:
            raise RuntimeError(f"fixture: git {args} in {cwd or self.path}: {p.stderr.decode()}{out}")
        return out.rstrip("\n")

    def commit(self, cwd=None, message="work", date=None, **changes):
        """Writes files, dots as two underscores, and commits everything that is not ignored."""
        cwd = cwd or self.path
        self.tick += 1
        for name, text in changes.items():
            put(cwd / name.replace("__", "."), text)
        self.git("add", "-A", cwd=cwd)
        self.git("commit", "-qm", message, "--allow-empty", cwd=cwd, date=date)
        return self.git("rev-parse", "HEAD", cwd=cwd)

    def wt(self, name, own=False, at=None, start="main", path=None):
        """A worktree with a new branch, with one commit of its own if asked."""
        path = path or self.path / ".github/worktrees" / (at or name)
        self.git("worktree", "add", "-q", "--no-track", "-b", name, path, start)
        if own:
            self.commit(path, f"work on {name}", **{name.replace("/", "-").replace(".", "-") + "__txt": f"{name}\n"})
        return path

    def merged(self, name, **more):
        """A worktree whose branch has a commit and is merged into main with a merge commit."""
        path = self.wt(name, own=True, **more)
        self.git("merge", "-q", "--no-ff", "-m", f"merge {name}", name)
        return path

    def squash(self, name):
        self.git("merge", "-q", "--squash", name)
        self.commit(message=f"squash {name}")

    def origin(self):
        """A bare remote next to the root, and a second clone that can move it."""
        bare = self.world.dir / f"{self.path.name}.git"
        self.git("clone", "-q", "--bare", self.path, bare)
        self.git("remote", "add", "origin", bare)
        self.git("fetch", "-q", "origin")
        self.git("remote", "set-head", "origin", "main")
        other = self.world.dir / f"{self.path.name}-other"
        self.git("clone", "-q", bare, other)
        return bare, other

    def state(self, path):
        """All of one worktree: files, index with flags, HEAD, status, an operation in progress."""
        ask = lambda *a: self.git(*a, cwd=path, ok=False)
        if not os.path.isdir(path):
            return {"folder": "absent"}
        operation = {}
        folder = ask("rev-parse", "--absolute-git-dir")[2:].strip()
        for name in ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG", "BISECT_START"):
            part = Path(folder) / name
            if part.is_dir():
                operation.update({f"{name}/{p.name}": p.read_bytes() for p in part.iterdir() if p.is_file()})
            elif part.exists():
                operation[name] = part.read_bytes()
        return {"files": files(path, skip=(".git", ".github") if Path(path) == self.path else ()),
                "index": ask("ls-files", "-s", "-v", "-z"), "branch": ask("symbolic-ref", "-q", "HEAD"),
                "head": ask("rev-parse", "HEAD"), "operation": operation,
                "status": ask("status", "--porcelain=v2", "--branch", "--ignored", "-uall", "-z"),
                "bisect": ask("for-each-ref", "refs/bisect")}

    def refs(self):
        return dict(reversed(line.split(" ")) for line in self.git("for-each-ref", "--format=%(objectname) %(refname)").splitlines())

    def registered(self):
        """git's own list: path to the lines about it."""
        blocks = self.git("worktree", "list", "--porcelain", "-z").split("\0\0")
        return {b.split("\0")[0][len("worktree "):]: b.strip("\0").split("\0")[1:] for b in blocks if b.strip("\0")}

    def everything(self):
        """The whole repository, to show that a refusal changed nothing."""
        listed, logs = self.registered(), self.path / ".git/logs/refs/heads"
        return {"refs": self.refs(), "worktrees": listed, "reflogs": {str(p.relative_to(logs)): p.read_text() for p in logs.rglob("*") if p.is_file()}, "HEAD": self.git("symbolic-ref", "-q", "HEAD", ok=False),
                **{p: self.state(p) if os.path.isdir(p) else "no folder" for p in listed}}

def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path

def du(path):
    return int(subprocess.run(["/usr/bin/du", "-sk", str(path)], capture_output=True, text=True).stdout.split()[0]) * 1024

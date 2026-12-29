//! Calls to git, and where the repositories and their worktrees are. Nothing here writes to a repository.

use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::ffi::{OsStr, OsString};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::path::{Component, Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::OnceLock;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::{env, fs, thread};

/// Folders that tools fill and can fill again. ADR-001 names them.
pub const CACHES: [&str; 4] = ["target", "node_modules", ".venv", "__pycache__"];

pub struct Repo {
    /// The main checkout, or the git folder of a bare repository.
    pub path: PathBuf,
    /// The git folder that all worktrees share.
    pub common: PathBuf,
    /// Where git answers for this repository. Not always `path`: that checkout may be broken.
    pub dir: PathBuf,
    pub trees: Vec<Tree>,
    /// Those that phorest has removed and that can be restored. They are in `trees` no more.
    pub trash: Vec<Tree>,
    refs: OnceLock<Refs>,
    commits: OnceLock<HashMap<String, Commit>>,
}

/// What git says about one commit. It cannot change while the tips of main stay the same.
#[derive(Clone)]
pub struct Commit {
    pub tree: String,
    pub time: i64,
    /// Behind and ahead of each tip of main, in their order.
    pub against: Vec<(u64, u64)>,
}

pub struct Refs {
    /// The commit of each local branch.
    pub branches: HashMap<String, String>,
    pub main: Option<Main>,
}

pub struct Main {
    pub name: String,
    /// The commits to ask: the one of the local and the origin main that contains the other, or both if they diverged.
    pub tips: Vec<String>,
    pub on_origin: bool,
}

impl Repo {
    pub fn name(&self) -> String {
        text(self.path.file_name().unwrap_or(self.path.as_os_str()).as_bytes())
    }

    /// The folder that holds the trash.
    pub fn bin(&self) -> PathBuf {
        self.common.join("worktree-trash")
    }

    /// Read on the first call only, since finding a worktree by name does not need it.
    pub fn refs(&self) -> &Refs {
        self.refs.get_or_init(|| refs(&self.dir))
    }

    /// One question answers for the tips of all branches. A detached commit is asked for by itself.
    pub fn commit(&self, commit: &str) -> Option<Commit> {
        self.commits.get_or_init(|| commits(self)).get(commit).cloned().or_else(|| lone_commit(self, commit))
    }
}

/// The name of the worktree at this path: what is below `.github/worktrees` if it lies there, else its folder.
pub fn name_of(repo: &Path, path: &Path) -> String {
    let own = path.strip_prefix(repo.join(".github/worktrees")).ok().map(Path::as_os_str);
    text(own.or(path.file_name()).unwrap_or(path.as_os_str()).as_bytes())
}

fn refs(dir: &Path) -> Refs {
    let format = "--format=%(refname) %(objectname) %(symref)";
    let list = read(&mut git(dir, &["for-each-ref", format, "refs/heads", "refs/remotes/origin"])).unwrap_or_default();
    let (mut branches, mut origin, mut named) = (HashMap::new(), HashMap::new(), None);
    // git leaves out an origin/HEAD that points to nothing.
    for l in text(&list).lines() {
        let mut f = l.split(' ');
        let (Some(name), Some(commit)) = (f.next(), f.next()) else { continue };
        if let Some(b) = name.strip_prefix("refs/heads/") {
            branches.insert(b.to_string(), commit.to_string());
        } else if name == "refs/remotes/origin/HEAD" {
            named = f.next().and_then(|s| s.strip_prefix("refs/remotes/origin/")).map(str::to_string);
        } else if let Some(b) = name.strip_prefix("refs/remotes/origin/") {
            origin.insert(b.to_string(), commit.to_string());
        }
    }
    let known = |b: &&str| branches.contains_key(*b) || origin.contains_key(*b);
    let main = named.or_else(|| ["main", "master"].iter().find(|b| known(b)).map(|b| b.to_string())).map(|name| {
        let contains = |a: &String, b: &String| read(&mut git(dir, &["merge-base", "--is-ancestor", b, a])).is_some();
        let tips = match (branches.get(&name), origin.get(&name)) {
            (Some(l), Some(o)) if l == o || contains(l, o) => vec![l.clone()],
            (Some(l), Some(o)) if contains(o, l) => vec![o.clone()],
            (l, o) => l.into_iter().chain(o).cloned().collect(),
        };
        Main { tips, on_origin: origin.contains_key(&name), name }
    });
    Refs { branches, main }
}

/// The tips of all branches and of origin's main. Empty if git cannot read one of them, or is older than 2.41.
fn commits(repo: &Repo) -> HashMap<String, Commit> {
    let main = repo.refs().main.as_ref();
    let mut format = "--format=%(objectname) %(tree) %(committerdate:unix)".to_string();
    format.extend(main.iter().flat_map(|m| &m.tips).map(|t| format!(" %(ahead-behind:{t})")));
    let origin = main.map_or("refs/heads".into(), |m| format!("refs/remotes/origin/{}", m.name));
    let list = read(&mut git(&repo.dir, &["for-each-ref", &format, "refs/heads", &origin])).unwrap_or_default();
    let commit = |l: &str| {
        let f: Vec<&str> = l.split(' ').collect();
        let numbers: Vec<u64> = f.get(3..)?.iter().filter_map(|n| n.parse().ok()).collect();
        let against = numbers.chunks_exact(2).map(|n| (n[1], n[0])).collect();
        Some((f[0].to_string(), Commit { tree: f[1].into(), time: f[2].parse().ok()?, against }))
    };
    text(&list).lines().filter_map(commit).collect()
}

fn lone_commit(repo: &Repo, commit: &str) -> Option<Commit> {
    let said = line(&mut git(&repo.dir, &["log", "--max-count=1", "--format=%T %ct", commit]))?;
    let (tree, time) = said.split_once(' ')?;
    let count = |tip: &String| {
        let range = format!("{tip}...{commit}");
        let n = line(&mut git(&repo.dir, &["rev-list", "--count", "--left-right", &range]))?;
        let (behind, ahead) = n.split_once('\t')?;
        Some((behind.parse().ok()?, ahead.parse().ok()?))
    };
    let against = repo.refs().main.iter().flat_map(|m| &m.tips).map(count).collect::<Option<_>>()?;
    Some(Commit { tree: tree.into(), time: time.parse().ok()?, against })
}

pub struct Tree {
    pub path: PathBuf,
    pub name: String,
    pub branch: Option<String>,
    /// git shows no branch now, a rebase or a bisect that is under way began on this one.
    pub branch_from_operation: bool,
    pub head: Option<String>,
    pub main_checkout: bool,
    /// The worktree's own git folder. None when the folder is gone or holds something else.
    pub admin: Option<PathBuf>,
    /// The reason, which may be empty.
    pub locked: Option<String>,
    /// Set when the lock is ours: the worktree is in the trash, or a removal or restore of it was cut off.
    pub note: Option<Note>,
}

/// What phorest writes as the lock reason of a worktree that it removes. It holds all that a restore needs, so there is no
/// file of our own.
#[derive(Serialize, Deserialize, Default, Clone)]
#[serde(default)]
pub struct Note {
    /// The name of its folder in the trash.
    pub id: String,
    pub path: String,
    pub branch: Option<String>,
    /// HEAD was on the branch. It is not during a rebase.
    pub attached: bool,
    pub head: Option<String>,
    /// The commit of the branch.
    pub tip: Option<String>,
    pub time: Option<i64>,
    /// The removal came to its end.
    pub done: bool,
    /// Another worktree had the branch too, by the owner's own --force.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub shared: bool,
    /// A purge has begun, so the folder is not whole any more.
    pub purge: bool,
    /// The files `.git` and `gitdir`, if they are not as phorest writes them, for example with relative paths.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub pointers: Option<(String, String)>,
}

impl Note {
    pub const PREFIX: &str = "trash ";

    pub fn parse(reason: &str) -> Option<Note> {
        serde_json::from_str(reason.strip_prefix(Note::PREFIX)?).ok()
    }

    /// The path is relative to the repository here and absolute everywhere else, so that a repository that was moved or
    /// copied restores into itself.
    pub fn reason(&self, repo: &Repo) -> String {
        let (path, base) = (Path::new(&self.path), &repo.path);
        let same = path.components().zip(base.components()).take_while(|(a, b)| a == b).count();
        let up = base.components().skip(same).map(|_| Component::ParentDir);
        let path: PathBuf = up.chain(path.components().skip(same)).collect();
        let note = Note { path: path.to_string_lossy().into_owned(), ..self.clone() };
        format!("{}{}", Note::PREFIX, serde_json::to_string(&note).unwrap_or_default())
    }

    /// Notes from before had an absolute path, and that stays as it is.
    fn found_in(mut self, repo: &Repo) -> Note {
        if !self.path.is_empty() {
            let mut path = PathBuf::new();
            for c in repo.path.join(&self.path).components() {
                if c == Component::ParentDir { _ = path.pop() } else { path.push(c) }
            }
            self.path = path.to_string_lossy().into_owned();
        }
        self
    }
}

/// On a Mac /usr/bin/git only looks up the git of the developer tools and starts that, which takes longer than most
/// answers. So it is looked up once. Any other git on the PATH is taken as it is.
fn program() -> &'static Path {
    static GIT: OnceLock<PathBuf> = OnceLock::new();
    GIT.get_or_init(|| {
        let folders = env::var_os("PATH").unwrap_or_default();
        let first = env::split_paths(&folders).map(|d| d.join("git")).find(|g| g.exists());
        let looks_up = cfg!(target_os = "macos") && first.is_some_and(|g| g == Path::new("/usr/bin/git"));
        let real = if looks_up { read(Command::new("/usr/bin/xcrun").args(["--find", "git"])) } else { None };
        real.map(|p| path(&p)).filter(|p| p.is_file()).unwrap_or("git".into())
    })
}

/// git started in `dir`. The caller's GIT_DIR, GIT_INDEX_FILE and the like would point it elsewhere, so of git's
/// variables only the ones that name settings go through.
fn command<S: AsRef<OsStr>>(dir: &Path, args: &[S]) -> Command {
    const KEPT: [&str; 5] =
        ["GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "GIT_CEILING_DIRECTORIES", "GIT_EXEC_PATH"];
    let mut c = Command::new(program());
    for (k, _) in env::vars_os() {
        if k.as_bytes().starts_with(b"GIT_") && !KEPT.iter().any(|x| k == *x) {
            c.env_remove(k);
        }
    }
    // Reading writes nothing: no index refresh, no fsmonitor daemon, no fetch of missing objects, and no lfs filter,
    // which stores what it reads.
    c.args(["--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "log.showSignature=false"]);
    c.args(["-c", "filter.lfs.clean=", "-c", "filter.lfs.process=", "-c", "filter.lfs.required=false"]);
    c.env("GIT_NO_LAZY_FETCH", "1").env("GIT_TERMINAL_PROMPT", "0").env("LC_ALL", "C");
    c.arg("-C").arg(dir).args(args).stdin(Stdio::null());
    c
}

/// git for the repository or worktree at `dir` itself. Without the ceiling a plain folder that replaced a worktree
/// inside the main checkout would get the answers of the main checkout.
pub fn git<S: AsRef<OsStr>>(dir: &Path, args: &[S]) -> Command {
    let mut ceiling = env::var_os("GIT_CEILING_DIRECTORIES").unwrap_or_default();
    if let Some(up) = dir.parent() {
        ceiling.push(":");
        ceiling.push(up);
    }
    let mut c = command(dir, args);
    c.env("GIT_CEILING_DIRECTORIES", ceiling);
    c
}

/// What a command prints, or None if it fails.
pub fn read(c: &mut Command) -> Option<Vec<u8>> {
    let o = c.stderr(Stdio::null()).output().ok()?;
    o.status.success().then_some(o.stdout)
}

/// The same for an answer of one line.
pub fn line(c: &mut Command) -> Option<String> {
    read(c).map(|o| text(o.strip_suffix(b"\n").unwrap_or(&o)))
}

pub fn text(b: &[u8]) -> String {
    String::from_utf8_lossy(b).into_owned()
}

/// The path on a line of its own. A name may end in a newline too, so only one is cut.
fn path(b: &[u8]) -> PathBuf {
    PathBuf::from(OsString::from_vec(b.strip_suffix(b"\n").unwrap_or(b).to_vec()))
}

/// A folder for what git must write to answer a question. It goes away with the value.
pub struct Temp(pub PathBuf);

impl Temp {
    pub fn new() -> Option<Temp> {
        static COUNT: AtomicUsize = AtomicUsize::new(0);
        let n = COUNT.fetch_add(1, Ordering::Relaxed);
        let t = Temp(env::temp_dir().join(format!("phorest-{}-{n}", std::process::id())));
        fs::create_dir(&t.0).ok().map(|_| t)
    }

    /// New objects go here, so the repository is only read.
    pub fn keep_objects(&self, repo: &Repo, c: &mut Command) {
        // git reads this variable as a list, and quotes keep a colon in the path from ending an entry.
        let known = repo.common.join("objects").to_string_lossy().replace('\\', "\\\\").replace('"', "\\\"");
        c.env("GIT_OBJECT_DIRECTORY", &self.0).env("GIT_ALTERNATE_OBJECT_DIRECTORIES", format!("\"{known}\""));
    }
}

impl Drop for Temp {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

/// The tree that merging `branch` into `main` gives, or None on a conflict or an error.
pub fn merged_tree(repo: &Repo, base: Option<&str>, main: &str, branch: &str) -> Option<String> {
    let temp = Temp::new()?;
    let mut args = vec!["merge-tree".to_string(), "--write-tree".into(), "--no-messages".into()];
    args.extend(base.map(|b| format!("--merge-base={b}")));
    args.extend([main.to_string(), branch.to_string()]);
    let mut c = git(&repo.dir, &args);
    temp.keep_objects(repo, &mut c);
    // A merge driver from the settings can answer "keep main" and hide missing work. One that fails is a conflict.
    // The names go in through variables, because in `-c name=value` a name cannot hold an equals sign.
    let list = &["config", "-z", "--name-only", "--get-regexp", r"^merge\..*\.driver$"];
    let drivers = read(&mut git(&repo.dir, list)).unwrap_or_default();
    let off = drivers.split(|b| *b == 0).filter(|d| !d.is_empty()).map(|d| (text(d), "false"));
    let off: Vec<_> = off.chain([("merge.renormalize".to_string(), "false")]).collect();
    c.env("GIT_CONFIG_COUNT", off.len().to_string());
    for (i, (key, value)) in off.iter().enumerate() {
        c.env(format!("GIT_CONFIG_KEY_{i}"), key).env(format!("GIT_CONFIG_VALUE_{i}"), value);
    }
    line(&mut c)
}

/// The results of `f` in the order of `items`, PHOREST_JOBS at a time.
pub fn parallel<T: Sync, R: Send>(items: &[T], f: impl Fn(&T) -> R + Sync) -> Vec<R> {
    let jobs = env::var("PHOREST_JOBS").ok().and_then(|j| j.parse().ok()).filter(|j| *j > 0);
    let jobs = jobs.unwrap_or_else(|| thread::available_parallelism().map_or(4, |n| n.get()));
    let next = AtomicUsize::new(0);
    let work = || {
        let mut done = Vec::new();
        while let Some((i, item)) = Some(next.fetch_add(1, Ordering::Relaxed)).and_then(|i| Some((i, items.get(i)?))) {
            done.push((i, f(item)));
        }
        done
    };
    let mut all: Vec<(usize, R)> = thread::scope(|s| {
        let threads: Vec<_> = (0..jobs.min(items.len())).map(|_| s.spawn(work)).collect();
        threads.into_iter().flat_map(|t| t.join().unwrap()).collect()
    });
    all.sort_by_key(|x| x.0);
    all.into_iter().map(|x| x.1).collect()
}

/// The shared git folders of the repositories below the roots, and the linked worktrees there of whatever repository.
pub fn walk(roots: impl Iterator<Item = PathBuf>) -> (Vec<PathBuf>, Vec<PathBuf>) {
    let (mut found, mut linked) = (Vec::new(), Vec::new());
    let mut todo: Vec<PathBuf> =
        roots.filter(|r| !r.as_os_str().is_empty()).filter_map(|r| fs::canonicalize(r).ok()).collect();
    while let Some(dir) = todo.pop() {
        if dir.join(".git").is_dir() {
            found.extend(fs::canonicalize(dir.join(".git")));
            continue;
        }
        if self::linked(&dir).is_some() {
            linked.push(dir.clone());
        }
        for e in fs::read_dir(&dir).into_iter().flatten().flatten() {
            // The type of a link is link, so links are not followed.
            if e.file_type().is_ok_and(|t| t.is_dir()) && !CACHES.iter().any(|c| e.file_name() == *c) {
                todo.push(e.path());
            }
        }
    }
    (found, linked)
}

/// The git folder of the linked worktree at `dir`, of whatever repository. That of a submodule has no `commondir`. One
/// that cannot be read now, as on a disk that is not mounted, is known by its name, and given as the file has it.
pub fn linked(dir: &Path) -> Option<PathBuf> {
    let dot = dir.join(".git");
    let written = || Some(path(fs::read(&dot).ok()?.strip_prefix(b"gitdir: ")?));
    let named = |a: &Path| !a.join("HEAD").exists() && a.parent().is_some_and(|p| p.ends_with("worktrees"));
    pointer(&dot, "gitdir: ").or_else(written).filter(|a| a.join("commondir").exists() || named(a))
}

/// The shared git folder of the repository that `dir` lies in. For a submodule, that of the repository around it.
pub fn discover(dir: &Path) -> Option<PathBuf> {
    let mut dir = fs::canonicalize(dir).ok()?;
    while let Some(up) = read(&mut command(&dir, &["rev-parse", "--show-superproject-working-tree"])) {
        if up.is_empty() {
            break;
        }
        dir = path(&up);
    }
    let common = read(&mut command(&dir, &["rev-parse", "--path-format=absolute", "--git-common-dir"]))?;
    fs::canonicalize(path(&common)).ok()
}

/// The path a git folder's one-line file points to, which may be relative to that file.
pub fn pointer(file: &Path, prefix: &str) -> Option<PathBuf> {
    let b = fs::read(file).ok()?;
    let p = path(b.strip_prefix(prefix.as_bytes())?);
    fs::canonicalize(file.parent()?.join(p)).ok()
}

/// The git folder of the linked worktree at `tree`, if that is still the one registered in this repository. The folder
/// may be gone, plain, a clone, or a copy of another worktree, and `git worktree list` does not tell all of these.
fn admin(tree: &Path, common: &Path) -> Option<PathBuf> {
    let dot = tree.join(".git");
    let admin = pointer(&dot, "gitdir: ").filter(|a| dot.is_file() && a.parent() == Some(&common.join("worktrees")))?;
    (pointer(&admin.join("gitdir"), "")? == fs::canonicalize(dot).ok()?).then_some(admin)
}

/// git shows no branch during a rebase or a bisect. It keeps the name in the worktree's git folder.
fn operation_branch(admin: &Path) -> Option<String> {
    let read = |f: &str| fs::read_to_string(admin.join(f)).ok();
    let rebased = read("rebase-merge/head-name").or_else(|| read("rebase-apply/head-name"));
    let name = match rebased {
        Some(full) => full.trim_end().strip_prefix("refs/heads/")?.to_string(),
        None => read("BISECT_START")?.trim_end().to_string(),
    };
    // A bisect that began detached holds a commit there.
    (name.len() < 40 || !name.bytes().all(|b| b.is_ascii_hexdigit())).then_some(name)
}

/// Has this repository linked worktrees? This spares a call to git for most repositories.
pub fn has_linked(common: &Path) -> bool {
    fs::read_dir(common.join("worktrees")).is_ok_and(|mut d| d.next().is_some())
}

/// Reads the worktrees of the repository with this shared git folder.
pub fn open(common: &Path) -> Result<Repo, String> {
    let path_ = if common.ends_with(".git") { common.parent().unwrap_or(common) } else { common };
    // With a broken main checkout git still answers from a linked worktree.
    let linked = fs::read_dir(common.join("worktrees")).into_iter().flatten().flatten();
    let linked = linked.filter_map(|e| Some(pointer(&e.path().join("gitdir"), "")?.parent()?.to_path_buf()));
    let (dir, list) = std::iter::once(path_.to_path_buf())
        .chain(linked)
        .find_map(|d| read(&mut git(&d, &["worktree", "list", "--porcelain", "-z"])).map(|l| (d, l)))
        .ok_or_else(|| format!("{}: git cannot read this repository", path_.display()))?;

    let (refs, commits) = (OnceLock::new(), OnceLock::new());
    let mut repo = Repo { path: path_.into(), common: common.into(), dir, trees: vec![], trash: vec![], refs, commits };
    let fields: Vec<&[u8]> = list.split(|b| *b == 0).collect();
    // An empty field ends an entry. The first entry is the main checkout.
    for (i, entry) in fields.split(|f| f.is_empty()).filter(|e| !e.is_empty()).enumerate() {
        let Some(tree) = tree(&repo, i == 0, entry) else { continue };
        let trashed = tree.note.is_some() && tree.path.parent() == Some(&repo.bin());
        if trashed { repo.trash.push(tree) } else { repo.trees.push(tree) }
    }
    repo.trees.sort_by(|a, b| (!a.main_checkout, &a.name).cmp(&(!b.main_checkout, &b.name)));
    Ok(repo)
}

fn tree(repo: &Repo, main_checkout: bool, entry: &[&[u8]]) -> Option<Tree> {
    let get = |key: &str| {
        entry.iter().find_map(|f| match f.strip_prefix(key.as_bytes())? {
            [] => Some(&[][..]),
            rest => rest.strip_prefix(b" "),
        })
    };
    if get("bare").is_some() {
        return None;
    }
    let mut listed = PathBuf::from(OsStr::from_bytes(get("worktree")?));
    let locked = get("locked").map(text);
    let note = locked.as_ref().and_then(|l| Note::parse(l)).map(|n| n.found_in(repo));
    let admin = if main_checkout {
        repo.path.join(".git").exists().then(|| repo.common.clone())
    } else if let Some((path, admin)) = note.as_ref().and_then(|n| moved(repo, n)) {
        listed = path;
        Some(admin)
    } else {
        // What stands in the trash under this name, but is not the folder that was put there, is not ours.
        Some(&listed).filter(|l| note.is_none() || l.parent() != Some(&repo.bin())).and_then(|l| admin(l, &repo.common))
    };
    // git may write an accent in another way than the file system does, and lsof speaks as the file system.
    let real = if admin.is_some() { fs::canonicalize(&listed).ok() } else { None };
    let path = real.unwrap_or(listed);
    let branch = get("branch").map(|b| text(b.strip_prefix(b"refs/heads/").unwrap_or(b)));
    let paused = if branch.is_none() { admin.as_ref().and_then(|a| operation_branch(a)) } else { None };
    Some(Tree {
        name: if main_checkout { repo.name() } else { name_of(&repo.path, &path) },
        branch_from_operation: paused.is_some(),
        branch: branch.or(paused),
        head: get("HEAD").map(text).filter(|h| h.bytes().any(|b| b != b'0')),
        main_checkout,
        admin,
        locked,
        note,
        path,
    })
}

/// Where the folder of a worktree with our note is, and its git folder. Between the move and the note to git about it,
/// git still names the old place. A link never counts as the folder.
fn moved(repo: &Repo, note: &Note) -> Option<(PathBuf, PathBuf)> {
    let one_name = Path::new(&note.id).file_name() == Some(OsStr::new(&note.id));
    let in_bin = one_name.then(|| repo.bin().join(&note.id));
    in_bin.into_iter().chain([PathBuf::from(&note.path)]).find_map(|path| {
        let dot = path.join(".git");
        let real = |p: &Path, dir: bool| p.symlink_metadata().is_ok_and(|m| if dir { m.is_dir() } else { m.is_file() });
        let to = Some(&dot).filter(|_| real(&path, true) && real(&dot, false)).and_then(|d| fs::read(d).ok())?;
        // Only the last name counts: a relative path does not lead anywhere from the trash.
        let admin = repo.common.join("worktrees").join(self::path(to.strip_prefix(b"gitdir: ")?).file_name()?);
        let reason = fs::read_to_string(admin.join("locked")).ok()?;
        (Note::parse(reason.trim_end())?.id == note.id).then_some((path, admin))
    })
}

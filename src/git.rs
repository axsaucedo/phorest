//! Calls to git, and where the repositories and their worktrees are. Nothing here writes to a repository.

use std::collections::HashMap;
use std::ffi::{OsStr, OsString};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::path::{Path, PathBuf};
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
    refs: OnceLock<Refs>,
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

    /// Read on the first call only, since finding a worktree by name does not need it.
    pub fn refs(&self) -> &Refs {
        self.refs.get_or_init(|| refs(&self.dir))
    }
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
            (Some(l), Some(o)) if contains(l, o) => vec![l.clone()],
            (Some(l), Some(o)) if contains(o, l) => vec![o.clone()],
            (l, o) => l.into_iter().chain(o).cloned().collect(),
        };
        Main { tips, on_origin: origin.contains_key(&name), name }
    });
    Refs { branches, main }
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
}

/// git started in `dir`. The caller's GIT_DIR, GIT_INDEX_FILE and the like would point it elsewhere, so of git's
/// variables only the ones that name settings go through.
fn command<S: AsRef<OsStr>>(dir: &Path, args: &[S]) -> Command {
    const KEPT: [&str; 5] =
        ["GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "GIT_CEILING_DIRECTORIES", "GIT_EXEC_PATH"];
    let mut c = Command::new("git");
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
        let t = Temp(env::temp_dir().join(format!("wtt-{}-{n}", std::process::id())));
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

/// The results of `f` in the order of `items`, WTT_JOBS at a time.
pub fn parallel<T: Sync, R: Send>(items: &[T], f: impl Fn(&T) -> R + Sync) -> Vec<R> {
    let jobs = env::var("WTT_JOBS").ok().and_then(|j| j.parse().ok()).filter(|j| *j > 0);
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

/// The shared git folders of the repositories below the roots.
pub fn walk(roots: &OsStr) -> Vec<PathBuf> {
    let mut found = Vec::new();
    let mut todo: Vec<PathBuf> = env::split_paths(roots)
        .filter(|r| !r.as_os_str().is_empty())
        .filter_map(|r| fs::canonicalize(r).ok())
        .collect();
    while let Some(dir) = todo.pop() {
        if dir.join(".git").is_dir() {
            found.extend(fs::canonicalize(dir.join(".git")));
            continue;
        }
        for e in fs::read_dir(&dir).into_iter().flatten().flatten() {
            // The type of a link is link, so links are not followed.
            if e.file_type().is_ok_and(|t| t.is_dir()) && !CACHES.iter().any(|c| e.file_name() == *c) {
                todo.push(e.path());
            }
        }
    }
    found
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
fn pointer(file: &Path, prefix: &str) -> Option<PathBuf> {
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

    let mut repo =
        Repo { path: path_.to_path_buf(), common: common.to_path_buf(), dir, trees: Vec::new(), refs: OnceLock::new() };
    let fields: Vec<&[u8]> = list.split(|b| *b == 0).collect();
    // An empty field ends an entry. The first entry is the main checkout.
    for (i, entry) in fields.split(|f| f.is_empty()).filter(|e| !e.is_empty()).enumerate() {
        repo.trees.extend(tree(&repo, i == 0, entry));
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
    let listed = PathBuf::from(OsStr::from_bytes(get("worktree")?));
    if listed.starts_with(repo.common.join("worktree-trash")) && get("locked").is_some() {
        return None;
    }
    let admin = if main_checkout {
        repo.path.join(".git").exists().then(|| repo.common.clone())
    } else {
        admin(&listed, &repo.common)
    };
    // git may write an accent in another way than the file system does, and lsof speaks as the file system.
    let real = if admin.is_some() { fs::canonicalize(&listed).ok() } else { None };
    let path = real.unwrap_or(listed);
    let own = path.strip_prefix(repo.path.join(".github/worktrees")).ok().filter(|_| !main_checkout);
    let name = own.map(Path::as_os_str).or(path.file_name()).unwrap_or(path.as_os_str());
    let branch = get("branch").map(|b| text(b.strip_prefix(b"refs/heads/").unwrap_or(b)));
    let paused = if branch.is_none() { admin.as_ref().and_then(|a| operation_branch(a)) } else { None };
    Some(Tree {
        name: text(name.as_bytes()),
        branch_from_operation: paused.is_some(),
        branch: branch.or(paused),
        head: get("HEAD").map(text).filter(|h| h.bytes().any(|b| b != b'0')),
        main_checkout,
        admin,
        locked: get("locked").map(text),
        path,
    })
}

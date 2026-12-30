//! What phorest knows about a worktree.

use crate::git::{self, CACHES, Main, Repo, Temp, Tree, git, line, merged_tree, read, text};
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};
use std::ffi::OsStr;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::Duration;
use std::{env, fs, thread};

/// One worktree as `phorest list --json` shows it. ADR-002 calls it W. What could not be found out is None.
#[derive(Serialize, Deserialize)]
pub struct Facts {
    pub repo: String,
    pub name: String,
    pub path: String,
    pub branch: Option<String>,
    pub head: Option<String>,
    pub main_checkout: bool,
    pub state: State,
    pub finished: bool,
    pub committed: Option<i64>,
    pub ahead: Option<u64>,
    pub behind: Option<u64>,
    pub changed: Option<usize>,
    pub untracked: Option<usize>,
    pub ignored: Option<usize>,
    pub busy: Option<Vec<Busy>>,
    pub blockers: Vec<Blocker>,
    pub size: Option<u64>,
    /// The known caches in it, for `in_caches`.
    #[serde(skip)]
    pub caches: Vec<PathBuf>,
}

#[derive(Serialize, Deserialize)]
pub struct Busy {
    pub pid: u32,
    pub program: String,
    pub pane: Option<String>,
    /// What ph says the agent in that pane does. For the text only.
    #[serde(skip)]
    pub state: Option<String>,
}

/// A reason not to remove a worktree, with what would be lost or what is in the way. ADR-001 lists the kinds.
#[derive(Serialize, Deserialize)]
pub struct Blocker {
    pub kind: String,
    pub names: Vec<String>,
}

/// ADR-002 says what each one means.
#[derive(Serialize, Deserialize, Clone, Copy, PartialEq)]
#[serde(rename_all = "lowercase")]
pub enum State {
    Main,
    New,
    Merged,
    Squashed,
    Open,
    Unknown,
    Detached,
}

impl State {
    fn finished(self) -> bool {
        matches!(self, State::Merged | State::Squashed)
    }
}

/// Everything about one worktree, read now. `registered` are the paths of all worktrees we know of. What removes a
/// worktree asks this function too, so that the list and the removal cannot disagree.
pub fn facts(repo: &Repo, tree: &Tree, registered: &[&Path], programs: Option<&Programs>) -> Facts {
    let head = tree.head.as_ref().and_then(|h| repo.commit(h));
    // With a diverged main the numbers are those against the local one.
    let (behind, ahead) = head.as_ref().and_then(|c| c.against.first().copied()).unzip();
    let status = tree.admin.as_ref().map_or(Err(String::new()), |_| status(&tree.path, "none"));
    let count =
        |f: fn(&Status) -> &Vec<String>| status.as_ref().ok().filter(|s| s.missed.is_none()).map(|s| f(s).len());
    let caches = status.iter().flat_map(|s| &s.caches).map(|c| tree.path.join(c.trim_end_matches('/'))).collect();
    let state = state(repo, tree);
    let busy = programs.map(|p| p.inside(&tree.path));
    let blockers = blockers(repo, tree, registered, state, status.as_ref(), busy.as_deref());
    Facts {
        repo: repo.path.to_string_lossy().into_owned(),
        name: tree.name.clone(),
        path: tree.path.to_string_lossy().into_owned(),
        branch: tree.branch.clone(),
        head: tree.head.clone(),
        main_checkout: tree.main_checkout,
        state,
        finished: state.finished(),
        committed: head.map(|c| c.time),
        ahead,
        behind,
        changed: count(|s| &s.changed),
        untracked: count(|s| &s.untracked),
        ignored: count(|s| &s.ignored),
        busy,
        blockers,
        size: None,
        caches,
    }
}

/// The repositories in the known caches of a worktree, as an editable install clones them. The list does not ask this,
/// since a cache can hold a hundred thousand files. Everything that removes a worktree does.
pub fn in_caches(tree: &Path, caches: &[PathBuf]) -> Vec<Blocker> {
    let (mut todo, mut inside) = (caches.to_vec(), Vec::new());
    while let Some(dir) = todo.pop() {
        // A link is not followed, and a cache that is a file cannot be read as a folder.
        let entries: Vec<_> = fs::read_dir(&dir).into_iter().flatten().flatten().collect();
        if entries.iter().any(|e| e.file_name() == ".git") {
            inside.push(dir);
        } else {
            todo.extend(entries.iter().filter(|e| e.file_type().is_ok_and(|t| t.is_dir())).map(|e| e.path()));
        }
    }
    inside.sort();
    let (nested, ignored): (Vec<_>, Vec<_>) =
        inside.into_iter().partition(|r| is_from_outside(r, tree) || has_worktrees_outside(&r.join(".git"), tree));
    let nested = nested.iter().map(|r| r.to_string_lossy().into_owned()).collect();
    let ignored = ignored.iter().map(|r| format!("{}/", r.strip_prefix(tree).unwrap_or(r).display())).collect();
    [("nested", nested), ("ignored", ignored)].map(|(kind, names)| Blocker { kind: kind.into(), names }).into()
}

/// The files in a worktree that git does not have. Without submodules: in the trash their way to their git folder is cut.
pub fn loose(path: &Path) -> Result<Vec<Blocker>, String> {
    let s = status(path, "all")?;
    if let Some(why) = s.missed {
        return Err(format!("git status says {why}"));
    }
    let all = [("changed", s.changed), ("untracked", s.untracked), ("ignored", s.ignored)];
    Ok(all.into_iter().map(|(kind, names)| Blocker { kind: kind.into(), names }).collect())
}

/// Puts those names to the ones that are there already. Were any of them new?
pub fn add(all: &mut Vec<Blocker>, more: Vec<Blocker>) -> bool {
    let mut any = false;
    for Blocker { kind, mut names } in more {
        let old = all.iter_mut().find(|b| b.kind == kind);
        let known: HashSet<&String> = old.iter().flat_map(|b| &b.names).collect();
        names.retain(|n| !known.contains(n));
        any |= !names.is_empty();
        match old {
            Some(b) => b.names.extend(names),
            None if names.is_empty() => {}
            None => all.push(Blocker { kind, names }),
        }
    }
    any
}

/// Bytes on disk. du says nothing useful when it could not look into a folder, and fails then. The screen stops one that
/// nobody waits for any more: it can take minutes, and it stands in the worktree like any program.
pub fn size(path: &Path, wanted: impl Fn() -> bool) -> Option<u64> {
    let mut du = Command::new("du");
    du.args(["-s", "-k"]).arg(path).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null());
    let mut du = du.spawn().ok()?;
    while du.try_wait().ok()?.is_none() {
        if !wanted() {
            let _ = du.kill();
        }
        thread::sleep(Duration::from_millis(10));
    }
    let out = du.wait_with_output().ok().filter(|o| o.status.success())?;
    text(&out.stdout).split_whitespace().next()?.parse::<u64>().ok().map(|k| k * 1024)
}

fn blockers(
    repo: &Repo,
    tree: &Tree,
    registered: &[&Path],
    state: State,
    status: Result<&Status, &String>,
    busy: Option<&[Busy]>,
) -> Vec<Blocker> {
    let mut found: Vec<Blocker> = Vec::new();
    let mut unknown = Vec::new();
    let mut add = |kind: &str, names: Vec<String>| {
        if !names.is_empty() {
            found.push(Blocker { kind: kind.into(), names });
        }
    };
    let here = tree.path.to_string_lossy().into_owned();
    let refs = repo.refs();

    let is_main = refs.main.as_ref().is_some_and(|m| tree.branch.as_ref() == Some(&m.name));
    if tree.main_checkout || is_main {
        add("main", vec![if is_main { tree.branch.clone().unwrap_or_default() } else { here.clone() }]);
    }
    let reason = |r: &String| if r.is_empty() { "no reason given".to_string() } else { r.clone() };
    // Our own lock is that of a removal or restore that was cut off, and running it again is the way out.
    add("locked", tree.locked.iter().filter(|_| tree.note.is_none()).map(reason).collect());
    let inside = registered.iter().filter(|p| p.starts_with(&tree.path) && **p != tree.path);
    let mut nested: Vec<PathBuf> = inside.map(|p| p.to_path_buf()).collect();

    if let Some(admin) = &tree.admin {
        let disk = |p: &Path| fs::metadata(p).ok().map(|m| m.dev());
        match disk(&tree.path).zip(disk(&repo.common)) {
            Some((a, b)) if a != b => add("other-disk", vec![here]),
            Some(_) => {}
            None => unknown.push("which disk it is on".into()),
        }
        add("operation", operations(admin));
        if let Ok(s) = status {
            add("changed", s.changed.clone());
            add("untracked", s.untracked.clone());
            add("ignored", s.ignored.clone());
        }
        if let Err(why) | Ok(Status { missed: Some(why), .. }) = status {
            unknown.push(format!("which files changed: git status says {why}"));
        }
        match index(&tree.path) {
            Some((hidden, mut submodules)) => {
                let set_up = |s: &String| git::pointer(&tree.path.join(s).join(".git"), "gitdir: ");
                let set_up: Vec<_> = submodules.iter().filter_map(set_up).collect();
                let all = admin.join("modules");
                let modules = modules(&all);
                // The main checkout never goes, and all worktrees may lie in it.
                if !tree.main_checkout {
                    let files = || status.iter().flat_map(|s| s.untracked.iter().chain(&s.ignored));
                    let folders = files().filter(|f| f.ends_with('/')).map(|f| tree.path.join(f));
                    // Of a worktree whose git folder cannot be read git names the files, and not the folder.
                    let around = files().flat_map(|f| Path::new(f).ancestors().skip(1));
                    let around: HashSet<&Path> = around.filter(|a| !a.as_os_str().is_empty()).collect();
                    nested.extend(around.iter().map(|a| tree.path.join(a)).filter(|a| is_from_outside(a, &tree.path)));
                    let own = submodules.iter().map(|s| tree.path.join(s));
                    let (inside, linked) = git::walk(folders.chain(own));
                    nested.extend(linked.into_iter().filter(|w| is_from_outside(w, &tree.path)));
                    let inside = inside.into_iter().chain(modules.iter().cloned());
                    let inside = inside.filter(|r| has_worktrees_outside(r, &tree.path));
                    nested
                        .extend(inside.map(|r| if r.ends_with(".git") { r.parent().unwrap_or(&r).into() } else { r }));
                }
                let down = modules.into_iter().filter(|m| !set_up.contains(m));
                submodules.extend(down.filter_map(|m| Some(text(m.strip_prefix(&all).ok()?.as_os_str().as_bytes()))));
                add("hidden", hidden);
                add("submodule", submodules);
            }
            None => unknown.push("which files are hidden: git ls-files failed".into()),
        }
    } else {
        add("missing", vec![here]);
    }
    // One of a repository that is known was found in both ways.
    nested.sort();
    nested.dedup();
    add("nested", nested.iter().map(|p| p.to_string_lossy().into_owned()).collect());
    match only_here(repo, tree, state) {
        Some(commits) => add("commits", commits),
        None => unknown.push("which commits are only here: git rev-list failed".into()),
    }
    match busy {
        Some(b) => add("busy", self::busy(b).names),
        None => unknown.push("which programs are in it: lsof failed".into()),
    }
    add("unknown", unknown);
    found
}

pub fn busy(programs: &[Busy]) -> Blocker {
    Blocker { kind: "busy".into(), names: programs.iter().map(|b| format!("{} {}", b.program, b.pid)).collect() }
}

/// What `--force` may pass, because the trash keeps it.
pub fn forceable(kind: &str) -> bool {
    ["changed", "submodule", "untracked", "ignored", "hidden", "commits", "operation"].contains(&kind)
}

/// What git has begun in this worktree and not ended.
pub fn operations(admin: &Path) -> Vec<String> {
    let todo = fs::read_to_string(admin.join("sequencer/todo")).unwrap_or_default();
    let has = |f: &str| admin.join(f).exists();
    let all = [
        // An autostash holds edits that were not committed. Only its file names them.
        ("rebase", has("rebase-merge") || (has("rebase-apply") && !has("rebase-apply/applying"))),
        ("rebase autostash", has("rebase-merge/autostash") || has("rebase-apply/autostash")),
        ("am", has("rebase-apply/applying")),
        ("merge", has("MERGE_HEAD")),
        ("merge autostash", has("MERGE_AUTOSTASH")),
        // Between two of several commits there is only the list of what is left to do.
        ("cherry-pick", has("CHERRY_PICK_HEAD") || todo.starts_with("pick")),
        ("revert", has("REVERT_HEAD") || todo.starts_with("revert")),
        ("bisect", has("BISECT_LOG")),
    ];
    all.iter().filter(|(_, on)| *on).map(|(name, _)| name.to_string()).collect()
}

/// The files that git was told not to look at and that are on disk, and the submodules that are set up.
fn index(path: &Path) -> Option<(Vec<String>, Vec<String>)> {
    let list = read(&mut git(path, &["ls-files", "-v", "-s", "-z"]))?;
    let (mut hidden, mut submodules) = (Vec::new(), Vec::new());
    for e in list.split(|b| *b == 0).filter(|e| !e.is_empty()) {
        // "H 100644 HASH 0<tab>NAME". A small letter means assume-unchanged, an S skip-worktree.
        let tab = e.iter().position(|b| *b == b'\t')?;
        let name = &e[tab + 1..];
        let file = path.join(OsStr::from_bytes(name));
        if e[2..].starts_with(b"160000") && file.join(".git").exists() {
            submodules.push(text(name));
        } else if (e[0].is_ascii_lowercase() || e[0] == b'S') && file.symlink_metadata().is_ok() {
            hidden.push(text(name));
        }
    }
    Some((hidden, submodules))
}

/// Is this folder, which lies in `tree`, a worktree of a repository that does not?
pub fn is_from_outside(dir: &Path, tree: &Path) -> bool {
    git::linked(dir).is_some_and(|admin| !admin.starts_with(tree))
}

/// Does this repository, which lies in `tree`, have a worktree that does not? That one breaks when the repository moves.
fn has_worktrees_outside(common: &Path, tree: &Path) -> bool {
    let linked = fs::read_dir(common.join("worktrees")).into_iter().flatten().flatten();
    linked.filter_map(|e| git::pointer(&e.path().join("gitdir"), "")).any(|w| !w.starts_with(tree))
}

/// The git folders of submodules, which stay when a submodule is taken down. One below another counts with that.
fn modules(dir: &Path) -> Vec<PathBuf> {
    let folders = fs::read_dir(dir).into_iter().flatten().flatten().map(|e| e.path()).filter(|p| p.is_dir());
    folders.flat_map(|d| if d.join("HEAD").exists() { vec![d] } else { modules(&d) }).collect()
}

/// The commits that a checkout moved away from while HEAD was detached, as far as git still has them. The reflog knows
/// more, but an amended or rebased commit has a successor.
pub fn left_behind(path: &Path, admin: &Path) -> Option<Vec<String>> {
    let log = text(&fs::read(admin.join("logs/HEAD")).unwrap_or_default());
    let from = |l: &str| {
        let (old, message) = (l.split(' ').next()?, l.split_once('\t')?.1);
        // While HEAD is on a branch the name of that stands here.
        let detached = message.strip_prefix("checkout: moving from ")?.split(' ').next()? == old;
        detached.then(|| old.to_string())
    };
    still_there(path, log.lines().filter_map(from).collect())
}

/// The commits that HEAD has got since it was at `head`. A branch without a commit was at none, and it stays when the
/// worktree goes.
pub fn since(path: &Path, head: Option<&str>) -> Result<Vec<String>, String> {
    let Some(head) = head else { return Ok(Vec::new()) };
    let new = read(&mut git(path, &["rev-list", "HEAD", "--not", head])).ok_or("git rev-list failed")?;
    Ok(text(&new).lines().map(str::to_string).collect())
}

/// Those of these commits that git has not deleted.
pub fn still_there(path: &Path, mut commits: Vec<String>) -> Option<Vec<String>> {
    commits.sort();
    commits.dedup();
    if commits.is_empty() {
        return Some(commits);
    }
    let there = read(git(path, &["rev-list", "--no-walk", "--ignore-missing"]).args(commits))?;
    Some(text(&there).lines().map(str::to_string).collect())
}

/// The commits that go when this worktree and its branch go: those of HEAD, of the branch, and of the refs that belong
/// to the worktree alone, without those of another local branch, a tag or origin's main.
fn only_here(repo: &Repo, tree: &Tree, state: State) -> Option<Vec<String>> {
    let refs = repo.refs();
    let branch = tree.branch.as_ref().filter(|b| refs.branches.contains_key(*b));
    let mut args = vec!["rev-list".to_string()];
    args.extend(tree.head.clone());
    args.extend(branch.map(|b| format!("refs/heads/{b}")));
    let dir = if tree.admin.is_some() {
        args.extend(["worktree", "bisect", "rewritten"].map(|r| format!("--glob=refs/{r}")));
        args.extend(tree.admin.as_ref().map_or(Some(Vec::new()), |a| left_behind(&tree.path, a))?);
        &tree.path
    } else if args.len() == 1 {
        return Some(Vec::new());
    } else {
        &repo.dir
    };
    args.push("--not".into());
    // The branch of a main checkout stays, and the work of a finished one is in main.
    if !(tree.main_checkout || state == State::Main || state.finished()) {
        args.extend(branch.map(|b| format!("--exclude={b}")));
    }
    args.extend(["--branches".into(), "--tags".into()]);
    args.extend(refs.main.as_ref().filter(|m| m.on_origin).map(|m| format!("refs/remotes/origin/{}", m.name)));
    read(&mut git(dir, &args)).map(|o| text(&o).lines().map(str::to_string).collect())
}

fn state(repo: &Repo, tree: &Tree) -> State {
    let Some(branch) = &tree.branch else { return State::Detached };
    if tree.branch_from_operation {
        return State::Open;
    }
    let refs = repo.refs();
    let Some(main) = &refs.main else { return State::Unknown };
    if *branch == main.name {
        return State::Main;
    }
    let Some(tip) = refs.branches.get(branch) else { return State::New }; // no commit yet, so none that main lacks
    let reflog = reflog(repo, branch);
    let each: Vec<State> = (0..main.tips.len()).map(|m| state_against(repo, main, m, tip, &reflog)).collect();
    match each[..] {
        // Of no main at all nothing is known, and all() would say yes below.
        [] => State::Unknown,
        [one] => one,
        [a, b] if a == b => a,
        // A merge here and a squash there: both mains have the work.
        _ if each.iter().all(|s| s.finished()) => State::Squashed,
        _ => State::Open,
    }
}

/// The commit and the message of each entry, newest first. The file expires, so what is missing proves nothing.
fn reflog(repo: &Repo, branch: &str) -> Vec<(String, String)> {
    let full = format!("refs/heads/{branch}");
    if let Ok(log) = fs::read(repo.common.join("logs").join(&full)) {
        // "OLD NEW NAME <MAIL> TIME ZONE<tab>MESSAGE", where the tab may be missing if there is no message.
        let entry = |l: &str| {
            let (who, message) = l.split_once('\t').unwrap_or((l, ""));
            Some((who.split(' ').nth(1)?.to_string(), message.to_string()))
        };
        return text(&log).lines().rev().filter_map(entry).collect();
    }
    // git may keep reflogs in another form than files.
    let log = read(&mut git(&repo.dir, &["reflog", "show", "--format=%H %gs", &full, "--"])).unwrap_or_default();
    text(&log).lines().filter_map(|l| l.split_once(' ')).map(|(c, m)| (c.to_string(), m.to_string())).collect()
}

fn state_against(repo: &Repo, main: &Main, nth: usize, tip: &str, reflog: &[(String, String)]) -> State {
    let main = &main.tips[nth];
    let own_commit = reflog.iter().any(|(_, message)| message.starts_with("commit"));
    let (Some(at), Some(main_at)) = (repo.commit(tip), repo.commit(main)) else { return State::Open };
    let Some((behind, ahead)) = at.against.get(nth) else { return State::Open };
    if *ahead == 0 {
        return if own_commit { State::Merged } else { State::New };
    }
    // Where main has not moved since, merging gives the tree of the branch.
    if *behind == 0 && at.tree != main_at.tree {
        return State::Open;
    }
    let start = reflog.last().filter(|(_, message)| message.starts_with("branch: Created from"));
    let Some((start, _)) = start.filter(|_| own_commit) else { return State::Open };
    let adds_nothing = |base| merged_tree(repo, base, main, tip).is_some_and(|t| t == main_at.tree);
    let start_tree = || line(&mut git(&repo.dir, &["rev-parse", &format!("{start}^{{tree}}")]));
    // The second question sees what main took back: after a merge git's own base is the branch itself.
    if adds_nothing(None) && adds_nothing(Some(start)) && start_tree().is_some_and(|t| t != at.tree) {
        State::Squashed
    } else {
        State::Open
    }
}

#[derive(Default)]
pub struct Status {
    pub changed: Vec<String>,
    pub untracked: Vec<String>,
    /// Without the known caches.
    pub ignored: Vec<String>,
    pub caches: Vec<String>,
    /// What git said about a folder that it could not look into.
    pub missed: Option<String>,
}

/// Spike 1 shows why each of these settings is overridden: every one of them can hide a file.
/// The error is the last line that git said.
fn status(path: &Path, skip_submodules: &str) -> Result<Status, String> {
    let args = "--work-tree=. -c core.fileMode=true -c core.trustctime=true -c core.checkStat=default \
                status --porcelain=v2 -z --untracked-files=all --ignored=matching";
    let skip = format!("--ignore-submodules={skip_submodules}");
    let o = git(path, &args.split_whitespace().chain([&*skip]).collect::<Vec<_>>()).output();
    let o = o.map_err(|e| e.to_string())?;
    let said = text(&o.stderr);
    if !o.status.success() {
        return Err(said.lines().last().unwrap_or_default().to_string());
    }
    let missed = said.lines().rfind(|l| l.contains("could not open directory")).map(str::to_string);
    let mut s = Status { missed, ..Status::default() };
    let mut entries = o.stdout.split(|b| *b == 0);
    while let Some(e) = entries.next().filter(|e| !e.is_empty()) {
        let name = |fields| e.splitn(fields, |b| *b == b' ').last().map(text).unwrap_or_default();
        match e[0] {
            b'1' => s.changed.push(name(9)),
            b'2' => {
                s.changed.push(name(10));
                entries.next(); // the old name
            }
            b'u' => s.changed.push(name(11)),
            b'?' => s.untracked.push(name(2)),
            b'!' if is_cache(path, &name(2)) => s.caches.push(name(2)),
            b'!' => s.ignored.push(name(2)),
            _ => {}
        }
    }
    Ok(s)
}

/// git ends the name of a folder in a slash, but not that of a link to one. A `.venv` with an ignore file of its own is
/// not ignored as a folder. git then names what is in it.
fn is_cache(tree: &Path, ignored: &str) -> bool {
    let whole = ignored.strip_suffix('/').and_then(|d| d.rsplit('/').next()).is_some_and(|n| CACHES.contains(&n));
    let ignores_itself = |venv: &Path| {
        let own = fs::read_to_string(tree.join(venv).join(".gitignore")).unwrap_or_default();
        own.lines().any(|l| l.trim_end() == "*")
    };
    whole || Path::new(ignored).ancestors().skip(1).any(|a| a.ends_with(".venv") && ignores_itself(a))
}

/// The programs of this user that are running, with their folders and open files.
pub struct Programs {
    list: Vec<Program>,
    panes: Vec<Pane>,
}

struct Pane {
    folder: PathBuf,
    name: String,
    state: String,
}

#[derive(Default)]
struct Program {
    pid: u32,
    parent: u32,
    name: String,
    folder: Option<String>,
    paths: Vec<String>,
    /// It is git's daemon that watches a worktree for changes.
    monitor: bool,
}

/// Asks lsof once for everything, which is as fast as asking for one folder. None unless the answer is whole: lsof must
/// say it went well and must show this very process.
pub fn programs() -> Option<Programs> {
    let mut lsof = Command::new("lsof");
    lsof.args(["-nP", "-w", "+c", "0", "-F", "pcRfn"])
        .env("LC_ALL", "en_US.UTF-8")
        .current_dir("/")
        .stdin(Stdio::null());
    let out = read(&mut lsof)?;
    let (mut list, mut is_folder): (Vec<Program>, bool) = (Vec::new(), false);
    for l in text(&out).lines().filter(|l| !l.is_empty()) {
        // The first letter says what the line is.
        let (key, value) = l.split_at(l.chars().next().map_or(0, char::len_utf8));
        if key == "p" {
            list.push(Program { pid: value.parse().ok()?, ..Program::default() });
            continue;
        }
        let Some(p) = list.last_mut() else { continue };
        match key {
            "R" => p.parent = value.parse().ok()?,
            "c" => p.name = value.to_string(),
            "f" => is_folder = value == "cwd",
            "n" if value.starts_with('/') => {
                if is_folder {
                    p.folder = Some(value.to_string());
                }
                p.paths.push(value.to_string());
            }
            // Its socket, by a name that may be relative. git starts this daemon by itself, and again when it needs it.
            "n" if value.ends_with("fsmonitor--daemon.ipc") => p.monitor = true,
            _ => {}
        }
    }
    // phorest and the git processes it has started stand in worktrees too, but they do not count.
    let parents: HashMap<u32, u32> = list.iter().map(|p| (p.pid, p.parent)).collect();
    let me = std::process::id();
    parents.get(&me)?;
    let ours = |pid: u32| std::iter::successors(Some(pid), |p| parents.get(p).copied()).take(64).any(|p| p == me);
    list.retain(|p| !ours(p.pid) && !p.monitor);
    Some(Programs { list, panes: panes().unwrap_or_default() })
}

/// ph knows its panes by folder only, not by process.
fn panes() -> Option<Vec<Pane>> {
    env::var_os("PH_SOCK")?;
    let out = read(Command::new("ph").args(["ls", "--json"]).stdin(Stdio::null()))?;
    let all: Vec<serde_json::Value> = serde_json::from_slice(&out).ok()?;
    let pane = |p: &serde_json::Value| {
        let folder = fs::canonicalize(p["folder"].as_str()?).ok()?;
        Some(Pane { folder, name: p["pane"].as_str()?.into(), state: p["state"].as_str().unwrap_or_default().into() })
    };
    Some(all.iter().filter_map(pane).collect())
}

impl Programs {
    pub fn inside(&self, path: &Path) -> Vec<Busy> {
        let folder = lsof_name(path);
        let below = |p: &String| p.strip_prefix(&folder).is_some_and(|rest| rest.is_empty() || rest.starts_with('/'));
        let here = self.list.iter().filter(|p| p.paths.iter().any(below));
        here.map(|p| {
            let (pane, state) = self.pane(p).map(|p| (p.name.clone(), p.state.clone())).unzip();
            Busy { pid: p.pid, program: p.name.clone(), pane, state }
        })
        .collect()
    }

    /// The pane that stands in the program's folder. With two of them there is no telling which one it is.
    fn pane(&self, program: &Program) -> Option<&Pane> {
        let folder = program.folder.as_ref()?;
        let mut there = self.panes.iter().filter(|p| lsof_name(&p.folder) == *folder);
        there.next().filter(|_| there.next().is_none())
    }
}

/// A path as lsof prints it: everything that is not printable has an escape.
fn lsof_name(path: &Path) -> String {
    let mut out = String::new();
    for c in path.to_string_lossy().chars() {
        match c {
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\x08' => out.push_str("\\b"),
            '\x0c' => out.push_str("\\f"),
            '\x7f' => out.push_str("\\x7f"),
            '\0'..='\x1f' => out.extend(['^', (c as u8 + b'@') as char]),
            _ => out.push(c),
        }
    }
    out
}

/// What a worktree has changed since its branch left main.
#[derive(Serialize, Deserialize, Default)]
pub struct Changes {
    pub base: String,
    pub commits: Vec<Commit>,
    pub files: Vec<File>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub patch: Option<String>,
}

#[derive(Serialize, Deserialize)]
pub struct Commit {
    pub commit: String,
    pub subject: String,
}

impl Changes {
    /// The lines of all files, added and deleted.
    pub fn lines(&self) -> (u64, u64) {
        let sum = |n: fn(&File) -> Option<u64>| self.files.iter().filter_map(n).sum();
        (sum(|f| f.added), sum(|f| f.deleted))
    }
}

#[derive(Serialize, Deserialize)]
pub struct File {
    pub path: String,
    pub status: char,
    /// Lines. None for a binary file, and for a repository inside the worktree.
    pub added: Option<u64>,
    pub deleted: Option<u64>,
}

/// `patch` asks for the text of the changes too.
pub fn changes(repo: &Repo, tree: &Tree, patch: bool) -> Result<Changes, &'static str> {
    let main = repo.refs().main.as_ref().ok_or("it is not known which branch is main")?;
    let head = tree.head.as_ref().ok_or("there is no commit yet")?;
    // With two mains this is the later of the two places where the branch left them.
    let args: Vec<&String> = [head].into_iter().chain(&main.tips).collect();
    let base = line(git(&repo.dir, &["merge-base"]).args(args)).ok_or("the branch shares no history with main")?;
    let range = format!("{base}..{head}");
    let log = read(&mut git(&repo.dir, &["log", "-z", "--format=%H %s", &range])).ok_or("git log failed")?;
    let split = |c: &[u8]| text(c).split_once(' ').map(|(c, s)| Commit { commit: c.into(), subject: s.into() });
    let commits = log.split(|b| *b == 0).filter_map(split).collect();

    let status = status(&tree.path, "none").map_err(|_| "git status failed")?;
    let failed = "git diff failed";
    // git diff writes to the index it reads, also with --no-optional-locks, so it gets a copy.
    let temp = Temp::new().ok_or("no temporary folder can be made")?;
    let index = tree.admin.as_ref().ok_or(failed)?.join("index");
    if index.exists() {
        fs::copy(index, temp.0.join("known")).map_err(|_| "the index cannot be copied")?;
    }
    let with_index = |name: &str, c: &mut Command| {
        c.env("GIT_INDEX_FILE", temp.0.join(name)).env("GIT_LITERAL_PATHSPECS", "1");
        temp.keep_objects(repo, c);
        read(c)
    };
    let known = |form: &[&str]| with_index("known", diff(&tree.path, form).arg(&base).arg("--"));
    let mut files = files(&known(&["--raw", "--numstat", "-z"]).ok_or(failed)?);

    // git diff leaves out untracked files. In an index of their own they are new files.
    let (repositories, loose): (Vec<_>, Vec<_>) = status.untracked.into_iter().partition(|u| u.ends_with('/'));
    if !loose.is_empty() {
        let list = temp.0.join("list");
        fs::write(&list, loose.join("\0")).map_err(|_| "a temporary file cannot be written")?;
        let mut add =
            git(&tree.path, &["-c", "core.splitIndex=false", "add", "--intent-to-add", "--pathspec-file-nul"]);
        with_index("new", add.arg("--pathspec-from-file").arg(&list)).ok_or(failed)?;
    }
    let new = |form: &[&str]| {
        if loose.is_empty() { Some(Vec::new()) } else { with_index("new", &mut diff(&tree.path, form)) }
    };
    let untracked = self::files(&new(&["--raw", "--numstat", "-z"]).ok_or(failed)?);
    files.extend(untracked.into_iter().map(|f| File { status: '?', ..f }));
    files.extend(repositories.into_iter().map(|path| File { path, status: '?', added: None, deleted: None }));

    let form = ["--patch", "--color=never"];
    let patch =
        if patch { Some(text(&[known(&form).ok_or(failed)?, new(&form).ok_or(failed)?].concat())) } else { None };
    Ok(Changes { base, commits, files, patch })
}

/// git diff without what the settings may add: programs that convert or show files, and other prefixes.
fn diff(path: &Path, form: &[&str]) -> Command {
    let fixed = "-c core.splitIndex=false diff -M --no-ext-diff --no-textconv --no-relative --src-prefix=a/ --dst-prefix=b/ \
                 --ignore-submodules=none --submodule=short";
    git(path, &fixed.split_whitespace().chain(form.iter().copied()).collect::<Vec<_>>())
}

/// Reads `--raw --numstat -z`: first a letter for each file, then its numbers.
fn files(out: &[u8]) -> Vec<File> {
    let mut files: Vec<File> = Vec::new();
    let mut fields = out.split(|b| *b == 0).map(text);
    while let Some(field) = fields.next().filter(|f| !f.is_empty()) {
        if field.starts_with(':') {
            let status = field.rsplit(' ').next().and_then(|s| s.chars().next()).unwrap_or('?');
            let first = fields.next().unwrap_or_default();
            let path = if matches!(status, 'R' | 'C') { fields.next().unwrap_or_default() } else { first };
            // A file in conflict comes twice, as U and as what it is against the base.
            match files.iter_mut().find(|f| f.path == path) {
                Some(f) if status == 'U' => f.status = 'U',
                Some(_) => {}
                None => files.push(File { path, status, added: None, deleted: None }),
            }
            continue;
        }
        let mut parts = field.splitn(3, '\t');
        let mut number = || parts.next().and_then(|n| n.parse().ok());
        let (added, deleted) = (number(), number());
        let mut path = parts.next().unwrap_or_default().to_string();
        if path.is_empty() {
            path = fields.nth(1).unwrap_or_default(); // a rename: the old name, then the new one
        }
        if let Some(f) = files.iter_mut().find(|f| f.path == path) {
            (f.added, f.deleted) = (added.max(f.added), deleted.max(f.deleted));
        }
    }
    files
}

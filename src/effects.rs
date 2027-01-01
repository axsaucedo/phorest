//! What phorest does to a worktree: into the trash, back from it, and the purge. ADR-001 has the rules.
//!
//! Every step looks before it acts and leaves the worktree in its place or restorable, so a job that was cut off anywhere
//! can be run again. The lock with our note comes first and goes last: it keeps git from forgetting the worktree.

use crate::facts::{self, Blocker, Facts};
use crate::git::{self, Note, Repo, Tree, git};
use crate::mainline;
use serde::{Deserialize, Serialize};
use std::collections::HashSet;
use std::ffi::{CString, OsStr};
use std::fs::{self, File, Permissions, TryLockError};
use std::io::{Error, ErrorKind};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{MetadataExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const DAY: i64 = 86400;
/// Held commits by its reflog in trash from before.
// What lies in repositories already keeps the name that the program had first, or nobody would find what is in the trash.
const KEPT: &str = "refs/worktree/wtt";
const REFLOG: &str = "wtt-reflog";
const TEMP: &str = "wtt-temp";

/// Runs a git that changes something. It is made by `git::git`, whose ceiling keeps it out of the repository around the
/// trash if a `.git` file is broken. None of these writes a file of the worktree or asks origin.
fn run(c: &mut std::process::Command) -> Result<(), String> {
    mainline::run(mainline::apart(c), None)
}

/// One in the trash as the JSON shows it. ADR-002 calls it T.
#[derive(Serialize, Deserialize)]
pub struct Trashed {
    pub id: String,
    pub repo: String,
    pub path: String,
    pub branch: Option<String>,
    pub head: Option<String>,
    pub time: Option<i64>,
    pub size: Option<u64>,
}

impl Trashed {
    /// What its name was.
    pub fn name(&self) -> String {
        git::name_of(Path::new(&self.repo), Path::new(&self.path))
    }
}

fn trashed(repo: &Repo, at: &Path, note: &Note) -> Trashed {
    Trashed {
        id: git::text(at.file_name().unwrap_or_default().as_bytes()),
        repo: repo.path.to_string_lossy().into_owned(),
        path: note.path.clone(),
        branch: note.branch.clone(),
        head: note.head.clone(),
        time: note.time,
        size: None,
    }
}

#[derive(Clone, Copy, PartialEq)]
pub enum Mode {
    Plain,
    Force,
    /// Only what is finished, and nothing that moved in the last day.
    Clean,
}

/// Why nothing was removed.
pub enum No {
    Blocked(Vec<Blocker>),
    Failed(String),
}

impl<T: Into<String>> From<T> for No {
    fn from(text: T) -> No {
        No::Failed(text.into())
    }
}

/// What is in the way of a removal.
pub fn against(facts: Facts, tree: &Tree, mode: Mode) -> Result<Vec<Blocker>, No> {
    if tree.admin.as_ref().is_some_and(|a| has_reftable(a)) {
        return Err(format!("{REFTABLE}. git worktree remove deletes it, without a trash").into());
    }
    let mut found = facts.blockers;
    facts::add(&mut found, facts::in_caches(&tree.path, &facts.caches));
    if mode == Mode::Clean {
        found.extend(recent(tree));
        if !facts.finished {
            return Err("it is not finished any more".into());
        }
    }
    let stops = |b: &Blocker| mode != Mode::Force || !facts::forceable(&b.kind);
    if found.iter().any(stops) { Err(No::Blocked(found)) } else { Ok(found) }
}

const REFTABLE: &str = "its repository keeps refs in the reftable format, and from there a restore would not be exact";

fn has_reftable(admin: &Path) -> bool {
    admin.join("reftable").exists()
}

/// Did its HEAD move in the last day?
pub fn recent(tree: &Tree) -> Option<Blocker> {
    let name = match last_move(&tree.admin.as_ref()?.join("logs/HEAD")).map(|then| now() - then) {
        Some(ago) if ago >= DAY => return None,
        Some(ago) => format!("its HEAD moved {} hours ago", ago.max(0) / 3600),
        None if has_reftable(tree.admin.as_ref()?) => REFTABLE.to_string(),
        None => "it is not known when its HEAD moved".to_string(),
    };
    Some(Blocker { kind: "recent".into(), names: vec![name] })
}

/// The newest time in a reflog, or that of the file if it is older: `git gc` writes the file again. Not that of the last
/// line, since a commit can be given an old date and git takes that one here too.
fn last_move(log: &Path) -> Option<i64> {
    let changed = fs::metadata(log).ok()?.modified().ok()?.duration_since(UNIX_EPOCH).ok()?;
    let text = git::text(&fs::read(log).ok()?);
    let time = |l: &str| l.split('\t').next()?.rsplit(' ').nth(1)?.parse::<i64>().ok();
    let last = text.lines().filter_map(time).max()?;
    Some(last.min(changed.as_secs() as i64))
}

pub struct Removal {
    pub trashed: Trashed,
    pub forced: Vec<Blocker>,
    /// Why the branch is still there, if it is.
    pub branch_stays: Option<String>,
}

/// Moves the worktree at `path` to the trash. One that an earlier removal or restore left half way is put back first.
pub fn remove(common: &Path, path: &Path, registered: &[&Path], mode: Mode) -> Result<Removal, No> {
    let _alone = alone(common)?;
    let (mut repo, mut path) = (git::open(common)?, path.to_path_buf());
    if let Some(t) = repo.trash.iter().chain(&repo.trees).find(|t| t.path == path && t.note.is_some()) {
        path = put_back(&repo, t)?;
        repo = git::open(common)?;
    }
    let tree = repo.trees.iter().find(|t| t.path == path).ok_or("it is not there any more")?;
    let Some(admin) = &tree.admin else { return Err("its folder is gone or holds something else".into()) };
    let bin = repo.bin();
    let _ = fs::create_dir(&bin);
    if !is_folder(&bin) {
        return Err(format!("{} is not a folder, so there is no place for the trash", bin.display()).into());
    }
    let refs = repo.refs();
    let mut note = Note {
        id: new_id(&bin, &tree.name),
        path: path.to_str().ok_or("its path is not valid text")?.to_string(),
        branch: tree.branch.clone(),
        attached: tree.branch.is_some() && !tree.branch_from_operation,
        head: tree.head.clone(),
        tip: tree.branch.as_ref().and_then(|b| refs.branches.get(b)).cloned(),
        time: Some(now()),
        shared: tree.branch.is_some() && repo.trees.iter().any(|t| t.path != path && t.branch == tree.branch),
        ..Note::default()
    };
    if note.attached && note.head != note.tip {
        return Err("its branch moves right now".into());
    }
    let found = (fs::read_to_string(path.join(".git")), fs::read_to_string(admin.join("gitdir")));
    let found = (found.0.map_err(|e| e.to_string())?, found.1.map_err(|e| e.to_string())?);
    note.pointers = Some(found).filter(|p| *p != pointers(admin, &path));

    run(git(&repo.dir, &["worktree", "lock", "--reason", &note.reason(&repo)]).arg(&path))?;
    let unlock = || run(git(&repo.dir, &["worktree", "unlock"]).arg(&path));
    if admin.join("fsmonitor--daemon.ipc").exists() {
        let _ = run(&mut git(&path, &["fsmonitor--daemon", "stop"]));
    }
    let programs = facts::programs();
    let mut forced = match against(facts::facts(&repo, tree, registered, programs.as_ref()), tree, mode) {
        Ok(forced) => forced,
        Err(no) => {
            unlock()?;
            return Err(no);
        }
    };
    let at = bin.join(&note.id);
    if let Err(e) = rename(&path, &at) {
        unlock()?;
        return Err(format!("its folder cannot be moved: {e}").into());
    }
    let undo = |no: No| {
        let done = rename(&at, &path).map_err(|e| e.to_string());
        match done
            .and_then(|()| point(admin, &path, &note))
            .and_then(|()| tidy(&repo, &path, admin, &note))
            .and_then(|()| unlock())
        {
            Ok(()) => no,
            Err(e) => format!("it could not be put back: {e}. Run phorest restore {}", note.id).into(),
        }
    };
    // Whoever came in between the last look and the move is still in the folder.
    match facts::programs().map(|p| p.inside(&at)) {
        Some(inside) if inside.is_empty() => {}
        Some(inside) => return Err(undo(No::Blocked(vec![facts::busy(&inside)]))),
        None => {
            let names = vec!["which programs are in it: lsof failed".into()];
            return Err(undo(No::Blocked(vec![Blocker { kind: "unknown".into(), names }])));
        }
    }
    // Or committed by its whole path, from anywhere. Nobody was shown that commit, so --force does not take it either.
    let commits = || {
        point(admin, &at, &note)?;
        let now = git::open(common)?;
        let mut all = now.trash.iter().chain(&now.trees);
        let tree = all.find(|t| t.note.as_ref().is_some_and(|n| n.id == note.id)).ok_or("git does not list it")?;
        facts::commits(&now, tree)
    };
    match commits() {
        Ok(mut names) => {
            let shown: HashSet<&String> = forced.iter().flat_map(|b| &b.names).collect();
            names.retain(|n| !shown.contains(n));
            if !names.is_empty() {
                return Err(undo(No::Blocked(vec![Blocker { kind: "commits".into(), names }])));
            }
        }
        Err(e) => return Err(undo(e.into())),
    }
    // And what somebody who is nowhere near wrote by its whole path in that time is named too.
    match facts::loose(&at) {
        Ok(late) => {
            if facts::add(&mut forced, late) && mode != Mode::Force {
                return Err(undo(No::Blocked(forced)));
            }
        }
        Err(e) => return Err(undo(e.into())),
    }
    let changed = || -> Result<(), String> {
        keep(&repo, &at, admin, &note)?;
        if let Some(head) = note.head.as_ref().filter(|_| note.attached) {
            run(&mut git(&at, &["update-ref", "--no-deref", "HEAD", head, head]))?;
        }
        Ok(())
    };
    if let Err(e) = changed() {
        return Err(undo(e.into()));
    }

    let half = |e: String| format!("{e}. It is half way in the trash: phorest restore {}", note.id);
    let mut branch_stays = None;
    if let (Some(branch), Some(tip)) = (&note.branch, &note.tip) {
        let full = format!("refs/heads/{branch}");
        if let Ok(log) = fs::read(common.join("logs").join(&full)) {
            put(admin, &admin.join(REFLOG), &log).map_err(half)?;
        }
        // Read again: since HEAD let go of the branch, git lets anybody check it out.
        let now = git::open(common).map_err(half)?;
        let other = now.trees.iter().find(|t| t.path != path && t.branch.as_ref() == Some(branch));
        branch_stays = match other {
            Some(t) => Some(format!("the branch {branch} stays, {} has it too", t.path.display())),
            None => run(&mut git(&repo.dir, &["update-ref", "-d", &full, tip]))
                .err()
                .map(|e| format!("the branch {branch} stays: {e}")),
        };
    }
    note.done = true;
    put(admin, &admin.join("locked"), note.reason(&repo).as_bytes()).map_err(half)?;
    Ok(Removal { trashed: trashed(&repo, &at, &note), forced, branch_stays })
}

/// Puts the one whose folder is now at `path` back where it was, and says where that is and which branch it is on.
pub fn restore(common: &Path, path: &Path) -> Result<(PathBuf, Option<String>), String> {
    let _alone = alone(common)?;
    let repo = git::open(common)?;
    let mut all = repo.trash.iter().chain(&repo.trees);
    let tree = all.find(|t| t.path == path && t.note.is_some()).ok_or("it is not in the trash any more")?;
    let to = put_back(&repo, tree)?;
    let attached = tree.note.as_ref().is_some_and(|n| n.attached);
    let on = tree.admin.as_ref().and_then(|a| on_branch(a));
    Ok((to, on.or_else(|| tree.note.clone().and_then(|n| n.branch).filter(|_| !attached))))
}

/// One word for the shell, in a command that a person copies out of a message.
fn quoted(word: impl std::fmt::Display) -> String {
    format!("'{}'", word.to_string().replace('\'', r"'\''"))
}

/// The branch that HEAD is on, None if it is detached.
fn on_branch(admin: &Path) -> Option<String> {
    let head = fs::read(admin.join("HEAD")).ok()?;
    Some(git::text(head.strip_prefix(b"ref: refs/heads/")?).trim_end().to_string())
}

/// Folder, branch, reflog and HEAD are looked at each by itself: a kill or a person may have left any of them undone.
fn put_back(repo: &Repo, tree: &Tree) -> Result<PathBuf, String> {
    let mut note = tree.note.clone().unwrap_or_default();
    if note.purge {
        return Err("a purge of it was cut off, so it is not whole any more. phorest trash --purge ends that".into());
    }
    let admin = tree.admin.as_ref().ok_or("its folder is gone or holds something else")?;
    let in_bin = tree.path.parent() == Some(&repo.bin()) && tree.path != Path::new(&note.path);
    let to = if in_bin { PathBuf::from(&note.path) } else { tree.path.clone() };
    if in_bin && to.symlink_metadata().is_ok() {
        return Err(format!("something is at {} now. Move that away, then run this again", to.display()));
    }
    // The folder that is there of those above it. Asked before a branch or a file changes.
    let above = to.ancestors().skip(1).find(|p| p.symlink_metadata().is_ok()).filter(|_| in_bin);
    if let Some(above) = above {
        let open = CString::new(above.as_os_str().as_bytes())
            .is_ok_and(|p| unsafe { libc::access(p.as_ptr(), libc::W_OK | libc::X_OK) == 0 });
        let disk = |p: &Path| fs::metadata(p).ok().map(|m| m.dev());
        if !above.is_dir() || !open || disk(above) != disk(&repo.bin()) {
            let at = above.display();
            return Err(format!(
                "{at} has to be a folder that can be written to, on the disk of the trash. Set that right, then run \
                 this again"
            ));
        }
    }
    let refs = &repo.refs().branches;
    let on = on_branch(admin);
    let on_it = on.is_some() && on == note.branch;
    // A HEAD that somebody has moved on since stays where it is.
    let attach = note.attached && note.tip.is_some() && on.is_none() && tree.head == note.head;
    let now = note.branch.as_ref().and_then(|b| refs.get(b));
    if let Some(branch) = &note.branch {
        let other = now.is_some() && now != note.tip.as_ref() && !(on_it && note.tip.is_some());
        if other && (in_bin || attach) {
            let (repo, old) = (quoted(repo.path.display()), quoted(branch));
            return Err(format!(
                "the branch {branch} is at another commit now. Give that one another name with \
                 git -C {repo} branch -m {old} NEW-NAME, then run this again"
            ));
        }
        let holds = |t: &&Tree| t.path != tree.path && t.admin.is_some() && t.branch.as_ref() == Some(branch);
        if let Some(other) = repo.trees.iter().find(holds).filter(|_| !note.shared && (in_bin || attach)) {
            let at = other.path.display();
            return Err(format!(
                "the branch {branch} is checked out in {at} now. Let go of it with git -C {} switch --detach, \
                 then run this again",
                quoted(&at)
            ));
        }
        // Two names that differ only in case share one file on this disk, and git does not always notice.
        let one_file = |o: &str| now.is_none() && o.to_lowercase() == branch.to_lowercase();
        let clash =
            |o: &&String| o.starts_with(&format!("{branch}/")) || branch.starts_with(&format!("{o}/")) || one_file(o);
        if let Some(other) = refs.keys().find(clash) {
            return Err(format!(
                "git cannot have the branch {branch} beside the branch {other}. Rename that one with \
                 git -C {} branch -m {} NEW-NAME, then run this again",
                quoted(repo.path.display()),
                quoted(other)
            ));
        }
    }

    note.done = false;
    put(admin, &admin.join("locked"), note.reason(repo).as_bytes())?;
    // First of all: after a move of the repository git finds nothing from here, and after a copy it finds the original.
    point(admin, &tree.path, &note)?;
    if let (Some(branch), Some(tip)) = (&note.branch, &note.tip) {
        let full = format!("refs/heads/{branch}");
        let file = repo.common.join("logs").join(&full);
        let had = fs::read(&file).unwrap_or_default();
        if now.is_none() {
            // Without an entry of its own in the reflog, so that the old one comes back as it was.
            run(&mut git(&repo.dir, &["-c", "core.logAllRefUpdates=false", "update-ref", &full, tip, ""]))?;
            if !had.is_empty() {
                put(admin, &file, &had)?;
            }
        }
        // Somebody may have made the branch again, and what they did stays behind the old entries.
        let old = fs::read(admin.join(REFLOG)).unwrap_or_default();
        let ours = now.is_none() || now == Some(tip) || on_it;
        if ours && !holds(&had, &old) {
            fs::create_dir_all(file.parent().unwrap_or(&file)).map_err(|e| e.to_string())?;
            put(admin, &file, &[old, had].concat())?;
        }
        if attach {
            run(&mut git(&tree.path, &["symbolic-ref", "HEAD", &full]))?;
        }
    }
    if in_bin {
        fs::create_dir_all(to.parent().unwrap_or(&to))
            .and_then(|()| rename(&tree.path, &to))
            .map_err(|e| format!("its folder cannot be moved to {}: {e}", to.display()))?;
    }
    point(admin, &to, &note)?;
    tidy(repo, &to, admin, &note)?;
    run(git(&repo.dir, &["worktree", "unlock"]).arg(&to))?;
    Ok(to)
}

/// Is the last entry of the old reflog in the one that is there? The rest may differ, since `git gc` writes it again.
fn holds(log: &[u8], old: &[u8]) -> bool {
    let lines = |b: &[u8]| git::text(b).lines().map(|l| l.trim_end().to_string()).collect::<Vec<_>>();
    lines(old).last().is_none_or(|last| lines(log).contains(last))
}

/// What the trash of one repository holds, with sizes if asked.
pub fn list(repo: &Repo, sizes: bool) -> Vec<Trashed> {
    let one = |t: &Tree| {
        let note = t.note.clone().unwrap_or_default();
        Trashed { size: if sizes { facts::size(&t.path, || true) } else { None }, ..trashed(repo, &t.path, &note) }
    };
    repo.trash.iter().map(one).collect()
}

/// Deletes for good what is in the trash for more than `days`, with 0 all of it, and ends every purge that was cut off.
/// Says what is gone and what could not be deleted.
pub fn purge(common: &Path, days: u64, sizes: bool) -> Result<(Vec<Trashed>, Vec<String>), String> {
    let _alone = alone(common)?;
    let repo = git::open(common)?;
    let (mut gone, mut failed) = (Vec::new(), Vec::new());
    let limit = i64::try_from(days).unwrap_or(i64::MAX).saturating_mul(DAY);
    for (tree, item) in repo.trash.iter().zip(list(&repo, sizes)) {
        let note = tree.note.clone().unwrap_or_default();
        if note.purge || days == 0 || note.time.is_some_and(|t| now().saturating_sub(t) > limit) {
            match delete(&repo, tree, note) {
                Ok(()) => gone.push(item),
                Err(e) => failed.push(format!("{} is not purged: {e}", item.id)),
            }
        }
    }
    Ok((gone, failed))
}

/// The folder goes first and what git knows about it last, so that a purge that was cut off is found again.
fn delete(repo: &Repo, tree: &Tree, mut note: Note) -> Result<(), String> {
    if !is_folder(&repo.bin()) || tree.path.parent() != Some(&repo.bin()) {
        return Err("it is not in the trash".into());
    }
    if let Some(other) = repo.trees.iter().find(|t| t.path.starts_with(&tree.path)) {
        return Err(format!("the worktree {} lies in it", other.path.display()));
    }
    // Without its .git file it is one that lost it to a purge. Anything else there was put there by somebody.
    let there = |p: &Path| p.symlink_metadata().is_ok();
    let half = is_folder(&tree.path) && (note.purge || !there(&tree.path.join(".git")));
    if there(&tree.path) && tree.admin.is_none() && !half {
        return Err("what is there now is not the folder that was put there".into());
    }
    // Asked for each one right before it goes, and before the note says that it is not whole any more.
    let inside = facts::programs().ok_or("it is not known which programs are in it: lsof failed")?.inside(&tree.path);
    if !inside.is_empty() {
        return Err(format!("it is in use by {}, the number is the pid", facts::busy(&inside).names.join(", ")));
    }
    if is_folder(&tree.path) {
        let disk = |p: &Path| p.symlink_metadata().map(|m| m.dev()).map_err(|e| e.to_string());
        // A worktree that went to the trash with this one still has the path from before.
        let own = [tree.path.as_path(), Path::new(&note.path)];
        open_up(&tree.path, disk(&repo.bin())?, &own).map_err(|e| e.to_string())?;
        if let Some(admin) = &tree.admin {
            point(admin, &tree.path, &note)?;
            // From here on it is not whole any more, and a restore must know.
            note.purge = true;
            put(admin, &admin.join("locked"), note.reason(repo).as_bytes())?;
        }
        // This does not follow links.
        fs::remove_dir_all(&tree.path).map_err(|e| e.to_string())?;
    }
    let_go(repo, &note)?;
    run(git(&repo.dir, &["worktree", "remove", "-f", "-f"]).arg(&tree.path))
}

/// Makes every folder one that can be emptied. A disk that somebody mounted in it stops the purge, and so does a
/// worktree of a repository that is not in one of the `own` places.
fn open_up(folder: &Path, disk: u64, own: &[&Path]) -> Result<(), Error> {
    let meta = folder.symlink_metadata()?;
    if meta.dev() != disk {
        return Err(Error::other(format!("another disk is mounted at {}", folder.display())));
    }
    if meta.permissions().mode() & 0o700 != 0o700 {
        fs::set_permissions(folder, Permissions::from_mode(0o700))?;
    }
    if folder != own[0] && own.iter().all(|o| facts::is_from_outside(folder, o)) {
        let what = format!("the worktree {} of another repository lies in it", folder.display());
        return Err(Error::other(format!("{what}. Bring it back with phorest restore, and move that one out")));
    }
    for e in fs::read_dir(folder)? {
        let e = e?;
        if e.file_type()?.is_dir() {
            open_up(&e.path(), disk, own)?;
        }
    }
    Ok(())
}

/// Lets only one phorest at a time change a repository. The lock ends with the process, however that ends.
fn alone(common: &Path) -> Result<File, String> {
    let folder = File::open(common).map_err(|e| format!("{}: {e}", common.display()))?;
    for _ in 0..300 {
        match folder.try_lock() {
            Ok(()) => return Ok(folder),
            Err(TryLockError::WouldBlock) => std::thread::sleep(Duration::from_millis(100)),
            Err(TryLockError::Error(e)) => return Err(format!("{} cannot be locked: {e}", common.display())),
        }
    }
    Err("another phorest is at work in this repository. Run this again when it has ended".into())
}

/// What git's two files about the place of a worktree say, when it is at `path`.
fn pointers(admin: &Path, path: &Path) -> (String, String) {
    (format!("gitdir: {}\n", admin.display()), format!("{}/.git\n", path.display()))
}

/// Tells git where the folder is now. `git worktree repair` does this too, but it also writes into every other folder
/// that it takes for a worktree of this repository, and one of those may belong to another repository by now.
fn point(admin: &Path, at: &Path, note: &Note) -> Result<(), String> {
    // The old ones only if they still lead here: they do not all survive a move of the repository.
    let one = |a: PathBuf, b: &Path| fs::canonicalize(a).is_ok_and(|a| fs::canonicalize(b).is_ok_and(|b| a == b));
    let lead = |(dot, gitdir): &(String, String)| {
        let to = dot.trim_start_matches("gitdir: ").trim_end_matches('\n');
        one(at.join(to), admin) && one(admin.join(gitdir.trim_end_matches('\n')), &at.join(".git"))
    };
    let (dot, gitdir) = match &note.pointers {
        Some(old) if at == Path::new(&note.path) && lead(old) => old.clone(),
        _ => pointers(admin, at),
    };
    let differs = |file: &Path, text: &str| fs::read(file).ok().as_deref() != Some(text.as_bytes());
    let (file, back) = (at.join(".git"), admin.join("gitdir"));
    if differs(&file, &dot) {
        // This one is in the worktree, and its times and those of the folder come back too.
        let time = |p: &Path| fs::metadata(p).and_then(|m| m.modified());
        let times = [at, &file].map(|p| (p, time(p)));
        put(admin, &file, dot.as_bytes())?;
        for (p, time) in times {
            let _ = time.and_then(|t| File::open(p)?.set_modified(t));
        }
    }
    if differs(&back, &gitdir) {
        put(admin, &back, gitdir.as_bytes())?;
    }
    Ok(())
}

/// Holds the commits that only a private ref, the branch of a stopped rebase, a stopped merge or the reflog of a detached
/// HEAD has, each by an ordinary ref, because `git gc` does not count the private refs of a linked worktree.
fn keep(repo: &Repo, at: &Path, admin: &Path, note: &Note) -> Result<(), String> {
    let private = ["refs/worktree", "refs/bisect", "refs/rewritten"];
    let list = git::read(git(at, &["for-each-ref", "--format=%(objectname)"]).args(private));
    let mut commits: Vec<String> =
        git::text(&list.ok_or("git for-each-ref failed")?).lines().map(String::from).collect();
    commits.extend(note.tip.clone());
    // git gc does not count what only these files name.
    let stashes = ["MERGE_AUTOSTASH", "rebase-merge/autostash", "rebase-apply/autostash"];
    for file in stashes.into_iter().chain(["MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD"]) {
        let named = fs::read_to_string(admin.join(file)).unwrap_or_default().lines().map(String::from).collect();
        commits.extend(facts::still_there(at, named).ok_or("git rev-list failed")?);
    }
    commits.extend(facts::left_behind(at, admin).ok_or("git rev-list failed")?);
    commits.sort();
    commits.dedup();
    commits.retain(|c| note.head.as_ref() != Some(c));
    let lines = commits.iter().enumerate().map(|(i, c)| format!("update refs/wtt/{}/{i} {c}\n", note.id));
    update_refs(repo, &lines.collect::<String>())
}

/// Lets go of what `keep` holds.
fn let_go(repo: &Repo, note: &Note) -> Result<(), String> {
    let ours = ["for-each-ref", "--format=delete %(refname)", &format!("refs/wtt/{}/", note.id)];
    update_refs(repo, &git::text(&git::read(&mut git(&repo.dir, &ours)).ok_or("git for-each-ref failed")?))
}

/// One git for all of them, since there can be many.
fn update_refs(repo: &Repo, lines: &str) -> Result<(), String> {
    if lines.is_empty() { Ok(()) } else { mainline::tell(&mut git(&repo.dir, &["update-ref", "--stdin"]), lines) }
}

/// Takes our own refs away, and our own files out of the worktree's git folder.
fn tidy(repo: &Repo, at: &Path, admin: &Path, note: &Note) -> Result<(), String> {
    let_go(repo, note)?;
    if admin.join("logs").join(KEPT).exists() {
        run(&mut git(at, &["update-ref", "-d", KEPT]))?;
    }
    for name in [REFLOG, TEMP] {
        let _ = fs::remove_file(admin.join(name));
    }
    Ok(())
}

/// Writes a file in one step, so that it is never seen half written.
fn put(admin: &Path, file: &Path, bytes: &[u8]) -> Result<(), String> {
    let temp = admin.join(TEMP);
    fs::write(&temp, bytes).and_then(|()| fs::rename(&temp, file)).map_err(|e| format!("{}: {e}", file.display()))
}

/// Moves a folder in one step, or not at all. Unlike rename(2) it never replaces an empty folder.
fn rename(from: &Path, to: &Path) -> Result<(), Error> {
    let c = |p: &Path| CString::new(p.as_os_str().as_bytes()).map_err(|_| Error::from(ErrorKind::InvalidInput));
    let (from, to) = (c(from)?, c(to)?);
    #[cfg(target_os = "macos")]
    let done = unsafe { libc::renamex_np(from.as_ptr(), to.as_ptr(), libc::RENAME_EXCL) };
    #[cfg(target_os = "linux")]
    let done =
        unsafe { libc::renameat2(libc::AT_FDCWD, from.as_ptr(), libc::AT_FDCWD, to.as_ptr(), libc::RENAME_NOREPLACE) };
    if done == 0 { Ok(()) } else { Err(Error::last_os_error()) }
}

fn is_folder(path: &Path) -> bool {
    path.symlink_metadata().is_ok_and(|m| m.is_dir())
}

pub fn now() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64)
}

/// The name, so that a person knows it, and the time in short, so that it is only there once.
fn new_id(bin: &Path, name: &str) -> String {
    let last = name.rsplit('/').next().unwrap_or(name);
    let safe = |c: char| if c.is_ascii_alphanumeric() || "._-".contains(c) { c } else { '-' };
    let name: String = last.chars().map(safe).skip_while(|c| "-.".contains(*c)).take(40).collect();
    let name = name.replace("..", "-"); // git does not take two dots in the name of a ref
    let mut n = SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_millis() as u64);
    loop {
        let (mut rest, mut digits) = (n, Vec::new());
        while rest > 0 {
            digits.insert(0, char::from_digit((rest % 36) as u32, 36).unwrap_or('0'));
            rest /= 36;
        }
        let id = format!("{}-{}", if name.is_empty() { "w" } else { &name }, String::from_iter(digits));
        if bin.join(OsStr::new(&id)).symlink_metadata().is_err() {
            return id;
        }
        n += 1;
    }
}

//! What wtt knows about a worktree.

use crate::git::{CACHES, Repo, Tree, git, line, text};
use serde::Serialize;
use std::fs;
use std::path::Path;

/// One worktree as `wtt list --json` shows it. ADR-002 calls it W. What could not be found out is None.
#[derive(Serialize)]
pub struct Facts {
    pub repo: String,
    pub name: String,
    pub path: String,
    pub branch: Option<String>,
    pub head: Option<String>,
    pub main_checkout: bool,
    pub committed: Option<i64>,
    pub ahead: Option<u64>,
    pub behind: Option<u64>,
    pub changed: Option<usize>,
    pub untracked: Option<usize>,
    pub ignored: Option<usize>,
}

pub fn facts(repo: &Repo, tree: &Tree) -> Facts {
    let head = tree.head.as_deref();
    // With a diverged main the numbers are those against the local one.
    let main = repo.refs().main.as_ref().and_then(|m| m.tips.first());
    let (behind, ahead) = head.zip(main).and_then(|(h, m)| behind_ahead(repo, m, h)).unzip();
    let committed = head.and_then(|h| line(&mut git(&repo.dir, &["rev-list", "--max-count=1", "--timestamp", h])));
    let status = tree.admin.as_ref().and_then(|_| status(&tree.path));
    let count = |f: fn(&Status) -> &Vec<String>| status.as_ref().filter(|s| s.whole).map(|s| f(s).len());
    Facts {
        repo: repo.path.to_string_lossy().into_owned(),
        name: tree.name.clone(),
        path: tree.path.to_string_lossy().into_owned(),
        branch: tree.branch.clone(),
        head: tree.head.clone(),
        main_checkout: tree.main_checkout,
        committed: committed.and_then(|c| c.split(' ').next()?.parse().ok()),
        ahead,
        behind,
        changed: count(|s| &s.changed),
        untracked: count(|s| &s.untracked),
        ignored: count(|s| &s.ignored),
    }
}

fn behind_ahead(repo: &Repo, main: &str, commit: &str) -> Option<(u64, u64)> {
    let range = format!("{main}...{commit}");
    let n = line(&mut git(&repo.dir, &["rev-list", "--count", "--left-right", &range]))?;
    let (behind, ahead) = n.split_once('\t')?;
    Some((behind.parse().ok()?, ahead.parse().ok()?))
}

#[derive(Default)]
pub struct Status {
    pub changed: Vec<String>,
    pub untracked: Vec<String>,
    /// Without the known caches.
    pub ignored: Vec<String>,
    /// False when git could not look into a folder.
    pub whole: bool,
}

/// Spike 1 shows why each of these settings is overridden: every one of them can hide a file.
fn status(path: &Path) -> Option<Status> {
    let args = "-c core.fileMode=true -c core.trustctime=true -c core.checkStat=default \
                status --porcelain=v2 -z --untracked-files=all --ignored=matching --ignore-submodules=none";
    let o = git(path, &args.split_whitespace().collect::<Vec<_>>()).output().ok().filter(|o| o.status.success())?;
    let mut s = Status { whole: !text(&o.stderr).contains("could not open directory"), ..Status::default() };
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
            b'!' if !is_cache(path, &name(2)) => s.ignored.push(name(2)),
            _ => {}
        }
    }
    Some(s)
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

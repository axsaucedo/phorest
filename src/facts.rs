//! What wtt knows about a worktree.

use crate::git::{CACHES, Repo, Tree, git, line, merged_tree, read, text};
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
    pub state: State,
    pub finished: bool,
    pub committed: Option<i64>,
    pub ahead: Option<u64>,
    pub behind: Option<u64>,
    pub changed: Option<usize>,
    pub untracked: Option<usize>,
    pub ignored: Option<usize>,
}

/// ADR-002 says what each one means.
#[derive(Serialize, Clone, Copy, PartialEq)]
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

pub fn facts(repo: &Repo, tree: &Tree) -> Facts {
    let head = tree.head.as_deref();
    // With a diverged main the numbers are those against the local one.
    let main = repo.refs().main.as_ref().and_then(|m| m.tips.first());
    let (behind, ahead) = head.zip(main).and_then(|(h, m)| behind_ahead(repo, m, h)).unzip();
    let committed = head.and_then(|h| line(&mut git(&repo.dir, &["rev-list", "--max-count=1", "--timestamp", h])));
    let status = tree.admin.as_ref().and_then(|_| status(&tree.path));
    let count = |f: fn(&Status) -> &Vec<String>| status.as_ref().filter(|s| s.whole).map(|s| f(s).len());
    let state = state(repo, tree);
    Facts {
        repo: repo.path.to_string_lossy().into_owned(),
        name: tree.name.clone(),
        path: tree.path.to_string_lossy().into_owned(),
        branch: tree.branch.clone(),
        head: tree.head.clone(),
        main_checkout: tree.main_checkout,
        state,
        finished: state.finished(),
        committed: committed.and_then(|c| c.split(' ').next()?.parse().ok()),
        ahead,
        behind,
        changed: count(|s| &s.changed),
        untracked: count(|s| &s.untracked),
        ignored: count(|s| &s.ignored),
    }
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
    let each: Vec<State> = main.tips.iter().map(|m| state_against(repo, m, tip, &reflog)).collect();
    match each[..] {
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
    let log = read(&mut git(&repo.dir, &["reflog", "show", "--format=%H %gs", &full, "--"])).unwrap_or_default();
    text(&log).lines().filter_map(|l| l.split_once(' ')).map(|(c, m)| (c.to_string(), m.to_string())).collect()
}

fn state_against(repo: &Repo, main: &str, tip: &str, reflog: &[(String, String)]) -> State {
    let own_commit = reflog.iter().any(|(_, message)| message.starts_with("commit"));
    if behind_ahead(repo, main, tip).is_some_and(|(_, ahead)| ahead == 0) {
        return if own_commit { State::Merged } else { State::New };
    }
    let start = reflog.last().filter(|(_, message)| message.starts_with("branch: Created from"));
    let Some((start, _)) = start.filter(|_| own_commit) else { return State::Open };
    let trees = [main, tip, start].map(|c| format!("{c}^{{tree}}"));
    let trees = read(&mut git(&repo.dir, &["rev-parse", &trees[0], &trees[1], &trees[2]])).unwrap_or_default();
    let trees = text(&trees);
    let [main_tree, tip_tree, start_tree] = trees.lines().collect::<Vec<_>>()[..] else { return State::Open };
    let adds_nothing = |base| merged_tree(repo, base, main, tip).is_some_and(|t| t == main_tree);
    // The second question sees what main took back: after a merge git's own base is the branch itself.
    if tip_tree != start_tree && adds_nothing(None) && adds_nothing(Some(start)) {
        State::Squashed
    } else {
        State::Open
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

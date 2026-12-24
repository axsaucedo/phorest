//! What wtt knows about a worktree.

use crate::git::{Repo, Tree};
use serde::Serialize;

/// One worktree as `wtt list --json` shows it. ADR-002 calls it W.
#[derive(Serialize)]
pub struct Facts {
    pub repo: String,
    pub name: String,
    pub path: String,
    pub branch: Option<String>,
    pub head: Option<String>,
    pub main_checkout: bool,
}

pub fn facts(repo: &Repo, tree: &Tree) -> Facts {
    Facts {
        repo: repo.path.to_string_lossy().into_owned(),
        name: tree.name.clone(),
        path: tree.path.to_string_lossy().into_owned(),
        branch: tree.branch.clone(),
        head: tree.head.clone(),
        main_checkout: tree.main_checkout,
    }
}

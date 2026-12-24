# Spike 3: facts

**Hypothesis.** `git worktree list --porcelain -z`, `git status --porcelain=v2 -z` and `git rev-list --count` give right answers for odd names and odd states, and `origin/HEAD` names main.

**Rerun.** `python3 .github/adrs/001-worktree-tool/research/spikes/03-facts.py`. One to three minutes on the loaded machine, one git process at a time, git 2.54.0, macOS.

## Cases

"WRONG" means that the plain reading of git's answer is not what is true, also where git may intend it that way. TMP is the test folder.

| Case | git is | What it said |
|---|---|---|
| 12 odd worktree folders, list -z | **WRONG** | missing {'TMP/wts/café split'}, extra {'TMP/wts/café split'} |
| same, list without -z | **WRONG** | 2 not found: {'TMP/wts/new\nline', 'TMP/wts/café split'} |
| odd file names and a rename, status v2 -z | **WRONG** | differences: {('café split.ign', '!'), ('café split', '?'), ('café split.ign', '!'), ('café split', '?')} |
| unicode branch name | right | plain UTF-8, not quoted |
| detached | right | ['worktree', 'HEAD', 'detached'] |
| locked, reason with a newline | right | 'two\nlines' |
| folder deleted | right | gitdir file points to non-existent location |
| folder deleted, locked | **WRONG** | keys: worktree, HEAD, branch, locked |
| folder replaced by a plain one | right | gitdir file points to non-existent location |
| git status in that plain folder | right | exit 128, fatal: not a git repository (or any of the parent directories): .git |
| folder replaced by another repository | **WRONG** | no prunable line, looks healthy |
| same, asked with rev-parse --git-common-dir | right | the common folder differs, so it can be told |
| git status in a plain folder that replaced a worktree inside the main checkout | **WRONG** | exit 0, it answers for the main checkout |
| same, asked with rev-parse --git-common-dir | **WRONG** | the common folder is the same, so it can not be told |
| rev-parse --absolute-git-dir is under COMMON/worktrees/ | right | true for a real worktree, false for both replacements |
| git worktree remove on it | right | exit 128, fatal: validation failed, cannot remove working tree: 'TMP/st/replaced-by-clone/.git' is not a .git file, error code 10 |
| folder moved by hand | right | gitdir file points to non-existent location |
| rebase stopped halfway shows its branch | **WRONG** | list: ['worktree', 'HEAD', 'detached'], status: (detached) |
| branch with no commit yet | right | HEAD 000000000000, status oid (initial) |
| bare repository | right | first entry: {'worktree': 'TMP/bare.git', 'bare': ''} |
| git folder kept elsewhere, first entry is the checkout | **WRONG** | TMP/sep.git |
| submodule, first entry is the checkout | **WRONG** | TMP/super/.git/modules/sub |
| asked through a symlink | right | TMP/states |
| behind 1, ahead 2 | right | ['1', '2'] |
| no upstream | right | status has no branch.ab line, so it must not be read as 0 and 0 |
| upstream gone | right | upstream origin/main, no branch.ab line |
| a tag has the branch's name, asked by short name | **WRONG** | git picks the tag, exit 0, warning: refname 'feat' is ambiguous. |
| clone, main is called trunk, a branch main also exists | right | origin/HEAD says trunk |
| remote added by hand, then fetch | right | origin/HEAD says trunk |
| origin renames trunk to develop, then fetch --prune | **WRONG** | origin/HEAD says trunk |
| that stale answer can be seen | right | rev-parse --verify exits 1 |
| origin still has trunk, but develop is its main | **WRONG** | origin/HEAD says trunk |
| same, after git remote set-head origin --auto | right | origin/HEAD says develop |
| no remote | **WRONG** | origin/HEAD says nothing; the main checkout is on refs/heads/trunk |
| no remote, main checkout on a work branch | **WRONG** | the main checkout is on refs/heads/work; init.defaultBranch says main |

## Verdict

**Parsing holds with `-z`, with one exception. The meaning needs care, and `origin/HEAD` alone does not find main.**

- **Names.** With `-z` every name comes back as made, except an accent stored as a separate character. git on macOS returns the composed form. Comparing it as text with a path from elsewhere fails, so compare after the same normalisation or by file identity. Without `-z` a folder with a newline is lost.
- **Missing folder.** `prunable` tells it, but not for a locked worktree. Check that the folder exists.
- **Replaced folder.** A path can hold something else now. For another repository the list looks healthy. For a plain folder inside the main checkout, `git status` answers for the main checkout with exit 0. One check tells all of these: `git -C <path> rev-parse --absolute-git-dir` must lie under `<common dir>/worktrees/`.
- **Rebase.** During a rebase both commands say detached and do not name the branch. git keeps the name in `rebase-merge/head-name` in the worktree's git folder. We did not test reading it.
- **First entry.** It is the git folder and not the checkout for a submodule and for `--separate-git-dir`. Leave them out of version 1, or find the checkout another way.
- **No upstream.** The `branch.ab` line is absent. Show "none", not 0 and 0.
- **Short names.** A tag with the branch's name wins, with a warning on stderr and exit 0. Always pass `refs/heads/<name>`.

## Finding main

`git symbolic-ref refs/remotes/origin/HEAD` is right after a clone and after a fetch in a repository with a remote added by hand. It stays stale when the remote changes its main branch, and fetch does not repair it. If the old branch is gone, `rev-parse --verify` shows the problem. If the old branch still exists, nothing local shows it. `git remote set-head origin --auto` repairs it, but it asks the remote and writes a ref, so it belongs in the command that updates main and not in the list.

The order we propose: `origin/HEAD` when it resolves, else local `main`, else local `master`, else unknown. With unknown, nothing is ever finished. The branch of the main checkout and `init.defaultBranch` were both wrong in the last case, so do not guess from them.

## What it means for the tool

- Read everything with `-z` and cut the list on an empty line. A lock reason can hold a newline.
- A rename in status v2 has a second path after its own NUL. A parser that forgets it reads the old name as a new entry.
- Test for "is this still our worktree" before any other question about a path, and again just before a removal.

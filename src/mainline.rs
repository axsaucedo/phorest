//! Moving main forward: bringing it up to date, branches that start from it, and landing them. Main only ever
//! fast-forwards.

use crate::effects::{self, Mode, No};
use crate::facts::State;
use crate::git::{self, Repo, Temp, Tree, git, line, read, text};
use crate::look::{self, AMBER, DIM, Ink, Line, RED, Span, To, plain, span};
use crate::{
    Args, Failure, complain, count, facts, failed, purge_old, purged_lines, refused, remark, removed, repos, short,
    word,
};
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::ffi::OsStr;
use std::io::Write;
use std::os::unix::{fs::PermissionsExt, process::CommandExt};
use std::path::Path;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};
use std::{env, fs, process, thread};

const FETCH_LIMIT: Duration = Duration::from_secs(30);

/// Pruning is off whatever the settings say: it deletes local tags too, and a tag can be all that holds a commit.
const FETCH: [&str; 5] = ["fetch", "--quiet", "--no-write-fetch-head", "--no-prune", "--no-prune-tags"];

/// ADR-002 says what each one means.
#[derive(Serialize, Deserialize, Clone, Copy, PartialEq)]
#[serde(rename_all = "kebab-case")]
pub enum Outcome {
    Updated,
    Current,
    Ahead,
    NoRemote,
    Unreachable,
    Diverged,
    Blocked,
}

impl Outcome {
    /// Nothing may be built on main as it is now.
    pub fn stops(self) -> bool {
        matches!(self, Outcome::Diverged | Outcome::Blocked)
    }
}

/// What happened, and more about it in words.
pub type Answer = (Outcome, Option<String>);

#[derive(Serialize, Deserialize)]
pub struct Update {
    pub repo: String,
    pub main: Option<String>,
    pub result: Outcome,
    pub detail: Option<String>,
}

/// Set when a person or the system asks the program to end. A fetch runs in a session of its own, where Ctrl-C does not
/// reach it, so it has to be stopped from here.
static STOPPED: AtomicBool = AtomicBool::new(false);

fn catch_signals() {
    extern "C" fn stop(_: libc::c_int) {
        STOPPED.store(true, Ordering::Relaxed);
    }
    for signal in [libc::SIGINT, libc::SIGTERM, libc::SIGHUP] {
        unsafe {
            // nohup asks for a signal to be ignored, and that stays.
            if libc::signal(signal, stop as extern "C" fn(libc::c_int) as libc::sighandler_t) == libc::SIG_IGN {
                libc::signal(signal, libc::SIG_IGN);
            }
        }
    }
}

/// git for a command that changes something. git::git is made for reading: it drops the owner's variables, turns off the
/// lfs filter and fetches no missing objects, and files written that way would be wrong. Here only what would point git at
/// another repository is dropped. Nothing may ask for a password.
pub fn effect<S: AsRef<OsStr>>(dir: &Path, args: &[S]) -> Command {
    // The list of `git rev-parse --local-env-vars`, but for GIT_CONFIG_COUNT, which holds settings of the owner.
    const ELSEWHERE: &str = "GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_CONFIG GIT_CONFIG_PARAMETERS GIT_OBJECT_DIRECTORY \
        GIT_DIR GIT_WORK_TREE GIT_IMPLICIT_WORK_TREE GIT_GRAFT_FILE GIT_INDEX_FILE GIT_NO_REPLACE_OBJECTS \
        GIT_REPLACE_REF_BASE GIT_PREFIX GIT_SHALLOW_FILE GIT_COMMON_DIR GIT_NAMESPACE";
    let start = || {
        let mut c = Command::new("git");
        ELSEWHERE.split_whitespace().for_each(|v| _ = c.env_remove(v));
        // Housekeeping would count towards the limit of a fetch, and start in every repository at once.
        c.args(["-c", "credential.interactive=false", "-c", "maintenance.auto=false", "-C"]).arg(dir);
        c.env("GIT_TERMINAL_PROMPT", "0").env("SSH_ASKPASS_REQUIRE", "never").stdin(Stdio::null());
        c
    };
    let mut c = start();
    let his = ["GIT_SSH_COMMAND", "GIT_SSH"].iter().any(|v| env::var_os(v).is_some());
    if !his && line(start().args(["config", "core.sshCommand"])).is_none() {
        c.env("GIT_SSH_COMMAND", "ssh -o BatchMode=yes");
    }
    c.args(args);
    c
}

fn stopped() -> Result<(), String> {
    if STOPPED.load(Ordering::Relaxed) { Err("stopped by a signal".into()) } else { Ok(()) }
}

/// Gives a command a session of its own. It is a group that can be stopped as a whole, it has no terminal to ask on, and
/// Ctrl-C does not reach it: a git that dies while it writes files leaves half of them.
pub fn apart(c: &mut Command) -> &mut Command {
    unsafe { c.pre_exec(|| if libc::setsid() < 0 { Err(std::io::Error::last_os_error()) } else { Ok(()) }) }
}

/// Runs a command to its end, or to the limit. The error is what it said. It writes to a file and not to a pipe, because
/// a program that it leaves behind, such as a shared ssh connection, would keep a pipe open.
pub fn run(c: &mut Command, limit: Option<Duration>) -> Result<(), String> {
    let temp = Temp::new().ok_or("no temporary folder can be made")?;
    let said = temp.0.join("said");
    let file = fs::File::create(&said).map_err(|e| e.to_string())?;
    c.stdout(file.try_clone().map_err(|e| e.to_string())?).stderr(file);
    if limit.is_some() {
        apart(c);
    }
    let mut child = c.spawn().map_err(|e| format!("git does not start: {e}"))?;
    let ok = match limit {
        None => child.wait().is_ok_and(|s| s.success()),
        Some(limit) => {
            let start = Instant::now();
            loop {
                if let Ok(Some(status)) = child.try_wait() {
                    break status.success();
                }
                if stopped().is_err() || start.elapsed() > limit {
                    end(&mut child);
                    stopped()?;
                    return Err(format!("no answer after {} seconds", limit.as_secs()));
                }
                thread::sleep(Duration::from_millis(20));
            }
        }
    };
    if ok { Ok(()) } else { Err(reason(&text(&fs::read(&said).unwrap_or_default()))) }
}

/// Runs a command that reads this text.
pub fn tell(c: &mut Command, input: &str) -> Result<(), String> {
    let temp = Temp::new().ok_or("no temporary folder can be made")?;
    let file = temp.0.join("input");
    let file = fs::write(&file, input).and_then(|()| fs::File::open(&file)).map_err(|e| e.to_string())?;
    run(c.stdin(file), None)
}

/// Asks the whole group to end, since git then takes its lock files away, and kills what is left after two seconds.
fn end(child: &mut Child) {
    let group = -(child.id() as i32);
    unsafe { libc::kill(group, libc::SIGTERM) };
    let start = Instant::now();
    while start.elapsed() < Duration::from_secs(2) && matches!(child.try_wait(), Ok(None)) {
        thread::sleep(Duration::from_millis(20));
    }
    unsafe { libc::kill(group, libc::SIGKILL) };
    let _ = child.wait();
}

/// The errors in what git said, with the names of files that it lists below them.
fn reason(said: &str) -> String {
    let errors = said.lines().filter(|l| ["error: ", "fatal: ", "\t"].iter().any(|s| l.starts_with(s)));
    let errors: Vec<&str> =
        errors.map(|l| l.trim_start_matches("error: ").trim_start_matches("fatal: ").trim()).collect();
    if errors.is_empty() { said.split_whitespace().collect::<Vec<_>>().join(" ") } else { errors.join(" ") }
}

/// Asks origin for its branches. None if that went well.
fn fetch(repo: &Repo) -> Option<Answer> {
    catch_signals();
    if line(&mut git(&repo.dir, &["remote", "get-url", "origin"])).is_none() {
        return Some((Outcome::NoRemote, None));
    }
    // A mirror takes the branches of origin in the place of the local ones, and commits would be lost.
    let into = read(&mut git(&repo.dir, &["config", "--get-all", "remote.origin.fetch"])).unwrap_or_default();
    let into = text(&into);
    let into: Vec<&str> = into.lines().filter_map(|l| l.split_once(':')).map(|(_, to)| to).collect();
    if into.is_empty() || into.iter().any(|to| to.starts_with("refs/heads/") || *to == "refs/*") {
        let why = "remote.origin.fetch does not keep the branches of origin apart from the local ones";
        return Some((Outcome::Blocked, Some(why.into())));
    }
    let mut c = effect(&repo.dir, &[&FETCH[..], &["--no-recurse-submodules", "origin"]].concat());
    let failed = run(&mut c, Some(FETCH_LIMIT)).err()?;
    // Whoever stops the program does not want it to go on with the last known state.
    let result = if stopped().is_err() { Outcome::Blocked } else { Outcome::Unreachable };
    Some((result, Some(failed)))
}

/// Moves main to the last known main of origin and puts that together with how the fetch went. The repository is read
/// again: a fetch can take long, and somebody may have switched branches meanwhile.
fn advance(common: &Path, repo: String, fetched: Option<Answer>) -> Update {
    let answer = |main, (result, detail): Answer| Update { repo: repo.clone(), main, result, detail };
    let now = match git::open(common) {
        Ok(now) => now,
        Err(e) => return answer(None, (Outcome::Blocked, Some(e))),
    };
    let refs = now.refs();
    let main = refs.main.as_ref().map(|m| m.name.clone());
    if let Some(known @ (Outcome::NoRemote | Outcome::Blocked, _)) = fetched {
        return answer(main, known);
    }
    let moved = match &refs.main {
        None => (Outcome::Blocked, Some("no main branch is known".to_string())),
        Some(m) if !refs.branches.contains_key(&m.name) => {
            (Outcome::Current, Some(format!("there is no local {}", m.name)))
        }
        Some(m) if !m.on_origin => (Outcome::Ahead, Some(format!("origin has no {}", m.name))),
        Some(m) => move_main(&now, &format!("refs/remotes/origin/{}", m.name)),
    };
    let both = match (fetched, moved) {
        (None, moved) => moved,
        (Some((unreachable, away)), (result, why)) => {
            let away = format!("origin: {}", away.unwrap_or_default());
            match (result, why) {
                (Outcome::Diverged | Outcome::Blocked, why) => {
                    (result, Some(format!("{}; {away}", why.unwrap_or_default())))
                }
                (Outcome::Updated, Some(n)) => (unreachable, Some(format!("{away}; {n} from the last fetch"))),
                _ => (unreachable, Some(away)),
            }
        }
    };
    answer(main, both)
}

/// Fast-forwards the local main to this commit, together with the checkout it is in. If anything is in the way, neither a
/// file nor a ref has changed.
pub fn move_main(repo: &Repo, commit: &str) -> Answer {
    let blocked = |why: String| (Outcome::Blocked, Some(why));
    if let Err(why) = stopped() {
        return blocked(why);
    }
    let refs = repo.refs();
    let Some(main) = refs.main.as_ref().map(|m| &m.name).filter(|m| refs.branches.contains_key(*m)) else {
        return blocked("there is no local main".into());
    };
    let range = format!("refs/heads/{main}...{commit}");
    let counts = line(&mut git(&repo.dir, &["rev-list", "--left-right", "--count", &range]));
    let counts =
        counts.as_deref().and_then(|c| c.split_once('\t')).and_then(|(a, b)| Some((a.parse().ok()?, b.parse().ok()?)));
    let new = match counts {
        None => return blocked(format!("git cannot compare {main} with {commit}")),
        Some((0, 0)) => return (Outcome::Current, None),
        Some((own, 0)) => return (Outcome::Ahead, Some(count(own, "commit"))),
        Some((0, new)) => new,
        Some((own, new)) => {
            return (
                Outcome::Diverged,
                Some(format!("{} only here, {} only on the other side", count(own, "commit"), count(new, "commit"))),
            );
        }
    };
    let holders: Vec<&Tree> = repo.trees.iter().filter(|t| t.branch.as_ref() == Some(main)).collect();
    let done = match holders[..] {
        // Not update-ref: git then refuses when a rebase in some worktree holds main.
        [] => {
            let into = format!("{commit}:refs/heads/{main}");
            run(apart(&mut effect(&repo.dir, &[&FETCH[..], &[".", &into]].concat())), None)
        }
        [tree] => fast_forward(tree, commit),
        // Only one of the folders would move, and in the others the new work would look deleted.
        _ => Err(format!("{main} is checked out in two folders")),
    };
    done.map_or_else(blocked, |()| (Outcome::Updated, Some(count(new, "commit"))))
}

fn fast_forward(tree: &Tree, commit: &str) -> Result<(), String> {
    let at = tree.path.display();
    let admin = tree.admin.as_ref().ok_or_else(|| format!("its folder is missing: {at}"))?;
    if let Some(operation) = facts::operations(admin).first() {
        return Err(format!("a {operation} is in progress in {at}"));
    }
    // git writes the files first and moves the branch after that. If the branch is locked it stops in between, so whether
    // it can be moved is asked before: this takes the locks and gives them back.
    let ask = format!("start\nupdate HEAD {commit}\nprepare\nabort\n");
    tell(&mut effect(&tree.path, &["update-ref", "--stdin"]), &ask)?;
    let merge = ["merge", "--ff-only", "--no-overwrite-ignore", "--no-autostash", commit];
    run(apart(&mut effect(&tree.path, &merge)), None)
}

/// One repository: its path, its main, how that went, and more about it.
pub fn row(u: &Update) -> Vec<Vec<Span>> {
    let ink = match u.result {
        Outcome::Updated => Ink::Text,
        Outcome::Diverged | Outcome::Blocked => AMBER,
        Outcome::Unreachable => RED,
        _ => DIM,
    };
    let main = span(Ink::Text, plain(u.main.as_deref().unwrap_or("-")));
    let detail = span(DIM, plain(u.detail.as_deref().unwrap_or_default()));
    vec![span(Ink::Glow, short(&u.repo)), main, span(ink, word(u.result)), detail]
}

pub fn update(args: &Args) -> Result<(), Failure> {
    let all = git::parallel(&repos(args.repo.as_ref(), true)?, |r| {
        advance(&r.common, r.path.to_string_lossy().into_owned(), fetch(r))
    });
    let behind = all.iter().filter(|u| u.result.stops() || u.result == Outcome::Unreachable).count();
    let of = |n: usize| format!("{n} {}", if n == 1 { "repository" } else { "repositories" });
    if !args.json {
        let mut lines = vec![Line::Title("update".into())];
        lines.extend(look::rows(all.iter().map(row).collect(), &[], &[0, 1, 3], To::Out));
        let moved = all.iter().filter(|u| u.result == Outcome::Updated).count();
        let mut foot = vec![(Ink::Glow, moved.to_string())];
        foot.push((DIM, format!(" of {} moved forward", of(all.len()))));
        look::panel(To::Out, lines, foot);
    }
    let error = (behind > 0).then(|| format!("main is not up to date in {}", of(behind)));
    if args.json {
        // Not through Failure, which would lose the order of the fields.
        println!("{}", serde_json::to_string(&Updates { error: &error, repos: &all }).unwrap_or_default());
        process::exit(error.is_some() as i32);
    }
    error.map_or(Ok(()), |e| Err(failed(e)))
}

#[derive(Serialize)]
struct Updates<'a> {
    #[serde(skip_serializing_if = "Option::is_none")]
    error: &'a Option<String>,
    repos: &'a [Update],
}

#[derive(Serialize)]
struct Made {
    path: String,
    branch: String,
    update: Outcome,
}

pub fn new(args: &Args) -> Result<(), Failure> {
    let name = args.words[1].to_str().filter(|n| is_branch_name(n));
    let name =
        name.ok_or_else(|| failed(format!("{} cannot be a branch name", plain(&args.words[1].to_string_lossy()))))?;
    let from = args.repo.clone().or_else(|| env::current_dir().ok()).unwrap_or_default();
    let common = git::discover(&from).ok_or_else(|| failed(format!("{}: no repository there", from.display())))?;
    let repo = git::open(&common).map_err(failed)?;
    let path = repo.path.join(".github/worktrees").join(name);
    free(&repo, &path, name)?;
    let fetched = fetch(&repo);
    // Asked again before main moves, since the fetch may have brought a branch of this name.
    let repo = git::open(&common).map_err(failed)?;
    free(&repo, &path, name)?;
    let update = advance(&common, String::new(), fetched);
    let why = plain(update.detail.as_deref().unwrap_or_default());
    let stop = |text: String| Failure(1, text, json!({ "update": update.result }));
    let refs = repo.refs();
    let start = refs.main.as_ref().map(|m| match refs.branches.contains_key(&m.name) {
        true => format!("refs/heads/{}", m.name),
        false => format!("refs/remotes/origin/{}", m.name),
    });
    let start = start.ok_or_else(|| stop("there is no main branch with a commit to start from".into()))?;
    if update.result.stops() {
        return Err(stop(format!("main is {}: {why}", word(update.result))));
    }
    make(&repo, &path, name, &start).map_err(stop)?;
    if let Err(e) = exclude(&repo, &path) {
        complain(&format!("the line for .git/info/exclude could not be written: {e}"));
    }
    if update.result == Outcome::Unreachable {
        complain(&format!("started from the last known main. {why}"));
    }
    let path = fs::canonicalize(&path).unwrap_or(path).to_string_lossy().into_owned();
    if args.json {
        let made = Made { path, branch: name.into(), update: update.result };
        println!("{}", serde_json::to_string(&made).unwrap_or_default());
    } else {
        look::line(To::Out, &span(Ink::Glow, plain(&path)));
    }
    Ok(())
}

/// git reads names like @{-1} as another branch and prints that one.
fn is_branch_name(name: &str) -> bool {
    line(&mut git(Path::new("/"), &["check-ref-format", "--branch", name])).is_some_and(|n| n == name)
}

/// Refuses if there is a branch of this name here or on origin, or anything at the path.
fn free(repo: &Repo, path: &Path, name: &str) -> Result<(), Failure> {
    if !repo.trees.iter().any(|t| t.main_checkout && t.admin.is_some()) {
        return Err(failed("a repository without a main checkout has no place for it"));
    }
    let list = ["for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin"];
    let list = read(&mut git(&repo.dir, &list)).ok_or_else(|| failed("git cannot list the branches"))?;
    for full in text(&list).lines() {
        let here = full.strip_prefix("refs/heads/");
        let Some(branch) = here.or(full.strip_prefix("refs/remotes/origin/")) else { continue };
        // Two names that differ only in case share one file on this disk, and git does not always notice.
        if branch.to_lowercase() == name.to_lowercase() {
            let place = if here.is_some() { "here" } else { "on origin" };
            return Err(failed(format!("there is a branch {} {place}", plain(branch))));
        }
        // git keeps a branch as a file and the part before a slash as a folder.
        let below = |a: &str, b: &str| a.strip_prefix(b).is_some_and(|rest| rest.starts_with('/'));
        if here.is_some() && (below(branch, name) || below(name, branch)) {
            return Err(failed(format!("the branch {} leaves no room for one named {name}", plain(branch))));
        }
    }
    // Itself, or else the last folder above it that is there.
    if let Some(there) = path.ancestors().find(|p| p.symlink_metadata().is_ok()).filter(|p| *p == path || !p.is_dir()) {
        return Err(failed(format!("there is something at {}", there.display())));
    }
    for tree in repo.trees.iter().filter(|t| !t.main_checkout) {
        let at = tree.path.display();
        if tree.path == path {
            return Err(failed(format!("git still knows a worktree at {at}. `git worktree prune` makes it forget")));
        }
        if path.starts_with(&tree.path) {
            return Err(failed(format!("it would lie inside the worktree {at}")));
        }
        if tree.branch.as_deref() == Some(name) {
            return Err(failed(format!("{at} is on a branch {name} without a commit")));
        }
    }
    Ok(())
}

/// The branch is made first and by itself, so that after a failure it is known to be ours to take away.
fn make(repo: &Repo, path: &Path, name: &str, start: &str) -> Result<(), String> {
    let full = format!("refs/heads/{name}");
    run(&mut effect(&repo.path, &["branch", "--no-track", name, start]), None)?;
    let tip = line(&mut git(&repo.dir, &["rev-parse", "--verify", &full])).unwrap_or_default();
    let new_folders: Vec<&Path> = path.ancestors().skip(1).take_while(|p| !p.exists()).collect();
    let add = [OsStr::new("worktree"), OsStr::new("add"), OsStr::new("--quiet"), path.as_os_str(), OsStr::new(name)];
    let Err(why) = run(&mut effect(&repo.path, &add), None) else { return Ok(()) };
    // A post-checkout hook that fails makes git fail too, but the worktree is whole then. While git still works on one it
    // is locked.
    let real = fs::canonicalize(path).ok();
    let now = git::open(&repo.common)?;
    if now.trees.iter().any(|t| Some(&t.path) == real.as_ref() && t.admin.is_some() && t.locked.is_none()) {
        complain(&format!("the worktree is made, but its post-checkout hook failed: {}", plain(&why)));
        return Ok(());
    }
    // Only folders that are empty, and the branch only if nobody has committed to it.
    new_folders.iter().for_each(|f| _ = fs::remove_dir(f));
    if tip.is_empty() {
        // For git no commit to compare with means any commit.
        return Err(format!("{why}. git does not say where it is, so the branch {name} stays"));
    }
    let _ = run(&mut effect(&repo.dir, &["update-ref", "-d", &full, &tip]), None);
    Err(why)
}

/// Keeps the folder of worktrees out of the status of the main checkout, unless something ignores it already. The
/// worktree is there by now: a pattern that ends in a slash matches only a folder that exists.
fn exclude(repo: &Repo, path: &Path) -> std::io::Result<()> {
    const LINE: &str = "/.github/worktrees/";
    let ignored = git(&repo.path, &["check-ignore", "--quiet"]).arg("--").arg(path).status()?.success();
    let file = repo.common.join("info/exclude");
    let had = text(&fs::read(&file).unwrap_or_default());
    if ignored || had.lines().any(|l| l == LINE) {
        return Ok(());
    }
    fs::create_dir_all(repo.common.join("info"))?;
    let newline = if had.is_empty() || had.ends_with('\n') { "" } else { "\n" };
    fs::OpenOptions::new().create(true).append(true).open(file)?.write_all(format!("{newline}{LINE}\n").as_bytes())
}

pub fn land(args: &Args) -> Result<(), Failure> {
    let (all, word) = (repos(None, true)?, &args.words[1]);
    let name = plain(&word.to_string_lossy());
    let text = format!("{name} is not landed");
    let no = |no: No| refused(no, &text, false, args.json);
    let registered = crate::registered(&all);
    let (repo, tree) = crate::to_remove(&all, word)?;
    let (common, mut path) = (&repo.common, tree.path.clone());
    if tree.note.is_some() {
        // A removal of it was cut off. Whole again, it tells whether it had landed before that.
        path = effects::restore(common, &path).map_err(|e| no(e.into()))?.0;
    }
    // Asked before the fetch, so that a refusal changes nothing, and after it, since it can take long.
    to_land(common, &path, &registered).map_err(no)?;
    let fetched = fetch(repo);
    let (now, branch, tip) = to_land(common, &path, &registered).map_err(no)?;
    if let Some((Outcome::Unreachable, why)) = &fetched {
        complain(&format!("goes on from the last known main. origin: {}", plain(why.as_deref().unwrap_or_default())));
    }
    let commit = match (tip, fetched) {
        (_, Some((Outcome::Blocked, why))) => return Err(no(why.unwrap_or_default().into())),
        (Some(tip), _) => Some(merge(&now, &branch, &tip).map_err(|e| no(e.into()))?),
        (None, fetched) => {
            let update = advance(common, String::new(), fetched);
            if update.result.stops() {
                let why = update.detail.unwrap_or_default();
                return Err(no(format!("main is {}: {why}", crate::word(update.result)).into()));
            }
            None
        }
    };

    // Whoever stops it while main moves gets a whole main, and nothing after that.
    let done = stopped().map_err(|e| e.into());
    let done =
        done.and_then(|()| effects::remove(common, &path, &registered, Mode::Plain)).map_err(|no| match &commit {
            None => refused(no, &format!("{name} is in main already, but it is not removed"), false, args.json),
            Some(c) => {
                let text = format!("{name} has landed as {}, but it is not removed", &c[..10]);
                let mut failure = refused(no, &text, false, args.json);
                failure.2["commit"] = json!(c);
                failure
            }
        })?;
    done.branch_stays.iter().for_each(|why| remark(why));
    let purged = purge_old(repo);
    if args.json {
        println!("{}", json!({ "commit": commit, "removed": done.trashed, "purged": purged }));
        return Ok(());
    }
    let row = match &commit {
        Some(c) => vec![(Ink::Glow, c[..10].to_string()), (Ink::Text, format!("  Merge branch '{}'", plain(&branch)))],
        None => span(DIM, "it was in main already"),
    };
    let mut lines = vec![Line::Title("landed".into()), Line::Row(row), Line::Title("moved to the trash".into())];
    lines.extend(removed(std::slice::from_ref(&done.trashed)));
    lines.extend(purged_lines(&purged));
    let main = now.refs().main.as_ref().map(|m| m.name.as_str()).unwrap_or_default();
    let range = format!("refs/remotes/origin/{main}..refs/heads/{main}");
    let ahead = line(&mut git(&now.dir, &["rev-list", "--count", &range])).and_then(|n| n.parse().ok());
    let mut foot = span(DIM, "nothing is pushed");
    if let Some(ahead @ 1..) = ahead {
        let ahead = (Ink::Glow, count(ahead, "commit"));
        foot.splice(0..0, [(DIM, format!("{} is ", plain(main))), ahead, (DIM, " ahead of origin, ".into())]);
    }
    look::panel(To::Out, lines, foot);
    Ok(())
}

/// The repository as it is now, the branch, and its commit if that is still to be merged. An error is why it cannot land.
fn to_land(common: &Path, path: &Path, registered: &[&Path]) -> Result<(Repo, String, Option<String>), No> {
    let programs = facts::programs();
    let repo = git::open(common)?;
    let tree = repo.trees.iter().find(|t| t.path == path).ok_or("it is not there any more")?;
    let mut facts = facts::facts(&repo, tree, registered, programs.as_ref());
    let state = facts.state;
    if state != State::Merged {
        facts.blockers.retain(|b| b.kind != "commits");
    }
    effects::against(facts, tree, Mode::Plain)?;
    let branch = tree.branch.clone().unwrap_or_default();
    let tip = repo.refs().branches.get(&branch).cloned();
    let why = match state {
        State::Merged => return Ok((repo, branch, None)),
        State::New if tip.as_ref().is_some_and(|t| landed(&repo, &branch, t)) => return Ok((repo, branch, None)),
        State::Open => return Ok((repo, branch, tip)),
        State::New => "it has no commit of its own",
        State::Squashed => "its work is in main already, without a merge. phorest remove takes it",
        State::Detached => "it is on no branch",
        State::Unknown => "it is not known which branch is main",
        State::Main => "it is main itself",
    };
    Err(why.into())
}

/// Has main a merge of this commit under this name? The reflog does not tell when all of the branch came by cherry-pick,
/// and then a landing that was cut off after the merge looks like a new branch.
fn landed(repo: &Repo, branch: &str, tip: &str) -> bool {
    let Some(main) = repo.refs().main.as_ref().and_then(|m| m.tips.first()) else { return false };
    let range = format!("{tip}..{main}");
    let log = read(&mut git(&repo.dir, &["log", "--merges", "--format=%P %s", &range])).unwrap_or_default();
    text(&log).lines().any(|l| l.ends_with(&format!(" {tip} Merge branch '{branch}'")))
}

/// Makes the merge commit and moves main to it in one step, also when origin is ahead. Until then no file and no ref has
/// changed.
fn merge(repo: &Repo, branch: &str, tip: &str) -> Result<String, String> {
    let main = repo.refs().main.as_ref().ok_or("it is not known which branch is main")?;
    let [onto] = &main.tips[..] else {
        return Err(format!("{} and the one of origin have diverged", main.name));
    };
    // With the owner's merge drivers and settings, as his own merge would. Attributes come from main, and not from the
    // folder that git starts in: that may be on another branch, or behind origin.
    let form = ["merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", onto, tip];
    let (code, out) = answer(effect(&repo.dir, &form).env("GIT_ATTR_SOURCE", onto))?;
    let mut names = out.split('\0').filter(|n| !n.is_empty());
    let tree = names.next().ok_or("git merge-tree gave no answer")?;
    if code == 1 {
        return Err(format!("it conflicts with {} in {}", main.name, names.collect::<Vec<_>>().join(", ")));
    }
    let message = format!("Merge branch '{branch}'");
    let mut form = vec!["commit-tree", tree, "-p", onto, "-p", tip, "-m", &message];
    // commit-tree does not look at this setting by itself.
    if line(&mut effect(&repo.dir, &["config", "--type=bool", "commit.gpgSign"])).as_deref() == Some("true") {
        form.push("-S");
    }
    let (_, commit) = answer(&mut effect(&repo.dir, &form))?;
    let commit = commit.trim_end();
    // Read again: whoever has switched branches meanwhile would get this merge on the other branch.
    let repo = &git::open(&repo.common)?;
    match move_main(repo, commit) {
        (Outcome::Updated, _) => {
            // Asked where main is checked out, since core.hooksPath may be relative. `git hook list` knows the ones in
            // settings too, but came with git 2.54. No older git runs any but the files.
            let holder = repo.trees.iter().find(|t| t.branch.as_ref() == Some(&main.name));
            let at = holder.map_or(&repo.path, |t| &t.path);
            let file = |hook: &str| {
                let form = ["rev-parse", "--path-format=absolute", "--git-path", &format!("hooks/{hook}")];
                let found = line(&mut effect(at, &form)).and_then(|f| fs::metadata(f).ok());
                found.is_some_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
            };
            // One that is switched off has that word and a tab before its name: disabled, or event-disabled.
            let off = |l: &str| l.split_once('\t').is_some_and(|(word, _)| word.ends_with("disabled"));
            let listed = |hook: &str| {
                let all = read(&mut effect(at, &["hook", "list", hook]));
                all.is_some_and(|all| text(&all).lines().any(|l| !off(l)))
            };
            let has = |hook: &&str| file(hook) || listed(hook);
            let hooks: Vec<&str> = ["pre-merge-commit", "commit-msg"].into_iter().filter(has).collect();
            if !hooks.is_empty() {
                remark(&format!("not run for this merge: the {} hook", hooks.join(" hook and the ")));
            }
            Ok(commit.to_string())
        }
        (result, why) => Err(format!("main is {}: {}", word(result), why.unwrap_or_default())),
    }
}

/// The exit code and what git prints. More than 1 is an error, 1 is an answer of merge-tree.
fn answer(c: &mut Command) -> Result<(i32, String), String> {
    let o = c.output().map_err(|e| format!("git does not start: {e}"))?;
    match o.status.code() {
        Some(code @ (0 | 1)) if !o.stdout.is_empty() => Ok((code, text(&o.stdout))),
        _ => Err(reason(&text(&o.stderr))),
    }
}

//! Moving main forward: bringing it up to date, and branches that start from it. Main only ever fast-forwards.

use crate::git::{self, Repo, Temp, Tree, git, line, read, text};
use crate::look::{self, AMBER, DIM, Ink, Line, RED, To, plain, span};
use crate::{Args, Failure, count, facts, repos, short};
use serde::Serialize;
use std::ffi::OsStr;
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};
use std::{env, fs, process, thread};

const FETCH_LIMIT: Duration = Duration::from_secs(30);

/// ADR-002 says what each one means.
#[derive(Serialize, Clone, Copy, PartialEq, Debug)]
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

#[derive(Serialize)]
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
    const ELSEWHERE: [&str; 15] = [
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_CONFIG",
        "GIT_CONFIG_PARAMETERS",
        "GIT_OBJECT_DIRECTORY",
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_IMPLICIT_WORK_TREE",
        "GIT_GRAFT_FILE",
        "GIT_INDEX_FILE",
        "GIT_NO_REPLACE_OBJECTS",
        "GIT_REPLACE_REF_BASE",
        "GIT_PREFIX",
        "GIT_SHALLOW_FILE",
        "GIT_COMMON_DIR",
        "GIT_NAMESPACE",
    ];
    let mut c = Command::new("git");
    ELSEWHERE.iter().for_each(|v| _ = c.env_remove(v));
    // Housekeeping would count towards the limit of a fetch, and start in every repository at once.
    c.args(["-c", "credential.interactive=false", "-c", "maintenance.auto=false"]);
    c.env("GIT_TERMINAL_PROMPT", "0").env("SSH_ASKPASS_REQUIRE", "never");
    let his = ["GIT_SSH_COMMAND", "GIT_SSH"].iter().any(|v| env::var_os(v).is_some())
        || line(&mut git(dir, &["config", "core.sshCommand"])).is_some();
    if !his {
        c.env("GIT_SSH_COMMAND", "ssh -o BatchMode=yes");
    }
    c.arg("-C").arg(dir).args(args).stdin(Stdio::null());
    c
}

/// Runs a command to its end, or to the limit. The error is what it said. It writes to a file and not to a pipe, because
/// a program that it leaves behind, such as a shared ssh connection, would keep a pipe open.
pub fn run(c: &mut Command, limit: Option<Duration>) -> Result<(), String> {
    let temp = Temp::new().ok_or("no temporary folder can be made")?;
    let said = temp.0.join("said");
    let file = fs::File::create(&said).map_err(|e| e.to_string())?;
    c.stdout(file.try_clone().map_err(|e| e.to_string())?).stderr(file);
    if limit.is_some() {
        // A session of its own is a group that can be stopped as a whole, and it has no terminal to ask on.
        unsafe { c.pre_exec(|| if libc::setsid() < 0 { Err(std::io::Error::last_os_error()) } else { Ok(()) }) };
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
                let stopped = STOPPED.load(Ordering::Relaxed);
                if stopped || start.elapsed() > limit {
                    end(&mut child);
                    let after = format!("no answer after {} seconds", limit.as_secs());
                    return Err(if stopped { "stopped by a signal".into() } else { after });
                }
                thread::sleep(Duration::from_millis(20));
            }
        }
    };
    if ok { Ok(()) } else { Err(reason(&text(&fs::read(&said).unwrap_or_default()))) }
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
    line(&mut git(&repo.dir, &["remote", "get-url", "origin"])).map_or(Some((Outcome::NoRemote, None)), |_| {
        // A mirror takes the branches of origin in the place of the local ones, and commits would be lost.
        let into = read(&mut git(&repo.dir, &["config", "--get-all", "remote.origin.fetch"])).unwrap_or_default();
        let into = text(&into);
        let into: Vec<&str> = into.lines().filter_map(|l| l.split_once(':')).map(|(_, to)| to).collect();
        if into.is_empty() || into.iter().any(|to| to.starts_with("refs/heads/") || *to == "refs/*") {
            let why = "remote.origin.fetch does not keep the branches of origin apart from the local ones";
            return Some((Outcome::Blocked, Some(why.into())));
        }
        let mut c =
            effect(&repo.dir, &["fetch", "--quiet", "--no-recurse-submodules", "--no-write-fetch-head", "origin"]);
        let failed = run(&mut c, Some(FETCH_LIMIT)).err()?;
        // Whoever stops the program does not want it to go on with the last known state.
        let result = if STOPPED.load(Ordering::Relaxed) { Outcome::Blocked } else { Outcome::Unreachable };
        Some((result, Some(failed)))
    })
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

/// Brings the local main up to date with origin.
pub fn bring_up_to_date(repo: &Repo) -> Update {
    advance(&repo.common, repo.path.to_string_lossy().into_owned(), fetch(repo))
}

/// Fast-forwards the local main to this commit, together with the checkout it is in. If anything is in the way, neither a
/// file nor a ref has changed.
pub fn move_main(repo: &Repo, commit: &str) -> Answer {
    let blocked = |why: String| (Outcome::Blocked, Some(why));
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
        [] => run(
            &mut effect(
                &repo.dir,
                &["fetch", "--quiet", "--no-write-fetch-head", ".", &format!("{commit}:refs/heads/{main}")],
            ),
            None,
        ),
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
    let temp = Temp::new().ok_or("no temporary folder can be made")?;
    let ask = temp.0.join("ask");
    fs::write(&ask, format!("start\nupdate HEAD {commit}\nprepare\nabort\n")).map_err(|e| e.to_string())?;
    let ask = fs::File::open(&ask).map_err(|e| e.to_string())?;
    run(effect(&tree.path, &["update-ref", "--stdin"]).stdin(ask), None)?;
    let merge = ["merge", "--ff-only", "--no-overwrite-ignore", "--no-autostash", commit];
    run(&mut effect(&tree.path, &merge), None)
}

pub fn update(args: &Args) -> Result<(), Failure> {
    let all = git::parallel(&repos(args.repo.as_ref(), true)?, bring_up_to_date);
    let failed = all.iter().filter(|u| u.result.stops() || u.result == Outcome::Unreachable).count();
    let of = |n: usize| format!("{n} {}", if n == 1 { "repository" } else { "repositories" });
    if !args.json {
        let row = |u: &Update| {
            let ink = match u.result {
                Outcome::Updated => Ink::Text,
                Outcome::Diverged | Outcome::Blocked => AMBER,
                Outcome::Unreachable => RED,
                _ => DIM,
            };
            let main = span(Ink::Text, plain(u.main.as_deref().unwrap_or("-")));
            let detail = span(DIM, plain(u.detail.as_deref().unwrap_or_default()));
            vec![span(Ink::Glow, short(&u.repo)), main, span(ink, word(u.result)), detail]
        };
        let rows = look::table(all.iter().map(row).collect(), &[], &[0, 1, 3], To::Out.room());
        let mut lines = vec![Line::Title("update".into())];
        lines.extend(rows.into_iter().map(Line::Row));
        let moved = all.iter().filter(|u| u.result == Outcome::Updated).count();
        let mut foot = vec![(Ink::Glow, moved.to_string())];
        foot.push((DIM, format!(" of {} moved forward", of(all.len()))));
        look::panel(To::Out, lines, foot);
    }
    let error = (failed > 0).then(|| format!("main is not up to date in {}", of(failed)));
    if args.json {
        // Not through Failure, which would lose the order of the fields.
        println!("{}", serde_json::to_string(&Updates { error: &error, repos: &all }).unwrap_or_default());
        process::exit(error.is_some() as i32);
    }
    error.map_or(Ok(()), |e| Err(crate::failed(e)))
}

#[derive(Serialize)]
struct Updates<'a> {
    #[serde(skip_serializing_if = "Option::is_none")]
    error: &'a Option<String>,
    repos: &'a [Update],
}

fn word(result: Outcome) -> String {
    serde_json::json!(result).as_str().unwrap_or_default().to_string()
}

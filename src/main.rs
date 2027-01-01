//! phorest: every git worktree of every repository, from one program.

mod effects;
mod facts;
mod git;
mod look;
mod mainline;
mod screen;

use effects::{Mode, No, Trashed};
use facts::{Blocker, Facts, State};
use git::{Repo, Tree};
use look::{AMBER, DIM, Ink, Line, Span, To, plain, span};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::HashSet;
use std::ffi::{OsStr, OsString};
use std::io::{IsTerminal, stdin};
use std::path::{Path, PathBuf};
use std::sync::atomic::Ordering;
use std::{env, fs, process};

const USAGE: [(&str, &str); 13] = [
    ("list [--all] [--size] [--repo PATH]", "every worktree of every repository"),
    ("", "--all: the main checkouts as well"),
    ("new NAME [--repo PATH]", "a worktree and a branch NAME from an up to date main"),
    ("go PART", "the path of the one that matches"),
    ("diff WORKTREE [--patch]", "what it changed since it left main"),
    ("land WORKTREE", "merges it into main and removes it"),
    ("remove WORKTREE [--force]", "moves it to the trash and deletes its branch"),
    ("restore ID", "puts it back as it was"),
    ("clean [--yes]", "the finished ones that nothing is in the way of; --yes removes them"),
    ("trash [--purge [--days N]]", "what can be restored, and how much disk it takes"),
    ("", "--purge: delete for good what is older than 14 or N days"),
    ("update [--repo PATH]", "fast-forwards main to origin in every repository"),
    ("shell", "eval \"$(phorest shell)\" lets phorest go and the screen cd"),
];

fn print_usage(to: To) {
    let rows = USAGE.iter().map(|(c, what)| vec![span(Ink::Glow, *c), span(Ink::Text, *what)]).collect();
    let mut lines = vec![Line::Title("usage: phorest COMMAND [--json]".into())];
    lines.extend(look::rows(rows, &[], &[1], to));
    look::panel(to, lines, span(DIM, "phorest alone opens the screen. It looks in PHOREST_ROOT, or in ~/Programming"));
}

/// Why the program ends without doing what was asked: the exit code, the text, and more fields for --json.
struct Failure(i32, String, Value);

fn failed(text: impl Into<String>) -> Failure {
    Failure(1, text.into(), json!({}))
}

fn usage(text: impl Into<String>) -> Failure {
    Failure(2, text.into(), json!({}))
}

#[derive(Default)]
struct Args {
    json: bool,
    all: bool,
    size: bool,
    patch: bool,
    force: bool,
    yes: bool,
    purge: bool,
    days: Option<u64>,
    repo: Option<PathBuf>,
    words: Vec<OsString>,
}

fn main() {
    // Rust ignores SIGPIPE, and then `phorest list | head` ends in a panic.
    unsafe { libc::signal(libc::SIGPIPE, libc::SIG_DFL) };
    let raw: Vec<OsString> = env::args_os().skip(1).collect();
    let before_dashes = raw.iter().take_while(|a| *a != "--");
    let json = before_dashes.clone().any(|a| a == "--json");
    look::PLAIN.store(json, Ordering::Relaxed);
    if before_dashes.clone().any(|a| a == "--help" || a == "-h") {
        return print_usage(To::Out);
    }
    // The screen is for a person, and a script that forgot the command gets told so.
    let screen = raw.is_empty() && stdin().is_terminal();
    let done = if screen { screen::open() } else { parse(raw).and_then(|(run, args)| run(&args)) };
    if let Err(Failure(code, text, mut more)) = done {
        if json {
            more["error"] = text.into();
            println!("{more}");
        } else {
            let matches: Vec<&str> =
                more["matches"].as_array().into_iter().flatten().filter_map(Value::as_str).collect();
            if matches.len() > 1 {
                let mut lines = vec![Line::Title(format!("phorest: {text}"))];
                lines.extend(matches.iter().map(|p| Line::Row(span(Ink::Glow, plain(p)))));
                look::panel(To::Err, lines, number_of(matches.len(), "worktree"));
            } else {
                complain(&text);
                matches.iter().for_each(|p| look::line(To::Err, &span(DIM, format!("  {}", plain(p)))));
            }
            if code == 2 {
                print_usage(To::Err);
            }
        }
        process::exit(code);
    }
}

/// Red is for this alone: something went wrong.
fn complain(text: &str) {
    look::line(To::Err, &[(look::RED, "phorest: ".to_string()), (Ink::Text, text.to_string())]);
}

/// Something to know that is not an error.
fn remark(text: &str) {
    look::line(To::Err, &span(DIM, plain(text)));
}

type Command = fn(&Args) -> Result<(), Failure>;

/// What runs a command, which options it takes, and how many words after its name.
fn command(name: &str) -> Option<(Command, &'static [&'static str], usize)> {
    Some(match name {
        "list" => (list, &["--all", "--size", "--repo"], 0),
        "go" => (go, &[], 1),
        "diff" => (diff, &["--patch"], 1),
        "remove" => (remove, &["--force"], 1),
        "clean" => (clean, &["--yes"], 0),
        "restore" => (restore, &[], 1),
        "trash" => (trash, &["--purge", "--days"], 0),
        "new" => (mainline::new, &["--repo"], 1),
        "land" => (mainline::land, &[], 1),
        "update" => (mainline::update, &["--repo"], 0),
        "shell" => (shell, &[], 0),
        _ => return None,
    })
}

fn parse(raw: Vec<OsString>) -> Result<(Command, Args), Failure> {
    let mut args = Args::default();
    let mut options = Vec::new();
    let mut raw = raw.into_iter();
    while let Some(a) = raw.next() {
        match a.to_str() {
            Some("--") => args.words.extend(raw.by_ref()),
            Some("--json") => args.json = true,
            Some(o) if o.starts_with("--") => {
                match o {
                    "--all" => args.all = true,
                    "--size" => args.size = true,
                    "--patch" => args.patch = true,
                    "--force" => args.force = true,
                    "--yes" => args.yes = true,
                    "--purge" => args.purge = true,
                    "--days" => {
                        let days = raw.next().map(|d| d.to_string_lossy().into_owned()).unwrap_or_default();
                        if days.is_empty() || !days.bytes().all(|b| b.is_ascii_digit()) {
                            return Err(usage("--days needs a whole number from 0"));
                        }
                        // More days than fit are more than anything is old.
                        args.days = Some(days.parse().unwrap_or(u64::MAX));
                    }
                    "--repo" => {
                        args.repo = Some(
                            raw.next()
                                .filter(|p| !p.as_encoded_bytes().starts_with(b"--"))
                                .ok_or_else(|| usage("--repo needs a path"))?
                                .into(),
                        )
                    }
                    _ => return Err(usage(format!("unknown option {o}"))),
                }
                options.push(o.to_string());
            }
            _ => args.words.push(a),
        }
    }
    let name = args.words.first().ok_or_else(|| usage("a command is missing"))?.to_string_lossy().into_owned();
    let (run, known, words) = command(&name).ok_or_else(|| usage(format!("unknown command {}", plain(&name))))?;
    if let Some(o) = options.iter().find(|o| !known.contains(&o.as_str())) {
        return Err(usage(format!("{name} does not take {o}")));
    }
    if args.days.is_some() && !args.purge {
        return Err(usage("--days goes with --purge"));
    }
    if args.words.len() != words + 1 {
        return Err(usage(format!("{name} takes {}, not {}", count(words, "name"), args.words.len() - 1)));
    }
    Ok((run, args))
}

/// The repositories to look at. One that git cannot read is named on stderr and left out.
fn repos(only: Option<&PathBuf>, all: bool) -> Result<Vec<Repo>, Failure> {
    let (repos, unread) = read_repos(only, all)?;
    unread.iter().for_each(|e| complain(e));
    Ok(repos)
}

/// The same, with what is wrong with the ones left out.
fn read_repos(only: Option<&PathBuf>, all: bool) -> Result<(Vec<Repo>, Vec<String>), Failure> {
    let mut found = match only {
        Some(p) => vec![git::discover(p).ok_or_else(|| failed(format!("{}: no repository there", p.display())))?],
        None => {
            let home = || env::home_dir().map(|h| h.join("Programming").into_os_string());
            let roots = env::var_os("PHOREST_ROOT").or_else(home).unwrap_or_default();
            let mut found = git::walk(env::split_paths(&roots)).0;
            found.extend(env::current_dir().ok().and_then(|d| git::discover(&d)));
            found
        }
    };
    found.sort();
    found.dedup();
    found.retain(|common| all || git::has_linked(common));
    let (mut repos, mut unread) = (Vec::new(), Vec::new());
    for opened in git::parallel(&found, |common| git::open(common)) {
        opened.map_or_else(|e| unread.push(plain(&e)), |r| repos.push(r));
    }
    Ok((repos, unread))
}

/// A worktree and the repository that it belongs to.
type Found<'a> = (&'a Repo, &'a Tree);

fn trees(repos: &[Repo]) -> impl Iterator<Item = Found<'_>> {
    repos.iter().flat_map(|r| r.trees.iter().map(move |t| (r, t)))
}

/// The paths of all linked worktrees.
fn registered(repos: &[Repo]) -> Vec<&Path> {
    trees(repos).filter(|(_, t)| !t.main_checkout).map(|(_, t)| t.path.as_path()).collect()
}

#[derive(Serialize)]
struct List {
    worktrees: Vec<Facts>,
}

fn list(args: &Args) -> Result<(), Failure> {
    // Before the first git, not beside it: a git that ends while lsof looks can lose its parent, and then it does not
    // look like one of ours but like a program in the worktree.
    let programs = facts::programs();
    let repos = repos(args.repo.as_ref(), args.all)?;
    let trees: Vec<_> = trees(&repos).filter(|(_, t)| args.all || !t.main_checkout).collect();
    let registered = registered(&repos);
    let worktrees = git::parallel(&trees, |(r, t)| {
        let mut f = facts::facts(r, t, &registered, programs.as_ref());
        f.size = if args.size { facts::size(&t.path, || true) } else { None };
        f
    });
    if args.json {
        println!("{}", serde_json::to_string(&List { worktrees }).unwrap_or_default());
    } else {
        print_list(&worktrees, args.size);
        if worktrees.is_empty() && args.repo.is_none() {
            eprintln!(
                "phorest: it looked in the folders of PHOREST_ROOT, or without that in ~/Programming, and in the repository you stand in"
            );
        }
    }
    Ok(())
}

fn print_list(all: &[Facts], sizes: bool) {
    let mut foot = number_of(all.len(), "worktree");
    let finished = all.iter().filter(|w| w.finished).count();
    foot.extend([(DIM, ", ".into()), (Ink::Glow, finished.to_string()), (DIM, " finished".into())]);
    if sizes {
        // The size of a main checkout holds that of the worktrees inside it.
        let inside = |w: &Facts| all.iter().any(|o| o.path != w.path && Path::new(&w.path).starts_with(&o.path));
        let total = all.iter().filter(|w| !inside(w)).filter_map(|w| w.size).sum();
        foot.extend([(DIM, ", ".into()), (Ink::Glow, human(total)), (DIM, " on disk".into())]);
    }
    let all: Vec<&Facts> = all.iter().collect();
    look::panel(To::Out, list_lines(&all, sizes), foot);
}

fn list_lines(all: &[&Facts], sizes: bool) -> Vec<Line> {
    let row = |w: &Facts| {
        let mut row = vec![span(Ink::Glow, plain(&w.name)), span(Ink::Text, plain(w.branch.as_deref().unwrap_or("-")))];
        row.extend(progress(w));
        if sizes {
            row.push(span(Ink::Text, w.size.map_or("?".into(), human)));
        }
        row.push(notes(w));
        row
    };
    let notes = if sizes { 6 } else { 5 };
    let rows = look::table(
        all.iter().map(|w| row(w)).collect(),
        if sizes { &[3, 5] } else { &[3] },
        &[0, 1, notes],
        To::Out.room(),
    );
    let mut lines = Vec::new();
    for (i, (w, row)) in all.iter().zip(rows).enumerate() {
        if i == 0 || all[i - 1].repo != w.repo {
            lines.push(Line::Title(short(&w.repo)));
        }
        lines.push(Line::Row(row));
    }
    lines
}

/// How far a worktree is: its state, its age, and its commits against main.
fn progress(w: &Facts) -> [Vec<Span>; 3] {
    let number = |sign, n: Option<u64>| match n {
        Some(0) => (DIM, format!("{sign}0")),
        n => (Ink::Text, n.map_or("?".to_string(), |n| format!("{sign}{n}"))),
    };
    let ink = match w.state {
        State::Merged | State::Squashed => look::GREEN,
        State::Open | State::Main => Ink::Text,
        _ => DIM,
    };
    [
        span(ink, word(w.state)),
        span(DIM, age(w.committed)),
        vec![number('+', w.ahead), (Ink::Text, " ".into()), number('-', w.behind)],
    ]
}

/// A state or a result by its name in the JSON.
fn word(v: impl Serialize) -> String {
    json!(v).as_str().unwrap_or_default().to_string()
}

fn count(n: usize, what: &str) -> String {
    format!("{n} {what}{}", if n == 1 { "" } else { "s" })
}

/// The same for the foot of a frame, where the number is what matters.
fn number_of(n: usize, what: &str) -> Vec<Span> {
    let text = count(n, what);
    let (number, word) = text.split_at(text.find(' ').unwrap_or(0));
    vec![(Ink::Glow, number.to_string()), (DIM, word.to_string())]
}

/// What is in the way of removing it, in a few words. The names are in the JSON.
fn notes(w: &Facts) -> Vec<Span> {
    let mut out: Vec<Span> = Vec::new();
    // What runs there comes first, since the others are cut first when it gets narrow.
    let (busy, rest): (Vec<_>, Vec<_>) = w.blockers.iter().filter(|b| b.kind != "main").partition(|b| b.kind == "busy");
    for b in busy.into_iter().chain(rest) {
        if !out.is_empty() {
            out.push((DIM, ", ".into()));
        }
        if let ("busy", Some(programs)) = (&*b.kind, &w.busy) {
            out.push((AMBER, "busy:".into()));
            for p in programs {
                out.extend([(Ink::Text, " ".to_string())]);
                out.extend(p.state.as_deref().and_then(look::mark).map(|(ink, mark)| (ink, format!("{mark} "))));
                out.push((AMBER, format!("{} {}", plain(&p.program), p.pid)));
            }
            continue;
        }
        let text = match (&*b.kind, b.names.len()) {
            ("commits", n) => format!("{} only here", count(n, "commit")),
            ("missing", _) => "missing".to_string(),
            ("other-disk", _) => "on another disk".to_string(),
            ("nested", n) => format!("{} inside", count(n, "worktree")),
            ("recent", _) => format!("recent, {}", b.names.join(", ")),
            ("operation" | "locked" | "unknown", _) => format!("{}: {}", b.kind, plain(&b.names.join(", "))),
            (kind, n) => format!("{n} {kind}"),
        };
        out.push((AMBER, text));
    }
    out
}

/// How long ago that was, in the largest unit that fits.
fn age(then: Option<i64>) -> String {
    const UNITS: [(i64, i64, &str); 6] = [
        (3600, 60, "m"),
        (86400, 3600, "h"),
        (14 * 86400, 86400, "d"),
        (63 * 86400, 7 * 86400, "w"),
        (365 * 86400, 30 * 86400, "mo"),
        (i64::MAX, 365 * 86400, "y"),
    ];
    let Some(then) = then else { return "?".into() };
    let seconds = effects::now() - then;
    if seconds < 60 {
        return "now".into();
    }
    UNITS.iter().find(|u| seconds < u.0).map_or(String::new(), |(_, unit, name)| format!("{}{name}", seconds / unit))
}

fn human(bytes: u64) -> String {
    let (mut n, mut unit) = (bytes as f64 / 1024.0, 0);
    while n >= 1000.0 && unit < 3 {
        n /= 1024.0;
        unit += 1;
    }
    format!("{n:.*}{}", if n < 10.0 && unit > 0 { 1 } else { 0 }, ["K", "M", "G", "T"][unit])
}

/// The path with ~ for the home folder.
fn short(path: &str) -> String {
    let home = env::home_dir().and_then(|h| Path::new(path).strip_prefix(h).ok().map(|p| format!("~/{}", p.display())));
    plain(&home.unwrap_or_else(|| path.to_string()))
}

/// The worktrees that go by exactly this name, branch, REPO/NAME or path.
fn exact<'a>(repos: &'a [Repo], word: &OsStr) -> Vec<Found<'a>> {
    let (path, name) = (fs::canonicalize(word).ok(), word.to_string_lossy());
    let found: Vec<_> =
        trees(repos).filter(|(r, t)| named(r, t, &name) || t.path == word || path.as_ref() == Some(&t.path)).collect();
    // A copy of a repository still lists the worktrees of the original, and they are not its own.
    let is_there = |path: &Path| found.iter().any(|(_, t)| t.path == path && t.admin.is_some());
    found.iter().copied().filter(|(_, t)| t.admin.is_some() || !is_there(&t.path)).collect()
}

fn named(repo: &Repo, tree: &Tree, name: &str) -> bool {
    tree.name == name || tree.branch.as_deref() == Some(name) || format!("{}/{}", repo.name(), tree.name) == name
}

/// The one that was found, or a failure that lists what matched.
fn only<'a>(found: &[Found<'a>], word: &OsStr) -> Result<Found<'a>, Failure> {
    let one = one(found, word)?;
    if one.1.admin.is_none() {
        let text = format!("the folder of {} is gone or holds something else", plain(&word.to_string_lossy()));
        return Err(Failure(1, text, json!({ "matches": [one.1.path.to_string_lossy()] })));
    }
    Ok(one)
}

/// The same, but its folder may be gone.
fn one<'a>(found: &[Found<'a>], word: &OsStr) -> Result<Found<'a>, Failure> {
    let word = plain(&word.to_string_lossy());
    let paths: Vec<_> = found.iter().map(|(_, t)| t.path.to_string_lossy()).collect();
    let text = match found {
        [one] => return Ok(*one),
        [] => format!("no worktree matches {word}"),
        _ => format!("{word} matches more than one"),
    };
    Err(Failure(1, text, json!({ "matches": paths })))
}

/// Is this part, which is in small letters, in REPO/NAME or in the branch?
fn holds(repo: &str, name: &str, branch: Option<&str>, part: &str) -> bool {
    let has = |text: &str| text.to_lowercase().contains(part);
    has(&format!("{repo}/{name}")) || branch.is_some_and(has)
}

fn go(args: &Args) -> Result<(), Failure> {
    let (repos, word) = (repos(None, true)?, &args.words[1]);
    let mut found: Vec<_> = trees(&repos).filter(|(r, t)| named(r, t, &word.to_string_lossy())).collect();
    // A part finds linked worktrees first: the name of a main checkout is also in REPO/NAME of all of its worktrees.
    let part = word.to_string_lossy().to_lowercase();
    for main_checkout in [false, true] {
        if found.is_empty() {
            let live = trees(&repos).filter(|(_, t)| t.main_checkout == main_checkout && t.admin.is_some());
            found = live.filter(|(r, t)| holds(&r.name(), &t.name, t.branch.as_deref(), &part)).collect();
        }
    }
    let path = &only(&found, word)?.1.path;
    if args.json {
        println!("{}", json!({ "path": path.to_string_lossy() }));
    } else {
        println!("{}", path.display());
    }
    Ok(())
}

/// A program cannot change the folder of the shell that started it, a function can. What `phorest go` prints is not always a
/// folder: with --json or --help it is shown as it is. The screen prints nothing when no worktree is chosen.
const SHELL: &str = r#"phorest() {
  if (( $# )) && [[ $1 != go ]]; then
    command phorest "$@"
    return
  fi
  local out
  out=$(command phorest "$@") || { local code=$?; [[ -n $out ]] && print -r -- "$out"; return $code; }
  if [[ -d $out ]]; then
    builtin cd -- "$out"
  elif [[ -n $out ]]; then
    print -r -- "$out"
  fi
}"#;

fn shell(args: &Args) -> Result<(), Failure> {
    let text = format!("{SHELL}\n");
    if args.json {
        println!("{}", json!({ "shell": text }))
    } else {
        print!("{text}")
    }
    Ok(())
}

fn commit_row(c: &facts::Commit) -> Vec<Vec<Span>> {
    vec![span(DIM, &c.commit[..10]), span(Ink::Text, plain(&c.subject))]
}

/// Added is plain and deleted is dim: green and red mean finished and error, and nothing else.
fn file_row(f: &facts::File) -> Vec<Vec<Span>> {
    let number = |sign, n: Option<u64>| n.map_or(String::new(), |n| format!("{sign}{n}"));
    let (added, deleted) = (span(Ink::Text, number('+', f.added)), span(DIM, number('-', f.deleted)));
    vec![span(DIM, f.status.to_string()), added, deleted, span(Ink::Glow, plain(&f.path))]
}

fn diff(args: &Args) -> Result<(), Failure> {
    let (repos, word) = (repos(None, true)?, &args.words[1]);
    let (repo, tree) = only(&exact(&repos, word), word)?;
    let changes = facts::changes(repo, tree, args.patch)
        .map_err(|e| failed(format!("{}: {e}", plain(&word.to_string_lossy()))))?;
    if args.json {
        println!("{}", serde_json::to_string(&changes).unwrap_or_default());
        return Ok(());
    }
    let since = format!("{} since {}", count(changes.commits.len(), "commit"), &changes.base[..10]);
    let mut lines = vec![Line::Title(plain(&format!("{}/{}: {since}", repo.name(), tree.name)))];
    lines.extend(look::rows(changes.commits.iter().map(commit_row).collect(), &[], &[1], To::Out));
    lines.push(Line::Title(format!("{} changed", count(changes.files.len(), "file"))));
    lines.extend(look::rows(changes.files.iter().map(file_row).collect(), &[1, 2], &[3], To::Out));
    let (added, deleted) = changes.lines();
    let foot = vec![(Ink::Glow, format!("+{added}")), (DIM, format!(" -{deleted} lines"))];
    look::panel(To::Out, lines, foot);
    let Some(patch) = &changes.patch else { return Ok(()) };
    if !To::Out.styled() {
        print!("\n{patch}");
        return Ok(());
    }
    println!();
    for l in patch.lines() {
        let ink = match l.as_bytes().first() {
            Some(b'@') => Ink::Glow,
            Some(b'+') if !l.starts_with("+++ ") => Ink::Text,
            Some(b' ') => Ink::Text,
            _ => DIM,
        };
        // A tab is kept, any other control character could speak to the terminal.
        look::line(To::Out, &span(ink, l.split('\t').map(plain).collect::<Vec<_>>().join("\t")));
    }
    Ok(())
}

/// Those in the trash that had this name, branch, REPO/NAME or path.
fn held<'a>(repos: &'a [Repo], word: &OsStr) -> Vec<Found<'a>> {
    let (path, name) = (std::path::absolute(word).ok(), word.to_string_lossy());
    let is = |r: &Repo, t: &Tree| {
        t.note.as_ref().filter(|n| !n.path.is_empty()).is_some_and(|n| {
            let was = git::name_of(&r.path, Path::new(&n.path));
            was == name
                || n.branch.as_deref() == Some(&name)
                || format!("{}/{was}", r.name()) == name
                || path.as_deref() == Some(Path::new(&n.path))
        })
    };
    repos.iter().flat_map(|r| r.trash.iter().map(move |t| (r, t))).filter(|(r, t)| is(r, t)).collect()
}

/// What names one of ours for a restore: its ID, REPO/ID, and that with the whole path. A copy of a repository has the same
/// IDs. One that was cut off outside of the trash still has its ID.
fn ids(repo: &Repo, tree: &Tree) -> Vec<String> {
    let Some(note) = &tree.note else { return Vec::new() };
    let id = if tree.path.parent() == Some(&repo.bin()) { id_of(tree) } else { note.id.clone() };
    if id.is_empty() {
        return Vec::new();
    }
    let long = [repo.name(), repo.path.to_string_lossy().into_owned()].map(|r| format!("{r}/{id}"));
    [id].into_iter().chain(long).collect()
}

fn id_of(tree: &Tree) -> String {
    tree.path.file_name().unwrap_or_default().to_string_lossy().into_owned()
}

/// The one that this word means. A removal that was cut off after the move is ended, one that came to its end is not begun
/// again.
fn to_remove<'a>(repos: &'a [Repo], word: &OsStr) -> Result<Found<'a>, Failure> {
    let mut found = exact(repos, word);
    if found.is_empty() {
        let held = held(repos, word);
        let (done, half): (Vec<_>, Vec<_>) = held.iter().partition(|(_, t)| t.note.as_ref().is_some_and(|n| n.done));
        if let ([], [.., (_, t)]) = (&half[..], &done[..]) {
            let name = plain(&word.to_string_lossy());
            return Err(failed(format!("{name} is in the trash already. phorest restore {} brings it back", id_of(t))));
        }
        found = half;
    }
    one(&found, word)
}

/// Says that something is in the way, and what. `force` tells whether the command takes --force.
fn refused(no: No, text: &str, force: bool, json: bool) -> Failure {
    let blockers = match no {
        No::Failed(e) => return failed(format!("{text}: {}", plain(&e))),
        No::Blocked(b) => b,
    };
    if !json {
        let mut lines = vec![Line::Title("in the way".into())];
        lines.extend(reason_rows(&blockers, true, force, To::Err));
        look::panel(To::Err, lines, number_of(blockers.len(), "reason"));
        return failed(text);
    }
    let why = reasons(&blockers, force).into_iter().map(|(kind, names, next)| {
        let next = if next.is_empty() { String::new() } else { format!("; {next}") };
        format!(". {kind}: {names}{next}")
    });
    Failure(1, text.to_string() + &why.collect::<String>(), json!({ "blockers": blockers }))
}

/// Does only a name lead to it, from inside of another repository? Then somebody may mean one that is gone from there.
fn is_elsewhere(repo: &Repo, tree: &Tree, word: &OsStr) -> bool {
    let name = word.to_string_lossy();
    let only_a_name = tree.name == name || tree.branch.as_deref() == Some(&name);
    let here = || env::current_dir().ok().and_then(|d| git::discover(&d));
    only_a_name && name != format!("{}/{}", repo.name(), tree.name) && here().is_some_and(|h| h != repo.common)
}

fn remove(args: &Args) -> Result<(), Failure> {
    let programs = facts::programs();
    let (repos, word) = (repos(None, true)?, &args.words[1]);
    let mode = if args.force { Mode::Force } else { Mode::Plain };
    let registered = registered(&repos);
    let text = format!("{} is not removed", plain(&word.to_string_lossy()));
    let refused = |no| refused(no, &text, true, args.json);
    let (repo, tree) = to_remove(&repos, word)?;
    if args.force && is_elsewhere(repo, tree, word) {
        let (word, repo) = (plain(&word.to_string_lossy()), plain(&repo.name()));
        let text =
            format!("{word} is in the repository {repo}, not in this one. {repo}/{} means that one", plain(&tree.name));
        return Err(Failure(1, text, json!({ "matches": [tree.path.to_string_lossy()] })));
    }
    if !repo.trash.iter().any(|t| t.path == tree.path) {
        let facts = facts::facts(repo, tree, &registered, programs.as_ref());
        effects::against(facts, tree, mode).map_err(refused)?;
    }
    let done = effects::remove(&repo.common, &tree.path, &registered, mode).map_err(refused)?;
    done.branch_stays.iter().for_each(|why| remark(why));
    let purged = purge_old(repo);
    if args.json {
        println!("{}", json!({ "removed": done.trashed, "forced": done.forced, "purged": purged }));
        return Ok(());
    }
    let mut lines = vec![Line::Title("moved to the trash".into())];
    lines.extend(removed(std::slice::from_ref(&done.trashed)));
    if !done.forced.is_empty() {
        lines.push(Line::Title("with what is only there".into()));
        lines.extend(reason_rows(&done.forced, false, true, To::Out));
    }
    lines.extend(purged_lines(&purged));
    let foot = vec![(DIM, "phorest restore ".into()), (Ink::Glow, done.trashed.id), (DIM, " brings it back".into())];
    look::panel(To::Out, lines, foot);
    Ok(())
}

fn trash(args: &Args) -> Result<(), Failure> {
    let mut repos = repos(None, false)?;
    let (mut purged, mut errors) = (Vec::new(), Vec::new());
    if args.purge {
        repos.retain(|r| !r.trash.is_empty());
        for r in &repos {
            let (gone, failed) = purge(r, args.days.unwrap_or(DAYS), true);
            purged.extend(gone);
            errors.extend(failed);
        }
        repos = self::repos(None, false)?;
    }
    let trash: Vec<Trashed> = git::parallel(&repos, |r| effects::list(r, true)).into_iter().flatten().collect();
    if args.json && errors.is_empty() {
        println!("{}", json!({ "trash": trash, "purged": purged }));
        return Ok(());
    }
    let failure = Failure(1, errors.join(". "), json!({ "trash": trash, "purged": purged }));
    if args.json {
        return Err(failure);
    }
    let mut lines = purged_lines(&purged);
    lines.push(Line::Title("the trash".into()));
    lines.extend(look::rows(trash.iter().map(|t| trash_row(t, &t.id)).collect(), &[2, 3], &[1, 4], To::Out));
    let mut foot = number_of(trash.len(), "worktree");
    let total = trash.iter().filter_map(|t| t.size).sum();
    foot.extend([
        (DIM, ", ".into()),
        (Ink::Glow, human(total)),
        (DIM, " on disk, phorest restore ID brings one back".into()),
    ]);
    look::panel(To::Out, lines, foot);
    if errors.is_empty() { Ok(()) } else { Err(failure) }
}

/// One in the trash behind its ID or its name.
fn trash_row(t: &Trashed, first: &str) -> Vec<Vec<Span>> {
    vec![
        span(Ink::Glow, plain(first)),
        span(Ink::Text, plain(t.branch.as_deref().unwrap_or("-"))),
        span(DIM, age(t.time)),
        span(Ink::Text, t.size.map_or("?".into(), human)),
        span(DIM, short(&t.path)),
    ]
}

/// How long the trash keeps a worktree.
const DAYS: u64 = 14;

/// What is gone, and what could not be deleted.
fn purge(repo: &Repo, days: u64, sizes: bool) -> (Vec<Trashed>, Vec<String>) {
    match effects::purge(&repo.common, days, sizes) {
        Ok((gone, failed)) => (gone, failed.iter().map(|e| plain(e)).collect()),
        Err(e) => (Vec::new(), vec![plain(&e)]),
    }
}

/// The purge at the end of a command that has moved something to the trash of this repository.
fn purge_old(repo: &Repo) -> Vec<Trashed> {
    let (gone, failed) = purge(repo, DAYS, false);
    failed.iter().for_each(|e| complain(e));
    gone
}

fn purged_lines(purged: &[Trashed]) -> Vec<Line> {
    let title = (!purged.is_empty()).then(|| Line::Title("deleted for good".into()));
    title.into_iter().chain(removed(purged)).collect()
}

#[derive(Serialize, Deserialize, Default)]
struct Cleaned {
    finished: Vec<Facts>,
    kept: Vec<Facts>,
    removed: Vec<Trashed>,
    purged: Vec<Trashed>,
}

fn clean(args: &Args) -> Result<(), Failure> {
    let programs = facts::programs();
    let repos = repos(None, false)?;
    let registered = registered(&repos);
    let trees: Vec<_> = trees(&repos).collect();
    let all = git::parallel(&trees, |(r, t)| facts::facts(r, t, &registered, programs.as_ref()));
    let mut done = Cleaned::default();
    let mut errors = Vec::new();
    let mut touched: Vec<&Repo> = Vec::new();
    for ((repo, tree), mut facts) in trees.into_iter().zip(all).filter(|(_, f)| f.finished) {
        facts.blockers.extend(effects::recent(tree));
        if facts.blockers.is_empty() {
            facts::add(&mut facts.blockers, facts::in_caches(&tree.path, &facts.caches));
        }
        if facts.blockers.is_empty() && args.yes {
            match effects::remove(&repo.common, &tree.path, &registered, Mode::Clean) {
                Ok(r) => {
                    r.branch_stays.iter().for_each(|why| remark(why));
                    done.removed.push(r.trashed);
                    if !touched.iter().any(|r| r.common == repo.common) {
                        touched.push(repo);
                    }
                }
                // Something came in between.
                Err(No::Blocked(b)) => facts.blockers = b,
                Err(No::Failed(e)) => errors.push(format!("{} is not removed: {}", plain(&tree.name), plain(&e))),
            }
        }
        if facts.blockers.is_empty() { done.finished.push(facts) } else { done.kept.push(facts) }
    }
    done.purged = touched.into_iter().flat_map(purge_old).collect();
    if args.json && errors.is_empty() {
        println!("{}", json!(done));
        return Ok(());
    }
    let failure = Failure(1, errors.join(". "), json!(done));
    if args.json {
        return Err(failure);
    }

    let mut lines = Vec::new();
    let mut foot = number_of(done.finished.len(), "worktree");
    if args.yes {
        lines.push(Line::Title("moved to the trash".into()));
        lines.extend(removed(&done.removed));
        lines.extend(purged_lines(&done.purged));
        foot = number_of(done.removed.len(), "worktree");
        foot.push((DIM, " removed, phorest restore ID brings one back".into()));
    } else {
        lines.push(Line::Title("finished".into()));
        lines.extend(list_lines(&done.finished.iter().collect::<Vec<_>>(), false));
        foot.push((DIM, " can go, phorest clean --yes moves them to the trash".into()));
    }
    if !done.kept.is_empty() {
        lines.push(Line::Title("finished, but kept".into()));
        lines.extend(list_lines(&done.kept.iter().collect::<Vec<_>>(), false));
    }
    look::panel(To::Out, lines, foot);
    if errors.is_empty() { Ok(()) } else { Err(failure) }
}

fn removed(all: &[Trashed]) -> Vec<Line> {
    let row = |t: &Trashed| {
        let branch = plain(t.branch.as_deref().unwrap_or("-"));
        vec![span(Ink::Glow, plain(&t.id)), span(Ink::Text, branch), span(DIM, short(&t.path))]
    };
    look::rows(all.iter().map(row).collect(), &[], &[1, 2], To::Out)
}

/// Each blocker with its names and with what to do about it.
fn reasons(blockers: &[Blocker], force: bool) -> Vec<(String, String, &'static str)> {
    // --force is no way out while something else is in the way.
    let force = force && blockers.iter().all(|b| facts::forceable(&b.kind));
    let one = |b: &Blocker| {
        let name = |n: &String| named_blocker(&b.kind, n);
        let mut names = b.names.iter().take(10).map(name).collect::<Vec<_>>().join(", ");
        if b.names.len() > 10 {
            names += &format!(" and {} more, which --json names", b.names.len() - 10);
        }
        let next = match next_step(&b.kind) {
            "" if force => "--force keeps it in the trash for 14 days",
            next => next,
        };
        (b.kind.clone(), names, next)
    };
    blockers.iter().map(one).collect()
}

/// One name of a blocker, made fit to be read.
fn named_blocker(kind: &str, name: &str) -> String {
    match kind {
        "commits" => name[..name.len().min(10)].to_string(),
        "busy" => {
            name.rsplit_once(' ').map_or(plain(name), |(program, pid)| format!("{} with pid {pid}", plain(program)))
        }
        _ => plain(name),
    }
}

/// What to do about something that is in the way.
fn next_step(kind: &str) -> &'static str {
    match kind {
        "busy" => "stop it or leave the folder, then run this again",
        "locked" => "git worktree unlock takes the lock away",
        "nested" => "remove that one or its worktrees elsewhere first",
        "main" => "the main checkout and the main branch always stay",
        "other-disk" => "the trash is on the disk of the git folder, so it cannot be moved there in one step",
        "missing" => "git worktree repair finds it if you moved it, git worktree prune forgets it if it is gone",
        "unknown" => "without an answer nothing is removed",
        "recent" => "phorest remove takes it also now",
        _ => "",
    }
}

fn reason_rows(blockers: &[Blocker], next: bool, force: bool, to: To) -> Vec<Line> {
    let row = |(kind, names, what): (String, String, &str)| {
        let mut row = vec![span(AMBER, kind), span(Ink::Text, names)];
        row.extend(next.then(|| span(DIM, what)));
        row
    };
    let rows = reasons(blockers, force).into_iter().map(row).collect();
    look::rows(rows, &[], if next { &[2, 1] } else { &[1] }, to)
}

fn restore(args: &Args) -> Result<(), Failure> {
    let (repos, word) = (repos(None, true)?, &args.words[1]);
    let all = repos.iter().flat_map(|r| r.trash.iter().chain(&r.trees).map(move |t| (r, t)));
    let mut found: Vec<_> = all.filter(|(r, t)| ids(r, t).iter().any(|id| *word == **id)).collect();
    if found.is_empty() {
        found = exact(&repos, word).into_iter().filter(|(_, t)| t.note.is_some()).chain(held(&repos, word)).collect();
    }
    let name = plain(&word.to_string_lossy());
    let (repo, tree) = match found[..] {
        [one] => one,
        [] => return Err(failed(format!("{name} is not in the trash. phorest trash lists what is"))),
        _ => {
            // The shortest form that tells them apart.
            let form =
                |i: usize| -> Vec<String> { found.iter().filter_map(|(r, t)| ids(r, t).get(i).cloned()).collect() };
            let differ = |f: &Vec<String>| f.iter().collect::<HashSet<_>>().len() == found.len();
            let ids = [form(0), form(1), form(2)].into_iter().find(differ).unwrap_or_default();
            return Err(Failure(
                1,
                format!("{name} is in the trash more than once, give one of these: {}", plain(&ids.join(", "))),
                json!({ "matches": ids }),
            ));
        }
    };
    let (path, branch) = effects::restore(&repo.common, &tree.path)
        .map_err(|e| failed(format!("{name} is not restored: {}", plain(&e))))?;
    let path = path.to_string_lossy();
    if let (None, Some(was)) = (&branch, tree.note.as_ref().and_then(|n| n.branch.as_ref())) {
        remark(&format!("its HEAD has moved since, so it is not on the branch {was}"));
    }
    if args.json {
        println!("{}", json!({ "path": path, "branch": branch }));
        return Ok(());
    }
    let name = span(Ink::Glow, plain(&git::name_of(&repo.path, Path::new(&*path))));
    let row = vec![name, span(Ink::Text, plain(branch.as_deref().unwrap_or("-"))), span(DIM, short(&path))];
    let mut lines = vec![Line::Title("back in its place".into())];
    lines.extend(look::rows(vec![row], &[], &[1, 2], To::Out));
    look::panel(To::Out, lines, span(DIM, "as it was"));
    Ok(())
}

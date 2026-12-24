//! wtt: every git worktree of every repository, from one program.

mod facts;
mod git;

use facts::Facts;
use git::{Repo, Tree};
use serde::Serialize;
use serde_json::{Value, json};
use std::ffi::{OsStr, OsString};
use std::io::IsTerminal;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};
use std::{env, fs, process};

const USAGE: &str = "\
usage: wtt COMMAND [--json]

  list [--all] [--size] [--repo PATH]   every linked worktree; --all adds the main checkouts, --size asks du
  go PART                               the path of the worktree whose name or branch is or holds PART
  diff WORKTREE [--patch]               commits and files changed since its branch left main
  shell                                 a zsh function that lets wtt go change the folder: eval \"$(wtt shell)\"

WTT_ROOT names the folders to look in, separated by colons. Without it that is ~/Programming.";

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
    repo: Option<PathBuf>,
    words: Vec<OsString>,
}

fn main() {
    // Rust ignores SIGPIPE, and then `wtt list | head` ends in a panic.
    unsafe { libc::signal(libc::SIGPIPE, libc::SIG_DFL) };
    let raw: Vec<OsString> = env::args_os().skip(1).collect();
    let before_dashes = raw.iter().take_while(|a| *a != "--");
    if before_dashes.clone().any(|a| a == "--help" || a == "-h") {
        println!("{USAGE}");
        return;
    }
    let json = before_dashes.clone().any(|a| a == "--json");
    if let Err(Failure(code, text, mut more)) = parse(raw).and_then(|(run, args)| run(&args)) {
        if json {
            more["error"] = text.into();
            println!("{more}");
        } else {
            eprintln!("wtt: {text}");
            for path in more["matches"].as_array().into_iter().flatten().filter_map(Value::as_str) {
                eprintln!("  {}", plain(path));
            }
            if code == 2 {
                eprintln!("{USAGE}");
            }
        }
        process::exit(code);
    }
}

type Command = fn(&Args) -> Result<(), Failure>;

/// What runs a command, which options it takes, and how many words after its name.
fn command(name: &str) -> Option<(Command, &'static [&'static str], usize)> {
    Some(match name {
        "list" => (list, &["--all", "--size", "--repo"], 0),
        "go" => (go, &[], 1),
        "diff" => (diff, &["--patch"], 1),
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
    if args.words.len() != words + 1 {
        return Err(usage(format!("{name} takes {}, not {}", count(words, "name"), args.words.len() - 1)));
    }
    Ok((run, args))
}

/// The repositories to look at. One that git cannot read is named on stderr and left out.
fn repos(only: Option<&PathBuf>, all: bool) -> Result<Vec<Repo>, Failure> {
    let mut found = match only {
        Some(p) => vec![git::discover(p).ok_or_else(|| failed(format!("{}: no repository there", p.display())))?],
        None => {
            let home = || env::home_dir().map(|h| h.join("Programming").into_os_string());
            let mut found = git::walk(&env::var_os("WTT_ROOT").or_else(home).unwrap_or_default());
            found.extend(env::current_dir().ok().and_then(|d| git::discover(&d)));
            found
        }
    };
    found.sort();
    found.dedup();
    found.retain(|common| all || git::has_linked(common));
    let opened = git::parallel(&found, |common| git::open(common));
    Ok(opened.into_iter().filter_map(|r| r.map_err(|e| eprintln!("wtt: {e}")).ok()).collect())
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
    let trees = repos.iter().flat_map(|r| r.trees.iter().map(move |t| (r, t)));
    let trees: Vec<_> = trees.filter(|(_, t)| args.all || !t.main_checkout).collect();
    let registered = repos.iter().flat_map(|r| &r.trees).filter(|t| !t.main_checkout);
    let registered: Vec<&Path> = registered.map(|t| t.path.as_path()).collect();
    let worktrees = git::parallel(&trees, |(r, t)| {
        let mut f = facts::facts(r, t, &registered, programs.as_ref());
        f.size = if args.size { facts::size(&t.path) } else { None };
        f
    });
    if args.json {
        println!("{}", serde_json::to_string(&List { worktrees }).unwrap_or_default());
    } else {
        print_list(&worktrees, args.size);
    }
    Ok(())
}

fn print_list(all: &[Facts], sizes: bool) {
    let now = SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64);
    let number = |sign, n: Option<u64>| n.map_or("?".to_string(), |n| format!("{sign}{n}"));
    for group in all.chunk_by(|a, b| a.repo == b.repo) {
        println!("{}", style("1", &short(&group[0].repo)));
        let rows: Vec<Vec<String>> = group
            .iter()
            .map(|w| {
                let state = serde_json::to_value(w.state).ok().and_then(|s| Some(s.as_str()?.to_string()));
                let mut row = vec![
                    plain(&w.name),
                    plain(w.branch.as_deref().unwrap_or("-")),
                    state.unwrap_or_default(),
                    w.committed.map_or("?".into(), |c| age(now - c)),
                    format!("{} {}", number('+', w.ahead), number('-', w.behind)),
                ];
                if sizes {
                    row.push(w.size.map_or("?".into(), human));
                }
                row
            })
            .collect();
        let widths: Vec<usize> =
            (0..rows[0].len()).map(|c| rows.iter().map(|r| width(&r[c])).max().unwrap_or(0)).collect();
        for (w, row) in group.iter().zip(&rows) {
            let pad = |c: usize| " ".repeat(widths[c] - width(&row[c]));
            let cells = row.iter().enumerate().map(|(c, text)| match c {
                2 if w.finished => style("32", text) + &pad(c),
                // Numbers line up on the right.
                3 | 5 => pad(c) + text,
                _ => text.clone() + &pad(c),
            });
            let line = format!("  {}  {}", cells.collect::<Vec<_>>().join("  "), style("33", &notes(w)));
            println!("{}", line.trim_end());
        }
    }
    let finished = all.iter().filter(|w| w.finished).count();
    // The size of a main checkout holds that of the worktrees inside it.
    let inside = |w: &Facts| all.iter().any(|o| o.path != w.path && Path::new(&w.path).starts_with(&o.path));
    let total: u64 = if sizes { all.iter().filter(|w| !inside(w)).filter_map(|w| w.size).sum() } else { 0 };
    let disk = if sizes { format!(", {} on disk", human(total)) } else { String::new() };
    println!("{}, {finished} finished{disk}", count(all.len(), "worktree"));
}

fn count(n: usize, what: &str) -> String {
    format!("{n} {what}{}", if n == 1 { "" } else { "s" })
}

/// What is in the way of removing it, in a few words. The names are in the JSON.
fn notes(w: &Facts) -> String {
    let words = w.blockers.iter().filter(|b| b.kind != "main").map(|b| match (b.kind, b.names.len()) {
        ("commits", n) => format!("{} only here", count(n, "commit")),
        ("missing", _) => "missing".to_string(),
        ("other-disk", _) => "on another disk".to_string(),
        ("nested", n) => format!("{} inside", count(n, "worktree")),
        ("operation" | "busy" | "locked" | "unknown", _) => format!("{}: {}", b.kind, plain(&b.names.join(", "))),
        (kind, n) => format!("{n} {kind}"),
    });
    words.collect::<Vec<_>>().join(", ")
}

/// How long ago, in the largest unit that fits.
fn age(seconds: i64) -> String {
    const UNITS: [(i64, i64, &str); 6] = [
        (3600, 60, "m"),
        (86400, 3600, "h"),
        (14 * 86400, 86400, "d"),
        (63 * 86400, 7 * 86400, "w"),
        (365 * 86400, 30 * 86400, "mo"),
        (i64::MAX, 365 * 86400, "y"),
    ];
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

/// A name may hold a line break, or an escape that a terminal would obey.
fn plain(name: &str) -> String {
    name.chars().map(|c| if c.is_control() { c.escape_default().to_string() } else { c.to_string() }).collect()
}

/// Columns on the screen, near enough: letters of the east take two, and an accent on its own none.
fn width(text: &str) -> usize {
    text.chars()
        .map(|c| match c as u32 {
            0x300..0x370 => 0,
            0x1100..0x1160 | 0x2e80..0xd7a4 | 0xf900..0xfb00 | 0xff00..0xff61 | 0x1f300..0x1fb00 => 2,
            _ => 1,
        })
        .sum()
}

/// The path with ~ for the home folder.
fn short(path: &str) -> String {
    let home = env::home_dir().and_then(|h| Path::new(path).strip_prefix(h).ok().map(|p| format!("~/{}", p.display())));
    plain(&home.unwrap_or_else(|| path.to_string()))
}

fn styled() -> bool {
    std::io::stdout().is_terminal() && env::var_os("NO_COLOR").is_none()
}

fn style(code: &str, text: &str) -> String {
    if styled() && !text.is_empty() { format!("\x1b[{code}m{text}\x1b[0m") } else { text.to_string() }
}

/// The worktrees that go by exactly this name, branch, REPO/NAME or path.
fn exact<'a>(repos: &'a [Repo], word: &OsStr) -> Vec<(&'a Repo, &'a Tree)> {
    let (path, name) = (fs::canonicalize(word).ok(), word.to_string_lossy());
    let trees = repos.iter().flat_map(|r| r.trees.iter().map(move |t| (r, t)));
    let is = |r: &Repo, t: &Tree| {
        t.name == name
            || t.branch.as_deref() == Some(&name)
            || format!("{}/{}", r.name(), t.name) == name
            || t.path == word
            || path.as_ref() == Some(&t.path)
    };
    trees.filter(|(r, t)| is(r, t)).collect()
}

/// The one that was found, or a failure that lists what matched.
fn only<'a>(found: &[(&'a Repo, &'a Tree)], word: &OsStr) -> Result<(&'a Repo, &'a Tree), Failure> {
    let word = plain(&word.to_string_lossy());
    let paths: Vec<_> = found.iter().map(|(_, t)| t.path.to_string_lossy()).collect();
    let text = match found {
        [(_, t)] if t.admin.is_none() => format!("the folder of {word} is gone or holds something else"),
        [one] => return Ok(*one),
        [] => format!("no worktree matches {word}"),
        _ => format!("{word} matches {} worktrees", found.len()),
    };
    Err(Failure(1, text, json!({ "matches": paths })))
}

fn go(args: &Args) -> Result<(), Failure> {
    let (repos, word) = (repos(None, true)?, &args.words[1]);
    let mut found = exact(&repos, word);
    // A part finds linked worktrees first: the name of a main checkout is also in REPO/NAME of all of its worktrees.
    let part = word.to_string_lossy().to_lowercase();
    for main_checkout in [false, true] {
        if found.is_empty() {
            let trees = repos.iter().flat_map(|r| r.trees.iter().map(move |t| (r, t)));
            let holds = |r: &Repo, t: &Tree| {
                let named = format!("{}/{}", r.name(), t.name).to_lowercase().contains(&part);
                named || t.branch.as_ref().is_some_and(|b| b.to_lowercase().contains(&part))
            };
            let live = trees.filter(|(_, t)| t.main_checkout == main_checkout && t.admin.is_some());
            found = live.filter(|(r, t)| holds(r, t)).collect();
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

/// A program cannot change the folder of the shell that started it, a function can. What `wtt go` prints is not always a
/// folder: with --json or --help it is shown as it is.
const SHELL: &str = r#"wtt() {
  if [[ $1 != go ]]; then
    command wtt "$@"
    return
  fi
  local out
  out=$(command wtt "$@") || { local code=$?; [[ -n $out ]] && print -r -- "$out"; return $code; }
  if [[ -d $out ]]; then
    builtin cd -- "$out"
  else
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

fn diff(args: &Args) -> Result<(), Failure> {
    let (repos, word) = (repos(None, true)?, &args.words[1]);
    let (repo, tree) = only(&exact(&repos, word), word)?;
    let color = !args.json && styled();
    let changes = facts::changes(repo, tree, args.patch.then_some(color))
        .map_err(|e| failed(format!("{}: {e}", plain(&word.to_string_lossy()))))?;
    if args.json {
        println!("{}", serde_json::to_string(&changes).unwrap_or_default());
        return Ok(());
    }
    println!("{} since {}", count(changes.commits.len(), "commit"), &changes.base[..10]);
    for c in &changes.commits {
        println!("  {}  {}", style("33", &c.commit[..10]), plain(&c.subject));
    }
    println!("{} changed", count(changes.files.len(), "file"));
    let number = |sign, n: Option<u64>| n.map_or(String::new(), |n| format!("{sign}{n}"));
    let rows: Vec<_> = changes.files.iter().map(|f| (number('+', f.added), number('-', f.deleted), f)).collect();
    let widest = |f: fn(&(String, String, &facts::File)) -> usize| rows.iter().map(f).max().unwrap_or(0);
    let (a, d) = (widest(|r| r.0.len()), widest(|r| r.1.len()));
    for (added, deleted, f) in &rows {
        let numbers = [style("32", &format!("{added:>a$}")), style("31", &format!("{deleted:>d$}"))].join(" ");
        println!("  {} {numbers}  {}", f.status, plain(&f.path));
    }
    if let Some(patch) = &changes.patch {
        print!("\n{patch}");
    }
    Ok(())
}

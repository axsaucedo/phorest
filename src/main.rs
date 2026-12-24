//! wtt: every git worktree of every repository, from one program.

mod facts;
mod git;

use git::Repo;
use serde_json::{Value, json};
use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::{env, process};

const USAGE: &str = "\
usage: wtt COMMAND [--json]

  list [--all] [--repo PATH]    every linked worktree; --all adds the main checkouts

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
    if let Err(Failure(code, text, mut more)) = run(raw) {
        if json {
            more["error"] = text.into();
            println!("{more}");
        } else {
            eprintln!("wtt: {text}");
            if code == 2 {
                eprintln!("{USAGE}");
            }
        }
        process::exit(code);
    }
}

fn run(raw: Vec<OsString>) -> Result<(), Failure> {
    let args = parse(raw)?;
    let command = args.words.first().and_then(|c| c.to_str()).unwrap_or_default();
    match command {
        "list" => list(&args),
        "" => Err(usage("a command is missing")),
        c => Err(usage(format!("unknown command {c}"))),
    }
}

/// Which options a command takes, and how many words after its name.
fn takes(command: &str) -> (&'static [&'static str], usize) {
    match command {
        "list" => (&["--all", "--repo"], 0),
        _ => (&[], 0),
    }
}

fn parse(raw: Vec<OsString>) -> Result<Args, Failure> {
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
    let command = args.words.first().map(|c| c.to_string_lossy().into_owned()).unwrap_or_default();
    let (known, words) = takes(&command);
    if known.is_empty() && words == 0 {
        return Ok(args); // run() says that the command is unknown
    }
    if let Some(o) = options.iter().find(|o| !known.contains(&o.as_str())) {
        return Err(usage(format!("{command} does not take {o}")));
    }
    if args.words.len() != words + 1 {
        return Err(usage(format!("{command} takes {words} names, not {}", args.words.len() - 1)));
    }
    Ok(args)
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

fn list(args: &Args) -> Result<(), Failure> {
    let repos = repos(args.repo.as_ref(), args.all)?;
    let trees: Vec<_> = repos.iter().flat_map(|r| r.trees.iter().map(move |t| (r, t))).collect();
    let trees: Vec<_> = trees.into_iter().filter(|(_, t)| args.all || !t.main_checkout).collect();
    let registered = repos.iter().flat_map(|r| &r.trees).filter(|t| !t.main_checkout);
    let registered: Vec<&Path> = registered.map(|t| t.path.as_path()).collect();
    let programs = facts::programs();
    let all = git::parallel(&trees, |(r, t)| facts::facts(r, t, &registered, programs.as_ref()));
    if args.json {
        println!("{}", json!({ "worktrees": all }));
        return Ok(());
    }
    for w in &all {
        println!("{}  {}", w.path, w.branch.as_deref().unwrap_or("-"));
    }
    Ok(())
}

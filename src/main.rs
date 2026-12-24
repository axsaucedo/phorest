//! wtt: every git worktree of every repository, from one program.

use std::ffi::OsString;
use std::process::exit;

const USAGE: &str = "\
usage: wtt COMMAND [--json]";

fn main() {
    // Rust ignores SIGPIPE, and then `wtt list | head` ends in a panic.
    unsafe { libc::signal(libc::SIGPIPE, libc::SIG_DFL) };
    let args: Vec<OsString> = std::env::args_os().skip(1).collect();
    if args.iter().any(|a| a == "--help" || a == "-h") {
        println!("{USAGE}");
        return;
    }
    let json = args.iter().any(|a| a == "--json");
    let command = args.iter().find(|a| *a != "--json");
    let text = match command {
        None => "a command is missing".to_string(),
        Some(c) => format!("unknown command {}", c.to_string_lossy()),
    };
    fail(json, 2, &text);
}

/// Ends the program. With --json the failure is the one document on stdout.
fn fail(json: bool, code: i32, text: &str) -> ! {
    if json {
        println!("{}", serde_json::json!({ "error": text }));
    } else {
        eprintln!("wtt: {text}");
    }
    if code == 2 && !json {
        eprintln!("{USAGE}");
    }
    exit(code)
}

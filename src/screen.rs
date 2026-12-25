//! The screen: every worktree in one list. One thread reads the keys and draws, others find out what there is to know and
//! tell it.

use crate::facts::{self, Facts, State};
use crate::git;
use crate::look::{self, AMBER, DIM, GREEN, Ink, Line, RED, Rgb, Span, flat, plain, span, width};
use crate::{Failure, age, count, failed, human, notes, progress, short};
use crossterm::event::{self, Event, KeyCode, KeyEvent, KeyEventKind, KeyModifiers};
use crossterm::terminal::{disable_raw_mode, enable_raw_mode};
use serde_json::{Value, json};
use std::collections::HashMap;
use std::ffi::{CStr, OsStr, OsString};
use std::fs::File;
use std::io::Write;
use std::os::fd::AsRawFd;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::OpenOptionsExt;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicI32, AtomicUsize, Ordering};
use std::sync::mpsc::{Receiver, Sender, channel};
use std::sync::{Mutex, OnceLock, RwLock};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use std::{env, panic, process, thread};

/// Where the screen is drawn. Not stdout, which gets only the chosen path.
static TERMINAL: OnceLock<File> = OnceLock::new();
/// The signal that asked the program to end.
static SIGNAL: AtomicI32 = AtomicI32::new(0);
/// The number of the reading of the list that is wanted. Whoever works for an older one stops.
static READING: AtomicUsize = AtomicUsize::new(0);
/// Held for reading by all that starts programs in worktrees, and for writing while somebody asks which programs are in
/// them. Otherwise our own git would look like a program that is in the way.
static GATE: RwLock<()> = RwLock::new(());
/// The commands that run for the screen.
static CHILDREN: Mutex<Vec<u32>> = Mutex::new(Vec::new());

struct Row {
    repo: String,
    name: String,
    branch: Option<String>,
    path: PathBuf,
    /// None until it is known.
    facts: Option<Facts>,
    size: Option<Option<u64>>,
}

/// What the other threads tell. The first number says which reading it belongs to, the second one which row.
enum News {
    Rows(usize, Vec<Row>, Vec<String>),
    Facts(usize, usize, Box<Facts>),
    Size(usize, usize, Option<u64>),
    Read(usize),
    /// What a command answered. The number is that of the panel that waits for it.
    Answer(usize, What, String, Value),
}

/// The commands that the screen starts.
#[derive(Clone, Copy, PartialEq)]
enum What {
    Diff,
    Trash,
    Finished,
    New,
    Clean,
    Update,
    Land,
    Remove,
    Restore,
}

impl What {
    /// What is said while it runs.
    fn doing(self) -> &'static str {
        match self {
            What::New => "making",
            What::Remove => "removing",
            What::Clean => "cleaning up",
            What::Land => "landing",
            What::Update => "updating",
            What::Restore => "restoring",
            What::Diff | What::Trash | What::Finished => "",
        }
    }

    fn only_reads(self) -> bool {
        self.doing().is_empty()
    }
}

/// What stands over the list.
struct Panel {
    kind: Kind,
    title: String,
    parts: Vec<Part>,
    foot: Vec<Span>,
    /// The first line that is drawn.
    top: usize,
    bar: Moving<1>,
    /// The room that the lines were made for, and the lines.
    laid: (usize, Vec<Line>),
}

enum Kind {
    Text,
    /// The answer with this number comes here.
    Wait(usize),
    /// The name of a new worktree is typed.
    New(String),
    /// The trash, a line for each: the ID, the name and the path. One of them is selected.
    Trash(Vec<[String; 3]>, usize),
    /// Runs the command on the thing with this name if the answer is `y`.
    Ask(What, String, Vec<OsString>),
}

/// A piece of a panel, before it is known how wide that is.
enum Part {
    Title(String),
    Row(Vec<Span>),
    /// Words that go on in the next line.
    Text(Ink, String),
    /// Rows of cells, which columns stand on the right, and which give way.
    Table(Vec<Vec<Vec<Span>>>, &'static [usize], &'static [usize]),
}

impl Panel {
    fn new(kind: Kind, title: String, parts: Vec<Part>, foot: Vec<Span>) -> Panel {
        Panel { kind, title, parts, foot, top: 0, bar: Moving::at([0.0]), laid: (0, Vec::new()) }
    }

    /// Makes the lines for this room, and gives the width that they take.
    fn lay(&mut self, room: usize) -> usize {
        if self.laid.0 != room {
            let one = |part: &Part| match part {
                Part::Title(t) => vec![Line::Title(look::middle(t, room - 2))],
                Part::Row(r) => vec![Line::Row(look::fit(r.clone(), room))],
                Part::Text(ink, t) => look::wrapped(t, room).into_iter().map(|l| Line::Row(span(*ink, l))).collect(),
                Part::Table(rows, right, give) => {
                    look::table(rows.clone(), right, give, Some(room)).into_iter().map(Line::Row).collect()
                }
            };
            self.laid = (room, self.parts.iter().flat_map(one).collect());
        }
        let wide = |l: &Line| match l {
            Line::Title(t) => width(t) + 4,
            Line::Row(r) => width(flat(r).trim_end()),
        };
        let lines = self.laid.1.iter().map(wide).max().unwrap_or(0);
        lines.max(width(&self.title) + 4).max(width(&flat(&self.foot)) + 4).min(room)
    }
}

/// Numbers on their way from where they were to where they go. They are where they go at once for everybody who asks for
/// `to`, only the drawing follows.
struct Moving<const N: usize> {
    from: [f64; N],
    to: [f64; N],
    since: Instant,
}

impl<const N: usize> Moving<N> {
    fn at(to: [f64; N]) -> Self {
        Moving { from: to, to, since: Instant::now() }
    }

    fn go(&mut self, to: [f64; N]) {
        if to != self.to {
            *self = Moving { from: self.now(), to, since: Instant::now() };
        }
    }

    /// The end of the way is not drawn yet. The time alone does not tell: a slow machine may be past it by then.
    fn moves(&self) -> bool {
        self.from != self.to
    }

    fn now(&mut self) -> [f64; N] {
        if self.since.elapsed() >= look::MOVE {
            self.from = self.to;
        }
        let part = look::ease(self.since.elapsed().as_secs_f64() / look::MOVE.as_secs_f64());
        std::array::from_fn(|i| self.from[i] + (self.to[i] - self.from[i]) * part)
    }
}

struct Screen {
    tell: Sender<News>,
    rows: Vec<Row>,
    /// The threads are not done with the list, and how many rows they are done with.
    reading: bool,
    known: usize,
    /// Which of the shown rows is selected, and its path, which stays the same when the list is read again.
    at: usize,
    chosen: Option<PathBuf>,
    /// Only rows with this text are shown, and it is being typed.
    filter: String,
    typing: bool,
    message: Vec<Span>,
    /// What is wrong with repositories that git cannot read.
    unread: Vec<String>,
    panel: Option<Panel>,
    /// How many commands were started.
    asked: usize,
    /// What changes something right now. One at a time.
    doing: Option<(What, String)>,
    /// How the program ends as soon as that is done.
    after: Option<(i32, Option<PathBuf>)>,
    /// How the program ends: its exit code, and the path to print.
    end: Option<(i32, Option<PathBuf>)>,
    /// The first line of the list that is drawn.
    top: usize,
    /// How many lines the panel showed.
    page: usize,
    bar: Moving<1>,
    /// Left, top, width and height of the panel.
    frame: Moving<4>,
    /// Worktrees, finished ones, and bytes.
    counts: Moving<3>,
    start: Instant,
    ph: bool,
    /// Without colour, and then nothing moves either.
    plain: bool,
}

pub fn open() -> Result<(), Failure> {
    let name = unsafe { libc::ttyname(0) };
    let name = if name.is_null() { c"/dev/tty" } else { unsafe { CStr::from_ptr(name) } };
    let terminal = File::options().write(true).custom_flags(libc::O_NOCTTY).open(OsStr::from_bytes(name.to_bytes()));
    let terminal = terminal.map_err(|e| failed(format!("the terminal cannot be opened: {e}")))?;
    let terminal = TERMINAL.get_or_init(|| terminal);
    take(terminal).map_err(|e| failed(format!("the terminal cannot be used: {e}")))?;

    let (tell, news) = channel();
    let screen = Screen {
        tell,
        rows: Vec::new(),
        reading: false,
        known: 0,
        at: 0,
        chosen: None,
        filter: String::new(),
        typing: false,
        message: Vec::new(),
        unread: Vec::new(),
        panel: None,
        asked: 0,
        doing: None,
        after: None,
        end: None,
        top: 0,
        page: 0,
        bar: Moving::at([0.0]),
        frame: Moving::at([0.0; 4]),
        counts: Moving::at([0.0; 3]),
        start: Instant::now(),
        ph: look::in_ph(),
        plain: env::var_os("NO_COLOR").is_some_and(|v| !v.is_empty()),
    };
    let (code, path) = screen.run(terminal, &news);
    give_back();
    // Whoever still reads for the list stops soon. Nobody waits long for that.
    READING.fetch_add(1, Ordering::Relaxed);
    CHILDREN.lock().iter().flat_map(|c| c.iter()).for_each(|c| _ = unsafe { libc::kill(*c as i32, libc::SIGTERM) });
    let stopped = CHILDREN.lock().is_ok_and(|c| !c.is_empty());
    for _ in 0..if stopped { 300 } else { 10 } {
        if GATE.try_write().is_ok() {
            break;
        }
        thread::sleep(Duration::from_millis(10));
    }
    if let Some(path) = path {
        let _ = std::io::stdout().write_all(&[path.as_os_str().as_bytes(), b"\n"].concat());
    }
    process::exit(code);
}

/// Prepares the terminal, and sees to it that it is given back however the program ends.
fn take(mut terminal: &File) -> std::io::Result<()> {
    extern "C" fn note(signal: libc::c_int) {
        SIGNAL.store(signal, Ordering::Relaxed);
    }
    for signal in [libc::SIGINT, libc::SIGTERM, libc::SIGHUP] {
        unsafe { libc::signal(signal, note as extern "C" fn(libc::c_int) as libc::sighandler_t) };
    }
    let hook = panic::take_hook();
    panic::set_hook(Box::new(move |why| {
        give_back();
        hook(why);
        process::exit(101);
    }));
    enable_raw_mode()?;
    // crossterm reads on after half a sequence, and would wait there for the next key. This way it gets nothing.
    unsafe {
        let mut settings: libc::termios = std::mem::zeroed();
        if libc::tcgetattr(0, &mut settings) == 0 {
            settings.c_cc[libc::VMIN] = 0;
            settings.c_cc[libc::VTIME] = 0;
            libc::tcsetattr(0, libc::TCSANOW, &settings);
        }
    }
    // The other screen, no cursor, a paste that says that it is one, and no new line after the last column.
    terminal.write_all(b"\x1b[?1049h\x1b[?25l\x1b[?2004h\x1b[?7l")
}

fn give_back() {
    let _ = disable_raw_mode();
    if let Some(mut terminal) = TERMINAL.get() {
        let _ = terminal.write_all(b"\x1b[?2026l\x1b[?7h\x1b[?2004l\x1b[?25h\x1b[?1049l");
    }
}

/// Reads the list: the names first, then what is known about each, and the sizes last.
fn read(reading: usize, tell: Sender<News>) {
    let wanted = || READING.load(Ordering::Relaxed) == reading;
    let gate = GATE.read();
    let Ok((repos, unread)) = crate::read_repos(None, false) else { return };
    drop(gate);
    let trees = repos.iter().flat_map(|r| r.trees.iter().map(move |t| (r, t)));
    let trees: Vec<_> = trees.filter(|(_, t)| !t.main_checkout).enumerate().collect();
    let row = |(_, (r, t)): &(usize, (&git::Repo, &git::Tree))| Row {
        repo: r.path.to_string_lossy().into_owned(),
        name: t.name.clone(),
        branch: t.branch.clone(),
        path: t.path.clone(),
        facts: None,
        size: None,
    };
    let _ = tell.send(News::Rows(reading, trees.iter().map(row).collect(), unread));

    let gate = GATE.write();
    let programs = if wanted() { facts::programs() } else { None };
    drop(gate);
    let registered = crate::registered(&repos);
    git::parallel(&trees, |(i, (r, t))| {
        let _gate = GATE.read();
        if wanted() {
            let facts = facts::facts(r, t, &registered, programs.as_ref());
            let _ = tell.send(News::Facts(reading, *i, Box::new(facts)));
        }
    });
    git::parallel(&trees, |(i, (_, t))| {
        let _gate = GATE.read();
        if wanted() {
            let _ = tell.send(News::Size(reading, *i, facts::size_while(&t.path, wanted)));
        }
    });
    let _ = tell.send(News::Read(reading));
}

/// Runs this program with --json and gives its answer. The current folder is that of the screen.
fn command(args: &[OsString]) -> Value {
    let run = || {
        let mut c = Command::new(env::current_exe().ok()?);
        c.arg("--json").args(args).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
        let child = c.spawn().ok()?;
        let id = child.id();
        CHILDREN.lock().ok()?.push(id);
        let out = child.wait_with_output().ok();
        CHILDREN.lock().ok()?.retain(|c| *c != id);
        let out = out?;
        let mut answer: Value = serde_json::from_slice(&out.stdout).ok()?;
        answer["notes"] = git::text(&out.stderr).lines().collect();
        Some(answer)
    };
    run().unwrap_or_else(|| json!({ "error": "wtt itself did not answer" }))
}

/// A text of the answer, made fit for the screen.
fn text(v: &Value) -> String {
    plain(v.as_str().unwrap_or_default())
}

fn list(v: &Value) -> &[Value] {
    v.as_array().map_or(&[], Vec::as_slice)
}

/// Keys and what they do, for the foot of a panel or of the screen.
fn keys(all: &[(&str, &str)]) -> Vec<Span> {
    let one = |(i, (key, what)): (usize, &(&str, &str))| {
        let gap = if i == 0 { "" } else { "  " };
        [(Ink::Text, gap.to_string()), (Ink::Glow, key.to_string()), (DIM, format!(" {what}"))]
    };
    all.iter().enumerate().flat_map(one).collect()
}

/// The foot of a question. Only the key that changes something has light.
fn question(yes: &str) -> Vec<Span> {
    keys(&[("y", yes)]).into_iter().chain([(DIM, "  any other key does nothing".into())]).collect()
}

impl Screen {
    fn run(mut self, mut terminal: &File, news: &Receiver<News>) -> (i32, Option<PathBuf>) {
        self.read();
        let (mut shown, mut stale) = (Canvas::new(0, 0, false), true);
        loop {
            while let Ok(n) = news.try_recv() {
                self.hear(n);
                stale = true;
            }
            let signal = SIGNAL.load(Ordering::Relaxed);
            if signal != 0 {
                return (128 + signal, None);
            }
            match self.end.take() {
                // What changes something comes to its end first, unless it is stopped by force.
                Some(end) if self.doing.is_some() && end.0 == 0 => self.after = Some(end),
                Some(end) => return end,
                None => {}
            }
            // Asked each time: a terminal that is gone has no size, and whoever changes the size may tell nobody.
            let Some((w, h)) = look::size(terminal.as_raw_fd()) else { return (129, None) };
            let (w, h) = if w == 0 || h == 0 { (80, 24) } else { (w, h) };
            let turns = !self.plain && self.turns();
            if stale || self.moves() || turns || (w, h) != (shown.w, shown.h) {
                let next = self.draw(w, h);
                if terminal.write_all(next.changes(&shown, self.plain).as_bytes()).is_err() {
                    return (129, None);
                }
                shown = next;
            }
            stale = false;
            let mut wait = Duration::from_millis(if self.moves() { 15 } else { 50 });
            while event::poll(wait).unwrap_or(false) {
                match event::read() {
                    Ok(Event::Key(key)) if key.kind != KeyEventKind::Release => self.key(key),
                    // What is pasted is text and never a command.
                    Ok(Event::Paste(text)) if self.types() => {
                        text.chars().filter(|c| !c.is_control()).for_each(|c| self.key(KeyCode::Char(c).into()));
                    }
                    _ => {}
                }
                stale = true;
                // Keys that are here already count before the next drawing.
                wait = Duration::from_micros(100);
            }
        }
    }

    fn read(&mut self) {
        let reading = READING.fetch_add(1, Ordering::Relaxed) + 1;
        (self.reading, self.known) = (true, 0);
        let tell = self.tell.clone();
        thread::spawn(move || read(reading, tell));
    }

    fn hear(&mut self, news: News) {
        let wanted = READING.load(Ordering::Relaxed);
        match news {
            News::Rows(reading, rows, unread) if reading == wanted => {
                // What was known stays on the screen until the new answers are here.
                let mut old: HashMap<PathBuf, Row> = self.rows.drain(..).map(|r| (r.path.clone(), r)).collect();
                let known = |r: Row| {
                    let (facts, size) = old.remove(&r.path).map_or((None, None), |o| (o.facts, o.size));
                    Row { facts, size, ..r }
                };
                self.rows = rows.into_iter().map(known).collect();
                if unread != self.unread {
                    self.message = span(RED, unread.join(", "));
                    self.unread = unread;
                }
                self.settle();
            }
            News::Facts(reading, i, facts) if reading == wanted => {
                self.rows[i].facts = Some(*facts);
                self.known += 1;
                // A question about this very worktree says what is now known to be in the way.
                if let Some(Panel { kind: Kind::Ask(what, _, args), .. }) = &self.panel
                    && args.last().is_some_and(|a| *a == *self.rows[i].path)
                    && self.chosen.as_ref() == Some(&self.rows[i].path)
                {
                    match what {
                        What::Remove => self.ask_remove(),
                        What::Land => self.ask_land(),
                        _ => {}
                    }
                }
            }
            News::Size(reading, i, size) if reading == wanted => self.rows[i].size = Some(size),
            News::Read(reading) if reading == wanted => {
                self.reading = false;
                // Nothing here is known to panic, and the check of what the terminal is like after one needs one.
                assert!(env::var_os("WTT_PANIC").is_none(), "WTT_PANIC is set");
            }
            News::Answer(_, what, name, answer) if !what.only_reads() => {
                self.doing = None;
                self.done(what, &name, &answer);
                self.read();
            }
            News::Answer(number, what, name, answer) => {
                if what == What::Finished {
                    self.read();
                }
                if matches!(self.panel, Some(Panel { kind: Kind::Wait(n), .. }) if n == number) {
                    self.panel = Some(match answer["error"].as_str() {
                        Some(e) => no(&name, e),
                        None => shown(what, &name, &answer),
                    });
                }
            }
            _ => {}
        }
    }

    /// Starts a command. Its answer comes as news, and to the panel with the number that this gives back.
    fn start(&mut self, what: What, name: &str, args: &[&OsStr]) -> usize {
        self.asked += 1;
        let (number, tell, name) = (self.asked, self.tell.clone(), name.to_string());
        let args: Vec<OsString> = args.iter().map(|a| a.to_os_string()).collect();
        thread::spawn(move || {
            // Which ones are finished is asked with a look at all programs, as before a removal.
            let answer = if what.only_reads() && what != What::Finished {
                let _gate = GATE.read();
                command(&args)
            } else {
                let _gate = GATE.write();
                command(&args)
            };
            let _ = tell.send(News::Answer(number, what, name, answer));
        });
        number
    }

    /// Starts a command that changes something. Whoever reads the list stops for it.
    fn change(&mut self, what: What, name: String, args: &[OsString]) {
        READING.fetch_add(1, Ordering::Relaxed);
        self.start(what, &name, &args.iter().map(OsString::as_os_str).collect::<Vec<_>>());
        self.doing = Some((what, name));
    }

    /// Says what a command that changes something has done, or why not.
    fn done(&mut self, what: What, name: &str, answer: &Value) {
        if what == What::Update && answer["repos"].is_array() {
            self.end = self.after.take();
            self.panel = Some(updated(list(&answer["repos"])));
            return;
        }
        if let Some(why) = answer["error"].as_str() {
            self.after = None;
            self.panel = Some(match list(&answer["blockers"]) {
                [] => no(name, why),
                blockers => stays(name, blockers),
            });
            return;
        }
        self.end = self.after.take();
        self.message = match what {
            What::Remove => said(name, " is in the trash, t brings it back"),
            What::New | What::Restore => {
                // It is selected as soon as the list is read again, so nothing may hide it.
                self.chosen = answer["path"].as_str().map(PathBuf::from);
                self.filter.clear();
                said(name, if what == What::New { " is made, enter goes there" } else { " is back in its place" })
            }
            What::Land => said(name, " has landed and is in the trash, nothing is pushed"),
            What::Clean => {
                said(&count(list(&answer["removed"]).len(), "worktree"), " in the trash, t brings them back")
            }
            _ => Vec::new(),
        };
        let notes: Vec<&str> = list(&answer["notes"]).iter().filter_map(Value::as_str).collect();
        let notes =
            notes.into_iter().map(|n| n.trim_start_matches("wtt: ")).filter(|n| !self.unread.iter().any(|u| u == n));
        let notes: Vec<Part> = notes.map(|n| Part::Text(Ink::Text, plain(n))).collect();
        if !notes.is_empty() {
            let parts = [Part::Row(self.message.clone())].into_iter().chain(notes).collect();
            self.panel = Some(Panel::new(Kind::Text, "done, but".into(), parts, keys(&[("esc", "closes")])));
        }
    }

    /// Opens a panel that asks before something changes.
    fn ask(&mut self, what: What, name: &str, args: &[&OsStr], title: String, parts: Vec<Part>, yes: &str) {
        let kind = Kind::Ask(what, name.into(), args.iter().map(|a| a.to_os_string()).collect());
        self.panel = Some(Panel::new(kind, title, parts, question(yes)));
    }

    fn ask_remove(&mut self) {
        let Some(row) = self.row() else { return };
        let (name, path) = (plain(&row.name), row.path.clone());
        let branch =
            row.branch.as_ref().map_or(String::new(), |b| format!(", and its branch {} goes with it", plain(b)));
        let mut parts = vec![
            Part::Row(span(DIM, short(&path.to_string_lossy()))),
            Part::Text(Ink::Text, format!("It moves to the trash{branch}. For 14 days t brings both back.")),
        ];
        let blockers = row.facts.as_ref().map(|f| json!(f.blockers)).unwrap_or_default();
        parts.extend(in_the_way(list(&blockers)));
        self.ask(
            What::Remove,
            &name,
            &["remove".as_ref(), path.as_os_str()],
            format!("remove {name}"),
            parts,
            "removes it",
        );
    }

    fn ask_land(&mut self) {
        let Some(row) = self.row() else { return };
        let (name, path) = (plain(&row.name), row.path.clone());
        let branch = plain(row.branch.as_deref().unwrap_or("-"));
        let ahead =
            row.facts.as_ref().and_then(|f| f.ahead).map(|n| format!(" with its {}", count(n as usize, "commit")));
        let mut parts = vec![
            Part::Row(span(DIM, short(&row.repo))),
            Part::Text(
                Ink::Text,
                format!(
                    "Main is brought up to date, and a merge commit brings in {branch}{}.",
                    ahead.unwrap_or_default()
                ),
            ),
            Part::Text(Ink::Text, "Then the worktree moves to the trash. Nothing is pushed.".into()),
        ];
        // The commits that only it has are what lands.
        let blockers = row.facts.iter().flat_map(|f| &f.blockers).filter(|b| b.kind != "commits");
        parts.extend(in_the_way(list(&json!(blockers.collect::<Vec<_>>()))));
        self.ask(What::Land, &name, &["land".as_ref(), path.as_os_str()], format!("land {name}"), parts, "lands it");
    }

    fn ask_restore(&mut self, [id, name, path]: [String; 3]) {
        let parts = vec![
            Part::Row(span(DIM, short(&path))),
            Part::Text(Ink::Text, "It goes back there as it was, with its branch and its changes.".into()),
        ];
        let title = format!("restore {name}");
        self.ask(What::Restore, &name, &["restore".as_ref(), "--".as_ref(), id.as_ref()], title, parts, "restores it");
    }

    /// Opens a panel that waits for the answer of a command.
    fn wait(&mut self, what: What, name: &str, args: &[&OsStr]) {
        let kind = Kind::Wait(self.start(what, name, args));
        let reading = look::mark("working").into_iter().chain([(DIM, " reading".into())]).collect();
        self.panel = Some(Panel::new(kind, name.into(), vec![Part::Row(reading)], keys(&[("esc", "closes")])));
    }

    /// The rows that are shown, which are those that `wtt go` would find.
    fn shown(&self) -> Vec<usize> {
        let part = self.filter.to_lowercase();
        let holds = |r: &Row| {
            let repo = r.repo.rsplit('/').next().unwrap_or_default();
            let named = format!("{repo}/{}", r.name).to_lowercase().contains(&part);
            named || r.branch.as_ref().is_some_and(|b| b.to_lowercase().contains(&part))
        };
        (0..self.rows.len()).filter(|&i| holds(&self.rows[i])).collect()
    }

    fn row(&self) -> Option<&Row> {
        self.shown().get(self.at).map(|&i| &self.rows[i])
    }

    /// Finds the selected row again after the rows have changed. If it is gone, the one in its place is selected.
    fn settle(&mut self) {
        let shown = self.shown();
        let chosen = shown.iter().position(|&i| Some(&self.rows[i].path) == self.chosen.as_ref());
        self.select(chosen.unwrap_or(self.at) as isize);
    }

    fn select(&mut self, at: isize) {
        self.at = at.clamp(0, (self.shown().len() as isize - 1).max(0)) as usize;
        self.chosen = self.row().map(|r| r.path.clone());
    }

    fn key(&mut self, key: KeyEvent) {
        // Escape and a letter in one go look like Alt and that letter.
        if key.modifiers.contains(KeyModifiers::ALT) {
            self.key(KeyCode::Esc.into());
            return self.key(KeyEvent::new(key.code, key.modifiers - KeyModifiers::ALT));
        }
        let control = key.modifiers.contains(KeyModifiers::CONTROL);
        self.message.clear();
        if control && key.code == KeyCode::Char('c') {
            self.end = Some((130, None));
            return;
        }
        if self.panel.is_some() {
            return self.panel_key(key);
        }
        match key.code {
            KeyCode::Down => self.select(self.at as isize + 1),
            KeyCode::Up => self.select(self.at as isize - 1),
            KeyCode::Char('j') if control || !self.typing => self.select(self.at as isize + 1),
            KeyCode::Char('k') if control || !self.typing => self.select(self.at as isize - 1),
            KeyCode::Enter => self.enter(),
            KeyCode::Esc if self.typing => self.typing = false,
            KeyCode::Esc if !self.filter.is_empty() => {
                self.filter.clear();
                self.settle();
            }
            KeyCode::Esc => self.end = Some((0, None)),
            _ if self.typing => {
                typed(&mut self.filter, key);
                self.settle();
            }
            KeyCode::Char('/') => self.typing = true,
            KeyCode::Char('n') if self.idle() => self.panel = Some(new(String::new())),
            KeyCode::Char('x') if self.idle() => self.ask_remove(),
            KeyCode::Char('l') if self.idle() => self.ask_land(),
            KeyCode::Char('c') if self.idle() => {
                READING.fetch_add(1, Ordering::Relaxed);
                self.wait(What::Finished, "finished worktrees", &["clean".as_ref()]);
            }
            KeyCode::Char('u') if self.idle() => {
                let text =
                    "Every repository is fetched and its main is fast-forwarded. Where that cannot be, main stays.";
                let parts = vec![Part::Text(Ink::Text, text.into())];
                self.ask(What::Update, "every main", &["update".as_ref()], "update main".into(), parts, "updates them");
            }
            KeyCode::Char('t') => self.wait(What::Trash, "the trash", &["trash".as_ref()]),
            KeyCode::Char('?') => self.panel = Some(help()),
            KeyCode::Char('d') => {
                let Some((name, path)) = self.row().map(|r| (plain(&r.name), r.path.clone())) else { return };
                self.wait(What::Diff, &name, &["diff".as_ref(), "--patch".as_ref(), path.as_os_str()]);
            }
            KeyCode::Char('q') if !control => self.end = Some((0, None)),
            _ => {}
        }
    }

    /// Only one thing changes at a time.
    fn idle(&mut self) -> bool {
        if let Some((what, name)) = &self.doing {
            self.message = said(what.doing(), &format!(" {name} comes first"));
        }
        self.doing.is_none()
    }

    fn panel_key(&mut self, key: KeyEvent) {
        let Some(panel) = &mut self.panel else { return };
        if let Kind::Ask(what, name, args) = &panel.kind {
            let long = panel.laid.1.len() > self.page;
            let scrolls = matches!(key.code, KeyCode::Down | KeyCode::Up | KeyCode::PageDown | KeyCode::PageUp);
            if !(long && scrolls) {
                let yes = (key.code == KeyCode::Char('y')).then(|| (*what, name.clone(), args.clone()));
                self.panel = None;
                if let Some((what, name, args)) = yes.filter(|_| self.idle()) {
                    self.change(what, name, &args);
                }
                return;
            }
        }
        if let Kind::New(name) = &mut panel.kind {
            match key.code {
                KeyCode::Enter if !name.is_empty() => {
                    let name = name.clone();
                    return self.ask_new(&name);
                }
                KeyCode::Esc => self.panel = None,
                _ => {
                    typed(name, key);
                    *panel = new(std::mem::take(name));
                }
            }
            return;
        }
        if let Kind::Trash(all, at) = &mut panel.kind {
            match key.code {
                KeyCode::Down | KeyCode::Char('j') => *at = (*at + 1).min(all.len() - 1),
                KeyCode::Up | KeyCode::Char('k') => *at = at.saturating_sub(1),
                KeyCode::Enter => {
                    let one = all[*at].clone();
                    return self.ask_restore(one);
                }
                KeyCode::Esc | KeyCode::Char('q') => self.panel = None,
                _ => {}
            }
            return;
        }
        match key.code {
            KeyCode::Down | KeyCode::Char('j') => panel.top += 1,
            KeyCode::Up | KeyCode::Char('k') => panel.top = panel.top.saturating_sub(1),
            KeyCode::PageDown | KeyCode::Char(' ') => panel.top += self.page,
            KeyCode::PageUp => panel.top = panel.top.saturating_sub(self.page),
            KeyCode::Esc | KeyCode::Char('q') => self.panel = None,
            _ => {}
        }
    }

    /// What comes now is text.
    fn types(&self) -> bool {
        self.panel.as_ref().map_or(self.typing, |p| matches!(p.kind, Kind::New(_)))
    }

    /// The repository of the selected row. Without one it is that of the current folder, which the command knows.
    fn ask_new(&mut self, name: &str) {
        let repo = self.row().map(|r| r.repo.clone());
        let parts = vec![
            Part::Text(DIM, repo.as_ref().map_or("the repository of the current folder".into(), |r| short(r))),
            Part::Text(
                Ink::Text,
                format!("Main is brought up to date with origin first. The branch {} starts there.", plain(name)),
            ),
            Part::Text(Ink::Text, format!("Its folder is .github/worktrees/{}", plain(name))),
        ];
        let mut args = vec![OsStr::new("new")];
        args.extend(repo.iter().flat_map(|r| [OsStr::new("--repo"), OsStr::new(r)]));
        args.extend([OsStr::new("--"), OsStr::new(name)]);
        self.ask(What::New, &plain(name), &args, format!("new worktree {}", plain(name)), parts, "makes it");
    }

    /// Leaves for the selected worktree.
    fn enter(&mut self) {
        let Some((name, path)) = self.row().map(|r| (r.name.clone(), r.path.clone())) else { return };
        if path.join(".git").exists() {
            self.end = Some((0, Some(path)));
        } else {
            self.message = vec![(Ink::Glow, plain(&name)), (RED, " is gone".into())];
            self.read();
        }
    }

    fn moves(&self) -> bool {
        let bars = self.bar.moves() || self.panel.as_ref().is_some_and(|p| p.bar.moves());
        !self.plain && (bars || self.counts.moves() || self.frame.moves())
    }

    /// Something on the screen turns, because it works.
    fn turns(&self) -> bool {
        let mut programs = self.rows.iter().filter_map(|r| r.facts.as_ref()?.busy.as_ref()).flatten();
        let waits = self.doing.is_some() || matches!(self.panel, Some(Panel { kind: Kind::Wait(_), .. }));
        self.reading || waits || programs.any(|p| p.state.as_deref() == Some("working"))
    }

    fn turned(&self, spans: Vec<Span>) -> Vec<Span> {
        let steps = if self.plain { 0 } else { (self.start.elapsed().as_millis() / look::STEP.as_millis()) as usize };
        spans.into_iter().map(|(ink, text)| (ink, look::turned(text, steps))).collect()
    }

    fn draw(&mut self, w: usize, h: usize) -> Canvas {
        let mut c = Canvas::new(w, h, self.ph);
        if w < 8 || h < 3 {
            // Nothing is drawn, so nothing is on its way either.
            (self.bar.from, self.counts.from, self.frame.from) = (self.bar.to, self.counts.to, self.frame.to);
            self.panel.iter_mut().for_each(|p| p.bar.from = p.bar.to);
            return c;
        }
        let shown = self.shown();
        // A line for each row, and one with the repository above its first row.
        let mut lines: Vec<Result<usize, &str>> = Vec::new();
        for (n, &i) in shown.iter().enumerate() {
            if n == 0 || self.rows[shown[n - 1]].repo != self.rows[i].repo {
                lines.push(Err(&self.rows[i].repo));
            }
            lines.push(Ok(n));
        }
        // The details need room that a small list has more use for.
        let detail = if h >= 16 && !shown.is_empty() { 3 } else { 0 };
        let body = h - 2 - detail;
        let selected = lines.iter().position(|l| *l == Ok(self.at)).unwrap_or(0);
        // The line above the first row belongs to it.
        let first = if selected == 1 { 0 } else { selected };
        self.top = self.top.min(first).max((selected + 1).saturating_sub(body)).min(lines.len().saturating_sub(body));

        let finished = self.rows.iter().filter(|r| r.facts.as_ref().is_some_and(|f| f.finished)).count();
        let bytes: u64 = self.rows.iter().filter_map(|r| r.size.flatten()).sum();
        self.counts.go([self.rows.len() as f64, finished as f64, bytes as f64]);
        let [all, finished, bytes] = if self.plain { self.counts.to } else { self.counts.now() };
        let some = (shown.len() < self.rows.len()).then(|| (Ink::Glow, shown.len().to_string()));
        let mut right: Vec<Span> = some.into_iter().flat_map(|n| [n, (DIM, " of ".into())]).collect();
        right.extend([
            (Ink::Glow, format!("{all:.0}")),
            (DIM, if all.round() == 1.0 { " worktree" } else { " worktrees" }.to_string()),
            (Ink::Glow, format!("  {finished:.0}")),
            (DIM, " finished".into()),
        ]);
        if bytes > 0.0 {
            right.extend([(Ink::Glow, format!("  {}", human(bytes as u64))), (DIM, " on disk".into())]);
        }
        let mut left = span(Ink::Title, " wtt ");
        if self.typing || !self.filter.is_empty() {
            left.extend([(Ink::Glow, " / ".into()), (Ink::Text, plain(&self.filter)), (Ink::Text, " ".into())]);
        }
        c.across((0, w), 0, '╭', &left, &right, '╮');
        if self.typing {
            c.cursor = Some(((10 + width(&plain(&self.filter))).min(w - 2), 0));
        }

        let rows = self.table(&shown, w - 4);
        for y in 0..body {
            c.put(0, y + 1, Ink::Glow, "│");
            c.put(w - 1, y + 1, Ink::Glow, "│");
            match lines.get(self.top + y) {
                Some(Err(repo)) => c.heading(y + 1, &short(repo)),
                Some(Ok(n)) => _ = c.spans(2, y + 1, &rows[*n]),
                None => {}
            }
        }
        if shown.is_empty() {
            let text = if self.filter.is_empty() { "no worktrees" } else { "nothing matches" };
            if !self.reading || !self.rows.is_empty() {
                c.put(w.saturating_sub(text.len()) / 2, 1 + (body - 1) / 2, DIM, text);
            }
            self.bar = Moving::at([0.0]);
        } else {
            if lines.len() > body {
                c.thumb(w - 1, 1, body, self.top, lines.len());
            }
            let to = [(selected - self.top) as f64];
            if self.bar.to == [0.0] {
                self.bar = Moving::at(to)
            } else {
                self.bar.go(to)
            }
            c.light(if self.plain { self.bar.to } else { self.bar.now() }[0], (0, w), 1, body);
        }
        if let (1.., Some(row)) = (detail, self.row()) {
            let blockers = row.facts.as_ref().map(|f| names(list(&json!(f.blockers)))).unwrap_or_default();
            let name = span(Ink::Title, format!(" {} ", plain(&row.name)));
            c.across((0, w), h - 4, '├', &name, &[], '┤');
            let path = span(DIM, short(&row.path.to_string_lossy()));
            for (y, line) in [(h - 3, path), (h - 2, blockers)] {
                c.put(0, y, Ink::Glow, &format!("│{}│", " ".repeat(w - 2)));
                c.spans(2, y, &look::fit(line, w - 4));
            }
        }
        let right = if let Some((what, name)) = &self.doing {
            let mut right = self.turned(look::mark("working").into_iter().collect());
            right.push((DIM, format!(" {} {name}", what.doing())));
            right
        } else if self.reading {
            let (known, all) = (self.known, self.rows.len());
            let mut right = self.turned(look::mark("working").into_iter().collect());
            let what = if known < all { format!(" reading {known} of {all}") } else { " reading sizes".into() };
            right.push((DIM, what));
            right
        } else {
            Vec::new()
        };
        let left = if self.message.is_empty() {
            self.foot(w.saturating_sub(6 + width(&flat(&right))))
        } else {
            self.message.clone()
        };
        c.across((0, w), h - 1, '╰', &left, &right, '╯');
        self.draw_panel(&mut c);
        c
    }

    /// The keys that make sense right now, as many as fit. The last one leads to all the others.
    fn foot(&self, room: usize) -> Vec<Span> {
        let row = self.row();
        let facts = row.and_then(|r| r.facts.as_ref());
        let any = row.is_some();
        let lands = facts.is_some_and(|f| matches!(f.state, State::Open | State::Merged));
        let all = [
            (any, "enter", "goes there"),
            (self.typing, "esc", "ends typing"),
            (!self.typing && any, "d", "diff"),
            (!self.typing, "n", "new"),
            (!self.typing && any, "x", "remove"),
            (!self.typing && lands, "l", "land"),
            (!self.typing && self.rows.iter().any(|r| r.facts.as_ref().is_some_and(|f| f.finished)), "c", "clean"),
            (!self.typing, "u", "update"),
            (!self.typing, "t", "trash"),
            (!self.typing && !self.rows.is_empty(), "/", "filter"),
            (!self.typing, "?", "keys"),
        ];
        let mut all: Vec<_> = all.iter().filter(|k| k.0).map(|k| (k.1, k.2)).collect();
        while all.len() > 1 && width(&flat(&keys(&all))) + 2 > room {
            all.remove(all.len() - 2);
        }
        let blank = || span(Ink::Text, " ");
        [blank(), keys(&all), blank()].concat()
    }

    fn draw_panel(&mut self, c: &mut Canvas) {
        let Some(mut panel) = self.panel.take() else {
            self.frame = Moving::at([0.0; 4]);
            return;
        };
        let edge = if c.w > 60 { 4 } else { 0 };
        let room = panel.lay(c.w - 2 * edge - 4);
        let (lines, most) = (panel.laid.1.len(), if c.h > 16 { c.h - 2 } else { c.h });
        // A short panel has air above and below its text.
        let air = usize::from(lines + 4 <= most);
        let (w, h) = (room + 4, (lines + 2 + 2 * air).min(most));
        let long = lines + 2 > h;
        let to = [(c.w - w) / 2, (c.h - h) / 2, w, h].map(|n| n as f64);
        if self.frame.to[2] == 0.0 {
            // It opens from its middle.
            self.frame = Moving::at([to[0] + to[2] * 0.2, to[1] + to[3] * 0.3, to[2] * 0.6, to[3] * 0.4]);
        }
        self.frame.go(to);
        let [x, y, w, h] = if self.plain { to } else { self.frame.now() }.map(|n| n.round() as usize);
        let (w, h) = (w.max(6), h.max(2 + 2 * air));

        c.fade();
        let (first, body) = (y + 1 + air, h - 2 - 2 * air);
        self.page = body.max(1);
        let selected = if let Kind::Trash(_, at) = panel.kind { Some(at) } else { None };
        if let Some(at) = selected {
            panel.top = panel.top.min(at).max((at + 1).saturating_sub(body));
        }
        panel.top = panel.top.min(lines.saturating_sub(body));
        c.across((x, w), y, '╭', &span(Ink::Title, format!(" {} ", panel.title)), &[], '╮');
        for at in y + 1..y + h - 1 {
            c.put(x, at, Ink::Glow, &format!("│{}│", " ".repeat(w - 2)));
        }
        for (n, at) in (first..first + body).enumerate() {
            c.end = x + w - 2;
            match panel.laid.1.get(panel.top + n) {
                Some(Line::Title(t)) => c.across((x, w), at, '├', &span(Ink::Title, format!(" {t} ")), &[], '┤'),
                Some(Line::Row(r)) => _ = c.spans(x + 2, at, &self.turned(r.clone())),
                None => {}
            }
            c.end = c.w;
        }
        if let Kind::New(name) = &panel.kind {
            c.cursor = Some(((x + 4 + width(&plain(name))).min(x + w - 3), first.min(c.h - 1)));
        }
        if let Some(at) = selected {
            panel.bar.go([(at - panel.top) as f64]);
            c.light(if self.plain { panel.bar.to } else { panel.bar.now() }[0], (x, w), first, body);
        }
        if long && lines > body {
            c.thumb(x + w - 1, first, body, panel.top, lines);
        }
        let mut foot = [span(Ink::Text, " "), panel.foot.clone()].concat();
        if long && selected.is_none() {
            foot.extend([vec![(Ink::Text, "  ".into())], keys(&[("↑/↓", "scroll")])].concat());
        }
        foot.push((Ink::Text, " ".into()));
        c.across((x, w), y + h - 1, '╰', &foot, &[], '╯');
        self.panel = Some(panel);
    }

    /// The shown rows in columns that fit into the room. When it gets narrow, whole columns give way, the least telling
    /// one first.
    fn table(&self, shown: &[usize], room: usize) -> Vec<Vec<Span>> {
        const LEAST: [usize; 7] = [16, 14, 8, 3, 7, 4, 18];
        const NOTES: usize = 6;
        let rows: Vec<Vec<Vec<Span>>> = shown.iter().map(|&i| self.columns(&self.rows[i], room)).collect();
        let mut kept: Vec<usize> = (0..=NOTES).collect();
        for column in [4, 5, 1, 3] {
            let least = |c: usize| rows.iter().map(|r| width(&flat(&r[c]))).max().unwrap_or(0).min(LEAST[c]) + 2;
            if kept.iter().map(|&c| least(c)).sum::<usize>() <= room + 2 {
                break;
            }
            kept.retain(|&c| c != column);
        }
        let keep = |row: Vec<Vec<Span>>| {
            row.into_iter().enumerate().filter(|(c, _)| kept.contains(c)).map(|(_, cell)| cell).collect()
        };
        let place =
            |columns: &[usize]| columns.iter().filter_map(|c| kept.iter().position(|k| k == c)).collect::<Vec<_>>();
        look::table(rows.into_iter().map(keep).collect(), &place(&[3, 5]), &place(&[0, 1, NOTES]), Some(room))
    }

    fn columns(&self, row: &Row, room: usize) -> Vec<Vec<Span>> {
        let branch = row.branch.as_deref().unwrap_or("-");
        let mut all = vec![
            span(Ink::Glow, plain(&row.name)),
            span(if branch == row.name { DIM } else { Ink::Text }, plain(branch)),
        ];
        match &row.facts {
            Some(facts) => all.extend(progress(facts)),
            None => all.extend([vec![], vec![], vec![]]),
        }
        // As wide as the longest word, so that the columns stay in their place while answers arrive.
        for (column, least) in [(2, 8), (3, 3), (4, 5)] {
            let missing = least - width(&flat(&all[column])).min(least);
            all[column].push((Ink::Text, " ".repeat(missing)));
        }
        all.push(match row.size {
            Some(size) => span(Ink::Text, size.map_or("?".into(), human)),
            None => span(Ink::Text, "    "),
        });
        let mut notes = self.turned(row.facts.as_ref().map(notes).unwrap_or_default());
        // Text of several pieces loses its end when it is cut, and here that is the least telling part.
        notes.push((Ink::Text, String::new()));
        all.push(notes);
        if room < 90 {
            // The details below have the whole names, and what is in the way needs the room more.
            all[..2].iter_mut().for_each(|c| *c = look::fit(std::mem::take(c), 16));
        }
        all
    }
}

const KEYS: [(&str, &str); 13] = [
    ("j k", "or the arrows, move"),
    ("enter", "leaves and goes to the worktree"),
    ("/", "filters by a part of REPO/NAME or branch"),
    ("d", "shows what it changed since it left main"),
    ("n", "makes a new one from an up to date main"),
    ("x", "moves it to the trash"),
    ("l", "lands it: merges it into main and removes it"),
    ("c", "cleans up the finished ones, in every repository"),
    ("u", "brings main up to date, in every repository"),
    ("t", "shows the trash, and enter restores there"),
    ("?", "shows the keys"),
    ("esc", "closes a panel, clears the filter, or leaves"),
    ("q", "leaves"),
];

fn help() -> Panel {
    let row = |(key, what): &(&str, &str)| vec![span(Ink::Glow, *key), span(Ink::Text, *what)];
    let parts = vec![Part::Table(KEYS.iter().map(row).collect(), &[], &[1])];
    Panel::new(Kind::Text, "keys".into(), parts, keys(&[("esc", "closes")]))
}

fn said(name: &str, what: &str) -> Vec<Span> {
    vec![(Ink::Text, " ".into()), (Ink::Glow, name.into()), (DIM, format!("{what} "))]
}

/// The panel of a refusal: each thing that is in the way.
fn stays(name: &str, blockers: &[Value]) -> Panel {
    let mut parts = vec![Part::Row(vec![(Ink::Glow, name.into()), (Ink::Text, " stays where it is.".into())])];
    parts.extend(in_the_way(blockers));
    Panel::new(Kind::Text, "not done".into(), parts, keys(&[("esc", "closes")]))
}

/// The blockers with their names, in one line.
fn names(blockers: &[Value]) -> Vec<Span> {
    let one = |b: &Value| {
        let kind = text(&b["kind"]);
        let names = list(&b["names"]).iter().map(|n| crate::named_blocker(&kind, n.as_str().unwrap_or_default()));
        let names = names.take(20).collect::<Vec<_>>().join(", ");
        [(AMBER, format!("{kind} ")), (Ink::Text, format!("{names}  "))]
    };
    let all: Vec<Span> = blockers.iter().flat_map(one).collect();
    if all.is_empty() { span(DIM, "nothing is in the way of removing it") } else { all }
}

/// Each kind of blocker with all of its names, and with what to do about it.
fn in_the_way(blockers: &[Value]) -> Vec<Part> {
    let mut rows = Vec::new();
    for b in blockers {
        let kind = text(&b["kind"]);
        let names = list(&b["names"]).iter().map(|n| crate::named_blocker(&kind, n.as_str().unwrap_or_default()));
        rows.extend(
            names
                .enumerate()
                .map(|(i, n)| vec![span(AMBER, if i == 0 { kind.as_str() } else { "" }), span(Ink::Text, n)]),
        );
        let next = crate::next_step(&kind).trim_start_matches("; ");
        if !next.is_empty() {
            rows.push(vec![Vec::new(), span(DIM, next)]);
        }
    }
    if rows.is_empty() { vec![] } else { vec![Part::Title("in the way".into()), Part::Table(rows, &[], &[1])] }
}

/// Says why something is not done.
fn no(name: &str, why: &str) -> Panel {
    let parts = vec![Part::Row(span(RED, "✕ not done")), Part::Text(Ink::Text, plain(why))];
    Panel::new(Kind::Text, name.into(), parts, keys(&[("esc", "closes")]))
}

/// The panel with the answer of a command that only reads.
fn shown(what: What, name: &str, answer: &Value) -> Panel {
    match what {
        What::Finished => finished(answer),
        What::Trash => in_trash(list(&answer["trash"])),
        _ => diff(name, answer),
    }
}

/// Asks for the name of a new worktree.
fn new(name: String) -> Panel {
    let row = vec![(Ink::Glow, "❯ ".into()), (Ink::Text, plain(&name)), (Ink::Text, " ".into())];
    let parts = vec![Part::Row(row), Part::Row(span(DIM, "one name for the worktree and its branch"))];
    Panel::new(Kind::New(name), "new worktree".into(), parts, keys(&[("enter", "goes on"), ("esc", "closes")]))
}

/// How main is in each repository. Those that did not move for a reason stand first.
fn updated(repos: &[Value]) -> Panel {
    let ink = |result: &str| match result {
        "diverged" | "blocked" => AMBER,
        "unreachable" => RED,
        "updated" => Ink::Text,
        _ => DIM,
    };
    let row = |r: &Value| {
        let result = text(&r["result"]);
        let repo = short(r["repo"].as_str().unwrap_or_default());
        vec![span(Ink::Glow, repo), span(ink(&result), result), span(DIM, text(&r["detail"]))]
    };
    let mut sorted: Vec<&Value> = repos.iter().collect();
    let place = |r: &&Value| match text(&r["result"]).as_str() {
        "diverged" | "blocked" | "unreachable" => 0,
        "updated" => 1,
        _ => 2,
    };
    sorted.sort_by_key(place);
    let moved = repos.iter().filter(|r| r["result"] == "updated").count();
    let table = Part::Table(sorted.into_iter().map(row).collect(), &[], &[0, 2]);
    let title = format!("main moved in {moved} of {}", repos.len());
    Panel::new(Kind::Text, title, vec![table], keys(&[("esc", "closes")]))
}

/// What a clean-up would take, and what it would leave although it is finished.
fn finished(answer: &Value) -> Panel {
    let (go, stay) = (list(&answer["finished"]), list(&answer["kept"]));
    let row = |w: &Value, why: String, ink| {
        let repo = w["repo"].as_str().unwrap_or_default().rsplit('/').next().unwrap_or_default();
        vec![span(Ink::Glow, text(&w["name"])), span(DIM, plain(repo)), span(GREEN, text(&w["state"])), span(ink, why)]
    };
    let why = |w: &Value| {
        let one = |b: &Value| match text(&b["kind"]) {
            kind if kind == "recent" => kind,
            kind => format!("{} {kind}", list(&b["names"]).len()),
        };
        list(&w["blockers"]).iter().map(one).collect::<Vec<_>>().join(", ")
    };
    let mut rows: Vec<_> = go.iter().map(|w| row(w, "goes to the trash".into(), Ink::Text)).collect();
    rows.extend(stay.iter().map(|w| row(w, format!("stays: {}", why(w)), AMBER)));
    let table = Part::Table(rows, &[], &[0, 1, 3]);
    if go.is_empty() {
        let none = Part::Row(span(Ink::Text, "nothing can go"));
        return Panel::new(Kind::Text, "clean up".into(), vec![none, table], keys(&[("esc", "closes")]));
    }
    let title = format!("clean up {}", count(go.len(), "worktree"));
    let kind = Kind::Ask(What::Clean, count(go.len(), "worktree"), vec!["clean".into(), "--yes".into()]);
    Panel::new(kind, title, vec![table], question("removes them"))
}

fn in_trash(all: &[Value]) -> Panel {
    let close = ("esc", "closes");
    if all.is_empty() {
        let empty = Part::Row(span(Ink::Text, "the trash is empty"));
        return Panel::new(Kind::Text, "trash".into(), vec![empty], keys(&[close]));
    }
    let now = SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64);
    let name = |t: &Value| {
        let path = t["path"].as_str().unwrap_or_default();
        let inside = path.strip_prefix(&format!("{}/.github/worktrees/", t["repo"].as_str().unwrap_or_default()));
        inside.or(path.rsplit('/').next()).unwrap_or_default().to_string()
    };
    let row = |t: &Value| {
        vec![
            span(Ink::Glow, plain(&name(t))),
            span(Ink::Text, t["branch"].as_str().map_or("-".into(), plain)),
            span(DIM, t["time"].as_i64().map_or("?".into(), |then| age(now - then))),
            span(Ink::Text, t["size"].as_u64().map_or("?".into(), human)),
            span(DIM, short(t["path"].as_str().unwrap_or_default())),
        ]
    };
    let one = |t: &Value| [t["id"].as_str().unwrap_or_default().into(), name(t), text(&t["path"])];
    let bytes = all.iter().filter_map(|t| t["size"].as_u64()).sum();
    let title = format!("trash: {}, {}", count(all.len(), "worktree"), human(bytes));
    let table = Part::Table(all.iter().map(row).collect(), &[2, 3], &[0, 1, 4]);
    Panel::new(Kind::Trash(all.iter().map(one).collect(), 0), title, vec![table], keys(&[("enter", "restores"), close]))
}

/// What a worktree has changed: its commits, its files and the text. Added is plain and deleted is dim, since green and red
/// mean finished and error.
fn diff(name: &str, answer: &Value) -> Panel {
    let (commits, files) = (list(&answer["commits"]), list(&answer["files"]));
    let commit = |c: &Value| vec![span(DIM, &text(&c["commit"])[..10]), span(Ink::Text, text(&c["subject"]))];
    let mut parts = vec![Part::Table(commits.iter().map(commit).collect(), &[], &[1])];
    let number = |sign, n: &Value| n.as_u64().map_or(String::new(), |n| format!("{sign}{n}"));
    let file = |f: &Value| {
        let numbers = [span(Ink::Text, number('+', &f["added"])), span(DIM, number('-', &f["deleted"]))];
        let [added, deleted] = numbers;
        vec![span(DIM, text(&f["status"])), added, deleted, span(Ink::Glow, text(&f["path"]))]
    };
    let sum = |key: &str| files.iter().filter_map(|f| f[key].as_u64()).sum::<u64>();
    parts.push(Part::Title(format!("{} +{} -{}", count(files.len(), "file"), sum("added"), sum("deleted"))));
    parts.push(Part::Table(files.iter().map(file).collect(), &[1, 2], &[3]));
    let mut head = false;
    for line in answer["patch"].as_str().unwrap_or_default().lines() {
        if let Some(names) = line.strip_prefix("diff --git ") {
            head = true;
            parts.push(Part::Title(plain(names.rsplit_once(" b/").map_or(names, |n| n.1))));
            continue;
        }
        let ink = match line.as_bytes().first() {
            _ if head && ["+++ ", "--- ", "index "].iter().any(|s| line.starts_with(s)) => continue,
            Some(b'@') => {
                head = false;
                Ink::Glow
            }
            Some(b'+' | b' ') => Ink::Text,
            _ => DIM,
        };
        // Of two pieces, so that it loses its end and not its middle where it is cut.
        parts.push(Part::Row(vec![(ink, plain(&line.replace('\t', "    "))), (ink, String::new())]));
    }
    let base = text(&answer["base"]);
    let title = format!("{name}: {} since {}", count(commits.len(), "commit"), &base[..base.len().min(10)]);
    Panel::new(Kind::Text, title, parts, keys(&[("esc", "closes")]))
}

/// Changes a line of text as this key says.
fn typed(text: &mut String, key: KeyEvent) {
    match key.code {
        KeyCode::Char('u') if key.modifiers.contains(KeyModifiers::CONTROL) => text.clear(),
        KeyCode::Char('w') if key.modifiers.contains(KeyModifiers::CONTROL) => {
            text.truncate(text.trim_end().rfind(' ').map_or(0, |i| i + 1));
        }
        KeyCode::Char('h') if key.modifiers.contains(KeyModifiers::CONTROL) => _ = text.pop(),
        KeyCode::Backspace => _ = text.pop(),
        KeyCode::Char(c) if !key.modifiers.contains(KeyModifiers::CONTROL) => text.push(c),
        _ => {}
    }
}

#[derive(Clone, PartialEq)]
struct Cell {
    /// Empty for the right half of a wide letter.
    text: String,
    colour: Option<Rgb>,
    ground: Option<Rgb>,
    bold: bool,
}

/// What the terminal shall show.
struct Canvas {
    w: usize,
    h: usize,
    ph: bool,
    cells: Vec<Cell>,
    /// The column where text ends.
    end: usize,
    /// Where one types.
    cursor: Option<(usize, usize)>,
}

impl Canvas {
    fn new(w: usize, h: usize, ph: bool) -> Canvas {
        let blank = Cell { text: " ".into(), colour: None, ground: None, bold: false };
        Canvas { w, h, ph, end: w, cells: vec![blank; w * h], cursor: None }
    }

    /// Writes text from this place on, as far as the line goes, and gives the place after it.
    fn put(&mut self, mut x: usize, y: usize, ink: Ink, text: &str) -> usize {
        for letter in text.chars() {
            let wide = width(letter.encode_utf8(&mut [0; 4]));
            if y >= self.h || x + wide > self.end {
                break;
            }
            let at = y * self.w + x;
            if wide == 0 {
                // An accent belongs to the letter before it.
                if x > 0 {
                    let half = x > 1 && self.cells[at - 1].text.is_empty();
                    self.cells[at - 1 - half as usize].text.push(letter);
                }
                continue;
            }
            // Half of a wide letter cannot stay.
            if self.cells[at].text.is_empty() && x > 0 {
                self.cells[at - 1].text = " ".into();
            }
            if x + wide < self.w && self.cells[at + wide].text.is_empty() {
                self.cells[at + wide].text = " ".into();
            }
            let (colour, ground) = look::colours(self.ph, ink, x, y);
            let bold = ink == Ink::Title;
            self.cells[at] = Cell { text: letter.into(), colour, ground, bold };
            if wide == 2 {
                self.cells[at + 1] = Cell { text: String::new(), colour, ground, bold };
            }
            x += wide;
        }
        x
    }

    fn spans(&mut self, x: usize, y: usize, spans: &[Span]) -> usize {
        spans.iter().fold(x, |x, (ink, text)| self.put(x, y, *ink, text))
    }

    /// A line of the frame with text at its left and at its right. The right one goes first when both do not fit.
    fn across(&mut self, (x, w): (usize, usize), y: usize, start: char, left: &[Span], right: &[Span], end: char) {
        self.end = self.w;
        let left = look::fit(left.to_vec(), w - 4);
        self.put(x, y, Ink::Glow, &format!("{start}{}{end}", "─".repeat(w - 2)));
        let after = self.spans(x + 2, y, &left);
        let long = width(&flat(right)) + 2;
        if long > 2 && after + long < x + w - 1 {
            let x = self.put(x + w - 2 - long, y, Ink::Text, " ");
            let x = self.spans(x, y, right);
            self.put(x, y, Ink::Text, " ");
        }
    }

    /// Takes the light off everything, since a panel stands before it.
    fn fade(&mut self) {
        for c in &mut self.cells {
            c.colour = Some(look::dimmed(c.colour));
            c.ground = c.ground.map(|g| look::dimmed(Some(g)));
        }
        self.cursor = None;
    }

    /// The repository of the rows below, on a line that does not glow.
    fn heading(&mut self, y: usize, repo: &str) {
        let repo = look::middle(repo, self.w - 6);
        let (above, name) = repo.split_at(repo.rfind('/').map_or(0, |i| i + 1));
        let from = self.put(2, y, DIM, above);
        let to = self.put(from, y, Ink::Text, name);
        self.bold(from, to, y);
        let rule = Ink::Is(look::dimmed(None));
        self.put(to + 1, y, rule, &"─".repeat((self.w - 2).saturating_sub(to + 1)));
    }

    /// The ground of the selected row, in a frame from `x` on that is `w` wide. On its way it leaves one row from the right
    /// while it comes into the next.
    fn light(&mut self, at: f64, (x, w): (usize, usize), top: usize, body: usize) {
        for y in 0..body {
            let part = 1.0 - (y as f64 - at).abs();
            if part > 0.0 {
                self.ground(x + 1, x + 1 + ((w - 2) as f64 * part).round() as usize, top + y);
            }
            if part >= 0.5 {
                self.put(x + 1, top + y, Ink::Title, "▌");
                self.bold(x + 2, x + w - 1, top + y);
            }
        }
    }

    /// A thicker piece of the line at the right says which part of `all` lines is shown.
    fn thumb(&mut self, x: usize, y: usize, body: usize, top: usize, all: usize) {
        let long = (body * body / all).max(1);
        let from = top * (body - long.min(body)) / (all - body).max(1);
        for n in from..(from + long).min(body) {
            self.put(x, y + n, Ink::Glow, "┃");
        }
    }

    fn ground(&mut self, from: usize, to: usize, y: usize) {
        for x in from..to.min(self.w) {
            self.cells[y * self.w + x].ground = Some(look::ground(self.ph));
        }
    }

    fn bold(&mut self, from: usize, to: usize, y: usize) {
        for x in from..to.min(self.w) {
            self.cells[y * self.w + x].bold = true;
        }
    }

    /// The bytes that turn what the terminal shows into this. Empty when nothing has changed.
    fn changes(&self, old: &Canvas, plain: bool) -> String {
        let new = (self.w, self.h) != (old.w, old.h);
        let (mut out, mut style, mut next) = (String::new(), (None, None, false), None);
        for (i, cell) in self.cells.iter().enumerate() {
            if cell.text.is_empty() || (!new && *cell == old.cells[i]) {
                continue;
            }
            if next != Some(i) || i % self.w == 0 {
                out += &format!("\x1b[{};{}H", i / self.w + 1, i % self.w + 1);
            }
            if !plain && style != (cell.colour, cell.ground, cell.bold) {
                style = (cell.colour, cell.ground, cell.bold);
                out += if cell.bold { "\x1b[0;1m" } else { "\x1b[0m" };
                if let Some((r, g, b)) = cell.colour {
                    out += &format!("\x1b[38;2;{r};{g};{b}m");
                }
                if let Some((r, g, b)) = cell.ground {
                    out += &format!("\x1b[48;2;{r};{g};{b}m");
                }
            }
            out += &cell.text;
            // A terminal may have its own mind about how wide an unusual letter is, so the next one gets its place.
            next = Some(i + 1).filter(|_| cell.text.is_ascii() || "─│".contains(&cell.text));
        }
        if out.is_empty() && self.cursor == old.cursor {
            return out;
        }
        let cursor = self.cursor.map(|(x, y)| format!("\x1b[{};{}H\x1b[?25h", y + 1, x + 1));
        let cursor = cursor.unwrap_or("\x1b[?25l".into());
        let clear = if new { "\x1b[2J" } else { "" };
        let reset = if plain { "" } else { "\x1b[0m" };
        format!("\x1b[?2026h{clear}{out}{reset}{cursor}\x1b[?2026l")
    }
}

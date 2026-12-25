//! The look of everything wtt draws for a person: phactory's purple neon. ADR-002 says what each colour is for, and the
//! numbers are phactory's.

use std::env;
use std::io::{IsTerminal, stderr, stdout};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

/// Set for --json, which has no colour on either stream.
pub static PLAIN: AtomicBool = AtomicBool::new(false);

/// ph and its shader turn exactly these two into light.
const NEON: Rgb = (184, 44, 255);
const NEON_DEEP: Rgb = (55, 13, 77);
/// Outside of ph what glows turns through these by its place.
const STOPS: [Rgb; 3] = [(168, 112, 255), (0, 176, 255), (255, 94, 135)];
const SPAN: f64 = 56.0;
/// What a panel stands before is drawn with this much of its light.
const DIMMED: f64 = 0.45;

/// How long something on the screen is on its way.
pub const MOVE: Duration = Duration::from_millis(200);
/// How long a mark that turns stays as it is.
pub const STEP: Duration = Duration::from_millis(150);
const WORKING: [&str; 4] = ["◐", "◓", "◑", "◒"];

/// The part of the way after this part of the time: fast at first, then settling.
pub fn ease(time: f64) -> f64 {
    1.0 - (1.0 - time.clamp(0.0, 1.0)).powi(4)
}

/// The mark of one that works, turned by this many steps. Any other text stays as it is.
pub fn turned(text: String, steps: usize) -> String {
    if text.trim_end() == WORKING[0] { text.replace(WORKING[0], WORKING[steps % 4]) } else { text }
}

pub type Rgb = (u8, u8, u8);

#[derive(Clone, Copy, PartialEq)]
pub enum Ink {
    /// The terminal's own colour.
    Text,
    Glow,
    /// A glow on its ground.
    Title,
    Is(Rgb),
}

pub const DIM: Ink = Ink::Is((138, 138, 138));
pub const AMBER: Ink = Ink::Is((251, 183, 41));
pub const GREEN: Ink = Ink::Is((41, 201, 121));
pub const RED: Ink = Ink::Is((255, 92, 92));

/// The mark of an agent's state, as ph names it.
pub fn mark(state: &str) -> Option<Span> {
    let (mark, ink) = match state {
        "working" => (WORKING[0], Ink::Is((79, 163, 255))),
        "blocked" => ("▲", AMBER),
        "done" => ("●", GREEN),
        "idle" => ("○", DIM),
        "error" => ("✕", RED),
        "unknown" => ("?", Ink::Is((180, 140, 255))),
        _ => return None,
    };
    Some((ink, mark.to_string()))
}

pub type Span = (Ink, String);

pub fn span(ink: Ink, text: impl Into<String>) -> Vec<Span> {
    vec![(ink, text.into())]
}

/// Where text goes. Each stream is asked by itself: `wtt go` in the zsh function has a pipe for its answer and the
/// terminal for what went wrong.
#[derive(Clone, Copy, PartialEq)]
pub enum To {
    Out,
    Err,
}

impl To {
    pub fn styled(self) -> bool {
        let terminal = if self == To::Out { stdout().is_terminal() } else { stderr().is_terminal() };
        terminal && !PLAIN.load(Ordering::Relaxed) && env::var_os("NO_COLOR").is_none_or(|v| v.is_empty())
    }

    fn print(self, text: &str) {
        if self == To::Out { print!("{text}") } else { eprint!("{text}") }
    }

    /// The columns inside a frame, or None when there is no frame and nothing is cut.
    pub fn room(self) -> Option<usize> {
        if !self.styled() {
            return None;
        }
        let columns = size(if self == To::Out { 1 } else { 2 }).map_or(0, |s| s.0);
        Some(if columns > 0 { columns.saturating_sub(4).max(8) } else { 76 })
    }
}

/// The columns and lines of a terminal, 0 if it does not know them. None if it is no terminal, or not any more.
pub fn size(fd: i32) -> Option<(usize, usize)> {
    let mut size: libc::winsize = unsafe { std::mem::zeroed() };
    let ok = unsafe { libc::ioctl(fd, libc::TIOCGWINSZ, &mut size) } == 0;
    ok.then_some((size.ws_col as usize, size.ws_row as usize))
}

/// In a pane of ph.
pub fn in_ph() -> bool {
    env::var_os("PH_PANE").is_some()
}

pub enum Line {
    /// The first one stands in the top line of the frame, a later one in a line across it.
    Title(String),
    Row(Vec<Span>),
}

/// Prints lines in a frame with `foot` in its last line. Where nothing is styled the same text comes without the frame.
pub fn panel(to: To, lines: Vec<Line>, foot: Vec<Span>) {
    let Some(room) = to.room() else {
        for l in lines {
            match l {
                Line::Title(t) => to.print(&format!("{t}\n")),
                Line::Row(r) => to.print(&format!("  {}\n", flat(&r).trim_end())),
            }
        }
        return to.print(&format!("{}\n", flat(&foot)));
    };
    let foot = fit(foot, room - 2);
    let lines: Vec<Line> = lines
        .into_iter()
        .map(|l| match l {
            Line::Title(t) => Line::Title(middle(&t, room - 2)),
            Line::Row(r) => Line::Row(fit(r, room)),
        })
        .collect();
    let widths = lines.iter().map(|l| match l {
        Line::Title(t) => width(t) + 2,
        Line::Row(r) => width(&flat(r)),
    });
    let wide = widths.max().unwrap_or(0).max(width(&flat(&foot)) + 2);
    let mut pen = Pen { out: String::new(), x: 0, y: 0, ph: in_ph() };
    for (i, l) in lines.into_iter().enumerate() {
        match l {
            Line::Title(t) if i == 0 => pen.across('╭', &span(Ink::Title, format!(" {t} ")), '╮', wide),
            Line::Title(t) => pen.across('├', &span(Ink::Title, format!(" {t} ")), '┤', wide),
            Line::Row(r) => {
                pen.put(Ink::Glow, "│ ");
                r.iter().for_each(|(ink, text)| pen.put(*ink, text));
                pen.put(Ink::Text, &" ".repeat(wide - width(&flat(&r)) + 1));
                pen.put(Ink::Glow, "│");
                pen.end();
            }
        }
    }
    let blank = || span(Ink::Text, " ");
    pen.across('╰', &[blank(), foot, blank()].concat(), '╯', wide);
    to.print(&pen.out);
}

/// Prints one line outside of a frame.
pub fn line(to: To, spans: &[Span]) {
    if !to.styled() {
        return to.print(&format!("{}\n", flat(spans)));
    }
    let mut pen = Pen { out: String::new(), x: 0, y: 0, ph: in_ph() };
    spans.iter().for_each(|(ink, text)| pen.put(*ink, text));
    pen.end();
    to.print(&pen.out);
}

/// Writes text in colour and knows the place it is at.
struct Pen {
    out: String,
    x: usize,
    y: usize,
    ph: bool,
}

impl Pen {
    fn put(&mut self, ink: Ink, text: &str) {
        let mut last = None;
        for c in text.chars() {
            let colours = colours(self.ph, ink, self.x, self.y);
            if last != Some(colours) {
                if let Some((r, g, b)) = colours.0 {
                    self.out += &format!("\x1b[38;2;{r};{g};{b}m");
                }
                if let Some((r, g, b)) = colours.1 {
                    self.out += &format!("\x1b[48;2;{r};{g};{b}m");
                }
                last = Some(colours);
            }
            self.out.push(c);
            self.x += width(c.encode_utf8(&mut [0; 4]));
        }
        if ink != Ink::Text && last.is_some() {
            self.out += "\x1b[0m";
        }
    }

    /// A line of the frame with text in it.
    fn across(&mut self, left: char, text: &[Span], right: char, wide: usize) {
        self.put(Ink::Glow, &format!("{left}─"));
        text.iter().for_each(|(ink, t)| self.put(*ink, t));
        self.put(Ink::Glow, &format!("{}{right}", "─".repeat(wide + 1 - width(&flat(text)))));
        self.end();
    }

    fn end(&mut self) {
        self.out.push('\n');
        (self.x, self.y) = (0, self.y + 1);
    }
}

#[derive(Clone, PartialEq)]
pub struct Cell {
    /// Empty for the right half of a wide letter.
    pub text: String,
    pub colour: Option<Rgb>,
    pub ground: Option<Rgb>,
    pub bold: bool,
}

/// What the terminal shall show.
pub struct Canvas {
    pub w: usize,
    pub h: usize,
    pub ph: bool,
    pub cells: Vec<Cell>,
    /// The column where text ends.
    pub end: usize,
    /// Where one types.
    pub cursor: Option<(usize, usize)>,
}

impl Canvas {
    pub fn new(w: usize, h: usize, ph: bool) -> Canvas {
        let blank = Cell { text: " ".into(), colour: None, ground: None, bold: false };
        Canvas { w, h, ph, end: w, cells: vec![blank; w * h], cursor: None }
    }

    /// Writes text from this place on, as far as the line goes, and gives the place after it.
    pub fn put(&mut self, mut x: usize, y: usize, ink: Ink, text: &str) -> usize {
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
            let (colour, ground) = colours(self.ph, ink, x, y);
            let bold = ink == Ink::Title;
            self.cells[at] = Cell { text: letter.into(), colour, ground, bold };
            if wide == 2 {
                self.cells[at + 1] = Cell { text: String::new(), colour, ground, bold };
            }
            x += wide;
        }
        x
    }

    pub fn spans(&mut self, x: usize, y: usize, spans: &[Span]) -> usize {
        spans.iter().fold(x, |x, (ink, text)| self.put(x, y, *ink, text))
    }

    /// A line of the frame with text at its left and at its right. The right one goes first when both do not fit.
    pub fn across(&mut self, (x, w): (usize, usize), y: usize, start: char, left: &[Span], right: &[Span], end: char) {
        self.end = self.w;
        let left = fit(left.to_vec(), w - 4);
        self.put(x, y, Ink::Glow, &format!("{start}{}{end}", "─".repeat(w - 2)));
        let after = self.spans(x + 2, y, &left);
        let long = width(&flat(right)) + 2;
        if long > 2 && after + long < x + w - 1 {
            let x = self.put(x + w - 2 - long, y, Ink::Text, " ");
            let x = self.spans(x, y, right);
            self.put(x, y, Ink::Text, " ");
        }
    }
}

/// What makes a terminal write in these colours.
pub fn sgr(colour: Option<Rgb>, ground: Option<Rgb>) -> String {
    let one = |which, c: Option<Rgb>| c.map_or(String::new(), |(r, g, b)| format!("\x1b[{which};2;{r};{g};{b}m"));
    one(38, colour) + &one(48, ground)
}

/// The colour of the text and of the ground at a place.
pub fn colours(ph: bool, ink: Ink, x: usize, y: usize) -> (Option<Rgb>, Option<Rgb>) {
    let glow = if ph { NEON } else { turn(x, y) };
    match ink {
        Ink::Text => (None, None),
        Ink::Glow => (Some(glow), None),
        Ink::Title => (Some(glow), Some(ground(ph))),
        Ink::Is(colour) => (Some(colour), None),
    }
}

/// What a selected row stands on.
pub fn ground(ph: bool) -> Rgb {
    if ph { NEON_DEEP } else { mix((0, 0, 0), STOPS[0], 0.3) }
}

/// The colour of something behind a panel. The terminal's own colour is not known, so a light grey stands for it.
pub fn dimmed(colour: Option<Rgb>) -> Rgb {
    mix((0, 0, 0), colour.unwrap_or((229, 229, 229)), DIMMED)
}

fn mix(a: Rgb, b: Rgb, part: f64) -> Rgb {
    let one = |a: u8, b: u8| (a as f64 + (b as f64 - a as f64) * part).round() as u8;
    (one(a.0, b.0), one(a.1, b.1), one(a.2, b.2))
}

/// The colour of a place, so that lines that meet agree.
fn turn(x: usize, y: usize) -> Rgb {
    let at = ((x + y) as f64 / SPAN).fract() * 3.0;
    mix(STOPS[at as usize], STOPS[(at as usize + 1) % 3], at.fract())
}

/// Lines up the columns of rows. `right` are those that stand on the right. In a frame the columns in `give` lose width
/// until the row fits, the widest first. The last of them holds the most to read, so the others go down to 20 before it.
pub fn table(rows: Vec<Vec<Vec<Span>>>, right: &[usize], give: &[usize], room: Option<usize>) -> Vec<Vec<Span>> {
    let columns = rows.iter().map(Vec::len).max().unwrap_or(0);
    let widest = |c: usize| rows.iter().map(|r| width(&flat(&r[c]))).max().unwrap_or(0);
    let mut widths: Vec<usize> = (0..columns).map(widest).collect();
    while room.is_some_and(|room| widths.iter().sum::<usize>() + 2 * columns.saturating_sub(1) > room) {
        let widest = |of: &[usize], least| of.iter().copied().filter(|c| widths[*c] > least).max_by_key(|c| widths[*c]);
        match widest(&give[..give.len() - 1], 20).or_else(|| widest(give, 8)) {
            Some(c) => widths[c] -= 1,
            None => break,
        }
    }
    let line = |row: Vec<Vec<Span>>| {
        let mut out = Vec::new();
        for (c, cell) in row.into_iter().enumerate() {
            let cell = fit(cell, widths[c]);
            let pad = (Ink::Text, " ".repeat(widths[c] - width(&flat(&cell))));
            if c > 0 {
                out.push((Ink::Text, "  ".to_string()));
            }
            if right.contains(&c) {
                out.push(pad);
                out.extend(cell);
            } else {
                out.extend(cell);
                out.push(pad);
            }
        }
        out
    };
    rows.into_iter().map(line).collect()
}

/// The same as the lines of a frame that is printed.
pub fn rows(rows: Vec<Vec<Vec<Span>>>, right: &[usize], give: &[usize], to: To) -> Vec<Line> {
    table(rows, right, give, to.room()).into_iter().map(Line::Row).collect()
}

pub fn flat(spans: &[Span]) -> String {
    spans.iter().map(|s| s.1.as_str()).collect()
}

/// A name loses its middle, since both of its ends tell it from others. Text of several pieces loses its end.
pub fn fit(spans: Vec<Span>, room: usize) -> Vec<Span> {
    if width(&flat(&spans)) <= room {
        return spans;
    }
    if let [(ink, text)] = &spans[..] {
        return span(*ink, middle(text, room));
    }
    let (mut left, mut out) = (room.saturating_sub(1), Vec::new());
    for (ink, text) in spans {
        let part = start(text.chars(), left);
        left -= width(&part);
        let cut = part.len() < text.len();
        out.push((ink, part));
        if cut {
            break;
        }
    }
    out.push((DIM, "…".to_string()));
    out
}

pub fn middle(text: &str, room: usize) -> String {
    if width(text) <= room {
        return text.to_string();
    }
    let room = room.saturating_sub(1);
    let tail: String = start(text.chars().rev(), room / 2).chars().rev().collect();
    format!("{}…{tail}", start(text.chars(), room - room / 2))
}

/// Text in lines that fit. A word that is longer than a line goes on in the next one.
pub fn wrapped(text: &str, room: usize) -> Vec<String> {
    let mut lines = vec![String::new()];
    for word in text.split_whitespace() {
        let last = lines.last_mut().unwrap();
        if !last.is_empty() && width(last) + 1 + width(word) <= room {
            *last += " ";
            *last += word;
            continue;
        }
        let mut rest = word;
        while !rest.is_empty() {
            let part = start(rest.chars(), room.max(2));
            rest = &rest[part.len()..];
            if lines.last().is_some_and(|l| !l.is_empty()) {
                lines.push(part)
            } else {
                *lines.last_mut().unwrap() = part
            }
        }
    }
    lines
}

/// As many of the letters as fit.
fn start(letters: impl Iterator<Item = char>, room: usize) -> String {
    let mut out = String::new();
    for c in letters {
        out.push(c);
        if width(&out) > room {
            out.pop();
            break;
        }
    }
    out
}

/// A name may hold a line break, or an escape that a terminal would obey.
pub fn plain(name: &str) -> String {
    name.chars().map(|c| if c.is_control() { c.escape_default().to_string() } else { c.to_string() }).collect()
}

/// Columns on the screen, near enough: letters of the east take two, and an accent on its own none.
pub fn width(text: &str) -> usize {
    let one = |c: char| match c as u32 {
        0x300..0x370 => 0,
        0x1100..0x1160 | 0x2e80..0xd7a4 | 0xf900..0xfb00 | 0xff00..0xff61 | 0x1f300..0x1fb00 => 2,
        _ => 1,
    };
    text.chars().map(one).sum()
}

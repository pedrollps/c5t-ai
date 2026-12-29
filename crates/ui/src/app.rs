//! The screens' shared state: loaded data, which screen is up, each screen's cursor, the status line.

use crate::config::Config;
use crate::data::{self, Data};
use crossterm::event::KeyCode;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Screen {
    Annex,
    Evidence,
    Book,
    Gallery,
    Ops,
    Decision,
    Diff,
}

pub const SCREENS: [(&str, Screen); 7] = [
    ("annex", Screen::Annex),
    ("evidence", Screen::Evidence),
    ("book", Screen::Book),
    ("gallery", Screen::Gallery),
    ("ops", Screen::Ops),
    ("decision", Screen::Decision),
    ("diff", Screen::Diff),
];

/// Global keys: screen switches, reload and quit. Screen keys come first, so a screen can
/// keep a letter for itself (the book screen keeps `v` for the outside viewer).
const GLOBAL_KEYS: [(char, Screen); 7] = [
    ('a', Screen::Annex),
    ('e', Screen::Evidence),
    ('b', Screen::Book),
    ('g', Screen::Gallery),
    ('o', Screen::Ops),
    ('d', Screen::Decision),
    ('f', Screen::Diff),
];

pub fn screen_named(name: &str) -> Option<Screen> {
    SCREENS.iter().find(|(n, _)| *n == name).map(|(_, s)| *s)
}

pub struct App {
    pub config: Config,
    pub data: Data,
    pub screen: Screen,
    pub previous: Option<Screen>, // where Esc goes back to from the evidence cards
    pub evidence_claim: Option<String>,
    pub cursor: [usize; 7], // one cursor per screen, in SCREENS order
    pub scroll: u16,        // scroll of the long right-hand panes (ops, diff hunks, cards)
    pub status: String,
    pub clipboard: Option<String>, // text the run loop sends to the terminal clipboard
    pub pending_run: Option<String>, // a reproduce command waiting for its second x press
    pub in_herdr: bool,            // set at start from Herdr's environment
    pub quit: bool,
}

impl App {
    pub fn new(config: Config, start: Screen) -> App {
        let data = data::load(&config);
        let status = data.errors.first().cloned().unwrap_or_default();
        App {
            config,
            data,
            screen: start,
            previous: None,
            evidence_claim: None,
            cursor: [0; 7],
            scroll: 0,
            status,
            clipboard: None,
            pending_run: None,
            in_herdr: crate::herdr::inside(),
            quit: false,
        }
    }

    fn slot(&self) -> usize {
        SCREENS
            .iter()
            .position(|(_, s)| *s == self.screen)
            .unwrap_or(0)
    }

    pub fn index(&self) -> usize {
        self.cursor[self.slot()]
    }

    /// Move the current screen's cursor within `len` items.
    pub fn move_cursor(&mut self, delta: i64, len: usize) {
        let slot = self.slot();
        let max = len.saturating_sub(1) as i64;
        self.cursor[slot] = (self.cursor[slot] as i64 + delta).clamp(0, max.max(0)) as usize;
        self.scroll = 0;
    }

    pub fn goto(&mut self, screen: Screen) {
        if screen == Screen::Evidence && self.screen != Screen::Evidence {
            self.evidence_claim = None;
        }
        self.screen = screen;
        self.scroll = 0;
    }

    /// Open the cards of one claim on top of the current screen.
    pub fn show_evidence(&mut self, claim_id: &str) {
        self.previous = Some(self.screen);
        self.screen = Screen::Evidence;
        self.evidence_claim = Some(claim_id.to_string());
        self.cursor[1] = 0;
        self.scroll = 0;
    }

    pub fn reload(&mut self) {
        self.data = data::load(&self.config);
        self.status = match self.data.errors.first() {
            Some(e) => e.clone(),
            None => format!("Reloaded: {} receipts.", self.data.receipts.len()),
        };
    }

    pub fn key(&mut self, code: KeyCode) {
        if crate::screens::key(self, code) {
            return;
        }
        match code {
            KeyCode::Char('q') => self.quit = true,
            KeyCode::Char('r') => self.reload(),
            KeyCode::Esc if self.screen == Screen::Evidence => {
                let back = self.previous.take().unwrap_or(Screen::Annex);
                self.screen = back;
            }
            KeyCode::PageDown => self.scroll = self.scroll.saturating_add(10),
            KeyCode::PageUp => self.scroll = self.scroll.saturating_sub(10),
            KeyCode::Char(c) => {
                if let Some((_, s)) = GLOBAL_KEYS.iter().find(|(k, _)| *k == c) {
                    self.goto(*s);
                }
            }
            _ => {}
        }
    }
}

//! Draws the current screen with its header and key bar, and routes keys to the screen first.

mod annex;
mod book;
mod decision;
mod diff;
mod evidence;
mod gallery;
mod ops;

use crate::app::{App, Screen};
use crate::theme;
use crossterm::event::KeyCode;
use ratatui::Frame;
use ratatui::layout::{Constraint, Layout, Rect};
use ratatui::text::Line;
use ratatui::widgets::{Block, Paragraph};

pub use decision::lines as decision_lines;
pub use diff::lines as diff_lines;
pub use ops::{lines as ops_lines, note as ops_note, token_bars};

const KEYS: &str =
    "a Anexo A  e Evidence  b Book  g Gallery  o Ops  d Decision  f Diff  r Reload  q Quit";

fn title(screen: Screen) -> &'static str {
    match screen {
        Screen::Annex => "Anexo A",
        Screen::Evidence => "Evidence",
        Screen::Book => "Book check",
        Screen::Gallery => "Trace gallery",
        Screen::Ops => "Ops: handoffs, brake, dead ends, tokens",
        Screen::Decision => "Decision",
        Screen::Diff => "Diff review (author hidden)",
    }
}

/// The screen's own keys, shown on the key bar above the global ones.
fn screen_keys(screen: Screen) -> &'static str {
    match screen {
        Screen::Annex => "up/down move  Enter evidence",
        Screen::Evidence => "up/down card  c copy reproduce  x run in Herdr pane  Esc back",
        Screen::Book => "up/down item  m Matches  n Does not match  v side by side",
        Screen::Gallery => "up/down move  Enter open in viewer",
        Screen::Ops | Screen::Decision => "PgUp/PgDn scroll (read only)",
        Screen::Diff => "up/down file  PgUp/PgDn scroll",
    }
}

pub fn draw(f: &mut Frame, app: &App) {
    let area = f.area();
    f.render_widget(Block::default().style(theme::base()), area);
    let [head, body, status, keys] = Layout::vertical([
        Constraint::Length(1),
        Constraint::Min(3),
        Constraint::Length(1),
        Constraint::Length(1),
    ])
    .areas(area);
    f.render_widget(
        Paragraph::new(Line::styled(
            format!(" c5t  {}", title(app.screen)),
            theme::title(),
        )),
        head,
    );
    match app.screen {
        Screen::Annex => annex::draw(f, body, app),
        Screen::Evidence => evidence::draw(f, body, app),
        Screen::Book => book::draw(f, body, app),
        Screen::Gallery => gallery::draw(f, body, app),
        Screen::Ops => ops::draw(f, body, app),
        Screen::Decision => decision::draw(f, body, app),
        Screen::Diff => diff::draw(f, body, app),
    }
    f.render_widget(
        Paragraph::new(Line::styled(format!(" {}", app.status), theme::muted())),
        status,
    );
    f.render_widget(
        Paragraph::new(Line::styled(
            format!(" {}  |  {KEYS}", screen_keys(app.screen)),
            theme::muted(),
        )),
        keys,
    );
}

/// The screen's own keys; returns true when the key was used.
pub fn key(app: &mut App, code: KeyCode) -> bool {
    match app.screen {
        Screen::Annex => annex::key(app, code),
        Screen::Evidence => evidence::key(app, code),
        Screen::Book => book::key(app, code),
        Screen::Gallery => gallery::key(app, code),
        Screen::Diff => diff::key(app, code),
        Screen::Ops | Screen::Decision => false,
    }
}

/// Up and down for a list screen of `len` items; true when used.
fn up_down(app: &mut App, code: KeyCode, len: usize) -> bool {
    match code {
        KeyCode::Up | KeyCode::Char('k') => app.move_cursor(-1, len),
        KeyCode::Down | KeyCode::Char('j') => app.move_cursor(1, len),
        _ => return false,
    }
    true
}

/// A bordered block in the c5t colours.
fn panel(title: &str) -> Block<'_> {
    Block::bordered()
        .title(title)
        .border_style(ratatui::style::Style::default().fg(theme::LINE))
        .style(theme::base())
}

fn split_side(area: Rect, side: u16) -> [Rect; 2] {
    Layout::horizontal([Constraint::Length(side), Constraint::Min(10)]).areas(area)
}

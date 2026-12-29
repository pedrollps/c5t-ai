//! The diff review screen: changed files on the left, the chosen file's hunks in colour. Blind.
//!
//! Read only: no author is shown, and approving a change stays the owner's merge OK.

use super::{panel, split_side, up_down};
use crate::app::App;
use crate::diffview::DiffView;
use crate::theme;
use crossterm::event::KeyCode;
use ratatui::Frame;
use ratatui::layout::Rect;
use ratatui::style::Style;
use ratatui::text::Line;
use ratatui::widgets::{List, ListItem, ListState, Paragraph};

/// The screen as plain text (for `c5t-ui diff --print`).
pub fn lines(view: &DiffView) -> Vec<String> {
    let mut out = vec![];
    for file in &view.files {
        out.push(file.label());
        out.extend(file.lines.iter().map(|l| format!("  {l}")));
    }
    if out.is_empty() {
        out.push("No diff: set [diff] file or command in ui.toml.".into());
    }
    out
}

fn line_style(line: &str) -> Style {
    let colour = match line.chars().next() {
        Some('+') => theme::GREEN,
        Some('-') => theme::RED,
        Some('@') => theme::PURPLE,
        _ => theme::FG,
    };
    Style::default().fg(colour).bg(theme::BG)
}

pub fn draw(f: &mut Frame, area: Rect, app: &App) {
    let files = &app.data.diff.files;
    let [side, main] = split_side(area, 44);
    let items: Vec<ListItem> = files.iter().map(|d| ListItem::new(d.label())).collect();
    let mut state = ListState::default().with_selected((!files.is_empty()).then_some(app.index()));
    f.render_stateful_widget(
        List::new(items)
            .highlight_style(theme::selected())
            .block(panel("Files")),
        side,
        &mut state,
    );
    let text: Vec<Line> = match files.get(app.index()) {
        Some(file) => file
            .lines
            .iter()
            .map(|l| Line::styled(l.clone(), line_style(l)))
            .collect(),
        None => vec![Line::styled(
            lines(&app.data.diff)[0].clone(),
            theme::muted(),
        )],
    };
    f.render_widget(
        Paragraph::new(text)
            .scroll((app.scroll, 0))
            .block(panel("Diff review (author hidden)")),
        main,
    );
}

pub fn key(app: &mut App, code: KeyCode) -> bool {
    up_down(app, code, app.data.diff.files.len())
}

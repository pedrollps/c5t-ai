//! The trace gallery: pictures, pages and Rerun recordings of a run; Enter opens one outside.

use super::{panel, up_down};
use crate::app::App;
use crate::gallery::label;
use crate::{theme, viewer};
use crossterm::event::KeyCode;
use ratatui::Frame;
use ratatui::layout::Rect;
use ratatui::widgets::{List, ListItem, ListState};

pub fn draw(f: &mut Frame, area: Rect, app: &App) {
    let mut items: Vec<ListItem> = app
        .data
        .entries
        .iter()
        .map(|e| ListItem::new(label(e)))
        .collect();
    if items.is_empty() {
        items.push(ListItem::new("No traces in the gallery folder yet.").style(theme::muted()));
    }
    let list = List::new(items)
        .highlight_style(theme::selected())
        .block(panel("Trace gallery"));
    let mut state =
        ListState::default().with_selected((!app.data.entries.is_empty()).then_some(app.index()));
    f.render_stateful_widget(list, area, &mut state);
}

pub fn key(app: &mut App, code: KeyCode) -> bool {
    if code == KeyCode::Enter {
        if let Some(entry) = app.data.entries.get(app.index()) {
            app.status = viewer::open(&entry.path, &app.config.viewer);
        }
        return true;
    }
    up_down(app, code, app.data.entries.len())
}

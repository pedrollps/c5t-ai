//! The Anexo A screen: one row per claim, coloured result, '!' where the annex and receipts disagree.

use super::{panel, up_down};
use crate::annex::{HEADERS, cells};
use crate::app::App;
use crate::theme;
use crossterm::event::KeyCode;
use ratatui::Frame;
use ratatui::layout::{Constraint, Layout, Rect};
use ratatui::text::Line;
use ratatui::widgets::{Cell, Paragraph, Row, Table, TableState};

pub fn note(app: &App) -> String {
    let rows = &app.data.rows;
    if rows.is_empty() {
        return "No rows: no receipts found yet. A line without a receipt is a HYPOTHESIS.".into();
    }
    let bad = rows.iter().filter(|r| !r.mismatch.is_empty()).count();
    let mut out = format!(
        "{} rows. '!' = the annex and the receipts disagree.",
        rows.len()
    );
    if bad > 0 {
        out.push_str(&format!(" {bad} row(s) disagree."));
    }
    out
}

pub fn draw(f: &mut Frame, area: Rect, app: &App) {
    let [top, table_area] =
        Layout::vertical([Constraint::Length(1), Constraint::Min(2)]).areas(area);
    f.render_widget(Paragraph::new(Line::styled(note(app), theme::muted())), top);
    let rows = app.data.rows.iter().map(|row| {
        let c = cells(row);
        Row::new(vec![
            Cell::from(c[0].clone()),
            Cell::from(c[1].clone()),
            Cell::from(c[2].clone()),
            Cell::from(c[3].clone()).style(theme::verdict(row.result)),
            Cell::from(c[4].clone()),
        ])
    });
    let widths = [
        Constraint::Length(24),
        Constraint::Min(20),
        Constraint::Length(22),
        Constraint::Length(14),
        Constraint::Length(13),
    ];
    let table = Table::new(rows, widths)
        .header(Row::new(HEADERS).style(theme::title()))
        .row_highlight_style(theme::selected())
        .block(panel("Anexo A"));
    let mut state = TableState::default().with_selected(Some(app.index()));
    f.render_stateful_widget(table, table_area, &mut state);
}

pub fn key(app: &mut App, code: KeyCode) -> bool {
    if code == KeyCode::Enter {
        if let Some(row) = app.data.rows.get(app.index()) {
            let claim = row.claim_id.clone();
            app.show_evidence(&claim);
        }
        return true;
    }
    up_down(app, code, app.data.rows.len())
}

//! The decision screen: question, phase, each option with its evidence, who is ready. Read only.
//!
//! The owner decides with `c5t-decisions decide`; the presence button waits on their D3 choice.

use super::panel;
use crate::app::App;
use crate::meeting::{option_cells, summary};
use crate::theme;
use ratatui::Frame;
use ratatui::layout::{Constraint, Layout, Rect};
use ratatui::text::Line;
use ratatui::widgets::{Cell, Paragraph, Row, Table, Wrap};

pub const HEADERS: [&str; 6] = [
    "Option",
    "Title",
    "Author",
    "Challenges answered",
    "Evidence",
    "State",
];
pub const DECIDE_HINT: &str =
    "Decide with: c5t-decisions --root <state> decide <meeting> ... (only the owner)";

pub fn draw(f: &mut Frame, area: Rect, app: &App) {
    let view = &app.data.meeting;
    let [top, table_area, hint] = Layout::vertical([
        Constraint::Length(4),
        Constraint::Min(3),
        Constraint::Length(1),
    ])
    .areas(area);
    let lines: Vec<Line> = summary(view).into_iter().map(Line::raw).collect();
    f.render_widget(
        Paragraph::new(lines)
            .wrap(Wrap { trim: false })
            .block(panel("Meeting")),
        top,
    );
    let rows = view.options.iter().map(|o| {
        let c = option_cells(o);
        let style = if o.withdrawn {
            theme::muted()
        } else {
            theme::base()
        };
        Row::new(vec![
            Cell::from(c[0].clone()),
            Cell::from(c[1].clone()),
            Cell::from(c[2].clone()),
            Cell::from(c[3].clone()),
            Cell::from(c[4].clone()).style(theme::verdict(o.evidence)),
            Cell::from(c[5].clone()),
        ])
        .style(style)
    });
    let widths = [
        Constraint::Length(8),
        Constraint::Min(20),
        Constraint::Length(10),
        Constraint::Length(20),
        Constraint::Length(14),
        Constraint::Length(10),
    ];
    f.render_widget(
        Table::new(rows, widths)
            .header(Row::new(HEADERS).style(theme::title()))
            .block(panel("Options")),
        table_area,
    );
    f.render_widget(
        Paragraph::new(Line::styled(DECIDE_HINT, theme::muted())),
        hint,
    );
}

/// The screen as plain text (for `c5t-ui decision --print`).
pub fn lines(app_view: &crate::meeting::MeetingView) -> Vec<String> {
    let mut out = summary(app_view);
    out.extend(app_view.options.iter().map(|o| option_cells(o).join("\t")));
    out
}

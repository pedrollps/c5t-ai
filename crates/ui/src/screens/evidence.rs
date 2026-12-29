//! The evidence cards: one card per receipt of a claim (or every receipt), `c` copies reproduce.

use super::{panel, up_down};
use crate::app::App;
use crate::evidence::card;
use crate::theme;
use crossterm::event::KeyCode;
use ratatui::Frame;
use ratatui::layout::Rect;
use ratatui::text::{Line, Span};
use ratatui::widgets::{Paragraph, Wrap};

fn shown(app: &App) -> Vec<crate::receipts::Receipt> {
    app.data.receipts_for(app.evidence_claim.as_deref())
}

/// The reproduce commands of the shown receipts, one per line.
pub fn reproduce_text(app: &App) -> String {
    shown(app)
        .iter()
        .map(|r| r.get("reproduce"))
        .filter(|s| !s.is_empty())
        .collect::<Vec<_>>()
        .join("\n")
}

pub fn draw(f: &mut Frame, area: Rect, app: &App) {
    let receipts = shown(app);
    let mut lines: Vec<Line> = vec![];
    if receipts.is_empty() {
        let what = app
            .evidence_claim
            .as_deref()
            .map_or("No receipts yet.".to_string(), |c| {
                format!("{c}: no receipt, so this line is a HYPOTHESIS.")
            });
        lines.push(Line::styled(what, theme::muted()));
    }
    for (i, r) in receipts.iter().enumerate() {
        let marker = if i == app.index() { "> " } else { "  " };
        lines.push(Line::styled(
            format!("{marker}{} / {}", r.claim_id, r.get("layer")),
            theme::title(),
        ));
        for (label, value) in card(r) {
            let style = if label == "Verdict" {
                theme::verdict(r.verdict)
            } else {
                theme::base()
            };
            lines.push(Line::from(vec![
                Span::styled(format!("  {label:<17} "), theme::muted()),
                Span::styled(value, style),
            ]));
        }
        lines.push(Line::raw(""));
    }
    let title = app
        .evidence_claim
        .as_deref()
        .map_or("Evidence: all receipts".to_string(), |c| {
            format!("Evidence: {c}")
        });
    let offset = app.scroll + card_offset(app.index());
    f.render_widget(
        Paragraph::new(lines)
            .wrap(Wrap { trim: false })
            .scroll((offset, 0))
            .block(panel(&title)),
        area,
    );
}

/// Each card is a title, 14 lines and a blank line.
fn card_offset(index: usize) -> u16 {
    u16::try_from(index * 16).unwrap_or(u16::MAX)
}

/// x once shows the command, x again runs it in a new Herdr pane (a receipt's text is never
/// run on one key press). Any other key forgets the pending command.
fn run_key(app: &mut App) {
    // One shell line, stopping at the first failing command.
    let text = reproduce_text(app).lines().collect::<Vec<_>>().join(" && ");
    if text.is_empty() {
        app.status = "No reproduce command in these receipts.".into();
        return;
    }
    if !app.in_herdr {
        app.status = "x runs it in a new pane only inside Herdr; press c to copy it.".into();
        return;
    }
    if app.pending_run.as_deref() != Some(text.as_str()) {
        app.status = format!("Press x again to run in a new Herdr pane: {text}");
        app.pending_run = Some(text);
        return;
    }
    app.pending_run = None;
    let binary = crate::herdr::binary(&app.config.herdr_bin);
    let cwd = std::env::current_dir()
        .map(|d| d.to_string_lossy().to_string())
        .unwrap_or_default();
    app.status = match crate::herdr::run_in_new_pane(&binary, &text, Some(&cwd)) {
        Ok(pane) => format!("Running in pane {pane} (below)."),
        Err(e) => format!("Could not run it: {e}"),
    };
}

pub fn key(app: &mut App, code: KeyCode) -> bool {
    if code == KeyCode::Char('x') {
        run_key(app);
        return true;
    }
    app.pending_run = None;
    if code == KeyCode::Char('c') {
        let text = reproduce_text(app);
        if text.is_empty() {
            app.status = "No reproduce command in these receipts.".into();
        } else {
            app.clipboard = Some(text);
            app.status = "Reproduce command copied. Paste it in a pane to run it.".into();
        }
        return true;
    }
    let len = shown(app).len();
    up_down(app, code, len)
}

//! The ops screen: open handoffs, brake per intent, dead ends, tokens per agent with a bar chart.
//!
//! Read only: lifting a brake stays `c5t-session reset --by owner`, never a key here.

use super::panel;
use crate::app::App;
use crate::ops::{Brake, DeadEnd, Handoff, Ops, TokenRow};
use crate::theme;
use ratatui::Frame;
use ratatui::layout::Rect;
use ratatui::style::{Color, Style};
use ratatui::text::{Line, Span};
use ratatui::widgets::{Paragraph, Wrap};

pub const BAR_WIDTH: usize = 40;

pub fn handoff_cells(h: &Handoff) -> Vec<String> {
    let since = h
        .created
        .chars()
        .take(16)
        .collect::<String>()
        .replace('T', " ");
    let what = if h.wish.is_empty() {
        h.text.clone()
    } else {
        h.wish.clone()
    };
    vec![
        h.kind.clone(),
        h.intent_id.clone(),
        h.from_agent.clone(),
        since,
        h.tries.to_string(),
        what,
    ]
}

pub fn brake_cells(b: &Brake, brake_at: i64) -> Vec<String> {
    let state = if b.brake_on { "ON" } else { "off" };
    let by = if b.reset_by.is_empty() {
        "-".to_string()
    } else {
        b.reset_by.clone()
    };
    vec![
        b.intent_id.clone(),
        state.into(),
        format!("{}/{brake_at}", b.fails_since_reset),
        b.tries.to_string(),
        b.last_at.clone(),
        by,
    ]
}

pub fn dead_cells(d: &DeadEnd) -> Vec<String> {
    let seal = if d.live {
        d.status.clone()
    } else {
        format!("{} (not live)", d.status)
    };
    vec![d.id.clone(), seal, d.source.clone(), d.text.clone()]
}

fn thousands(n: i64) -> String {
    let digits = n.abs().to_string();
    let mut out = String::new();
    for (i, c) in digits.chars().enumerate() {
        if i > 0 && (digits.len() - i) % 3 == 0 {
            out.push(',');
        }
        out.push(c);
    }
    if n < 0 { format!("-{out}") } else { out }
}

pub fn token_cells(t: &TokenRow) -> Vec<String> {
    let mut out = vec![
        t.group.clone(),
        t.calls.to_string(),
        t.calls_without_usage.to_string(),
    ];
    out.extend(t.tokens.iter().map(|n| thousands(*n)));
    out
}

/// One bar per group, longest = `width` blocks; "+?" marks calls that reported nothing.
pub fn token_bars(rows: &[TokenRow], width: usize) -> Vec<String> {
    let top = rows.iter().map(TokenRow::total).max().unwrap_or(0);
    let name_width = rows
        .iter()
        .map(|r| r.group.chars().count())
        .max()
        .unwrap_or(0);
    rows.iter()
        .map(|r| {
            let total = r.total();
            let blocks = if top > 0 {
                ((width as f64) * (total as f64) / (top as f64)).round() as usize
            } else {
                0
            };
            let tail = if r.calls_without_usage > 0 { " +?" } else { "" };
            format!(
                "{:<name_width$}  {:<width$}  {}{tail}",
                r.group,
                "█".repeat(blocks),
                thousands(total)
            )
        })
        .collect()
}

/// One line: what is on, and how complete the token totals are.
pub fn note(ops: &Ops) -> String {
    if ops.handoffs.is_empty()
        && ops.brakes.is_empty()
        && ops.dead_ends.is_empty()
        && ops.tokens.is_empty()
        && ops.errors.is_empty()
    {
        return "Nothing to show: set the [ops] sources in ui.toml.".into();
    }
    let on = ops.brakes.iter().filter(|b| b.brake_on).count();
    let missing: i64 = ops.tokens.iter().map(|t| t.calls_without_usage).sum();
    let mut parts = vec![
        format!("{} open handoff(s)", ops.handoffs.len()),
        format!("{on} brake(s) on"),
        format!("{} dead end(s)", ops.dead_ends.len()),
    ];
    if missing > 0 {
        parts.push(format!(
            "{missing} call(s) reported no tokens, so totals are a floor"
        ));
    }
    parts.join("; ") + "."
}

/// The screen as plain text (for `c5t-ui ops --print`).
pub fn lines(ops: &Ops) -> Vec<String> {
    let mut out = vec![];
    if !ops.agents.is_empty() {
        out.push("Agents".to_string());
        out.extend(
            ops.agents
                .iter()
                .map(|a| crate::agents::cells(a).join("\t")),
        );
    }
    out.push("Handoffs".to_string());
    out.extend(ops.handoffs.iter().map(|h| handoff_cells(h).join("\t")));
    out.push("Brake".into());
    out.extend(
        ops.brakes
            .iter()
            .map(|b| brake_cells(b, ops.brake_at).join("\t")),
    );
    out.push("Dead ends".into());
    out.extend(ops.dead_ends.iter().map(|d| dead_cells(d).join("\t")));
    out.push(format!(
        "Tokens by {}",
        if ops.tokens_by.is_empty() {
            "?"
        } else {
            &ops.tokens_by
        }
    ));
    out.extend(ops.tokens.iter().map(|t| token_cells(t).join("\t")));
    out.extend(token_bars(&ops.tokens, BAR_WIDTH));
    out
}

/// Below this many columns the screen uses its narrow form: short lead cell, no wrapping.
pub const NARROW: u16 = 100;

/// `text` cut to `width` characters, with "…" when something was cut.
pub fn fit(text: &str, width: usize) -> String {
    if text.chars().count() <= width {
        return text.to_string();
    }
    let keep: String = text.chars().take(width.saturating_sub(1)).collect();
    format!("{keep}…")
}

fn section<'a>(title: &str, rows: Vec<(Vec<String>, Style)>, width: Option<u16>) -> Vec<Line<'a>> {
    let mut out = vec![Line::styled(title.to_string(), theme::title())];
    if rows.is_empty() {
        out.push(Line::styled("  (none)", theme::muted()));
    }
    for (cells, style) in rows {
        out.push(row_line(&cells, style, width));
    }
    out.push(Line::raw(""));
    out
}

/// Wide: the lead cell in 16 columns, then every cell with " | ". Narrow: the lead cell in 5
/// columns, then the cells with single spaces, cut to the pane so nothing wraps.
fn row_line<'a>(cells: &[String], style: Style, width: Option<u16>) -> Line<'a> {
    let Some(w) = width else {
        return Line::from(vec![
            Span::styled(format!("  {:<16}", cells[0]), style),
            Span::styled(format!(" {}", cells[1..].join("  |  ")), theme::base()),
        ]);
    };
    let lead = fit(&cells[0], 5);
    let rest = fit(&cells[1..].join(" "), usize::from(w).saturating_sub(12));
    Line::from(vec![
        Span::styled(format!("  {lead:<5}"), style),
        Span::styled(format!(" {rest}"), theme::base()),
    ])
}

fn colour(c: Color) -> Style {
    Style::default().fg(c).bg(theme::BG)
}

fn pick(on: bool, yes: Color, no: Color) -> Style {
    colour(if on { yes } else { no })
}

fn handoff_rows(ops: &Ops) -> Vec<(Vec<String>, Style)> {
    let trip = |h: &Handoff| h.kind == "BREAKER_TRIP";
    ops.handoffs
        .iter()
        .map(|h| (handoff_cells(h), pick(trip(h), theme::RED, theme::AMBER)))
        .collect()
}

/// State or seal first, so the colour sits on ON / off or on the seal.
fn brake_rows(ops: &Ops) -> Vec<(Vec<String>, Style)> {
    ops.brakes
        .iter()
        .map(|b| {
            let mut c = brake_cells(b, ops.brake_at);
            c.swap(0, 1);
            (c, pick(b.brake_on, theme::RED, theme::GREEN))
        })
        .collect()
}

fn dead_rows(ops: &Ops) -> Vec<(Vec<String>, Style)> {
    ops.dead_ends
        .iter()
        .map(|d| {
            let mut c = dead_cells(d);
            c.swap(0, 1);
            let style = if d.status == "verified" {
                colour(theme::RED)
            } else {
                pick(d.live, theme::AMBER, theme::MUTED)
            };
            (c, style)
        })
        .collect()
}

fn agent_rows(ops: &Ops) -> Vec<(Vec<String>, Style)> {
    use crate::agents::{cells, tone};
    ops.agents
        .iter()
        .map(|a| {
            let style = match tone(&a.status) {
                "working" => colour(theme::GREEN),
                "attention" => colour(theme::AMBER),
                "error" => colour(theme::RED),
                _ => theme::muted(),
            };
            (cells(a), style)
        })
        .collect()
}

fn token_rows(ops: &Ops) -> Vec<(Vec<String>, Style)> {
    ops.tokens
        .iter()
        .map(|t| {
            (
                token_cells(t),
                pick(t.calls_without_usage > 0, theme::AMBER, theme::FG),
            )
        })
        .collect()
}

/// Every line of the ops screen, in order; `width` set = the narrow form for that width.
pub fn body(ops: &Ops, width: Option<u16>) -> Vec<Line<'static>> {
    let by = if ops.tokens_by.is_empty() {
        "?"
    } else {
        &ops.tokens_by
    };
    let brake_title = if width.is_some() {
        "Brake (lift: c5t-session reset --by owner)"
    } else {
        "Brake (only the owner lifts it: c5t-session reset --by owner)"
    };
    let mut text = vec![];
    if !ops.agents.is_empty() {
        text.extend(section("Agents (Herdr)", agent_rows(ops), width));
    }
    text.extend(section("Open handoffs", handoff_rows(ops), width));
    text.extend(section(brake_title, brake_rows(ops), width));
    text.extend(section("Dead ends", dead_rows(ops), width));
    text.extend(section(&format!("Tokens by {by}"), token_rows(ops), width));
    let bar_width = width.map_or(BAR_WIDTH, |w| {
        usize::from(w).saturating_sub(40).clamp(5, BAR_WIDTH)
    });
    let bars = token_bars(&ops.tokens, bar_width);
    text.extend(
        bars.into_iter()
            .map(|b| Line::styled(format!("  {b}"), colour(theme::GREEN))),
    );
    text.push(Line::raw(""));
    text.push(Line::styled(note(ops), theme::muted()));
    text
}

pub fn draw(f: &mut Frame, area: Rect, app: &App) {
    let narrow = (area.width < NARROW).then(|| area.width.saturating_sub(2));
    let mut para = Paragraph::new(body(&app.data.ops, narrow))
        .scroll((app.scroll, 0))
        .block(panel("Ops"));
    if narrow.is_none() {
        para = para.wrap(Wrap { trim: false });
    }
    f.render_widget(para, area);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bars_scale_to_the_largest() {
        let rows = vec![
            TokenRow {
                group: "big".into(),
                calls: 2,
                calls_without_usage: 0,
                tokens: [900, 0, 100, 0],
            },
            TokenRow {
                group: "half".into(),
                calls: 1,
                calls_without_usage: 1,
                tokens: [500, 0, 0, 0],
            },
        ];
        let bars = token_bars(&rows, 10);
        assert_eq!(bars[0].matches('█').count(), 10);
        assert!(bars[0].ends_with("1,000"));
        assert_eq!(bars[1].matches('█').count(), 5);
        assert!(bars[1].ends_with("500 +?"));
        assert!(token_bars(&[], 10).is_empty());
        assert_eq!(thousands(1_234_567), "1,234,567");
    }

    #[test]
    fn fit_cuts_with_an_ellipsis() {
        assert_eq!(fit("abcdef", 10), "abcdef");
        assert_eq!(fit("abcdef", 4), "abc…");
        assert_eq!(fit("", 0), "");
    }
}

//! The book screen: items to compare; `m` Matches, `n` Does not match, `v` opens the side-by-side page.
//!
//! The owner's eye on the comparison is the proof; the screen only records their answer.

use super::{panel, split_side, up_down};
use crate::app::App;
use crate::book::{self, Choice, item_label};
use crate::{clock, theme, viewer};
use crossterm::event::KeyCode;
use ratatui::Frame;
use ratatui::layout::Rect;
use ratatui::text::Line;
use ratatui::widgets::{List, ListItem, ListState, Paragraph, Wrap};

pub fn draw(f: &mut Frame, area: Rect, app: &App) {
    let [side, main] = split_side(area, 40);
    let items: Vec<ListItem> = app
        .data
        .items
        .iter()
        .map(|i| ListItem::new(item_label(i, &app.data.answers)))
        .collect();
    let list = List::new(items)
        .highlight_style(theme::selected())
        .block(panel("Items"));
    let mut state = ListState::default().with_selected(Some(app.index()));
    f.render_stateful_widget(list, side, &mut state);
    let text: Vec<Line> = match app.data.items.get(app.index()) {
        None => vec![Line::styled(
            "Nothing to check: no book-check file.",
            theme::muted(),
        )],
        Some(item) => vec![
            Line::raw(format!(
                "Source: {}  {}  page {}",
                item.source, item.label, item.page
            )),
            Line::raw(format!("Claim: {}", item.claim_id)),
            Line::raw(format!(
                "Equation c5t uses (LaTeX): {}",
                item.equation_latex
            )),
            Line::raw(format!(
                "Crop: {}",
                item.crop
                    .file_name()
                    .map(|n| n.to_string_lossy().to_string())
                    .unwrap_or_default()
            )),
            Line::raw(""),
            Line::styled(
                "Pictures open outside the terminal: press v for the side-by-side page.",
                theme::muted(),
            ),
        ],
    };
    f.render_widget(
        Paragraph::new(text)
            .wrap(Wrap { trim: false })
            .block(panel("Book check")),
        main,
    );
}

fn answer(app: &mut App, choice: Choice) {
    let (Some(item), Some(decisions)) = (
        app.data.items.get(app.index()).cloned(),
        app.config.decisions.clone(),
    ) else {
        app.status = "No item, or no [data] decisions file in ui.toml.".into();
        return;
    };
    match book::record(&item, choice, &decisions, &clock::now_iso()) {
        Ok(_) => {
            app.data
                .answers
                .insert(item.item_id.clone(), choice.word().into());
            let word = if choice == Choice::Matches {
                "Matches"
            } else {
                "Does not match"
            };
            app.status = format!("{}: {word} saved.", item.item_id);
        }
        Err(e) => app.status = e,
    }
}

fn view(app: &mut App) {
    let Some(item) = app.data.items.get(app.index()).cloned() else {
        return;
    };
    let out = app
        .config
        .decisions
        .as_ref()
        .and_then(|d| d.parent().map(|p| p.join("compare")))
        .unwrap_or_else(|| std::path::PathBuf::from("compare"));
    app.status = match book::compare_page(&item, &out) {
        Ok(page) => viewer::open(&page, &app.config.viewer),
        Err(e) => e,
    };
}

pub fn key(app: &mut App, code: KeyCode) -> bool {
    match code {
        KeyCode::Char('m') => answer(app, Choice::Matches),
        KeyCode::Char('n') => answer(app, Choice::DoesNotMatch),
        KeyCode::Char('v') => view(app),
        _ => return up_down(app, code, app.data.items.len()),
    }
    true
}

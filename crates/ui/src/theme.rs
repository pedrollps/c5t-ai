//! The c5t look in the terminal: bone white on near-black, one colour per verdict.

use crate::verdict::Verdict;
use ratatui::style::{Color, Modifier, Style};

pub const BG: Color = Color::Rgb(0x0e, 0x0e, 0x0c);
pub const FG: Color = Color::Rgb(0xec, 0xe6, 0xd6);
pub const MUTED: Color = Color::Rgb(0xa5, 0x9f, 0x8f);
pub const LINE: Color = Color::Rgb(0x3a, 0x38, 0x2f);
pub const GREEN: Color = Color::Rgb(0x9f, 0xc7, 0x9a);
pub const RED: Color = Color::Rgb(0xe0, 0x8a, 0x7a);
pub const AMBER: Color = Color::Rgb(0xe3, 0xc2, 0x7a);
pub const PURPLE: Color = Color::Rgb(0xb4, 0xa8, 0xd8);

pub fn base() -> Style {
    Style::default().fg(FG).bg(BG)
}

pub fn muted() -> Style {
    Style::default().fg(MUTED).bg(BG)
}

pub fn title() -> Style {
    base().add_modifier(Modifier::BOLD)
}

pub fn selected() -> Style {
    Style::default().fg(BG).bg(FG)
}

pub fn verdict(v: Verdict) -> Style {
    let colour = match v {
        Verdict::Pass => GREEN,
        Verdict::Fail => RED,
        Verdict::Indeterminate => AMBER,
        Verdict::Skipped => MUTED,
        Verdict::Hypothesis => PURPLE,
    };
    let style = Style::default().fg(colour).bg(BG);
    if v == Verdict::Fail {
        style.add_modifier(Modifier::BOLD)
    } else {
        style
    }
}

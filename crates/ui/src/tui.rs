//! Runs a screen in the terminal: raw mode, draw, read keys, send copies to the clipboard.

use crate::app::App;
use crate::screens;
use crossterm::clipboard::CopyToClipboard;
use crossterm::event::{self, Event, KeyEventKind};
use crossterm::execute;
use std::io;
use std::time::Duration;

pub fn run(mut app: App) -> io::Result<()> {
    let mut terminal = ratatui::init();
    let result = (|| -> io::Result<()> {
        while !app.quit {
            terminal.draw(|f| screens::draw(f, &app))?;
            if !event::poll(Duration::from_millis(250))? {
                continue;
            }
            if let Event::Key(key) = event::read()? {
                if key.kind == KeyEventKind::Press {
                    app.key(key.code);
                }
            }
            if let Some(text) = app.clipboard.take() {
                // OSC 52: the terminal (and Herdr) puts the text on the system clipboard.
                execute!(io::stdout(), CopyToClipboard::to_clipboard_from(text))?;
            }
        }
        Ok(())
    })();
    ratatui::restore();
    result
}

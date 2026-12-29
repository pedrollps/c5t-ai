//! Test helpers: a sealed copy of the SYNTHETIC fx_rc fixture, and a headless screen.

#![allow(dead_code)]

use c5t_ui::app::{App, Screen};
use c5t_ui::config::{self, Config};
use c5t_ui::hashing::sha256_file;
use ratatui::Terminal;
use ratatui::backend::TestBackend;
use std::path::{Path, PathBuf};

pub fn fixture() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("fixtures/fx_rc")
}

fn copy_dir(from: &Path, to: &Path) {
    std::fs::create_dir_all(to).unwrap();
    for entry in std::fs::read_dir(from).unwrap().flatten() {
        let target = to.join(entry.file_name());
        if entry.path().is_dir() {
            copy_dir(&entry.path(), &target);
        } else {
            std::fs::copy(entry.path(), target).unwrap();
        }
    }
}

/// A writable copy with each crop's sha256 sealed into book-check.json, as the paper tool does.
pub fn fx(tmp: &tempfile::TempDir) -> PathBuf {
    let root = tmp.path().join("fx_rc");
    copy_dir(&fixture(), &root);
    let book = root.join("book/book-check.json");
    let mut payload: serde_json::Value =
        serde_json::from_str(&std::fs::read_to_string(&book).unwrap()).unwrap();
    for item in payload["items"].as_array_mut().unwrap() {
        let crop = book.parent().unwrap().join(item["crop"].as_str().unwrap());
        item["crop_sha256"] = sha256_file(&crop).unwrap().into();
    }
    std::fs::write(&book, serde_json::to_string_pretty(&payload).unwrap()).unwrap();
    root
}

/// The fixture's config with a viewer that only leaves `<file>.opened` next to the file.
pub fn cfg(root: &Path) -> Config {
    let mut c = config::load(&root.join("ui.toml")).unwrap();
    #[cfg(windows)]
    {
        let fake = root.join("fake-viewer.cmd");
        std::fs::write(&fake, "@type nul > \"%~1.opened\"\r\n").unwrap();
        c.viewer = vec![fake.to_string_lossy().into_owned()];
    }
    #[cfg(not(windows))]
    {
        c.viewer = vec!["sh".into(), "-c".into(), "touch \"$0.opened\"".into()];
    }
    c
}

/// Everything the screen shows, as one string.
pub fn render(app: &App) -> String {
    let mut term = Terminal::new(TestBackend::new(160, 50)).unwrap();
    term.draw(|f| c5t_ui::screens::draw(f, app)).unwrap();
    let buf = term.backend().buffer().clone();
    let width = buf.area.width as usize;
    buf.content
        .chunks(width)
        .map(|row| row.iter().map(|c| c.symbol()).collect::<String>())
        .collect::<Vec<_>>()
        .join("\n")
}

pub fn app(root: &Path, screen: Screen) -> App {
    App::new(cfg(root), screen)
}

pub fn wait_for(path: &Path) -> bool {
    (0..200).any(|_| {
        std::thread::sleep(std::time::Duration::from_millis(25));
        path.exists()
    })
}

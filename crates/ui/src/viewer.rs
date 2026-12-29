//! Opens a picture, page or recording in an outside viewer without waiting for it.

use std::path::Path;
use std::process::{Command, Stdio};

/// The argv that opens `path`: ui.toml's viewer, Rerun for .rrd, else the system's own opener.
pub fn command_for(path: &Path, viewer: &[String], os: &str) -> Vec<String> {
    let file = path.display().to_string();
    if !viewer.is_empty() {
        return viewer.iter().cloned().chain([file]).collect();
    }
    if path
        .extension()
        .and_then(|e| e.to_str())
        .is_some_and(|e| e.eq_ignore_ascii_case("rrd"))
    {
        return vec!["rerun".into(), file];
    }
    match os {
        // explorer.exe opens a file in its default app with no shell in between.
        "windows" => vec!["explorer".into(), file],
        "macos" => vec!["open".into(), file],
        _ => vec!["xdg-open".into(), file],
    }
}

/// Open `path`; returns a short line for the status bar.
pub fn open(path: &Path, viewer: &[String]) -> String {
    if !path.exists() {
        return format!("not found: {}", path.display());
    }
    let argv = command_for(path, viewer, std::env::consts::OS);
    let name = path
        .file_name()
        .map(|n| n.to_string_lossy().to_string())
        .unwrap_or_default();
    match Command::new(&argv[0])
        .args(&argv[1..])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
    {
        Ok(_) => format!("opened {name} in the outside viewer"),
        Err(e) => format!("could not open {name}: {e}"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn openers() {
        let p = Path::new("/x/a.png");
        assert_eq!(command_for(p, &[], "linux"), ["xdg-open", "/x/a.png"]);
        assert_eq!(command_for(p, &[], "macos")[0], "open");
        assert_eq!(command_for(p, &[], "windows")[0], "explorer");
        assert_eq!(command_for(Path::new("t.rrd"), &[], "linux")[0], "rerun");
        assert_eq!(command_for(p, &["iv".into()], "linux"), ["iv", "/x/a.png"]);
        assert!(open(Path::new("/no/such.png"), &[]).starts_with("not found"));
    }
}

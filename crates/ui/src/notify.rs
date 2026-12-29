//! Tells Herdr when a new FAIL shows up, through Herdr's own `notification show` command.

use crate::receipts::Receipt;
use crate::verdict::Verdict;
use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

pub const STATE_NAME: &str = "c5t-ui-fails.json";

/// ui.toml's bin, else HERDR_BIN_PATH (set for plugins), else plain `herdr`.
pub fn herdr_bin(configured: &str) -> String {
    if !configured.is_empty() {
        return configured.to_string();
    }
    std::env::var("HERDR_BIN_PATH")
        .ok()
        .filter(|v| !v.is_empty())
        .unwrap_or_else(|| "herdr".into())
}

/// ui.toml's state file, else a file in Herdr's plugin state folder.
pub fn state_path(configured: Option<&Path>) -> Result<PathBuf, String> {
    if let Some(p) = configured {
        return Ok(p.to_path_buf());
    }
    match std::env::var("HERDR_PLUGIN_STATE_DIR") {
        Ok(dir) if !dir.is_empty() => Ok(PathBuf::from(dir).join(STATE_NAME)),
        _ => Err("set [herdr] state in ui.toml, or run this as a Herdr plugin action".into()),
    }
}

pub fn failing(receipts: &[Receipt]) -> BTreeSet<String> {
    receipts
        .iter()
        .filter(|r| r.verdict == Verdict::Fail)
        .map(|r| r.claim_id.clone())
        .collect()
}

/// Title and body of the notification.
pub fn message(new: &[String]) -> (String, String) {
    let title = if new.len() == 1 {
        "c5t: 1 new FAIL".to_string()
    } else {
        format!("c5t: {} new FAILs", new.len())
    };
    let mut body = new.iter().take(5).cloned().collect::<Vec<_>>().join(", ");
    if new.len() > 5 {
        body.push_str(" and more");
    }
    (title, body)
}

/// Announce FAILs not seen before, save the current set, return the new claim ids.
pub fn check(receipts: &[Receipt], state: &Path, binary: &str) -> Result<Vec<String>, String> {
    let seen: BTreeSet<String> = std::fs::read_to_string(state)
        .ok()
        .and_then(|t| serde_json::from_str(&t).ok())
        .unwrap_or_default();
    let now = failing(receipts);
    let new: Vec<String> = now.difference(&seen).cloned().collect();
    if !new.is_empty() {
        let (title, body) = message(&new);
        let _ = Command::new(binary)
            .args(["notification", "show", &title, "--body", &body])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }
    if let Some(parent) = state.parent() {
        std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    std::fs::write(state, serde_json::to_string(&now).unwrap_or_default())
        .map_err(|e| e.to_string())?;
    Ok(new)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn message_words() {
        assert_eq!(message(&["A".into()]).0, "c5t: 1 new FAIL");
        let many: Vec<String> = (0..7).map(|i| format!("C{i}")).collect();
        let (title, body) = message(&many);
        assert_eq!(title, "c5t: 7 new FAILs");
        assert!(body.ends_with("C4 and more"));
        assert_eq!(herdr_bin("/opt/herdr"), "/opt/herdr");
    }
}

//! Opens the c5t layout in Herdr: Anexo A as a tab, evidence beside it, ops and decision under them.
//!
//! Runs `herdr plugin pane open` for each pane through `HERDR_BIN_PATH` (set for plugin actions),
//! reading each new pane's id from Herdr's JSON reply to place the next one.

use crate::notify::herdr_bin;
use serde_json::Value;
use std::process::Command;

pub const PLUGIN_ID: &str = "c5t.ui";

/// One pane to open: entrypoint, placement, and which earlier pane it splits (index, direction).
#[derive(Debug, Clone, PartialEq)]
pub struct Step {
    pub entrypoint: &'static str,
    pub placement: &'static str,
    pub split: Option<(usize, &'static str)>,
}

/// Anexo A | Evidence, then Ops under Anexo A and Decision under Evidence.
/// Book check, gallery and diff open on demand (their own keys or Herdr's plugin pane menu).
pub const LAYOUT: [Step; 4] = [
    Step {
        entrypoint: "annex",
        placement: "tab",
        split: None,
    },
    Step {
        entrypoint: "evidence",
        placement: "split",
        split: Some((0, "right")),
    },
    Step {
        entrypoint: "ops",
        placement: "split",
        split: Some((0, "down")),
    },
    Step {
        entrypoint: "decision",
        placement: "split",
        split: Some((1, "down")),
    },
];

/// The argv for one step, given the pane ids opened so far.
pub fn argv(plugin: &str, step: &Step, panes: &[String]) -> Result<Vec<String>, String> {
    let mut out: Vec<String> = [
        "plugin",
        "pane",
        "open",
        "--plugin",
        plugin,
        "--entrypoint",
        step.entrypoint,
        "--placement",
        step.placement,
    ]
    .iter()
    .map(|s| (*s).to_string())
    .collect();
    if let Some((index, direction)) = step.split {
        let target = panes
            .get(index)
            .ok_or_else(|| format!("no pane to split for {}", step.entrypoint))?;
        out.extend([
            "--target-pane".into(),
            target.clone(),
            "--direction".into(),
            direction.into(),
        ]);
    }
    out.push("--no-focus".into());
    Ok(out)
}

/// The new pane's id from Herdr's reply (`result.plugin_pane.pane.pane_id`), searched by key.
pub fn pane_id(reply: &str) -> Option<String> {
    let value: Value = serde_json::from_str(reply.trim()).ok()?;
    find(&value)
}

fn find(value: &Value) -> Option<String> {
    match value {
        Value::Object(map) => map
            .get("pane_id")
            .and_then(Value::as_str)
            .map(str::to_string)
            .or_else(|| map.values().find_map(find)),
        Value::Array(items) => items.iter().find_map(find),
        _ => None,
    }
}

/// Open every pane of the layout; returns the pane ids in layout order.
pub fn open_layout(binary: &str, plugin: &str) -> Result<Vec<String>, String> {
    let mut panes = vec![];
    for step in &LAYOUT {
        let args = argv(plugin, step, &panes)?;
        let done = Command::new(binary)
            .args(&args)
            .output()
            .map_err(|e| format!("could not run {binary}: {e}"))?;
        let reply = String::from_utf8_lossy(&done.stdout);
        if !done.status.success() {
            let err = String::from_utf8_lossy(&done.stderr);
            return Err(format!(
                "{} pane: {}",
                step.entrypoint,
                err.lines().last().unwrap_or(reply.trim())
            ));
        }
        panes.push(
            pane_id(&reply)
                .ok_or_else(|| format!("{} pane: no pane id in Herdr's reply", step.entrypoint))?,
        );
    }
    Ok(panes)
}

/// The commands the layout would run, one per line (for `c5t-ui layout --dry-run`).
pub fn dry_run(binary: &str, plugin: &str) -> Vec<String> {
    let fake: Vec<String> = (0..LAYOUT.len()).map(|i| format!("<pane {i}>")).collect();
    LAYOUT
        .iter()
        .filter_map(|s| argv(plugin, s, &fake).ok())
        .map(|a| format!("{binary} {}", a.join(" ")))
        .collect()
}

/// True inside a pane Herdr started (Herdr sets these for its panes and plugin panes).
pub fn inside() -> bool {
    ["HERDR_PLUGIN_ENTRYPOINT_ID", "HERDR_PANE_ID"]
        .iter()
        .any(|k| std::env::var(k).is_ok_and(|v| !v.is_empty()))
}

/// The two Herdr calls that run `command` in a new pane under the current one: split (no
/// focus, so the screen keeps the keyboard), then `pane run`, which types the line into the
/// new pane's shell. Real Herdr 0.9.5 does exactly this (checked in the cloud).
pub fn split_argv(cwd: Option<&str>) -> Vec<String> {
    let mut out: Vec<String> = [
        "pane",
        "split",
        "--current",
        "--direction",
        "down",
        "--no-focus",
    ]
    .map(String::from)
    .to_vec();
    if let Some(dir) = cwd.filter(|d| !d.is_empty()) {
        out.extend(["--cwd".to_string(), dir.to_string()]);
    }
    out
}

/// Split, then run `command` in the new pane; returns the new pane's id.
pub fn run_in_new_pane(binary: &str, command: &str, cwd: Option<&str>) -> Result<String, String> {
    let call = |args: &[String]| {
        Command::new(binary)
            .args(args)
            .output()
            .map_err(|e| format!("could not run {binary}: {e}"))
    };
    let done = call(&split_argv(cwd))?;
    let reply = String::from_utf8_lossy(&done.stdout);
    if !done.status.success() {
        return Err(format!(
            "herdr pane split: {}",
            String::from_utf8_lossy(&done.stderr).trim()
        ));
    }
    let pane = pane_id(&reply).ok_or("herdr pane split: no pane id in Herdr's reply")?;
    let run = vec![
        "pane".to_string(),
        "run".to_string(),
        pane.clone(),
        command.to_string(),
    ];
    let done = call(&run)?;
    if !done.status.success() {
        return Err(format!(
            "herdr pane run: {}",
            String::from_utf8_lossy(&done.stderr).trim()
        ));
    }
    Ok(pane)
}

pub fn plugin_id() -> String {
    std::env::var("HERDR_PLUGIN_ID")
        .ok()
        .filter(|v| !v.is_empty())
        .unwrap_or_else(|| PLUGIN_ID.into())
}

pub fn binary(configured: &str) -> String {
    herdr_bin(configured)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn argv_and_reply() {
        let first = argv("c5t.ui", &LAYOUT[0], &[]).unwrap();
        assert_eq!(
            first.join(" "),
            "plugin pane open --plugin c5t.ui --entrypoint annex --placement tab --no-focus"
        );
        let second = argv("c5t.ui", &LAYOUT[1], &["p1".into()]).unwrap();
        assert!(
            second
                .join(" ")
                .contains("--target-pane p1 --direction right")
        );
        assert!(argv("c5t.ui", &LAYOUT[3], &["p1".into()]).is_err());
        let reply = r#"{"id":"1","result":{"type":"plugin_pane_opened","plugin_pane":{"plugin_id":"c5t.ui","entrypoint":"annex","pane":{"pane_id":"w1:t2:p3"}}}}"#;
        assert_eq!(pane_id(reply).as_deref(), Some("w1:t2:p3"));
        assert_eq!(pane_id("not json"), None);
        assert_eq!(dry_run("herdr", "c5t.ui").len(), 4);
    }
}

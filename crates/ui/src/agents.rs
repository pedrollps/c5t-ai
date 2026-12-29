//! The agents Herdr is running and what each is doing (working, blocked, done...), from `herdr pane list`.

use serde_json::Value;
use std::process::Command;

#[derive(Debug, Clone, PartialEq, serde::Serialize)]
pub struct AgentRow {
    pub pane: String,
    pub status: String,
    pub cwd: String,
    pub focused: bool,
}

/// Rows from Herdr's `pane list` reply (`result.panes[]`); panes with no agent show "unknown".
pub fn parse(reply: &str) -> Result<Vec<AgentRow>, String> {
    let value: Value = serde_json::from_str(reply.trim()).map_err(|e| format!("not JSON: {e}"))?;
    let panes = value["result"]["panes"]
        .as_array()
        .ok_or("no result.panes in Herdr's reply")?;
    Ok(panes
        .iter()
        .map(|p| AgentRow {
            pane: p["pane_id"].as_str().unwrap_or("?").to_string(),
            status: p["agent_status"].as_str().unwrap_or("unknown").to_string(),
            cwd: p["cwd"].as_str().unwrap_or("").to_string(),
            focused: p["focused"].as_bool().unwrap_or(false),
        })
        .collect())
}

/// Ask the running Herdr for its panes.
pub fn load(binary: &str) -> Result<Vec<AgentRow>, String> {
    let done = Command::new(binary)
        .args(["pane", "list"])
        .output()
        .map_err(|e| format!("could not run {binary}: {e}"))?;
    if !done.status.success() {
        let err = String::from_utf8_lossy(&done.stderr);
        return Err(format!("herdr pane list: {}", err.trim()));
    }
    parse(&String::from_utf8_lossy(&done.stdout))
}

/// How a status reads on the screen: "attention" for anything that waits on a person.
pub fn tone(status: &str) -> &'static str {
    match status {
        "working" | "running" | "busy" => "working",
        "blocked" | "waiting" | "needs_input" | "permission" => "attention",
        "error" | "failed" | "crashed" => "error",
        _ => "quiet",
    }
}

pub fn cells(a: &AgentRow) -> Vec<String> {
    let mark = if a.focused { "*" } else { "" };
    vec![a.status.clone(), format!("{}{mark}", a.pane), a.cwd.clone()]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_herdr_reply_and_tones() {
        let reply = r#"{"id":"cli:pane:list","result":{"panes":[
            {"pane_id":"w1:p1","agent_status":"working","cwd":"/r","focused":true},
            {"pane_id":"w1:p2","cwd":"/h"}],"type":"pane_list"}}"#;
        let rows = parse(reply).unwrap();
        assert_eq!(rows[0].status, "working");
        assert_eq!(cells(&rows[0]), ["working", "w1:p1*", "/r"]);
        assert_eq!(rows[1].status, "unknown");
        assert!(parse("{}").unwrap_err().contains("result.panes"));
        assert!(parse("x").unwrap_err().contains("not JSON"));
        assert_eq!(tone("needs_input"), "attention");
        assert_eq!(tone("crashed"), "error");
        assert_eq!(tone("idle"), "quiet");
    }
}

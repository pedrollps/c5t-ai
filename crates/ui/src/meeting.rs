//! Loads one decision meeting's status (what `c5t-decisions status` prints) for the decision screen.
//!
//! Read only: deciding stays `c5t-decisions decide`; the presence button waits on the owner's D3.

use crate::config::Config;
use crate::ops::{list, n, s};
use crate::source::read_json;
use crate::verdict::{Verdict, parse, worst};
use serde_json::Value;

#[derive(Debug, Clone, PartialEq)]
pub struct OptionRow {
    pub id: String,
    pub title: String,
    pub author: String,
    pub challenges: i64,
    pub answered: i64,
    pub withdrawn: bool,
    pub evidence: Verdict, // worst verdict of the receipts it cites; HYPOTHESIS if none
}

#[derive(Debug, Clone, PartialEq, Default)]
pub struct MeetingView {
    pub meeting: String,
    pub question: String,
    pub phase: String,
    pub round: i64,
    pub max_rounds: i64,
    pub options: Vec<OptionRow>,
    pub ready: Vec<String>,
    pub waiting_for: Vec<String>,
    pub open_challenges: usize,
    pub errors: Vec<String>,
}

fn names(v: &Value, key: &str) -> Vec<String> {
    v.get(key)
        .and_then(Value::as_array)
        .map(|a| {
            a.iter()
                .filter_map(Value::as_str)
                .map(str::to_string)
                .collect()
        })
        .unwrap_or_default()
}

fn option(row: &Value) -> OptionRow {
    let verdicts: Vec<Verdict> = row
        .get("verdicts")
        .and_then(Value::as_object)
        .map(|m| m.values().map(|v| parse(v.as_str())).collect())
        .unwrap_or_default();
    OptionRow {
        id: s(row, "id"),
        title: s(row, "title"),
        author: s(row, "author"),
        challenges: n(row, "challenges"),
        answered: n(row, "answered"),
        withdrawn: row.get("withdrawn") == Some(&Value::Bool(true)),
        evidence: if verdicts.is_empty() {
            Verdict::Hypothesis
        } else {
            worst(verdicts)
        },
    }
}

pub fn from_status(payload: &Value) -> Result<MeetingView, String> {
    let options = list(payload, "options")
        .map_err(|_| "not a meeting status (no options list)".to_string())?;
    Ok(MeetingView {
        meeting: s(payload, "meeting"),
        question: s(payload, "question"),
        phase: s(payload, "phase"),
        round: n(payload, "round"),
        max_rounds: payload
            .get("max_rounds")
            .and_then(Value::as_i64)
            .unwrap_or(3),
        options: options
            .iter()
            .filter(|r| r.is_object())
            .map(option)
            .collect(),
        ready: names(payload, "ready"),
        waiting_for: names(payload, "waiting_for"),
        open_challenges: payload
            .get("open_challenges")
            .and_then(Value::as_array)
            .map_or(0, Vec::len),
        errors: vec![],
    })
}

pub fn load(config: &Config) -> MeetingView {
    let Some(source) = &config.decision else {
        return MeetingView::default();
    };
    read_json(source)
        .and_then(|p| from_status(&p))
        .unwrap_or_else(|e| MeetingView {
            errors: vec![format!("decision: {e}")],
            ..Default::default()
        })
}

/// Question, phase and who the meeting waits for, as plain lines.
pub fn summary(view: &MeetingView) -> Vec<String> {
    if view.meeting.is_empty() {
        return vec!["No meeting: set [decision] status or status_command in ui.toml.".into()];
    }
    let join = |v: &[String]| {
        if v.is_empty() {
            "nobody".to_string()
        } else {
            v.join(", ")
        }
    };
    vec![
        format!("{}: {}", view.meeting, view.question),
        format!(
            "Phase {}, round {} of {}; open challenges {}; ready: {}; waiting for {}.",
            view.phase,
            view.round,
            view.max_rounds,
            view.open_challenges,
            join(&view.ready),
            join(&view.waiting_for)
        ),
    ]
}

pub fn option_cells(row: &OptionRow) -> [String; 6] {
    [
        row.id.clone(),
        row.title.clone(),
        row.author.clone(),
        format!("{}/{}", row.answered, row.challenges),
        row.evidence.to_string(),
        (if row.withdrawn { "withdrawn" } else { "live" }).into(),
    ]
}

//! Turns one receipt into the lines of an evidence card, in a fixed order.

use crate::receipts::Receipt;
use crate::verdict::Verdict;

pub const MISSING: &str = "(not in receipt)";

fn joined(a: &str, b: &str) -> String {
    format!("{a} {b}").trim().to_string()
}

/// The card for one receipt; every field shows, a missing one says so.
pub fn card(r: &Receipt) -> Vec<(&'static str, String)> {
    let value = if r.get("value").is_empty() {
        MISSING.to_string()
    } else {
        joined(r.get("value"), r.get("unit"))
    };
    let limit = match (r.get("limit"), r.verdict) {
        ("", Verdict::Pass) => "not stated: ask what this PASS does not cover".to_string(),
        (l, _) => l.to_string(),
    };
    let pairs = [
        ("Claim", r.get("claim").to_string()),
        ("Layer", r.get("layer").to_string()),
        ("Method", r.get("method").to_string()),
        ("Verdict", r.verdict.to_string()),
        ("Reason", r.get("reason").to_string()),
        ("Value", value),
        ("Limit of proof", limit),
        ("Number origin", r.get("number_origin").to_string()),
        ("Tool", joined(r.get("tool"), r.get("tool_version"))),
        ("Input sha256", r.get("input_sha256").to_string()),
        ("Criterion sha256", r.get("criterion_sha256").to_string()),
        ("Toolchain sha256", r.get("toolchain_sha256").to_string()),
        ("Reproduce", r.get("reproduce").to_string()),
        (
            "Receipt",
            format!(
                "{} ({})",
                r.source,
                r.receipt_sha256.chars().take(12).collect::<String>()
            ),
        ),
    ];
    pairs
        .into_iter()
        .map(|(l, v)| (l, if v.is_empty() { MISSING.to_string() } else { v }))
        .collect()
}

/// The card as plain text (for --print and the tests).
pub fn card_text(r: &Receipt) -> String {
    let lines = card(r);
    let width = lines
        .iter()
        .map(|(l, _)| l.chars().count())
        .max()
        .unwrap_or(0);
    lines
        .iter()
        .map(|(l, v)| format!("{l:<width$}  {v}"))
        .collect::<Vec<_>>()
        .join("\n")
}

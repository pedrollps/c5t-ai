//! Each screen as plain text or JSON, for `--print` / `--json` and for the tests.

use crate::app::Screen;
use crate::data::Data;
use crate::evidence::card_text;
use crate::{annex, book, gallery};
use serde_json::json;

pub fn lines(screen: Screen, d: &Data) -> Vec<String> {
    match screen {
        Screen::Annex => d.rows.iter().map(|r| annex::cells(r).join("\t")).collect(),
        Screen::Evidence => d.receipts.iter().map(|r| card_text(r) + "\n").collect(),
        Screen::Book => d
            .items
            .iter()
            .map(|i| book::item_label(i, &d.answers))
            .collect(),
        Screen::Gallery => d.entries.iter().map(gallery::label).collect(),
        Screen::Ops => crate::screens::ops_lines(&d.ops),
        Screen::Decision => crate::screens::decision_lines(&d.meeting),
        Screen::Diff => crate::screens::diff_lines(&d.diff),
    }
}

/// Anexo A rows as JSON, with the receipt files behind each row (same keys as the Python ui).
pub fn annex_json(d: &Data) -> String {
    let rows: Vec<_> = d.rows.iter().map(|r| json!({
        "claim_id": r.claim_id, "claim": r.claim, "method": r.method, "result": r.result.word(),
        "hash": r.hash, "mismatch": r.mismatch, "receipts": r.receipts.iter().map(|x| &x.source).collect::<Vec<_>>(),
    })).collect();
    serde_json::to_string_pretty(&json!({"rows": rows, "errors": d.errors})).unwrap_or_default()
}

pub fn ops_json(d: &Data) -> String {
    serde_json::to_string_pretty(&d.ops).unwrap_or_default()
}

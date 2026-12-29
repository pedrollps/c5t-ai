//! Builds the Anexo A rows, from the annex CSV or straight from the receipts, linked to receipts.

use crate::hashing::sha256_json;
use crate::receipts::Receipt;
use crate::verdict::{Verdict, parse, worst};
use std::collections::BTreeMap;
use std::path::Path;

/// Column headers are Portuguese in Anexo A (the owner, 2026-12-13); English ones are accepted too.
pub const HEADERS: [&str; 5] = ["Id", "Afirmação", "Método", "Resultado", "Hash"];
const COLUMNS: [(&str, &[&str]); 5] = [
    ("id", &["Id", "ID", "claim_id"]),
    ("claim", &["Afirmação", "Afirmacao", "Claim", "claim"]),
    ("method", &["Método", "Metodo", "Method", "method"]),
    ("result", &["Resultado", "Result", "result", "verdict"]),
    ("hash", &["Hash", "hash", "receipt_sha256"]),
];

/// One Anexo A line and the receipts behind it. `mismatch` is set when the CSV says something
/// the receipts don't back up.
#[derive(Debug, Clone, PartialEq)]
pub struct AnnexRow {
    pub claim_id: String,
    pub claim: String,
    pub method: String,
    pub result: Verdict,
    pub hash: String,
    pub receipts: Vec<Receipt>,
    pub mismatch: String,
}

/// The receipt hash for one layer, or the hash of the sorted layer hashes for several.
pub fn row_hash(receipts: &[Receipt]) -> String {
    match receipts {
        [] => String::new(),
        [one] => one.receipt_sha256.clone(),
        many => {
            let mut hashes: Vec<&str> = many.iter().map(|r| r.receipt_sha256.as_str()).collect();
            hashes.sort_unstable();
            sha256_json(&serde_json::json!(hashes))
        }
    }
}

fn group(receipts: &[Receipt]) -> BTreeMap<String, Vec<Receipt>> {
    let mut out: BTreeMap<String, Vec<Receipt>> = BTreeMap::new();
    for r in receipts {
        out.entry(r.claim_id.clone()).or_default().push(r.clone());
    }
    out
}

fn methods(receipts: &[Receipt]) -> String {
    let mut seen: Vec<&str> = vec![];
    for m in receipts
        .iter()
        .map(|r| r.get("method"))
        .filter(|m| !m.is_empty())
    {
        if !seen.contains(&m) {
            seen.push(m);
        }
    }
    seen.join(" + ")
}

/// One row per claim_id; the result is the worst of its layers.
pub fn from_receipts(receipts: &[Receipt]) -> Vec<AnnexRow> {
    group(receipts)
        .into_iter()
        .map(|(claim_id, g)| AnnexRow {
            claim: g[0].get("claim").to_string(),
            method: methods(&g),
            result: worst(g.iter().map(|r| r.verdict)),
            hash: row_hash(&g),
            claim_id,
            receipts: g,
            mismatch: String::new(),
        })
        .collect()
}

fn mismatch(stated: Verdict, g: &[Receipt]) -> String {
    if g.is_empty() {
        return if stated == Verdict::Hypothesis {
            String::new()
        } else {
            format!("annex says {stated} but no receipt was found")
        };
    }
    let backed = worst(g.iter().map(|r| r.verdict));
    if backed == stated {
        String::new()
    } else {
        format!("annex says {stated}, receipts say {backed}")
    }
}

fn columns(header: &csv::StringRecord) -> Result<BTreeMap<&'static str, usize>, String> {
    let names: Vec<&str> = header
        .iter()
        .map(|h| h.trim_start_matches('\u{feff}'))
        .collect();
    COLUMNS
        .iter()
        .map(|(key, options)| {
            options
                .iter()
                .find_map(|o| names.iter().position(|n| n == o))
                .map(|i| (*key, i))
                .ok_or_else(|| format!("annex CSV has no '{key}' column (looked for {options:?})"))
        })
        .collect()
}

/// Rows in the CSV's order, each linked to the receipts with the same claim_id.
pub fn from_csv(path: &Path, receipts: &[Receipt]) -> Result<Vec<AnnexRow>, String> {
    let groups = group(receipts);
    let mut reader = csv::Reader::from_path(path).map_err(|e| format!("Anexo A: {e}"))?;
    let cols = columns(reader.headers().map_err(|e| e.to_string())?)?;
    let mut rows = vec![];
    for record in reader.records() {
        let record = record.map_err(|e| format!("Anexo A: {e}"))?;
        let cell = |k: &str| record.get(cols[k]).unwrap_or("").to_string();
        let claim_id = cell("id").trim().to_string();
        let g = groups.get(&claim_id).cloned().unwrap_or_default();
        let stated = parse(Some(&cell("result")));
        let hash = cell("hash");
        rows.push(AnnexRow {
            result: if g.is_empty() {
                Verdict::Hypothesis
            } else {
                stated
            },
            hash: if hash.is_empty() { row_hash(&g) } else { hash },
            mismatch: mismatch(stated, &g),
            claim: cell("claim"),
            method: cell("method"),
            claim_id,
            receipts: g,
        });
    }
    Ok(rows)
}

/// Use the annex CSV when there is one, else build the rows from the receipts.
pub fn build(csv_path: Option<&Path>, receipts: &[Receipt]) -> Result<Vec<AnnexRow>, String> {
    match csv_path {
        Some(p) if p.is_file() => from_csv(p, receipts),
        _ => Ok(from_receipts(receipts)),
    }
}

/// The table cells of one row; a mismatch gets a '!' in front of the id.
pub fn cells(row: &AnnexRow) -> [String; 5] {
    let marker = if row.mismatch.is_empty() { "" } else { "! " };
    [
        format!("{marker}{}", row.claim_id),
        row.claim.clone(),
        row.method.clone(),
        row.result.to_string(),
        row.hash.chars().take(12).collect(),
    ]
}

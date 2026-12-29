//! The book check: items to compare, the owner's Matches / Does not match record, side-by-side page.

use crate::hashing::{sha256_file, sha256_hex};
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::io::Write;
use std::path::{Path, PathBuf};

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Choice {
    Matches,
    DoesNotMatch,
}

impl Choice {
    pub fn word(self) -> &'static str {
        match self {
            Choice::Matches => "matches",
            Choice::DoesNotMatch => "does_not_match",
        }
    }
}

/// One equation to compare: the crop from the PDF and the equation c5t uses.
#[derive(Debug, Clone, PartialEq)]
pub struct BookItem {
    pub item_id: String,
    pub claim_id: String,
    pub source: String,
    pub label: String,
    pub page: i64,
    pub crop: PathBuf,
    pub crop_sha256: String,
    pub equation_latex: String,
    pub equation_image: Option<PathBuf>,
}

fn text(raw: &Value, key: &str) -> String {
    match raw.get(key) {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Null) | None => String::new(),
        Some(v) => v.to_string(),
    }
}

fn item(raw: &Value, base: &Path) -> Result<BookItem, String> {
    let id = raw
        .get("id")
        .ok_or_else(|| format!("bad book-check item {raw}: no id"))?;
    let crop = raw
        .get("crop")
        .and_then(Value::as_str)
        .ok_or_else(|| format!("bad book-check item {raw}: no crop"))?;
    let image = raw
        .get("equation_image")
        .and_then(Value::as_str)
        .filter(|s| !s.is_empty());
    Ok(BookItem {
        item_id: id.as_str().map_or_else(|| id.to_string(), str::to_string),
        claim_id: text(raw, "claim_id"),
        source: text(raw, "source"),
        label: text(raw, "label"),
        page: raw.get("page").and_then(Value::as_i64).unwrap_or(0),
        crop: base.join(crop),
        crop_sha256: text(raw, "crop_sha256"),
        equation_latex: text(raw, "equation_latex"),
        equation_image: image.map(|i| base.join(i)),
    })
}

/// Read book-check.json: {"items": [...]}; paths are relative to the file.
pub fn load(path: &Path) -> Result<Vec<BookItem>, String> {
    let text = std::fs::read_to_string(path).map_err(|e| format!("{}: {e}", path.display()))?;
    let payload: Value =
        serde_json::from_str(&text).map_err(|e| format!("{}: {e}", path.display()))?;
    let items = payload
        .get("items")
        .and_then(Value::as_array)
        .ok_or_else(|| format!("{}: expected {{'items': [...]}}", path.display()))?;
    let base = path.parent().unwrap_or(Path::new("."));
    items.iter().map(|raw| item(raw, base)).collect()
}

/// The crop's current sha256; refuses a missing crop or one that changed since it was made.
pub fn check_crop(item: &BookItem) -> Result<String, String> {
    if !item.crop.is_file() {
        return Err(format!("crop not found: {}", item.crop.display()));
    }
    let actual = sha256_file(&item.crop).map_err(|e| e.to_string())?;
    if !item.crop_sha256.is_empty() && actual != item.crop_sha256 {
        return Err(format!(
            "crop for {} changed since it was made; rebuild it",
            item.item_id
        ));
    }
    Ok(actual)
}

/// Append the owner's answer to the decisions file (JSON lines) and return the line.
pub fn record(
    item: &BookItem,
    choice: Choice,
    decisions: &Path,
    at: &str,
) -> Result<Value, String> {
    let line = json!({
        "item_id": item.item_id,
        "claim_id": item.claim_id,
        "choice": choice.word(),
        "crop_sha256": check_crop(item)?,
        "equation_sha256": sha256_hex(item.equation_latex.as_bytes()),
        "source": item.source,
        "label": item.label,
        "page": item.page,
        "by": "owner (c5t-ui book screen)",
        "at": at,
    });
    if let Some(parent) = decisions.parent() {
        std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let mut file = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(decisions)
        .map_err(|e| e.to_string())?;
    writeln!(file, "{line}").map_err(|e| e.to_string())?;
    Ok(line)
}

/// The newest answer per item id, read back from the decisions file.
pub fn latest(decisions: &Path) -> Result<BTreeMap<String, String>, String> {
    let Ok(body) = std::fs::read_to_string(decisions) else {
        return Ok(BTreeMap::new());
    };
    let mut out = BTreeMap::new();
    for line in body.lines().filter(|l| !l.trim().is_empty()) {
        let v: Value = serde_json::from_str(line).map_err(|e| format!("answers: {e}"))?;
        out.insert(text(&v, "item_id"), text(&v, "choice"));
    }
    Ok(out)
}

/// The list line: id, label and the last answer (or "to check").
pub fn item_label(item: &BookItem, answers: &BTreeMap<String, String>) -> String {
    let answer = match answers.get(&item.item_id).map(String::as_str) {
        Some("matches") => "Matches",
        Some("does_not_match") => "Does not match",
        _ => "to check",
    };
    format!("{}  {}  [{answer}]", item.item_id, item.label)
}

fn escape(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&#x27;")
}

fn file_uri(path: &Path) -> String {
    let abs = std::fs::canonicalize(path).unwrap_or_else(|_| path.to_path_buf());
    let text = abs.to_string_lossy().replace('\\', "/");
    let text = text.trim_start_matches("//?/");
    let encoded: String = text
        .chars()
        .map(|c| {
            if c == ' ' {
                "%20".to_string()
            } else {
                c.to_string()
            }
        })
        .collect();
    if encoded.starts_with('/') {
        format!("file://{encoded}")
    } else {
        format!("file:///{encoded}")
    }
}

/// Write the side-by-side page (no scripts) for an outside viewer and return its path.
pub fn compare_page(item: &BookItem, out_dir: &Path) -> Result<PathBuf, String> {
    let equation = match &item.equation_image {
        Some(img) => format!("<img src=\"{}\" alt=\"equation\">", escape(&file_uri(img))),
        None => format!("<pre>{}</pre>", escape(&item.equation_latex)),
    };
    let page = format!(
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><title>Book check {id}</title>\n<style>\n\
body {{ background:#0e0e0c; color:#ece6d6; font-family:Georgia,serif; margin:24px; }}\n\
.row {{ display:flex; gap:24px; align-items:flex-start; }}\n\
figure {{ flex:1; margin:0; border:1px solid #3a382f; padding:12px; }}\n\
img {{ max-width:100%; background:#fff; }}\npre {{ white-space:pre-wrap; font-size:1.1em; }}\n</style></head><body>\n\
<h1>{source} {label} (page {page})</h1>\n<p>Claim {claim}. Answer in the c5t screen: Matches or Does not match.</p>\n\
<div class=\"row\">\n<figure><figcaption>Book crop</figcaption><img src=\"{crop}\" alt=\"book crop\"></figure>\n\
<figure><figcaption>Equation c5t uses</figcaption>{equation}</figure>\n</div></body></html>\n",
        id = escape(&item.item_id),
        source = escape(&item.source),
        label = escape(&item.label),
        page = item.page,
        claim = escape(&item.claim_id),
        crop = escape(&file_uri(&item.crop)),
    );
    std::fs::create_dir_all(out_dir).map_err(|e| e.to_string())?;
    let safe: String = item
        .item_id
        .chars()
        .map(|c| {
            if c.is_alphanumeric() || c == '-' || c == '_' {
                c
            } else {
                '_'
            }
        })
        .collect();
    let path = out_dir.join(format!("compare-{safe}.html"));
    std::fs::write(&path, page).map_err(|e| e.to_string())?;
    Ok(path)
}

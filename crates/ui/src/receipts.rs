//! Loads the judge's receipts from *.json / *.jsonl files or a --json command; maps field names.

use crate::config::{Config, FIELDS};
use crate::hashing::sha256_json;
use crate::source;
use crate::verdict::{Verdict, parse};
use serde_json::{Map, Value};
use std::collections::BTreeMap;
use std::path::Path;

/// One receipt as the screens see it; `raw` keeps every original field.
#[derive(Debug, Clone, PartialEq)]
pub struct Receipt {
    pub claim_id: String,
    pub verdict: Verdict,
    pub receipt_sha256: String,
    pub source: String,
    pub text: BTreeMap<String, String>, // claim, layer, method, reason, tool, ... as text
    pub raw: Value,
}

impl Receipt {
    pub fn get(&self, name: &str) -> &str {
        self.text.get(name).map_or("", String::as_str)
    }
}

fn as_text(value: Option<&Value>) -> String {
    match value {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(s)) => s.clone(),
        Some(v @ (Value::Object(_) | Value::Array(_))) => v.to_string(),
        Some(v) => v.to_string(),
    }
}

/// Map one raw receipt onto the canonical names; a missing claim_id is refused.
pub fn from_raw(
    raw: &Map<String, Value>,
    fields: &BTreeMap<String, String>,
    source: &str,
) -> Result<Receipt, String> {
    let get = |name: &str| as_text(raw.get(fields[name].as_str()));
    let claim_id = get("claim_id");
    if claim_id.is_empty() {
        return Err(format!(
            "{source}: receipt without '{}'",
            fields["claim_id"]
        ));
    }
    let text = FIELDS
        .iter()
        .filter(|n| !["claim_id", "verdict", "receipt_sha256"].contains(n))
        .map(|n| (n.to_string(), get(n)))
        .collect();
    let value = Value::Object(raw.clone());
    let stated = get("receipt_sha256");
    Ok(Receipt {
        claim_id,
        verdict: parse(raw.get(fields["verdict"].as_str()).and_then(Value::as_str)),
        receipt_sha256: if stated.is_empty() {
            sha256_json(&value)
        } else {
            stated
        },
        source: source.to_string(),
        text,
        raw: value,
    })
}

fn records(payload: Value, source: &str) -> Result<Vec<Map<String, Value>>, String> {
    let payload = match payload {
        Value::Object(mut map) if matches!(map.get("receipts"), Some(Value::Array(_))) => {
            map.remove("receipts").unwrap_or_default()
        }
        other => other,
    };
    let list = match payload {
        Value::Object(map) => return Ok(vec![map]),
        Value::Array(list) => list,
        _ => {
            return Err(format!(
                "{source}: expected a receipt object or a list of them"
            ));
        }
    };
    list.into_iter()
        .map(|v| match v {
            Value::Object(map) => Ok(map),
            _ => Err(format!(
                "{source}: expected a receipt object or a list of them"
            )),
        })
        .collect()
}

/// Read JSON (one object, a list, or {"receipts": [...]}) or JSON lines.
pub fn parse_text(text: &str, source: &str) -> Result<Vec<Map<String, Value>>, String> {
    let stripped = text.trim();
    if stripped.is_empty() {
        return Ok(vec![]);
    }
    if let Ok(value) = serde_json::from_str::<Value>(stripped) {
        return records(value, source);
    }
    let mut out = vec![];
    for (number, line) in stripped.lines().enumerate() {
        if line.trim().is_empty() {
            continue;
        }
        let where_ = format!("{source}:{}", number + 1);
        let value: Value =
            serde_json::from_str(line).map_err(|e| format!("{where_}: not JSON ({e})"))?;
        out.extend(records(value, &where_)?);
    }
    Ok(out)
}

fn files(folder: &Path) -> Vec<std::path::PathBuf> {
    let mut found = vec![];
    let mut stack = vec![folder.to_path_buf()];
    while let Some(dir) = stack.pop() {
        for entry in std::fs::read_dir(&dir).into_iter().flatten().flatten() {
            let path = entry.path();
            if path.is_dir() {
                stack.push(path);
            } else if matches!(
                path.extension().and_then(|e| e.to_str()),
                Some("json" | "jsonl")
            ) {
                found.push(path);
            }
        }
    }
    found.sort();
    found
}

/// Every *.json and *.jsonl under `folder`, in path order.
pub fn load_dir(folder: &Path, fields: &BTreeMap<String, String>) -> Result<Vec<Receipt>, String> {
    if !folder.is_dir() {
        return Err(format!("receipts folder not found: {}", folder.display()));
    }
    let mut found = vec![];
    for path in files(folder) {
        let source = path
            .strip_prefix(folder)
            .unwrap_or(&path)
            .to_string_lossy()
            .replace('\\', "/");
        let text = std::fs::read_to_string(&path).map_err(|e| format!("{source}: {e}"))?;
        for raw in parse_text(&text, &source)? {
            found.push(from_raw(&raw, fields, &source)?);
        }
    }
    Ok(found)
}

/// Receipts from the command if one is set, else the folder, else none; sorted.
pub fn load(config: &Config) -> Result<Vec<Receipt>, String> {
    let mut found = if !config.receipts_command.is_empty() {
        let text = source::run(&config.receipts_command, source::COMMAND_TIMEOUT)
            .map_err(|e| format!("receipts {e}"))?;
        let name = &config.receipts_command[0];
        parse_text(&text, name)?
            .iter()
            .map(|r| from_raw(r, &config.fields, name))
            .collect::<Result<_, _>>()?
    } else if let Some(folder) = &config.receipts {
        load_dir(folder, &config.fields)?
    } else {
        vec![]
    };
    found.sort_by(|a, b| {
        (&a.claim_id, a.get("layer"), &a.receipt_sha256).cmp(&(
            &b.claim_id,
            b.get("layer"),
            &b.receipt_sha256,
        ))
    });
    Ok(found)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fields() -> BTreeMap<String, String> {
        FIELDS
            .iter()
            .map(|f| (f.to_string(), f.to_string()))
            .collect()
    }

    #[test]
    fn object_list_wrapped_and_lines() {
        assert_eq!(parse_text("{\"claim_id\": \"A\"}", "s").unwrap().len(), 1);
        assert_eq!(
            parse_text("[{\"claim_id\": \"A\"}, {\"claim_id\": \"B\"}]", "s")
                .unwrap()
                .len(),
            2
        );
        assert_eq!(
            parse_text("{\"receipts\": [{\"claim_id\": \"A\"}]}", "s")
                .unwrap()
                .len(),
            1
        );
        assert_eq!(
            parse_text("{\"claim_id\": \"A\"}\n\n{\"claim_id\": \"B\"}\n", "s")
                .unwrap()
                .len(),
            2
        );
        assert!(
            parse_text("{\"a\": 1}\nnot json", "s")
                .unwrap_err()
                .starts_with("s:2: not JSON")
        );
        assert!(parse_text("[1]", "s").is_err());
        assert!(parse_text("  ", "s").unwrap().is_empty());
    }

    #[test]
    fn mapping_rules() {
        let raw = parse_text(
            "{\"claim_id\": \"A\", \"verdict\": \"wow\", \"value\": 0.632, \"tool\": {\"n\": 1}}",
            "s",
        )
        .unwrap();
        let r = from_raw(&raw[0], &fields(), "s").unwrap();
        assert_eq!(r.verdict, Verdict::Indeterminate); // unknown word is never PASS
        assert_eq!(r.get("value"), "0.632");
        assert_eq!(r.get("tool"), "{\"n\":1}");
        assert_eq!(r.receipt_sha256.len(), 64);
        let none = parse_text("{\"verdict\": \"PASS\"}", "s").unwrap();
        assert!(
            from_raw(&none[0], &fields(), "s")
                .unwrap_err()
                .contains("without 'claim_id'")
        );
    }
}

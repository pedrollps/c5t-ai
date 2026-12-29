//! Loads the ops view (handoffs, dead ends, brake, tokens) from the JSON c5t commands print.
//!
//! Sources: `c5t-session handoffs`, `c5t-session overview`, `c5t-core calls tokens`. Never SQLite.

use crate::config::Config;
use crate::source::read_json;
use serde::Serialize;
use serde_json::Value;

pub const TOKEN_FIELDS: [&str; 4] = [
    "input_tokens",
    "cached_input_tokens",
    "output_tokens",
    "reasoning_tokens",
];

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Handoff {
    pub kind: String,
    pub intent_id: String,
    pub from_agent: String,
    pub text: String,
    pub wish: String,
    pub created: String,
    pub tries: usize,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Brake {
    pub intent_id: String,
    pub tries: i64,
    pub fails_since_reset: i64,
    pub brake_on: bool,
    pub last_at: String,
    pub reset_by: String,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct DeadEnd {
    pub id: String,
    pub status: String,
    pub source: String,
    pub live: bool,
    pub text: String,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct TokenRow {
    pub group: String,
    pub calls: i64,
    pub calls_without_usage: i64,
    #[serde(serialize_with = "token_map")]
    pub tokens: [i64; 4],
}

/// Tokens as {"input_tokens": n, ...} in JSON, the same keys the Python ui prints.
fn token_map<S: serde::Serializer>(tokens: &[i64; 4], out: S) -> Result<S::Ok, S::Error> {
    use serde::ser::SerializeMap;
    let mut map = out.serialize_map(Some(4))?;
    for (name, value) in TOKEN_FIELDS.iter().zip(tokens) {
        map.serialize_entry(name, value)?;
    }
    map.end()
}

impl TokenRow {
    pub fn total(&self) -> i64 {
        self.tokens[0] + self.tokens[2] // input (cached counted once inside it) + output
    }
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Ops {
    pub handoffs: Vec<Handoff>,
    pub brakes: Vec<Brake>,
    pub dead_ends: Vec<DeadEnd>,
    pub tokens: Vec<TokenRow>,
    pub tokens_by: String,
    pub brake_at: i64,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub agents: Vec<crate::agents::AgentRow>, // only inside Herdr; empty elsewhere
    pub errors: Vec<String>,
}

impl Default for Ops {
    fn default() -> Self {
        Ops {
            handoffs: vec![],
            brakes: vec![],
            dead_ends: vec![],
            agents: vec![],
            tokens: vec![],
            tokens_by: String::new(),
            brake_at: 3,
            errors: vec![],
        }
    }
}

pub(crate) fn s(v: &Value, key: &str) -> String {
    match v.get(key) {
        Some(Value::String(t)) => t.clone(),
        Some(Value::Null) | None => String::new(),
        Some(other) => other.to_string(),
    }
}

pub(crate) fn n(v: &Value, key: &str) -> i64 {
    v.get(key).and_then(Value::as_i64).unwrap_or(0)
}

pub(crate) fn list<'a>(payload: &'a Value, key: &str) -> Result<&'a Vec<Value>, String> {
    payload
        .get(key)
        .and_then(Value::as_array)
        .ok_or_else(|| format!("expected list under '{key}'"))
}

pub fn handoffs(payload: &Value) -> Result<Vec<Handoff>, String> {
    Ok(list(payload, "open")?
        .iter()
        .filter(|e| e.is_object())
        .map(|e| Handoff {
            kind: Some(s(e, "kind"))
                .filter(|k| !k.is_empty())
                .unwrap_or_else(|| "?".into()),
            intent_id: s(e, "intent_id"),
            from_agent: s(e, "from_agent"),
            text: s(e, "text"),
            wish: s(e, "wish"),
            created: s(e, "created"),
            tries: e.get("tried").and_then(Value::as_array).map_or(0, Vec::len),
        })
        .collect())
}

pub fn overview(payload: &Value) -> Result<(Vec<Brake>, Vec<DeadEnd>, i64), String> {
    let brakes = list(payload, "intents")?
        .iter()
        .filter(|r| r.is_object())
        .map(|r| Brake {
            intent_id: s(r, "intent_id"),
            tries: n(r, "tries"),
            fails_since_reset: n(r, "fails_since_reset"),
            brake_on: r.get("brake_on") == Some(&Value::Bool(true)),
            last_at: s(r, "last_at"),
            reset_by: r.get("last_reset").map(|x| s(x, "by")).unwrap_or_default(),
        })
        .collect();
    let dead = list(payload, "dead_ends")?
        .iter()
        .filter(|r| r.is_object())
        .map(|r| DeadEnd {
            id: s(r, "id"),
            status: s(r, "status"),
            source: s(r, "source"),
            live: r.get("live") == Some(&Value::Bool(true)),
            text: s(r, "text"),
        })
        .collect();
    Ok((
        brakes,
        dead,
        payload.get("brake_at").and_then(Value::as_i64).unwrap_or(3),
    ))
}

pub fn tokens(payload: &Value) -> Result<(Vec<TokenRow>, String), String> {
    let totals = payload
        .get("totals")
        .and_then(Value::as_object)
        .ok_or("expected dict under 'totals'")?;
    let rows = totals
        .iter()
        .map(|(group, row)| {
            if !row.is_object() {
                return Err(format!("token row '{group}' is not an object"));
            }
            Ok(TokenRow {
                group: group.clone(),
                calls: n(row, "calls"),
                calls_without_usage: n(row, "calls_without_usage"),
                tokens: TOKEN_FIELDS.map(|f| n(row, f)),
            })
        })
        .collect::<Result<Vec<_>, _>>()?;
    Ok((rows, s(payload, "by")))
}

/// Every configured part; a broken one becomes a message and the others still load.
pub fn load(config: &Config) -> Ops {
    let mut ops = Ops::default();
    for (part, source) in &config.ops {
        let result = read_json(source).and_then(|payload| match part.as_str() {
            "handoffs" => handoffs(&payload).map(|h| ops.handoffs = h),
            "overview" => overview(&payload)
                .map(|(b, d, at)| (ops.brakes, ops.dead_ends, ops.brake_at) = (b, d, at)),
            _ => tokens(&payload).map(|(t, by)| (ops.tokens, ops.tokens_by) = (t, by)),
        });
        if let Err(e) = result {
            ops.errors.push(format!("ops {part}: {e}"));
        }
    }
    if crate::herdr::inside() {
        match crate::agents::load(&crate::herdr::binary(&config.herdr_bin)) {
            Ok(rows) => ops.agents = rows,
            Err(e) => ops.errors.push(format!("ops agents: {e}")),
        }
    }
    ops
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn bad_payloads() {
        assert!(
            handoffs(&json!({"open": "x"}))
                .unwrap_err()
                .contains("expected list")
        );
        assert!(overview(&json!([])).is_err());
        assert!(
            tokens(&json!({"totals": {"a": 3}}))
                .unwrap_err()
                .contains("not an object")
        );
        assert!(
            tokens(&json!({"totals": [1]}))
                .unwrap_err()
                .contains("expected dict")
        );
    }

    #[test]
    fn token_total_counts_cached_once() {
        let row = TokenRow {
            group: "a".into(),
            calls: 1,
            calls_without_usage: 0,
            tokens: [100, 60, 10, 5],
        };
        assert_eq!(row.total(), 110);
    }
}

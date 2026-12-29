//! Turns each harness's tool-call JSON (Codex, Antigravity, Pi) into one c5t.hook.call.v1, like hook_calls.py.

use std::sync::LazyLock;

use regex::Regex;
use serde_json::{Map, Value, json};

use crate::pyjson::py_str;

pub const SCHEMA: &str = "c5t.hook.call.v1";

static PATCH_PATH: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?m)^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$").unwrap()
});
static PATH_KEY: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)(path|file|dir|target|uri)").unwrap());
static AGY_KINDS: LazyLock<Vec<(Regex, &'static str)>> = LazyLock::new(|| {
    [
        (r"(?i)run_command|shell|terminal", "exec"),
        (
            r"(?i)write|edit|replace|create|delete|move|rename|patch",
            "write",
        ),
        (r"(?i)url|browser|fetch|web", "net"),
        (r"(?i)read|view|list|grep|search|find|glob", "read"),
    ]
    .into_iter()
    .map(|(rx, kind)| (Regex::new(rx).unwrap(), kind))
    .collect()
});

fn get(p: &Map<String, Value>, key: &str) -> Value {
    p.get(key).cloned().unwrap_or(Value::Null)
}

/// str(x or "") for a field.
fn text_or_empty(p: &Map<String, Value>, key: &str) -> String {
    let v = p.get(key);
    if crate::pyjson::truthy(v) {
        py_str(v.unwrap())
    } else {
        String::new()
    }
}

fn object(v: Option<&Value>) -> Map<String, Value> {
    match v {
        Some(Value::Object(m)) => m.clone(),
        _ => Map::new(),
    }
}

fn paths_in(args: &Map<String, Value>) -> Vec<String> {
    let mut out = Vec::new();
    for (key, value) in args {
        if !PATH_KEY.is_match(key) {
            continue;
        }
        match value {
            Value::String(s) => out.push(s.clone()),
            Value::Array(items) => {
                out.extend(items.iter().filter_map(|v| v.as_str().map(String::from)))
            }
            _ => {}
        }
    }
    out
}

fn sorted_set(mut paths: Vec<String>) -> Value {
    paths.sort();
    paths.dedup();
    json!(paths)
}

fn str_or_null(v: Option<&Value>) -> Value {
    match v {
        None | Some(Value::Null) => Value::Null,
        Some(x) => Value::String(py_str(x)),
    }
}

pub fn normalize(
    harness: &str,
    payload: &Map<String, Value>,
) -> Result<Map<String, Value>, String> {
    let call = match harness {
        "codex" => codex(payload),
        "agy" => agy(payload),
        "pi" => pi(payload),
        _ => return Err("ValueError".into()),
    };
    let mut out = Map::new();
    out.insert("schema".into(), json!(SCHEMA));
    out.insert("harness".into(), json!(harness));
    out.extend(call);
    Ok(out)
}

fn codex(p: &Map<String, Value>) -> Map<String, Value> {
    let tool = text_or_empty(p, "tool_name");
    let tin = object(p.get("tool_input"));
    let mut paths = paths_in(&tin);
    let (mut kind, mut command) = ("other", Value::Null);
    if tool == "Bash" {
        kind = "exec";
        command = Value::String(tin.get("command").map(py_str).unwrap_or_default());
    } else if ["apply_patch", "Edit", "Write"].contains(&tool.as_str()) {
        kind = "write";
        let patch = ["input", "patch", "command"]
            .iter()
            .find_map(|k| tin.get(*k).filter(|v| crate::pyjson::truthy(Some(v))))
            .map(py_str)
            .unwrap_or_default();
        paths.extend(PATCH_PATH.captures_iter(&patch).map(|c| c[1].to_string()));
    } else if tool.starts_with("mcp__") {
        kind = "mcp";
    }
    let mut m = Map::new();
    m.insert("event".into(), get(p, "hook_event_name"));
    m.insert("tool".into(), json!(tool));
    m.insert("kind".into(), json!(kind));
    m.insert("command".into(), command);
    m.insert("paths".into(), sorted_set(paths));
    m.insert("cwd".into(), get(p, "cwd"));
    m.insert("session_id".into(), get(p, "session_id"));
    m.insert("model".into(), get(p, "model"));
    m
}

fn agy(p: &Map<String, Value>) -> Map<String, Value> {
    let call = object(p.get("toolCall"));
    let tool = text_or_empty(&call, "name");
    let args = object(call.get("args"));
    let kind = if tool.starts_with("mcp") {
        "mcp"
    } else {
        AGY_KINDS
            .iter()
            .find(|(rx, _)| rx.is_match(&tool))
            .map(|(_, k)| *k)
            .unwrap_or("other")
    };
    let command = if kind == "exec" {
        str_or_null(args.get("CommandLine"))
    } else {
        Value::Null
    };
    let mut m = Map::new();
    m.insert("event".into(), get(p, "hookEventName"));
    m.insert("tool".into(), json!(tool));
    m.insert("kind".into(), json!(kind));
    m.insert("command".into(), command);
    m.insert("paths".into(), sorted_set(paths_in(&args)));
    m.insert("cwd".into(), get(p, "cwd"));
    m.insert("session_id".into(), get(p, "conversationId"));
    m.insert("model".into(), get(p, "modelName"));
    m
}

fn pi_kind(tool: &str) -> &'static str {
    match tool {
        t if t.starts_with("mcp") => "mcp",
        "bash" | "powershell" => "exec",
        "write" | "edit" => "write",
        "read" | "grep" | "find" | "ls" => "read",
        _ => "other",
    }
}

fn pi(p: &Map<String, Value>) -> Map<String, Value> {
    let tool = text_or_empty(p, "toolName");
    let tin = object(p.get("input"));
    let kind = pi_kind(&tool);
    let command = if kind == "exec" {
        str_or_null(tin.get("command"))
    } else {
        Value::Null
    };
    let mut m = Map::new();
    m.insert("event".into(), get(p, "event"));
    m.insert("tool".into(), json!(tool));
    m.insert("kind".into(), json!(kind));
    m.insert("command".into(), command);
    m.insert("paths".into(), sorted_set(paths_in(&tin)));
    m.insert("cwd".into(), get(p, "cwd"));
    m.insert("session_id".into(), get(p, "sessionId"));
    m.insert("model".into(), get(p, "model"));
    m.insert("parent_call".into(), get(p, "parentToolCallId"));
    m
}

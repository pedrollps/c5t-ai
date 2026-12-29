//! c5t-hook-shim in Rust: sends a Codex, Antigravity or Pi tool call to the c5t hook and answers, failing closed.
//!
//!     c5t-hook-shim --harness codex|agy|pi [--log FILE] -- <c5t hook command...>
//!
//! Same decisions and the same answers as harness/src/c5t.execution.harness/hook_shim.py, without Python's
//! start-up on every tool call. Any doubt is a deny, written the way each tool understands.

mod calls;
mod guard;
mod pyjson;

use std::io::{Read, Write};
use std::process::{Command, ExitCode, Stdio};
use std::time::{Duration, Instant};

use serde_json::{Map, Value, json};

const HOOK_TIMEOUT: Duration = Duration::from_secs(20);

struct Args {
    harness: String,
    log: Option<String>,
    hook: Vec<String>,
}

/// So a bad command line still gets a deny in the right format.
fn guess_harness(raw: &[String]) -> String {
    let head = &raw[..raw.iter().position(|a| a == "--").unwrap_or(raw.len())];
    for name in ["agy", "pi"] {
        if head
            .iter()
            .any(|a| a == name || *a == format!("--harness={name}"))
        {
            return name.into();
        }
    }
    "codex".into()
}

const USAGE: &str = "usage: c5t-hook-shim [-h] --harness {codex,agy,pi} [--log LOG]";

/// The same two lines argparse prints before it gives up.
fn usage_error(message: &str) -> String {
    eprintln!("{USAGE}\nc5t-hook-shim: error: {message}");
    "SystemExit".into()
}

fn parse(raw: &[String]) -> Result<Args, String> {
    let split = raw.iter().position(|a| a == "--").unwrap_or(raw.len());
    let (mut harness, mut log, mut extra) = (None, None, Vec::new());
    let mut it = raw[..split].iter();
    while let Some(a) = it.next() {
        let (key, inline) = match a.split_once('=') {
            Some((k, v)) if k.starts_with("--") => (k.to_string(), Some(v.to_string())),
            _ => (a.clone(), None),
        };
        if key != "--harness" && key != "--log" {
            extra.push(a.clone());
            continue;
        }
        let Some(value) = inline.or_else(|| it.next().cloned()) else {
            return Err(usage_error(&format!(
                "argument {key}: expected one argument"
            )));
        };
        if key == "--log" {
            log = Some(value);
        } else if ["codex", "agy", "pi"].contains(&value.as_str()) {
            harness = Some(value);
        } else {
            let msg = format!(
                "argument --harness: invalid choice: '{value}' (choose from codex, agy, pi)"
            );
            return Err(usage_error(&msg));
        }
    }
    let Some(harness) = harness else {
        return Err(usage_error(
            "the following arguments are required: --harness",
        ));
    };
    if !extra.is_empty() {
        return Err(usage_error(&format!(
            "unrecognized arguments: {}",
            extra.join(" ")
        )));
    }
    let hook = if split < raw.len() {
        raw[split + 1..].to_vec()
    } else {
        Vec::new()
    };
    Ok(Args { harness, log, hook })
}

/// Text the way Python's text=True reads it: \r\n and \r become \n.
fn text(bytes: &[u8]) -> Result<String, String> {
    let s = String::from_utf8(bytes.to_vec()).map_err(|_| "UnicodeDecodeError".to_string())?;
    Ok(s.replace("\r\n", "\n").replace('\r', "\n"))
}

fn last_chars(s: &str, n: usize) -> String {
    let chars: Vec<char> = s.chars().collect();
    chars[chars.len().saturating_sub(n)..].iter().collect()
}

fn ask_hook(hook: &[String], call: &Map<String, Value>) -> Result<(bool, String), String> {
    let Some((program, rest)) = hook.split_first() else {
        return Ok((false, "no c5t hook command given".into()));
    };
    let spawned = Command::new(program)
        .args(rest)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn();
    let mut child = match spawned {
        Ok(c) => c,
        Err(e) => {
            let name = match e.kind() {
                std::io::ErrorKind::NotFound => "FileNotFoundError",
                std::io::ErrorKind::PermissionDenied => "PermissionError",
                _ => "OSError",
            };
            return Ok((false, format!("c5t hook did not run: {name}")));
        }
    };
    let input = pyjson::dumps(&Value::Object(call.clone()));
    let mut stdin = child.stdin.take();
    let writer = std::thread::spawn(move || {
        if let Some(s) = stdin.as_mut() {
            let _ = s.write_all(input.as_bytes());
        }
    });
    let read = |pipe: Option<Box<dyn Read + Send>>| {
        std::thread::spawn(move || {
            let mut buf = Vec::new();
            if let Some(mut p) = pipe {
                let _ = p.read_to_end(&mut buf);
            }
            buf
        })
    };
    let out = read(
        child
            .stdout
            .take()
            .map(|p| Box::new(p) as Box<dyn Read + Send>),
    );
    let err = read(
        child
            .stderr
            .take()
            .map(|p| Box::new(p) as Box<dyn Read + Send>),
    );
    let started = Instant::now();
    let status = loop {
        match child.try_wait() {
            Ok(Some(s)) => break s,
            Ok(None) if started.elapsed() < HOOK_TIMEOUT => {
                std::thread::sleep(Duration::from_millis(2))
            }
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                return Ok((false, "c5t hook did not run: TimeoutExpired".into()));
            }
        }
    };
    let _ = writer.join();
    let stdout = text(&out.join().unwrap_or_default())?;
    let stderr = text(&err.join().unwrap_or_default())?;
    if status.success() {
        return Ok((true, String::new()));
    }
    let picked = if stderr.is_empty() { stdout } else { stderr };
    let mut reason = last_chars(picked.trim(), 300);
    if reason.is_empty() {
        reason = format!("c5t hook exit {}", status.code().unwrap_or(1));
    }
    Ok((false, reason))
}

fn decide(
    harness: &str,
    stdin: &str,
    hook: &[String],
) -> Result<(bool, String, Map<String, Value>), String> {
    let payload = match serde_json::from_str::<Value>(stdin) {
        Ok(Value::Object(m)) => m,
        Ok(_) => {
            return Ok((
                false,
                "unreadable hook input: ValueError".into(),
                Map::new(),
            ));
        }
        Err(_) => {
            return Ok((
                false,
                "unreadable hook input: JSONDecodeError".into(),
                Map::new(),
            ));
        }
    };
    let call = match calls::normalize(harness, &payload) {
        Ok(c) => c,
        Err(name) => return Ok((false, format!("unreadable hook input: {name}"), Map::new())),
    };
    let mut guarded: Vec<String> = std::env::args().take(1).collect();
    if let Ok(exe) = std::env::current_exe() {
        guarded.push(exe.to_string_lossy().into_owned());
    }
    guarded.extend(hook.iter().take(1).cloned());
    let refused = guard::refusal(&call, &guarded, guard::config_dirs());
    if !refused.is_empty() {
        return Ok((false, refused, call));
    }
    let (allowed, reason) = ask_hook(hook, &call)?;
    Ok((allowed, reason, call))
}

fn now_iso() -> String {
    let secs = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default();
    let (days, rem) = (secs.as_secs() / 86400, secs.as_secs() % 86400);
    let (y, m, d) = civil(days as i64);
    format!(
        "{y:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}.{:03}+00:00",
        rem / 3600,
        rem / 60 % 60,
        rem % 60,
        secs.subsec_millis()
    )
}

/// Days since 1970-01-01 to a calendar date (Howard Hinnant's method).
fn civil(z: i64) -> (i64, i64, i64) {
    let z = z + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (yoe + era * 400 + i64::from(m <= 2), m, d)
}

fn log(path: &str, allowed: bool, reason: &str, call: &Map<String, Value>) {
    let pick = |k: &str| call.get(k).cloned().unwrap_or(Value::Null);
    let line = json!({
        "ts": now_iso(),
        "decision": if allowed { "allow" } else { "deny" },
        "reason": reason,
        "harness": pick("harness"),
        "tool": pick("tool"),
        "kind": pick("kind"),
        "paths": pick("paths"),
    });
    let p = std::path::Path::new(path);
    if let Some(parent) = p.parent().filter(|x| !x.as_os_str().is_empty()) {
        let _ = std::fs::create_dir_all(parent);
    }
    if let Ok(mut f) = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(p)
    {
        let _ = writeln!(f, "{}", pyjson::dumps(&line));
    }
}

fn answer(harness: &str, allowed: bool, reason: &str) -> ExitCode {
    if harness == "agy" || harness == "pi" {
        let out = if allowed {
            json!({"decision": "allow"})
        } else {
            json!({"decision": "deny", "reason": reason})
        };
        println!("{}", pyjson::dumps(&out));
        return ExitCode::SUCCESS;
    }
    if allowed {
        return ExitCode::SUCCESS;
    }
    eprintln!("c5t scope hook: {reason}");
    ExitCode::from(2)
}

fn run(raw: &[String]) -> Result<(String, bool, String), String> {
    let args = parse(raw)?;
    let mut buf = Vec::new();
    std::io::stdin()
        .read_to_end(&mut buf)
        .map_err(|_| "OSError".to_string())?;
    let stdin = text(&buf)?;
    let (allowed, reason, call) = decide(&args.harness, &stdin, &args.hook)?;
    if let Some(path) = &args.log {
        log(path, allowed, &reason, &call);
    }
    Ok((args.harness, allowed, reason))
}

fn main() -> ExitCode {
    let raw: Vec<String> = std::env::args().skip(1).collect();
    let fallback = guess_harness(&raw);
    match run(&raw) {
        Ok((harness, allowed, reason)) => answer(&harness, allowed, &reason),
        Err(name) => answer(&fallback, false, &format!("shim error: {name}")),
    }
}

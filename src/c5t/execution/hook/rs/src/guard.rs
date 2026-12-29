//! The shim's own first check, like hook_guard.py and protected.py: harness config, sign-in folders and the hook itself.

use std::env;
use std::path::{Component, Path, PathBuf};

use std::sync::LazyLock;

use regex::Regex;
use serde_json::{Map, Value};

use crate::pyjson::{py_str, truthy};

static SHELL_HINTS: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r#"(?i)(?:^|[\s/\\"'=:;(])\.(?:pi|codex|gemini|agents|opencode|copilot|c5t)(?:[/\\\s"';)]|$)"#,
        r"|\.git[/\\](?:hooks|config)|core\.hookspath|\.github[/\\](?:hooks|copilot)",
        r"|\.claude[/\\]settings|\b(?:agents|agents\.override|claude|gemini)\.md\b",
        r"|\.github[/\\]instructions|copilot-instructions\.md",
        r"|\bplan\s+ok\b|plan_ok\.json",
        // a folder named through its variable ($PI_CODING_AGENT_DIR/..., %CODEX_HOME%\...)
        r"|\b(?:PI_CODING_AGENT_DIR|CODEX_HOME|COPILOT_HOME)\b|%programdata%|\$env:programdata",
    ))
    .unwrap()
});

/// protected.HARNESS_CONFIG, in the same order.
pub const HARNESS_CONFIG: &[&str] = &[
    ".github/hooks/",
    ".github/copilot/",
    ".claude/settings*.json",
    ".opencode/",
    ".git/hooks/",
    ".git/config",
    ".codex/",
    ".agents/",
    ".pi/",
    "AGENTS.md",
    "AGENTS.override.md",
    "CLAUDE.md",
    ".github/instructions/",
    ".github/copilot-instructions.md",
    "GEMINI.md",
    ".c5t/",
];

fn home() -> PathBuf {
    let var = if cfg!(windows) { "USERPROFILE" } else { "HOME" };
    env::var_os(var)
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."))
}

fn env_path(name: &str) -> Option<PathBuf> {
    env::var_os(name)
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
}

/// Home folders where the harnesses keep settings, hooks, extensions and sign-in tokens.
pub fn config_dirs() -> Vec<PathBuf> {
    let h = home();
    let mut out = vec![
        h.join(".pi"),
        h.join(".agents"),
        env_path("CODEX_HOME").unwrap_or_else(|| h.join(".codex")),
        h.join(".gemini"),
        env_path("COPILOT_HOME").unwrap_or_else(|| h.join(".copilot")),
        h.join(".claude"),
    ];
    if let Some(p) = env_path("PI_CODING_AGENT_DIR") {
        out.push(p);
    }
    if cfg!(windows) {
        let data = env_path("PROGRAMDATA").unwrap_or_else(|| PathBuf::from(r"C:\ProgramData"));
        out.push(data.join("OpenAI").join("Codex"));
        out.push(data.join("GitHub").join("Copilot"));
    } else {
        out.push(PathBuf::from("/etc/codex"));
        out.push(PathBuf::from("/etc/github-copilot"));
    }
    out.into_iter().map(|p| absolute(&p)).collect()
}

/// os.path.normpath(os.path.abspath(p)): lexical, no symlinks followed.
pub fn absolute(p: &Path) -> PathBuf {
    let full = if p.is_absolute() {
        p.to_path_buf()
    } else {
        env::current_dir().unwrap_or_default().join(p)
    };
    let mut out = PathBuf::new();
    for c in full.components() {
        match c {
            Component::ParentDir => {
                if !matches!(
                    out.components().next_back(),
                    Some(Component::RootDir | Component::Prefix(_)) | None
                ) {
                    out.pop();
                }
            }
            Component::CurDir => {}
            other => out.push(other.as_os_str()),
        }
    }
    out
}

/// Path.resolve(strict=False), like os.path.realpath: symlinks are followed one part at a
/// time, so "link/.." means the parent of the link's target, as in Python.
fn resolve(p: &Path) -> PathBuf {
    let start = if p.is_absolute() {
        p.to_path_buf()
    } else {
        env::current_dir().unwrap_or_default().join(p)
    };
    let mut todo: Vec<std::ffi::OsString> = Vec::new();
    let mut out = PathBuf::new();
    for c in start.components() {
        match c {
            Component::Prefix(_) | Component::RootDir => out.push(c.as_os_str()),
            other => todo.push(other.as_os_str().to_os_string()),
        }
    }
    todo.reverse();
    let mut hops = 0;
    while let Some(part) = todo.pop() {
        if part == "." {
            continue;
        }
        if part == ".." {
            out.pop();
            continue;
        }
        let next = out.join(&part);
        match std::fs::read_link(&next) {
            Ok(target) if hops < 40 => {
                hops += 1;
                let mut parts: Vec<std::ffi::OsString> = Vec::new();
                if target.is_absolute() {
                    out = PathBuf::new();
                    for c in target.components() {
                        match c {
                            Component::Prefix(_) | Component::RootDir => out.push(c.as_os_str()),
                            other => parts.push(other.as_os_str().to_os_string()),
                        }
                    }
                } else {
                    parts = target
                        .components()
                        .map(|c| c.as_os_str().to_os_string())
                        .collect();
                }
                todo.extend(parts.into_iter().rev());
            }
            _ => out = next,
        }
    }
    out
}

fn expand_user(raw: &str) -> PathBuf {
    if raw == "~" {
        return home();
    }
    if let Some(rest) = raw.strip_prefix("~/").or_else(|| raw.strip_prefix("~\\")) {
        return home().join(rest);
    }
    PathBuf::from(raw)
}

fn full(raw: &str, cwd: &Path) -> PathBuf {
    let p = expand_user(raw);
    resolve(&if p.is_absolute() { p } else { cwd.join(p) })
}

fn inside(path: &Path, folder: &Path) -> bool {
    path.starts_with(folder)
}

fn posix(p: &Path) -> String {
    p.to_string_lossy().replace('\\', "/")
}

/// fnmatch.fnmatchcase: * any run, ? one char, [..] a set; case-sensitive.
pub fn fnmatch(name: &str, pattern: &str) -> bool {
    fn go(n: &[char], p: &[char]) -> bool {
        match p.first() {
            None => n.is_empty(),
            Some('*') => (0..=n.len()).any(|i| go(&n[i..], &p[1..])),
            Some('?') => !n.is_empty() && go(&n[1..], &p[1..]),
            Some('[') => match p.iter().position(|&c| c == ']') {
                Some(end) if end > 1 && !n.is_empty() => {
                    let set = &p[1..end];
                    let (neg, set) = if set[0] == '!' {
                        (true, &set[1..])
                    } else {
                        (false, set)
                    };
                    (in_set(set, n[0]) != neg) && go(&n[1..], &p[end + 1..])
                }
                _ => !n.is_empty() && n[0] == '[' && go(&n[1..], &p[1..]),
            },
            Some(c) => !n.is_empty() && n[0] == *c && go(&n[1..], &p[1..]),
        }
    }
    go(
        &name.chars().collect::<Vec<_>>(),
        &pattern.chars().collect::<Vec<_>>(),
    )
}

fn in_set(set: &[char], c: char) -> bool {
    let mut i = 0;
    while i < set.len() {
        if i + 2 < set.len() && set[i + 1] == '-' {
            if set[i] <= c && c <= set[i + 2] {
                return true;
            }
            i += 3;
        } else {
            if set[i] == c {
                return true;
            }
            i += 1;
        }
    }
    false
}

/// protected.is_protected.
pub fn is_protected(rel: &str, patterns: &[&str]) -> bool {
    let path = rel.replace('\\', "/");
    let path = path.strip_prefix("./").unwrap_or(&path).to_string();
    let name = path.rsplit('/').next().unwrap_or(&path);
    patterns.iter().any(|pat| {
        if pat.ends_with('/') {
            path.starts_with(pat) || format!("/{path}").contains(&format!("/{pat}"))
        } else if pat.contains('/') {
            fnmatch(&path, pat) || fnmatch(&path, &format!("*/{pat}"))
        } else {
            fnmatch(name, pat)
        }
    })
}

struct Guard {
    cwd: PathBuf,
    dirs: Vec<PathBuf>,
    files: Vec<PathBuf>,
}

/// Why the call must be denied before the hook is asked; empty when the hook decides.
pub fn refusal(call: &Map<String, Value>, guarded_files: &[String], dirs: Vec<PathBuf>) -> String {
    let cwd_raw = if truthy(call.get("cwd")) {
        py_str(call.get("cwd").unwrap())
    } else {
        ".".into()
    };
    let cwd = absolute(Path::new(&cwd_raw));
    let files = guarded_files
        .iter()
        .filter(|f| !f.is_empty())
        .map(|f| full(f, &cwd))
        .collect();
    let guard = Guard { cwd, dirs, files };
    let kind = call
        .get("kind")
        .and_then(Value::as_str)
        .unwrap_or("other")
        .to_string();
    if let Some(Value::Array(paths)) = call.get("paths") {
        for raw in paths {
            let reason = path_refusal(&py_str(raw), &kind, &guard);
            if !reason.is_empty() {
                return reason;
            }
        }
    }
    match call.get("command") {
        Some(c) if kind == "exec" && truthy(Some(c)) => command_refusal(&py_str(c), &guard),
        _ => String::new(),
    }
}

fn path_refusal(raw: &str, kind: &str, g: &Guard) -> String {
    let f = full(raw, &g.cwd);
    if g.files.contains(&f) {
        return format!("{raw}: the hook and its shim can't be touched by the agent");
    }
    if g.dirs
        .iter()
        .any(|d| inside(&f, d) || inside(&f, &resolve(d)))
    {
        return format!("{raw}: harness config and sign-in folder");
    }
    if kind != "read" && is_protected(&posix(&f), HARNESS_CONFIG) {
        return format!("{raw}: harness config or instruction file");
    }
    String::new()
}

fn command_refusal(command: &str, g: &Guard) -> String {
    let text = command.replace('\\', "/").to_lowercase();
    let hit = g
        .dirs
        .iter()
        .chain(g.files.iter())
        .any(|p| text.contains(&posix(p).to_lowercase()));
    if hit || SHELL_HINTS.is_match(command) {
        return "command names a harness config, instruction file or the hook itself".into();
    }
    String::new()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fnmatch_like_python() {
        assert!(fnmatch(
            ".claude/settings.local.json",
            ".claude/settings*.json"
        ));
        assert!(fnmatch("a/b", "*"));
        assert!(fnmatch("x1", "x[0-9]") && fnmatch("x1", "x[1]") && !fnmatch("x1", "x[!0-9]"));
        assert!(!fnmatch("AGENTS.md", "agents.md"));
    }

    #[test]
    fn protected_like_python() {
        assert!(is_protected(
            "/home/p/repo/.codex/config.toml",
            HARNESS_CONFIG
        ));
        assert!(is_protected("repo/AGENTS.md", HARNESS_CONFIG));
        assert!(is_protected("/r/.claude/settings.json", HARNESS_CONFIG));
        assert!(!is_protected("/r/src/main.py", HARNESS_CONFIG));
    }
}

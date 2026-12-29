//! Reads ui.toml: where receipts, Anexo A, book check, traces, ops, decision and diff come from.
//!
//! Reads ui.toml: the sections and keys in `ui.example.toml`; unknown keys are refused.
//! Commands are argv lists, never a shell line. Relative paths start at the file's folder.

use serde::Deserialize;
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

/// Canonical receipt field -> name in the receipt (receipt v2 defaults).
pub const FIELDS: [&str; 17] = [
    "claim_id",
    "claim",
    "layer",
    "method",
    "verdict",
    "reason",
    "tool",
    "tool_version",
    "input_sha256",
    "criterion_sha256",
    "toolchain_sha256",
    "reproduce",
    "number_origin",
    "value",
    "unit",
    "limit",
    "receipt_sha256",
];

#[derive(Debug, Clone, Default, PartialEq)]
pub struct Source {
    pub path: Option<PathBuf>,
    pub command: Vec<String>,
}

impl Source {
    fn build(base: &Path, path: Option<String>, command: Option<Vec<String>>) -> Option<Source> {
        let source = Source {
            path: resolve(base, path),
            command: command.unwrap_or_default(),
        };
        (source.path.is_some() || !source.command.is_empty()).then_some(source)
    }
}

#[derive(Debug, Clone, Default)]
pub struct Config {
    pub receipts: Option<PathBuf>,
    pub receipts_command: Vec<String>,
    pub annex_csv: Option<PathBuf>,
    pub book: Option<PathBuf>,
    pub decisions: Option<PathBuf>,
    pub gallery: Option<PathBuf>,
    pub fields: BTreeMap<String, String>,
    pub image_mode: String,
    pub viewer: Vec<String>,
    pub herdr_bin: String,
    pub state: Option<PathBuf>,
    pub ops: BTreeMap<String, Source>,
    pub decision: Option<Source>,
    pub diff: Option<Source>,
}

#[derive(Deserialize, Default)]
#[serde(deny_unknown_fields)]
struct Data {
    receipts: Option<String>,
    receipts_command: Option<Vec<String>>,
    annex_csv: Option<String>,
    book: Option<String>,
    decisions: Option<String>,
    gallery: Option<String>,
}

#[derive(Deserialize, Default)]
#[serde(deny_unknown_fields)]
struct Images {
    mode: Option<String>,
    viewer: Option<Vec<String>>,
}

#[derive(Deserialize, Default)]
#[serde(deny_unknown_fields)]
struct Herdr {
    bin: Option<String>,
    state: Option<String>,
}

#[derive(Deserialize, Default)]
#[serde(deny_unknown_fields)]
struct Ops {
    overview: Option<String>,
    overview_command: Option<Vec<String>>,
    handoffs: Option<String>,
    handoffs_command: Option<Vec<String>>,
    tokens: Option<String>,
    tokens_command: Option<Vec<String>>,
}

#[derive(Deserialize, Default)]
#[serde(deny_unknown_fields)]
struct Decision {
    status: Option<String>,
    status_command: Option<Vec<String>>,
}

#[derive(Deserialize, Default)]
#[serde(deny_unknown_fields)]
struct Diff {
    file: Option<String>,
    command: Option<Vec<String>>,
}

#[derive(Deserialize, Default)]
#[serde(deny_unknown_fields)]
struct Raw {
    #[serde(default)]
    data: Data,
    #[serde(default)]
    fields: BTreeMap<String, String>,
    #[serde(default)]
    images: Images,
    #[serde(default)]
    herdr: Herdr,
    #[serde(default)]
    ops: Ops,
    #[serde(default)]
    decision: Decision,
    #[serde(default)]
    diff: Diff,
}

pub const IMAGE_MODES: [&str; 3] = ["viewer", "inline", "off"];

fn resolve(base: &Path, value: Option<String>) -> Option<PathBuf> {
    let text = value.filter(|v| !v.is_empty())?;
    let path = PathBuf::from(text);
    Some(if path.is_absolute() {
        path
    } else {
        base.join(path)
    })
}

fn field_map(given: BTreeMap<String, String>) -> Result<BTreeMap<String, String>, String> {
    let mut out: BTreeMap<String, String> = FIELDS
        .iter()
        .map(|f| (f.to_string(), f.to_string()))
        .collect();
    for (key, value) in given {
        if !FIELDS.contains(&key.as_str()) {
            return Err(format!("unknown key(s) in [fields]: {key}"));
        }
        out.insert(key, value);
    }
    Ok(out)
}

fn ops_sources(base: &Path, ops: Ops) -> BTreeMap<String, Source> {
    let parts = [
        ("overview", ops.overview, ops.overview_command),
        ("handoffs", ops.handoffs, ops.handoffs_command),
        ("tokens", ops.tokens, ops.tokens_command),
    ];
    parts
        .into_iter()
        .filter_map(|(name, path, cmd)| {
            Source::build(base, path, cmd).map(|s| (name.to_string(), s))
        })
        .collect()
}

/// Parse ui.toml text; relative paths are taken from `base`.
pub fn from_str(text: &str, base: &Path) -> Result<Config, String> {
    let raw: Raw = toml::from_str(text).map_err(|e| e.message().to_string())?;
    let mode = raw.images.mode.unwrap_or_else(|| "viewer".into());
    if !IMAGE_MODES.contains(&mode.as_str()) {
        return Err(format!("[images] mode must be one of {IMAGE_MODES:?}"));
    }
    Ok(Config {
        receipts: resolve(base, raw.data.receipts),
        receipts_command: raw.data.receipts_command.unwrap_or_default(),
        annex_csv: resolve(base, raw.data.annex_csv),
        book: resolve(base, raw.data.book),
        decisions: resolve(base, raw.data.decisions),
        gallery: resolve(base, raw.data.gallery),
        fields: field_map(raw.fields)?,
        image_mode: mode,
        viewer: raw.images.viewer.unwrap_or_default(),
        herdr_bin: raw.herdr.bin.unwrap_or_default(),
        state: resolve(base, raw.herdr.state),
        ops: ops_sources(base, raw.ops),
        decision: Source::build(base, raw.decision.status, raw.decision.status_command),
        diff: Source::build(base, raw.diff.file, raw.diff.command),
    })
}

/// Read a ui.toml file.
pub fn load(path: &Path) -> Result<Config, String> {
    let text = std::fs::read_to_string(path).map_err(|e| format!("{}: {e}", path.display()))?;
    let base = path.parent().map(Path::to_path_buf).unwrap_or_default();
    let base = std::fs::canonicalize(&base).unwrap_or(base);
    from_str(&text, &base)
}

/// --config, else C5T_UI_CONFIG, else ./ui.toml, else ui.toml in Herdr's plugin config folder.
pub fn find(given: Option<&str>) -> Result<PathBuf, String> {
    let herdr = std::env::var("HERDR_PLUGIN_CONFIG_DIR")
        .ok()
        .map(|d| PathBuf::from(d).join("ui.toml"));
    if given.is_none() && std::env::var("C5T_UI_CONFIG").is_err() && !Path::new("ui.toml").is_file()
    {
        if let Some(path) = herdr.filter(|p| p.is_file()) {
            return Ok(path);
        }
    }
    let env = std::env::var("C5T_UI_CONFIG").unwrap_or_default();
    let name = given
        .map(str::to_string)
        .filter(|s| !s.is_empty())
        .unwrap_or(if env.is_empty() {
            "ui.toml".into()
        } else {
            env
        });
    let path = PathBuf::from(name);
    if path.is_file() {
        Ok(path)
    } else {
        Err(format!(
            "config not found: {} (copy ui.example.toml)",
            path.display()
        ))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn relative_paths_and_defaults() {
        let cfg = from_str(
            "[data]\nreceipts = \"r\"\n[ops]\ntokens_command = [\"c5t-core\"]\n",
            Path::new("/base"),
        )
        .unwrap();
        assert_eq!(cfg.receipts, Some(PathBuf::from("/base/r")));
        assert_eq!(cfg.image_mode, "viewer");
        assert_eq!(cfg.ops["tokens"].command, vec!["c5t-core"]);
        assert!(!cfg.ops.contains_key("overview"));
        assert_eq!(cfg.fields["verdict"], "verdict");
    }

    #[test]
    fn refuses_unknown_and_shell_lines() {
        assert!(from_str("[data]\nsqlite = \"m.db\"\n", Path::new("/")).is_err());
        assert!(from_str("[nope]\n", Path::new("/")).is_err());
        assert!(
            from_str(
                "[ops]\ntokens_command = \"c5t-core calls\"\n",
                Path::new("/")
            )
            .is_err()
        );
        assert!(from_str("[fields]\nbogus = \"x\"\n", Path::new("/")).is_err());
        assert!(from_str("[images]\nmode = \"huge\"\n", Path::new("/")).is_err());
    }

    #[test]
    fn field_override() {
        let cfg = from_str("[fields]\nverdict = \"status\"\n", Path::new("/")).unwrap();
        assert_eq!(cfg.fields["verdict"], "status");
    }
}

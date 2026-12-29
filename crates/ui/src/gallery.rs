//! Lists the trace pictures, pages and Rerun recordings of a run folder for the gallery screen.

use std::path::{Path, PathBuf};

#[derive(Debug, Clone, PartialEq)]
pub struct Entry {
    pub path: PathBuf,
    pub name: String,
    pub kind: &'static str,
    pub size: u64,
}

pub fn kind(path: &Path) -> Option<&'static str> {
    match path.extension()?.to_str()?.to_lowercase().as_str() {
        "png" | "jpg" | "jpeg" | "svg" => Some("picture"),
        "html" => Some("page"),
        "rrd" => Some("rerun recording"),
        _ => None,
    }
}

/// Every gallery file under `folder`, by path; a missing folder gives an empty list.
pub fn scan(folder: Option<&Path>) -> Vec<Entry> {
    let Some(folder) = folder.filter(|f| f.is_dir()) else {
        return vec![];
    };
    let mut out = vec![];
    let mut stack = vec![folder.to_path_buf()];
    while let Some(dir) = stack.pop() {
        for item in std::fs::read_dir(&dir).into_iter().flatten().flatten() {
            let path = item.path();
            if path.is_dir() {
                stack.push(path);
            } else if let Some(k) = kind(&path) {
                let name = path
                    .strip_prefix(folder)
                    .unwrap_or(&path)
                    .to_string_lossy()
                    .replace('\\', "/");
                let size = item.metadata().map(|m| m.len()).unwrap_or(0);
                out.push(Entry {
                    path,
                    name,
                    kind: k,
                    size,
                });
            }
        }
    }
    out.sort_by(|a, b| a.path.cmp(&b.path));
    out
}

/// The list line for one gallery file.
pub fn label(e: &Entry) -> String {
    format!("{}  ({}, {} KB)", e.name, e.kind, (e.size / 1024).max(1))
}

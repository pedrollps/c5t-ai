//! Splits a unified diff into files and hunks for the blind diff review; counts +/- lines.

use crate::config::Config;
use crate::source::read_text;

#[derive(Debug, Clone, PartialEq, Default)]
pub struct FileDiff {
    pub path: String,
    pub lines: Vec<String>,
}

impl FileDiff {
    pub fn added(&self) -> usize {
        self.lines.iter().filter(|l| l.starts_with('+')).count()
    }
    pub fn removed(&self) -> usize {
        self.lines.iter().filter(|l| l.starts_with('-')).count()
    }
    pub fn label(&self) -> String {
        format!("{}  +{} -{}", self.path, self.added(), self.removed())
    }
}

#[derive(Debug, Clone, PartialEq, Default)]
pub struct DiffView {
    pub files: Vec<FileDiff>,
    pub errors: Vec<String>,
}

fn header_path(line: &str) -> String {
    let name = line[4..].split('\t').next().unwrap_or("").trim();
    name.strip_prefix("a/")
        .or_else(|| name.strip_prefix("b/"))
        .unwrap_or(name)
        .to_string()
}

/// One FileDiff per `+++` header; lines before the first header are ignored.
pub fn parse(text: &str) -> Vec<FileDiff> {
    let mut files: Vec<FileDiff> = vec![];
    let mut old = String::new();
    for line in text.lines() {
        if line.starts_with("--- ") {
            old = header_path(line);
        } else if line.starts_with("+++ ") {
            let new = header_path(line);
            files.push(FileDiff {
                path: if new == "/dev/null" { old.clone() } else { new },
                lines: vec![],
            });
        } else if let Some(file) = files.last_mut() {
            if line.starts_with(['@', '+', '-', ' ', '\\']) {
                file.lines.push(line.to_string());
            }
        }
    }
    files
}

pub fn load(config: &Config) -> DiffView {
    let Some(source) = &config.diff else {
        return DiffView::default();
    };
    match read_text(source) {
        Ok(text) => DiffView {
            files: parse(&text),
            errors: vec![],
        },
        Err(e) => DiffView {
            files: vec![],
            errors: vec![format!("diff: {e}")],
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn new_and_deleted_files() {
        let text = "preamble\n--- /dev/null\n+++ b/src/new.py\n@@ -0,0 +1 @@\n+x = 1\n--- a/src/old.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-y = 2\n";
        let files = parse(text);
        assert_eq!(
            files.iter().map(|f| f.path.as_str()).collect::<Vec<_>>(),
            ["src/new.py", "src/old.py"]
        );
        assert_eq!((files[0].added(), files[1].removed()), (1, 1));
        assert_eq!(files[1].label(), "src/old.py  +0 -1");
    }
}

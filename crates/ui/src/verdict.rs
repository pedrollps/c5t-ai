//! The result words the screens show, and how a row's result is the worst of its layers.

use std::fmt;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum Verdict {
    Fail,
    Indeterminate,
    Hypothesis,
    Skipped,
    Pass,
}

/// Worst first (plan section 7; PC check 3 confirms it against the annex code).
pub const SEVERITY: [Verdict; 5] = [
    Verdict::Fail,
    Verdict::Indeterminate,
    Verdict::Hypothesis,
    Verdict::Skipped,
    Verdict::Pass,
];

impl Verdict {
    pub fn word(self) -> &'static str {
        match self {
            Verdict::Pass => "PASS",
            Verdict::Fail => "FAIL",
            Verdict::Indeterminate => "INDETERMINATE",
            Verdict::Skipped => "SKIPPED",
            Verdict::Hypothesis => "HYPOTHESIS",
        }
    }
}

impl fmt::Display for Verdict {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.word())
    }
}

/// Read a result word; anything unknown or missing becomes INDETERMINATE, never PASS.
pub fn parse(word: Option<&str>) -> Verdict {
    let text = word.unwrap_or("").trim().to_uppercase();
    match text.as_str() {
        "PASS" => Verdict::Pass,
        "FAIL" => Verdict::Fail,
        "SKIPPED" => Verdict::Skipped,
        "HYPOTHESIS" | "HIPÓTESE" | "HIPOTESE" => Verdict::Hypothesis,
        _ => Verdict::Indeterminate,
    }
}

/// The worst verdict of a group; an empty group is a HYPOTHESIS (nothing backs it).
pub fn worst(verdicts: impl IntoIterator<Item = Verdict>) -> Verdict {
    verdicts.into_iter().min().unwrap_or(Verdict::Hypothesis)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_and_worst() {
        assert_eq!(parse(Some(" pass ")), Verdict::Pass);
        assert_eq!(parse(Some("hipótese")), Verdict::Hypothesis);
        assert_eq!(parse(Some("great")), Verdict::Indeterminate);
        assert_eq!(parse(None), Verdict::Indeterminate);
        assert_eq!(worst([Verdict::Pass, Verdict::Skipped]), Verdict::Skipped);
        assert_eq!(worst([Verdict::Pass, Verdict::Fail]), Verdict::Fail);
        assert_eq!(worst([]), Verdict::Hypothesis);
        assert_eq!(SEVERITY[0].to_string(), "FAIL");
    }
}

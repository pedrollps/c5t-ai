//! c5t index word counting in Rust: the top keywords of a text, the same list as Python's words.keywords.
use pyo3::prelude::*;
use std::collections::HashMap;
use unicode_normalization::char::canonical_combining_class;
use unicode_normalization::UnicodeNormalization;

const STOP: &[&str] = &[
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for", "from", "has",
    "have", "how", "i", "in", "is", "it", "its", "of", "on", "or", "our", "that", "the", "their",
    "this", "to", "was", "we", "what", "when", "where", "which", "who", "why", "will", "with",
    "you", "your", "o", "os", "de", "da", "das", "dos", "e", "em", "no", "na", "nos", "nas", "um",
    "uma", "para", "por", "com", "que", "qual", "quais", "onde", "como", "se", "ao", "aos", "pelo",
    "pela", "foi", "ser", "esta", "tem",
];

fn alnum(b: u8) -> bool {
    b.is_ascii_lowercase() || b.is_ascii_digit()
}

fn inner(b: u8) -> bool {
    alnum(b) || b == b'_' || b == b'.' || b == b'-'
}

/// Count the words the Python pattern [a-z0-9][a-z0-9_.-]*[a-z0-9]|[a-z0-9] finds in lowered text.
fn raw_counts(lowered: &str) -> HashMap<&str, u64> {
    let bytes = lowered.as_bytes();
    let mut counts: HashMap<&str, u64> = HashMap::new();
    let mut i = 0;
    while i < bytes.len() {
        if !alnum(bytes[i]) {
            i += 1;
            continue;
        }
        let mut j = i + 1;
        let mut last = i;
        while j < bytes.len() && inner(bytes[j]) {
            if alnum(bytes[j]) {
                last = j;
            }
            j += 1;
        }
        *counts.entry(&lowered[i..=last]).or_insert(0) += 1;
        i = last + 1;
    }
    counts
}

/// Lower case with accents off, as Python's words.fold: NFKD, then drop combining marks.
fn fold(text: &str) -> String {
    let low = text.to_lowercase();
    if low.is_ascii() {
        return low;
    }
    low.nfkd()
        .filter(|c| canonical_combining_class(*c) == 0)
        .collect()
}

fn top_words(text: &str, top: usize) -> Vec<String> {
    let lowered = fold(text);
    let mut counts = raw_counts(&lowered);
    for w in STOP {
        counts.remove(w);
    }
    let mut out: HashMap<String, u64> = HashMap::with_capacity(counts.len());
    for (raw, n) in counts {
        let b = raw.as_bytes();
        let folded = if b.len() > 3 && b[b.len() - 1] == b's' && b[b.len() - 2] != b's' {
            &raw[..raw.len() - 1]
        } else {
            raw
        };
        *out.entry(folded.to_string()).or_insert(0) += n;
    }
    let mut ranked: Vec<(String, u64)> = out.into_iter().collect();
    ranked.sort_unstable_by(|a, b| b.1.cmp(&a.1).then_with(|| a.0.cmp(&b.0)));
    ranked.truncate(top);
    ranked.into_iter().map(|(w, _)| w).collect()
}

/// keywords(text, top) -> the top most frequent search words, ties broken alphabetically.
#[pyfunction]
fn keywords(py: Python<'_>, text: &str, top: usize) -> Vec<String> {
    py.detach(|| top_words(text, top))
}

#[pymodule]
fn c5t_index_words(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(keywords, m)?)
}

#[cfg(test)]
mod tests {
    use super::top_words;

    #[test]
    fn counts_fold_plurals_and_drop_stop_words() {
        let text = "The gears and the gear: gear ratios, a ratio. The belt slips; belts slip.";
        assert_eq!(top_words(text, 3), vec!["gear", "belt", "ratio"]);
    }

    #[test]
    fn ties_go_alphabetically_and_top_cuts() {
        assert_eq!(top_words("zeta alpha beta", 2), vec!["alpha", "beta"]);
        assert!(top_words("", 5).is_empty());
    }

    #[test]
    fn accents_fold_so_portuguese_words_stay_whole() {
        assert_eq!(
            top_words("Tensão tensão tensao corrente", 1),
            vec!["tensao"]
        );
        assert_eq!(top_words("está é foi ação", 5), vec!["acao"]);
    }

    #[test]
    fn numbers_dots_and_dashes_stay_inside_words() {
        let got = top_words("v1.2 V1.2 ecvt-sim ecvt-sim 12V", 2);
        assert_eq!(got, vec!["ecvt-sim", "v1.2"]);
    }
}

//! Loads everything the screens show in one go; load errors become messages, not crashes.

use crate::annex::{self, AnnexRow};
use crate::book::{self, BookItem};
use crate::config::Config;
use crate::diffview::{self, DiffView};
use crate::gallery::{self, Entry};
use crate::meeting::{self, MeetingView};
use crate::ops::{self, Ops};
use crate::receipts::{self, Receipt};
use std::collections::BTreeMap;

#[derive(Debug, Clone, Default)]
pub struct Data {
    pub receipts: Vec<Receipt>,
    pub rows: Vec<AnnexRow>,
    pub items: Vec<BookItem>,
    pub answers: BTreeMap<String, String>,
    pub entries: Vec<Entry>,
    pub ops: Ops,
    pub meeting: MeetingView,
    pub diff: DiffView,
    pub errors: Vec<String>,
}

impl Data {
    /// The receipts of one claim, or all of them for None.
    pub fn receipts_for(&self, claim_id: Option<&str>) -> Vec<Receipt> {
        self.receipts
            .iter()
            .filter(|r| claim_id.is_none_or(|c| r.claim_id == c))
            .cloned()
            .collect()
    }
}

fn keep<T: Default>(errors: &mut Vec<String>, label: &str, result: Result<T, String>) -> T {
    result.unwrap_or_else(|e| {
        errors.push(format!("{label}: {e}"));
        T::default()
    })
}

pub fn load(config: &Config) -> Data {
    let mut d = Data::default();
    d.receipts = keep(&mut d.errors, "receipts", receipts::load(config));
    d.rows = keep(
        &mut d.errors,
        "Anexo A",
        annex::build(config.annex_csv.as_deref(), &d.receipts),
    );
    if let Some(path) = &config.book {
        d.items = keep(&mut d.errors, "book check", book::load(path));
    }
    if let Some(path) = &config.decisions {
        d.answers = keep(&mut d.errors, "answers", book::latest(path));
    }
    d.entries = gallery::scan(config.gallery.as_deref());
    d.ops = ops::load(config);
    d.errors.extend(d.ops.errors.clone());
    d.meeting = meeting::load(config);
    d.errors.extend(d.meeting.errors.clone());
    d.diff = diffview::load(config);
    d.errors.extend(d.diff.errors.clone());
    d
}

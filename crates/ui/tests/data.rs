//! The data side on the fixture: rows, cards, book items, ops, meeting and diff.

mod common;

use c5t_ui::app::Screen;
use c5t_ui::{book, config, data, notify, print};
use std::path::Path;

#[test]
fn fixture_loads_without_errors() {
    let tmp = tempfile::tempdir().unwrap();
    let d = data::load(&common::cfg(&common::fx(&tmp)));
    assert!(d.errors.is_empty(), "{:?}", d.errors);
    assert_eq!(d.rows.len(), 5);
    assert_eq!(d.ops.handoffs.len(), 2);
    assert_eq!(d.meeting.options.len(), 3);
    assert_eq!(d.diff.files.len(), 2);
    assert!(!d.items.is_empty() && !d.entries.is_empty());
}

#[test]
fn annex_rows_match_the_python_ui() {
    let tmp = tempfile::tempdir().unwrap();
    let d = data::load(&common::cfg(&common::fx(&tmp)));
    let text = print::lines(Screen::Annex, &d).join("\n");
    assert!(text.contains("FX-RC/tau-value\t") && text.contains("HYPOTHESIS"));
    let json: serde_json::Value = serde_json::from_str(&print::annex_json(&d)).unwrap();
    let results: Vec<&str> = json["rows"]
        .as_array()
        .unwrap()
        .iter()
        .map(|r| r["result"].as_str().unwrap())
        .collect();
    assert!(results.contains(&"PASS") && results.contains(&"FAIL"));
}

#[test]
fn every_view_prints() {
    let tmp = tempfile::tempdir().unwrap();
    let d = data::load(&common::cfg(&common::fx(&tmp)));
    let want = [
        (Screen::Evidence, "Limit of proof"),
        (Screen::Book, "BOOK-1"),
        (Screen::Gallery, "step-response.png"),
        (Screen::Ops, "FX-RC/overshoot\tON\t3/3"),
        (Screen::Decision, "M1: Which damping ratio"),
        (Screen::Diff, "src/fxbug/rc.py  +1 -1"),
    ];
    for (screen, text) in want {
        assert!(
            print::lines(screen, &d).join("\n").contains(text),
            "{screen:?}"
        );
    }
}

#[test]
fn changed_crop_is_refused_and_answers_append() {
    let tmp = tempfile::tempdir().unwrap();
    let root = common::fx(&tmp);
    let items = book::load(&root.join("book/book-check.json")).unwrap();
    let answers = root.join("book/decisions.jsonl");
    book::record(
        &items[0],
        book::Choice::Matches,
        &answers,
        "2026-12-23T00:00:00+00:00",
    )
    .unwrap();
    book::record(
        &items[0],
        book::Choice::DoesNotMatch,
        &answers,
        "2026-12-23T00:00:01+00:00",
    )
    .unwrap();
    assert_eq!(
        book::latest(&answers).unwrap()[&items[0].item_id],
        "does_not_match"
    );
    std::fs::write(&items[0].crop, b"changed").unwrap();
    assert!(
        book::record(&items[0], book::Choice::Matches, &answers, "t")
            .unwrap_err()
            .contains("changed since")
    );
}

#[test]
fn broken_sources_become_messages() {
    let tmp = tempfile::tempdir().unwrap();
    let root = common::fx(&tmp);
    std::fs::write(root.join("ops/tokens.json"), "{\"totals\": [1]}").unwrap();
    std::fs::write(root.join("decision/status.json"), "{\"meeting\": \"M\"}").unwrap();
    let d = data::load(&common::cfg(&root));
    assert!(
        d.errors
            .iter()
            .any(|e| e == "ops tokens: expected dict under 'totals'")
    );
    assert!(d.errors.iter().any(|e| e.contains("not a meeting status")));
    assert_eq!(d.ops.handoffs.len(), 2); // the other parts still load
}

#[test]
fn notify_announces_new_fails_once() {
    let tmp = tempfile::tempdir().unwrap();
    let root = common::fx(&tmp);
    let d = data::load(&common::cfg(&root));
    let log = tmp.path().join("herdr.log");
    #[cfg(windows)]
    let fake = {
        let file = tmp.path().join("herdr.cmd");
        std::fs::write(
            &file,
            format!("@echo %~1 %~2 %~3 >> \"{}\"\r\n", log.display()),
        )
        .unwrap();
        file
    };
    #[cfg(unix)]
    let fake = {
        use std::os::unix::fs::PermissionsExt;
        let file = tmp.path().join("herdr");
        std::fs::write(
            &file,
            format!("#!/bin/sh\necho \"$@\" >> \"{}\"\n", log.display()),
        )
        .unwrap();
        std::fs::set_permissions(&file, std::fs::Permissions::from_mode(0o700)).unwrap();
        file
    };
    let state = tmp.path().join("state/fails.json");
    let first = notify::check(&d.receipts, &state, fake.to_str().unwrap()).unwrap();
    assert!(!first.is_empty());
    assert!(
        notify::check(&d.receipts, &state, fake.to_str().unwrap())
            .unwrap()
            .is_empty()
    );
    assert!(
        std::fs::read_to_string(&log)
            .unwrap()
            .starts_with("notification show c5t:")
    );
}

#[test]
fn example_config_loads() {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("ui.example.toml");
    let cfg = config::load(&path).unwrap();
    assert_eq!(cfg.image_mode, "viewer");
}

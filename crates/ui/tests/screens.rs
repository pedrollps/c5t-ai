//! The screens, drawn headless with ratatui's TestBackend and driven by keys.

mod common;

use c5t_ui::app::Screen;
use crossterm::event::KeyCode;

#[test]
fn annex_enter_opens_the_claim_and_esc_goes_back() {
    let tmp = tempfile::tempdir().unwrap();
    let mut app = common::app(&common::fx(&tmp), Screen::Annex);
    assert!(common::render(&app).contains("Resultado"));
    let target = app.data.rows[2].claim_id.clone();
    app.key(KeyCode::Down);
    app.key(KeyCode::Down);
    app.key(KeyCode::Enter);
    assert_eq!(app.screen, Screen::Evidence);
    assert_eq!(app.evidence_claim.as_deref(), Some(target.as_str()));
    assert!(common::render(&app).contains(&format!("Evidence: {target}")));
    app.key(KeyCode::Char('c'));
    assert!(
        app.clipboard
            .as_deref()
            .unwrap_or("")
            .starts_with("c5t verify")
    );
    app.key(KeyCode::Esc);
    assert_eq!(app.screen, Screen::Annex);
}

#[test]
fn hypothesis_row_has_no_card() {
    let tmp = tempfile::tempdir().unwrap();
    let mut app = common::app(&common::fx(&tmp), Screen::Annex);
    app.show_evidence("FX-RC/energy");
    assert!(common::render(&app).contains("no receipt, so this line is a HYPOTHESIS"));
    app.key(KeyCode::Char('c'));
    assert_eq!(app.status, "No reproduce command in these receipts.");
}

#[test]
fn book_answers_are_saved_and_shown() {
    let tmp = tempfile::tempdir().unwrap();
    let root = common::fx(&tmp);
    let mut app = common::app(&root, Screen::Book);
    app.key(KeyCode::Char('m'));
    assert!(app.status.ends_with("Matches saved."), "{}", app.status);
    assert!(common::render(&app).contains("[Matches]"));
    let saved = std::fs::read_to_string(root.join("book/decisions.jsonl")).unwrap();
    assert!(
        saved.contains("\"choice\":\"matches\"") && saved.contains("owner (c5t-ui book screen)")
    );
    app.key(KeyCode::Char('v'));
    assert!(
        common::wait_for(&root.join("book/compare/compare-BOOK-1.html.opened")),
        "{}",
        app.status
    );
}

#[test]
fn gallery_enter_opens_the_viewer() {
    let tmp = tempfile::tempdir().unwrap();
    let mut app = common::app(&common::fx(&tmp), Screen::Gallery);
    let first = app.data.entries[0].path.clone();
    assert!(common::render(&app).contains("bode.html"));
    app.key(KeyCode::Enter);
    let mut marker = first.into_os_string();
    marker.push(".opened");
    assert!(
        common::wait_for(std::path::Path::new(&marker)),
        "{}",
        app.status
    );
}

#[test]
fn ops_decision_and_diff_show_their_data() {
    let tmp = tempfile::tempdir().unwrap();
    let root = common::fx(&tmp);
    let mut app = common::app(&root, Screen::Ops);
    let ops = common::render(&app);
    assert!(ops.contains("BREAKER_TRIP") && ops.contains("1 brake(s) on") && ops.contains('█'));
    app.key(KeyCode::Char('d'));
    let decision = common::render(&app);
    assert!(decision.contains("round 2 of 3") && decision.contains("ready: luna, qwen"));
    assert!(decision.contains("only the owner"));
    app.key(KeyCode::Char('f'));
    assert!(common::render(&app).contains("r_ohm * c_farad"));
    app.key(KeyCode::Down);
    assert!(common::render(&app).contains("2.0 * math.pi / 60.0"));
}

#[test]
fn reload_quit_and_book_keeps_v() {
    let tmp = tempfile::tempdir().unwrap();
    let mut app = common::app(&common::fx(&tmp), Screen::Annex);
    app.key(KeyCode::Char('r'));
    assert!(app.status.starts_with("Reloaded:"));
    app.key(KeyCode::Char('b'));
    app.key(KeyCode::Char('v')); // the book screen's own key, not a screen switch
    assert_eq!(app.screen, Screen::Book);
    app.key(KeyCode::Char('q'));
    assert!(app.quit);
}

#[test]
fn empty_config_screens_say_what_to_set() {
    let app = c5t_ui::app::App::new(
        c5t_ui::config::from_str("", std::path::Path::new("/")).unwrap(),
        Screen::Ops,
    );
    assert!(common::render(&app).contains("Nothing to show: set the [ops] sources"));
}

#[test]
fn x_outside_herdr_points_to_copy() {
    let tmp = tempfile::tempdir().unwrap();
    let mut app = common::app(&common::fx(&tmp), Screen::Annex);
    app.in_herdr = false;
    app.key(KeyCode::Enter);
    app.key(KeyCode::Char('x'));
    assert_eq!(
        app.status,
        "x runs it in a new pane only inside Herdr; press c to copy it."
    );
}

#[cfg(unix)]
#[test]
fn x_twice_runs_the_reproduce_line_in_a_new_pane() {
    let tmp = tempfile::tempdir().unwrap();
    let log = tmp.path().join("calls.log");
    let fake = tmp.path().join("herdr");
    let script = format!(
        "#!/bin/sh\necho \"$@\" >> {log}\n[ \"$2\" = split ] && printf '{{\"result\":{{\"pane\":{{\"pane_id\":\"w1:p9\"}}}}}}'\nexit 0\n",
        log = log.display()
    );
    std::fs::write(&fake, script).unwrap();
    std::process::Command::new("chmod")
        .args(["+x", fake.to_str().unwrap()])
        .status()
        .unwrap();
    let mut app = common::app(&common::fx(&tmp), Screen::Annex);
    app.in_herdr = true;
    app.config.herdr_bin = fake.to_string_lossy().to_string();
    app.key(KeyCode::Enter);
    app.key(KeyCode::Char('x'));
    assert!(
        app.status
            .starts_with("Press x again to run in a new Herdr pane: c5t verify")
    );
    assert!(!log.exists(), "nothing runs on the first press");
    app.key(KeyCode::Down); // any other key forgets the pending command
    app.key(KeyCode::Up);
    app.key(KeyCode::Char('x'));
    assert!(!log.exists());
    app.key(KeyCode::Char('x'));
    assert_eq!(app.status, "Running in pane w1:p9 (below).");
    let calls = std::fs::read_to_string(&log).unwrap();
    let lines: Vec<&str> = calls.lines().collect();
    assert!(lines[0].starts_with("pane split --current --direction down --no-focus"));
    assert!(lines[1].starts_with("pane run w1:p9 c5t verify"));
}

/// The screen drawn at a given width, as one string.
fn render_at(app: &c5t_ui::app::App, width: u16) -> String {
    use ratatui::{Terminal, backend::TestBackend};
    let mut term = Terminal::new(TestBackend::new(width, 50)).unwrap();
    term.draw(|f| c5t_ui::screens::draw(f, app)).unwrap();
    let buf = term.backend().buffer().clone();
    buf.content
        .chunks(usize::from(width))
        .map(|row| row.iter().map(|c| c.symbol()).collect::<String>())
        .collect::<Vec<_>>()
        .join("\n")
}

#[test]
fn ops_in_a_narrow_pane_cuts_lines_instead_of_wrapping() {
    let tmp = tempfile::tempdir().unwrap();
    let app = common::app(&common::fx(&tmp), Screen::Ops);
    let wide = render_at(&app, 160);
    assert!(wide.contains("only the owner lifts it"));
    let narrow = render_at(&app, 70);
    assert!(narrow.contains("Brake (lift: c5t-session reset --by owner)"));
    assert!(narrow.contains('…'), "long rows are cut with an ellipsis");
    assert!(narrow.contains("Tokens by"));
}

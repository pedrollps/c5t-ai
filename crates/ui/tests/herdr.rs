//! The Herdr side: the plugin manifest matches the screens, and the layout drives a fake herdr.

use c5t_ui::app::SCREENS;
use c5t_ui::herdr::LAYOUT;
#[cfg(unix)]
use c5t_ui::herdr::open_layout;
use std::path::Path;

fn manifest() -> toml::Value {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("herdr-plugin/herdr-plugin.toml");
    toml::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
}

#[test]
fn manifest_has_a_pane_per_screen_and_valid_ids() {
    let m = manifest();
    assert_eq!(m["id"].as_str(), Some("c5t.ui"));
    assert_eq!(m["min_herdr_version"].as_str(), Some("0.9.5"));
    let panes = m["panes"].as_array().unwrap();
    let ids: Vec<&str> = panes.iter().map(|p| p["id"].as_str().unwrap()).collect();
    for (name, _) in SCREENS {
        assert!(ids.contains(&name), "no pane for {name}");
    }
    panes.iter().for_each(check_pane);
    for step in LAYOUT {
        assert!(ids.contains(&step.entrypoint));
    }
    let actions: Vec<&str> = m["actions"]
        .as_array()
        .unwrap()
        .iter()
        .map(|a| a["id"].as_str().unwrap())
        .collect();
    assert_eq!(actions, ["layout", "notify-fails"]);
}

/// Ids Herdr accepts, a placement Herdr knows, and the command opens the screen of the same name.
fn check_pane(pane: &toml::Value) {
    let placements = ["overlay", "popup", "split", "tab", "zoomed"];
    let id = pane["id"].as_str().unwrap();
    let ok_id = id
        .chars()
        .all(|c| c.is_ascii_alphanumeric() || "-_:".contains(c));
    assert!(ok_id, "bad id {id}");
    assert!(placements.contains(&pane["placement"].as_str().unwrap()));
    let cmd: Vec<&str> = pane["command"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| v.as_str().unwrap())
        .collect();
    assert_eq!(cmd, ["bin/c5t-ui", id]);
}

#[cfg(unix)]
#[test]
fn layout_opens_four_panes_in_place() {
    let tmp = tempfile::tempdir().unwrap();
    let log = tmp.path().join("calls.log");
    let fake = tmp.path().join("herdr");
    let script = format!(
        "#!/bin/sh\necho \"$@\" >> {log}\nn=$(wc -l < {log})\nprintf '{{\"result\":{{\"plugin_pane\":{{\"pane\":{{\"pane_id\":\"p%s\"}}}}}}}}' \"$n\"\n",
        log = log.display()
    );
    std::fs::write(&fake, script).unwrap();
    std::process::Command::new("chmod")
        .args(["+x", fake.to_str().unwrap()])
        .status()
        .unwrap();
    let panes = open_layout(fake.to_str().unwrap(), "c5t.ui").unwrap();
    assert_eq!(panes, ["p1", "p2", "p3", "p4"]);
    let calls = std::fs::read_to_string(&log).unwrap();
    let lines: Vec<&str> = calls.lines().collect();
    assert!(lines[0].contains("--entrypoint annex --placement tab"));
    assert!(
        lines[1]
            .contains("--entrypoint evidence --placement split --target-pane p1 --direction right")
    );
    assert!(lines[2].contains("--target-pane p1 --direction down"));
    assert!(
        lines[3]
            .contains("--entrypoint decision --placement split --target-pane p2 --direction down")
    );
}

#[cfg(unix)]
#[test]
fn layout_stops_on_a_herdr_error() {
    let tmp = tempfile::tempdir().unwrap();
    let fake = tmp.path().join("herdr");
    std::fs::write(
        &fake,
        "#!/bin/sh\necho 'plugin_disabled: plugin c5t.ui is disabled' >&2\nexit 1\n",
    )
    .unwrap();
    std::process::Command::new("chmod")
        .args(["+x", fake.to_str().unwrap()])
        .status()
        .unwrap();
    let err = open_layout(fake.to_str().unwrap(), "c5t.ui").unwrap_err();
    assert_eq!(
        err,
        "annex pane: plugin_disabled: plugin c5t.ui is disabled"
    );
}

/// A fake herdr that logs its arguments and answers `pane split` like Herdr 0.9.5 does.
#[cfg(unix)]
fn fake_split_herdr(dir: &Path) -> (std::path::PathBuf, std::path::PathBuf) {
    let log = dir.join("calls.log");
    let fake = dir.join("herdr");
    let script = format!(
        "#!/bin/sh\nfor a in \"$@\"; do printf '[%s]' \"$a\" >> {log}; done\necho >> {log}\nif [ \"$2\" = split ]; then printf '{{\"id\":\"cli:pane:split\",\"result\":{{\"pane\":{{\"pane_id\":\"w1:p2\"}},\"type\":\"pane_info\"}}}}'; fi\n",
        log = log.display()
    );
    std::fs::write(&fake, script).unwrap();
    std::process::Command::new("chmod")
        .args(["+x", fake.to_str().unwrap()])
        .status()
        .unwrap();
    (fake, log)
}

#[cfg(unix)]
#[test]
fn run_in_new_pane_splits_then_runs_one_line() {
    use c5t_ui::herdr::run_in_new_pane;
    let tmp = tempfile::tempdir().unwrap();
    let (fake, log) = fake_split_herdr(tmp.path());
    let pane = run_in_new_pane(
        fake.to_str().unwrap(),
        "c5t verify 'a b' && echo ok",
        Some("/work"),
    )
    .unwrap();
    assert_eq!(pane, "w1:p2");
    let calls = std::fs::read_to_string(&log).unwrap();
    let lines: Vec<&str> = calls.lines().collect();
    assert_eq!(
        lines[0],
        "[pane][split][--current][--direction][down][--no-focus][--cwd][/work]"
    );
    assert_eq!(lines[1], "[pane][run][w1:p2][c5t verify 'a b' && echo ok]");
}

#[cfg(unix)]
#[test]
fn run_in_new_pane_reports_a_failed_split() {
    use c5t_ui::herdr::run_in_new_pane;
    let tmp = tempfile::tempdir().unwrap();
    let fake = tmp.path().join("herdr");
    std::fs::write(&fake, "#!/bin/sh\necho 'no current pane' >&2\nexit 1\n").unwrap();
    std::process::Command::new("chmod")
        .args(["+x", fake.to_str().unwrap()])
        .status()
        .unwrap();
    let err = run_in_new_pane(fake.to_str().unwrap(), "true", None).unwrap_err();
    assert_eq!(err, "herdr pane split: no current pane");
}

#[cfg(unix)]
#[test]
fn agents_come_from_herdr_pane_list() {
    let tmp = tempfile::tempdir().unwrap();
    let fake = tmp.path().join("herdr");
    std::fs::write(
        &fake,
        "#!/bin/sh\n[ \"$1 $2\" = \"pane list\" ] || exit 9\nprintf '{\"result\":{\"panes\":[{\"pane_id\":\"w1:p1\",\"agent_status\":\"blocked\",\"cwd\":\"/r\",\"focused\":false}]}}'\n",
    )
    .unwrap();
    std::process::Command::new("chmod")
        .args(["+x", fake.to_str().unwrap()])
        .status()
        .unwrap();
    let rows = c5t_ui::agents::load(fake.to_str().unwrap()).unwrap();
    assert_eq!(rows[0].status, "blocked");
    assert!(
        c5t_ui::agents::load("/no/such/herdr")
            .unwrap_err()
            .contains("could not run")
    );
}

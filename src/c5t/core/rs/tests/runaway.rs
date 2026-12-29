//! Planted runaways through the real c5t-cap binary: each cap stops its own kind, with its reason.
#![cfg(unix)]

use std::process::Command;

/// Each test gets its own folder (named after it): two scripts of the same length used to share
/// one status file when cargo ran the tests in parallel, so one test read the other's result.
fn run(name: &str, caps: &[&str], script: &str) -> (i32, serde_json::Value) {
    let dir = std::env::temp_dir().join(format!("c5t-cap-test-{}-{name}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let status = dir.join("status.json");
    let code = Command::new(env!("CARGO_BIN_EXE_c5t-cap"))
        .args(caps)
        .args([
            "--status",
            status.to_str().unwrap(),
            "--",
            "sh",
            "-c",
            script,
        ])
        .status()
        .unwrap()
        .code()
        .unwrap();
    let line = std::fs::read_to_string(&status).unwrap();
    (code, serde_json::from_str(&line).unwrap())
}

#[test]
fn a_normal_run_keeps_its_exit_code() {
    let (code, st) = run("normal", &["--wall-s", "10"], "exit 3");
    assert_eq!(
        (
            code,
            st["end"].as_str().unwrap(),
            st["exit"].as_i64().unwrap()
        ),
        (3, "exit", 3)
    );
}

#[test]
fn the_wall_cap_stops_the_whole_tree() {
    let (code, st) = run("wall", &["--wall-s", "1"], "sleep 30 & sleep 30");
    assert_eq!((code, st["end"].as_str().unwrap()), (210, "time"));
}

#[test]
fn the_cpu_cap_stops_a_busy_loop() {
    let (code, st) = run(
        "cpu",
        &["--cpu-s", "1", "--wall-s", "20"],
        "while :; do :; done",
    );
    assert_eq!((code, st["end"].as_str().unwrap()), (211, "cpu"));
}

#[test]
fn a_crash_is_not_a_cap() {
    let (code, st) = run("crash", &["--wall-s", "10"], "kill -SEGV $$");
    assert_eq!(st["end"].as_str().unwrap(), "crash");
    assert_ne!(code, 210);
}

#[test]
fn a_bad_command_is_a_launcher_error() {
    let out = Command::new(env!("CARGO_BIN_EXE_c5t-cap"))
        .args(["--memory", "x", "--", "true"])
        .status();
    assert_eq!(out.unwrap().code(), Some(213));
}

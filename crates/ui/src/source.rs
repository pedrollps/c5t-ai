//! Reads one source's text: a file, or an argv command run without a shell and with a time limit.

use crate::config::Source;
use std::io::Read;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

pub const COMMAND_TIMEOUT: Duration = Duration::from_secs(60);

/// Run `argv` and return its stdout; a non-zero exit or a timeout is an error.
pub fn run(argv: &[String], timeout: Duration) -> Result<String, String> {
    let (program, args) = argv.split_first().ok_or("empty command")?;
    let mut child = Command::new(program)
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("command failed to run: {e}"))?;
    let mut out = child.stdout.take().expect("piped");
    let mut err = child.stderr.take().expect("piped");
    let reader = std::thread::spawn(move || {
        let (mut o, mut e) = (String::new(), String::new());
        let _ = out.read_to_string(&mut o);
        let _ = err.read_to_string(&mut e);
        (o, e)
    });
    let start = Instant::now();
    let status = loop {
        if let Some(status) = child.try_wait().map_err(|e| e.to_string())? {
            break status;
        }
        if start.elapsed() > timeout {
            let _ = child.kill();
            let _ = child.wait();
            return Err(format!(
                "command failed to run: timed out after {} s",
                timeout.as_secs()
            ));
        }
        std::thread::sleep(Duration::from_millis(20));
    };
    let (stdout, stderr) = reader.join().unwrap_or_default();
    if !status.success() {
        let tail = stderr
            .lines()
            .rev()
            .find(|l| !l.trim().is_empty())
            .or_else(|| stdout.lines().rev().find(|l| !l.trim().is_empty()))
            .unwrap_or("no message");
        return Err(format!(
            "command exited {}: {tail}",
            status.code().unwrap_or(-1)
        ));
    }
    Ok(stdout)
}

/// The text of a source: the command when set, else the file.
pub fn read_text(source: &Source) -> Result<String, String> {
    if !source.command.is_empty() {
        return run(&source.command, COMMAND_TIMEOUT);
    }
    match &source.path {
        Some(path) => std::fs::read_to_string(path).map_err(|e| format!("{}: {e}", path.display())),
        None => Err("no file or command set".into()),
    }
}

/// The JSON of a source.
pub fn read_json(source: &Source) -> Result<serde_json::Value, String> {
    let text = read_text(source)?;
    serde_json::from_str(&text).map_err(|e| format!("not JSON: {e}"))
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;

    fn sh(script: &str) -> Vec<String> {
        vec!["sh".into(), "-c".into(), script.into()]
    }

    #[test]
    fn command_output_errors_and_timeout() {
        assert_eq!(run(&sh("echo hi"), COMMAND_TIMEOUT).unwrap(), "hi\n");
        assert_eq!(
            run(&sh("echo broken >&2; exit 3"), COMMAND_TIMEOUT).unwrap_err(),
            "command exited 3: broken"
        );
        assert!(
            run(&sh("sleep 5"), Duration::from_millis(200))
                .unwrap_err()
                .contains("timed out")
        );
        assert!(
            run(&["/no/such/program".to_string()], COMMAND_TIMEOUT)
                .unwrap_err()
                .contains("failed to run")
        );
        assert!(run(&[], COMMAND_TIMEOUT).is_err());
    }

    #[test]
    fn json_and_missing_source() {
        let src = Source {
            path: None,
            command: sh("echo '{\"a\": 1}'"),
        };
        assert_eq!(read_json(&src).unwrap()["a"], 1);
        let bad = Source {
            path: None,
            command: sh("echo nope"),
        };
        assert!(read_json(&bad).unwrap_err().starts_with("not JSON"));
        assert_eq!(
            read_text(&Source::default()).unwrap_err(),
            "no file or command set"
        );
    }
}

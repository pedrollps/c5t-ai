//! The launcher's options, and how a run ended (the status line and the exit code).

use serde_json::json;
use std::io::Write;

pub const TIME: u8 = 210;
pub const CPU: u8 = 211;
pub const MEMORY: u8 = 212;
pub const LAUNCHER_ERROR: u8 = 213;

#[derive(Debug, Default, Clone)]
pub struct Caps {
    pub memory_bytes: u64,
    pub cpu_s: f64,
    pub wall_s: f64,
    pub status: Option<String>,
}

/// Options up to `--`, then the command.
pub fn parse(args: &[String]) -> Result<(Caps, Vec<String>), String> {
    let mut caps = Caps::default();
    let mut i = 0;
    while i < args.len() {
        let word = args[i].as_str();
        if word == "--" {
            let argv = args[i + 1..].to_vec();
            return if argv.is_empty() {
                Err("no command after --".into())
            } else {
                Ok((caps, argv))
            };
        }
        let value = args.get(i + 1).ok_or(format!("{word} needs a value"))?;
        match word {
            "--memory" => caps.memory_bytes = value.parse().map_err(|_| "bad --memory")?,
            "--cpu-s" => caps.cpu_s = value.parse().map_err(|_| "bad --cpu-s")?,
            "--wall-s" => caps.wall_s = value.parse().map_err(|_| "bad --wall-s")?,
            "--status" => caps.status = Some(value.clone()),
            _ => return Err(format!("unknown option {word}")),
        }
        i += 2;
    }
    Err("say the command after --".into())
}

/// How the run ended: "exit", "crash" (killed by a signal or an exception code), "time", "cpu",
/// "memory" (a cap stopped it) or "launcher" (it could not be started or capped).
#[derive(Debug, Clone, PartialEq)]
pub struct Ended {
    pub end: String,
    pub exit: i64,
    pub cpu_s: f64,
    pub peak_bytes: u64,
    pub why: String,
}

impl Ended {
    pub fn launcher(why: &str) -> Self {
        Ended {
            end: "launcher".into(),
            exit: -1,
            cpu_s: 0.0,
            peak_bytes: 0,
            why: why.into(),
        }
    }

    pub fn exit_code(&self) -> u8 {
        match self.end.as_str() {
            "time" => TIME,
            "cpu" => CPU,
            "memory" => MEMORY,
            "launcher" => LAUNCHER_ERROR,
            _ => u8::try_from(self.exit & 0xFF).unwrap_or(1),
        }
    }

    pub fn line(&self) -> String {
        json!({"end": self.end, "exit": self.exit, "cpu_s": self.cpu_s,
               "peak_bytes": self.peak_bytes, "why": self.why})
        .to_string()
    }

    pub fn write(&self, path: Option<&str>) -> std::io::Result<()> {
        match path {
            Some(p) => std::fs::File::create(p)?.write_all(format!("{}\n", self.line()).as_bytes()),
            None => Ok(()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn words(text: &str) -> Vec<String> {
        text.split_whitespace().map(String::from).collect()
    }

    #[test]
    fn options_then_command() {
        let (caps, argv) =
            parse(&words("--memory 1024 --cpu-s 2 --wall-s 3.5 -- omc a.mos")).unwrap();
        assert_eq!(
            (caps.memory_bytes, caps.cpu_s, caps.wall_s),
            (1024, 2.0, 3.5)
        );
        assert_eq!(argv, vec!["omc", "a.mos"]);
    }

    #[test]
    fn refusals() {
        assert!(parse(&words("--memory x -- a")).is_err());
        assert!(parse(&words("--memory 1")).is_err());
        assert!(parse(&words("--nope 1 -- a")).is_err());
        assert!(parse(&words("--")).is_err());
    }

    #[test]
    fn exit_codes() {
        let mut e = Ended::launcher("x");
        assert_eq!(e.exit_code(), LAUNCHER_ERROR);
        e.end = "exit".into();
        e.exit = 3;
        assert_eq!(e.exit_code(), 3);
        e.end = "memory".into();
        assert_eq!(e.exit_code(), MEMORY);
    }
}

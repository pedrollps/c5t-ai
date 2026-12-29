//! c5t-cap: run one command under memory, CPU-time and wall-time caps and write why it ended.
//!
//!     c5t-cap [--memory BYTES] [--cpu-s S] [--wall-s S] [--status FILE] -- COMMAND ARGS...
//!
//! The command's stdin, stdout and stderr are its own (passed through). The status file gets one
//! JSON line: {"end": "exit"|"crash"|"time"|"cpu"|"memory", "exit": code, ...}. The exit code is
//! the command's own, or 210 (wall time), 211 (CPU time), 212 (memory), 213 (launcher error).

mod caps;
#[cfg(unix)]
mod unix;
#[cfg(windows)]
mod win;

use std::process::ExitCode;

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let (caps, argv) = match caps::parse(&args) {
        Ok(found) => found,
        Err(why) => {
            eprintln!("c5t-cap: {why}");
            return ExitCode::from(caps::LAUNCHER_ERROR);
        }
    };
    #[cfg(unix)]
    let ended = unix::run(&caps, &argv);
    #[cfg(windows)]
    let ended = win::run(&caps, &argv);
    let ended = ended.unwrap_or_else(|why| caps::Ended::launcher(&why));
    if let Err(why) = ended.write(caps.status.as_deref()) {
        eprintln!("c5t-cap: cannot write the status: {why}");
        return ExitCode::from(caps::LAUNCHER_ERROR);
    }
    ExitCode::from(ended.exit_code())
}

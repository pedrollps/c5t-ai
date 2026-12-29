//! Linux and Pop: rlimits, a systemd user scope for tree memory where there is one, the whole
//! process group killed on the wall cap and at the end, and the child killed if the launcher dies.

use crate::caps::{Caps, Ended};
use std::os::unix::process::CommandExt;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

fn scope_ready() -> bool {
    Command::new("systemctl")
        .args(["--user", "show-environment"])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
        && Command::new("systemd-run")
            .arg("--version")
            .stdout(Stdio::null())
            .status()
            .is_ok()
}

/// The command to start: inside a capped scope when memory is capped and systemd is there.
pub fn command(caps: &Caps, argv: &[String], unit: &str, scoped: bool) -> Vec<String> {
    if !scoped {
        return argv.to_vec();
    }
    let mut out: Vec<String> = ["systemd-run", "--user", "--scope", "--quiet", "--collect"]
        .iter()
        .map(|s| s.to_string())
        .collect();
    out.push(format!("--unit={unit}"));
    out.extend(["-p".into(), format!("MemoryMax={}", caps.memory_bytes)]);
    out.extend(["-p".into(), "MemorySwapMax=0".into(), "--".into()]);
    out.extend(argv.iter().cloned());
    out
}

fn checked(result: i32) -> std::io::Result<()> {
    if result < 0 {
        Err(std::io::Error::last_os_error())
    } else {
        Ok(())
    }
}

fn set(res: libc::__rlimit_resource_t, value: u64) -> std::io::Result<()> {
    let mut now = libc::rlimit {
        rlim_cur: 0,
        rlim_max: 0,
    };
    // SAFETY: plain libc calls on our own process, between fork and exec.
    unsafe {
        checked(libc::getrlimit(res, &mut now))?;
        let cap = if now.rlim_max == libc::RLIM_INFINITY {
            value
        } else {
            value.min(now.rlim_max)
        };
        checked(libc::setrlimit(
            res,
            &libc::rlimit {
                rlim_cur: cap,
                rlim_max: now.rlim_max,
            },
        ))
    }
}

pub fn run(caps: &Caps, argv: &[String]) -> Result<Ended, String> {
    let scoped = caps.memory_bytes > 0 && scope_ready();
    let unit = format!("c5t-cap-{}", std::process::id());
    let full = command(caps, argv, &unit, scoped);
    let (cpu, mem) = (caps.cpu_s.ceil() as u64, caps.memory_bytes);
    let parent = std::process::id();
    let mut cmd = Command::new(&full[0]);
    cmd.args(&full[1..]);
    // SAFETY: only async-signal-safe libc calls between fork and exec.
    unsafe {
        cmd.pre_exec(move || {
            checked(libc::setpgid(0, 0))?;
            checked(libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGKILL))?;
            if libc::getppid() as u32 != parent {
                return Err(std::io::Error::from_raw_os_error(libc::ESRCH));
            }
            set(libc::RLIMIT_CORE, 0)?;
            if cpu > 0 {
                set(libc::RLIMIT_CPU, cpu)?;
            }
            if mem > 0 && !scoped {
                set(libc::RLIMIT_DATA, mem)?;
            }
            Ok(())
        });
    }
    let child = cmd
        .spawn()
        .map_err(|e| format!("cannot start {}: {e}", argv[0]))?;
    let pid = child.id() as i32;
    let (status, usage, timed_out) =
        wait(pid, caps.wall_s).map_err(|e| format!("cannot wait for child: {e}"))?;
    // SAFETY: kill whatever is left in the run's own process group (kill on job close).
    unsafe { libc::killpg(pid, libc::SIGKILL) };
    if scoped {
        let _ = Command::new("systemctl")
            .args([
                "--user",
                "kill",
                "--signal=SIGKILL",
                &format!("{unit}.scope"),
            ])
            .stderr(Stdio::null())
            .status();
    }
    Ok(classify(caps, status, &usage, timed_out, scoped))
}

fn wait(pid: i32, wall_s: f64) -> std::io::Result<(i32, libc::rusage, bool)> {
    let start = Instant::now();
    let mut status = 0;
    // SAFETY: zeroed rusage is a valid value to be filled by wait4.
    let mut usage: libc::rusage = unsafe { std::mem::zeroed() };
    let mut pause = Duration::from_millis(2);
    let mut expired = false;
    loop {
        // SAFETY: waiting on our own child.
        let got = unsafe { libc::wait4(pid, &mut status, libc::WNOHANG, &mut usage) };
        if got == pid {
            return Ok((status, usage, expired));
        }
        if got < 0 {
            let error = std::io::Error::last_os_error();
            if error.kind() == std::io::ErrorKind::Interrupted {
                continue;
            }
            return Err(error);
        }
        if !expired && wall_s > 0.0 && start.elapsed().as_secs_f64() >= wall_s {
            // SAFETY: kill the whole group, then reap the child.
            unsafe {
                if libc::killpg(pid, libc::SIGKILL) < 0 {
                    checked(libc::kill(pid, libc::SIGKILL))?;
                }
            }
            expired = true;
            continue;
        }
        std::thread::sleep(pause);
        pause = (pause * 2).min(Duration::from_millis(20));
    }
}

fn classify(
    caps: &Caps,
    status: i32,
    usage: &libc::rusage,
    timed_out: bool,
    scoped: bool,
) -> Ended {
    let cpu_s = (usage.ru_utime.tv_sec + usage.ru_stime.tv_sec) as f64
        + (usage.ru_utime.tv_usec + usage.ru_stime.tv_usec) as f64 / 1e6;
    let peak_bytes = (usage.ru_maxrss as u64) * 1024;
    let signal = if libc::WIFSIGNALED(status) {
        libc::WTERMSIG(status)
    } else {
        0
    };
    let exit = if signal > 0 {
        -(signal as i64)
    } else {
        libc::WEXITSTATUS(status) as i64
    };
    let (end, why) = if timed_out {
        (
            "time",
            format!("stopped after {} s on the clock", caps.wall_s),
        )
    } else if caps.cpu_s > 0.0
        && (signal == libc::SIGXCPU || (signal == libc::SIGKILL && cpu_s >= caps.cpu_s))
    {
        ("cpu", format!("stopped after {} s of CPU", caps.cpu_s))
    } else if caps.memory_bytes > 0
        && exit != 0
        && ((signal == libc::SIGKILL && scoped)
            || peak_bytes as f64 >= 0.8 * caps.memory_bytes as f64)
    {
        (
            "memory",
            format!("stopped at the memory cap of {} bytes", caps.memory_bytes),
        )
    } else if signal > 0 {
        ("crash", format!("killed by signal {signal}"))
    } else {
        ("exit", String::new())
    };
    Ended {
        end: end.into(),
        exit,
        cpu_s,
        peak_bytes,
        why,
    }
}

#[test]
fn invalid_resource_is_an_error() {
    assert!(set(libc::__rlimit_resource_t::MAX, 0).is_err());
}

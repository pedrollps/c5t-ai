//! Windows: the command and every child in one Job Object, read through a completion port.
//!
//! The command starts suspended, joins the job, then resumes, so no child starts outside it.
//! Limits: job memory, job CPU time (user mode), kill on job close; breakaway is never allowed.
//! The completion port says exactly why the job ended (CPU time, memory or every process gone).
//! Every Win32 call is checked. Untested on Windows until it runs on the owner's PC.

use crate::caps::{Caps, Ended};
use std::os::windows::io::AsRawHandle;
use std::os::windows::process::CommandExt;
use std::process::Command;
use std::time::Instant;
use windows_sys::Win32::Foundation::{CloseHandle, HANDLE, INVALID_HANDLE_VALUE};
use windows_sys::Win32::System::Diagnostics::ToolHelp::{
    CreateToolhelp32Snapshot, Thread32First, Thread32Next, TH32CS_SNAPTHREAD, THREADENTRY32,
};
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectAssociateCompletionPortInformation,
    JobObjectBasicAccountingInformation, JobObjectExtendedLimitInformation,
    QueryInformationJobObject, SetInformationJobObject, TerminateJobObject,
    JOBOBJECT_ASSOCIATE_COMPLETION_PORT, JOBOBJECT_BASIC_ACCOUNTING_INFORMATION,
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_JOB_MEMORY, JOB_OBJECT_LIMIT_JOB_TIME,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};
use windows_sys::Win32::System::Threading::{
    OpenThread, ResumeThread, CREATE_SUSPENDED, THREAD_SUSPEND_RESUME,
};
use windows_sys::Win32::System::IO::{
    CreateIoCompletionPort, GetQueuedCompletionStatus, OVERLAPPED,
};

// The x64 header sizes, checked when the Windows build compiles (the cloud cross-compiles it).
const _: () = assert!(std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() == 144);
const _: () = assert!(std::mem::size_of::<JOBOBJECT_BASIC_ACCOUNTING_INFORMATION>() == 48);
const _: () = assert!(std::mem::size_of::<JOBOBJECT_ASSOCIATE_COMPLETION_PORT>() == 16);

const MSG_END_OF_JOB_TIME: u32 = 1;
const MSG_ACTIVE_PROCESS_ZERO: u32 = 4;
const MSG_PROCESS_MEMORY_LIMIT: u32 = 9;
const MSG_JOB_MEMORY_LIMIT: u32 = 10;
const KEY: usize = 0xC5;
const TICKS_PER_S: f64 = 10_000_000.0;

struct Owned(HANDLE);

impl Drop for Owned {
    fn drop(&mut self) {
        // SAFETY: a handle we opened; closing the job kills anything left in it.
        unsafe { CloseHandle(self.0) };
    }
}

fn ok(result: i32, what: &str) -> Result<(), String> {
    if result == 0 {
        Err(format!(
            "{what} failed: {}",
            std::io::Error::last_os_error()
        ))
    } else {
        Ok(())
    }
}

fn handle(h: HANDLE, what: &str) -> Result<Owned, String> {
    if h.is_null() || h == INVALID_HANDLE_VALUE {
        Err(format!(
            "{what} failed: {}",
            std::io::Error::last_os_error()
        ))
    } else {
        Ok(Owned(h))
    }
}

fn job(caps: &Caps) -> Result<(Owned, Owned), String> {
    // SAFETY: Win32 calls with structures we own; every result is checked.
    unsafe {
        let job = handle(
            CreateJobObjectW(std::ptr::null(), std::ptr::null()),
            "CreateJobObjectW",
        )?;
        let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
        let mut flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE; // never a breakaway flag
        if caps.memory_bytes > 0 {
            flags |= JOB_OBJECT_LIMIT_JOB_MEMORY;
            info.JobMemoryLimit = caps.memory_bytes as usize;
        }
        if caps.cpu_s > 0.0 {
            flags |= JOB_OBJECT_LIMIT_JOB_TIME;
            info.BasicLimitInformation.PerJobUserTimeLimit = (caps.cpu_s * TICKS_PER_S) as i64;
        }
        info.BasicLimitInformation.LimitFlags = flags;
        let size = std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32;
        let set = SetInformationJobObject(
            job.0,
            JobObjectExtendedLimitInformation,
            &info as *const _ as *const _,
            size,
        );
        ok(set, "SetInformationJobObject (limits)")?;
        let port = handle(
            CreateIoCompletionPort(INVALID_HANDLE_VALUE, std::ptr::null_mut(), 0, 1),
            "CreateIoCompletionPort",
        )?;
        let link = JOBOBJECT_ASSOCIATE_COMPLETION_PORT {
            CompletionKey: KEY as *mut _,
            CompletionPort: port.0,
        };
        let size = std::mem::size_of::<JOBOBJECT_ASSOCIATE_COMPLETION_PORT>() as u32;
        let set = SetInformationJobObject(
            job.0,
            JobObjectAssociateCompletionPortInformation,
            &link as *const _ as *const _,
            size,
        );
        ok(set, "SetInformationJobObject (completion port)")?;
        Ok((job, port))
    }
}

fn resume(pid: u32) -> Result<(), String> {
    // SAFETY: Toolhelp walk of the threads; only our suspended child's threads are resumed.
    unsafe {
        let snap = handle(
            CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0),
            "CreateToolhelp32Snapshot",
        )?;
        let mut entry: THREADENTRY32 = std::mem::zeroed();
        entry.dwSize = std::mem::size_of::<THREADENTRY32>() as u32;
        let mut more = Thread32First(snap.0, &mut entry);
        let mut resumed = 0;
        while more != 0 {
            if entry.th32OwnerProcessID == pid {
                let thread = handle(
                    OpenThread(THREAD_SUSPEND_RESUME, 0, entry.th32ThreadID),
                    "OpenThread",
                )?;
                if ResumeThread(thread.0) == u32::MAX {
                    return Err(format!(
                        "ResumeThread failed: {}",
                        std::io::Error::last_os_error()
                    ));
                }
                resumed += 1;
            }
            more = Thread32Next(snap.0, &mut entry);
        }
        if resumed == 0 {
            Err("the suspended thread was not found".into())
        } else {
            Ok(())
        }
    }
}

/// Wait for the job to empty; return what ended it ("" = every process left on its own).
fn watch(job: &Owned, port: &Owned, wall_s: f64) -> Result<&'static str, String> {
    let start = Instant::now();
    let mut cause = "";
    loop {
        let (mut msg, mut key, mut over) = (0u32, 0usize, std::ptr::null_mut::<OVERLAPPED>());
        // SAFETY: reading our own completion port, 100 ms at a time.
        let got = unsafe { GetQueuedCompletionStatus(port.0, &mut msg, &mut key, &mut over, 100) };
        if got != 0 && key == KEY {
            match msg {
                MSG_ACTIVE_PROCESS_ZERO => return Ok(cause),
                MSG_END_OF_JOB_TIME => cause = "cpu",
                MSG_JOB_MEMORY_LIMIT | MSG_PROCESS_MEMORY_LIMIT => {
                    cause = "memory";
                    // SAFETY: stop the whole tree once it hit the memory cap.
                    ok(
                        unsafe { TerminateJobObject(job.0, 1) },
                        "TerminateJobObject",
                    )?;
                }
                _ => {}
            }
        }
        if wall_s > 0.0 && cause.is_empty() && start.elapsed().as_secs_f64() >= wall_s {
            cause = "time";
            // SAFETY: stop the whole tree on the wall cap.
            ok(
                unsafe { TerminateJobObject(job.0, 1) },
                "TerminateJobObject",
            )?;
        }
    }
}

fn used(job: &Owned) -> Result<(f64, u64), String> {
    // SAFETY: queries into zeroed structures of the right size.
    unsafe {
        let mut acct: JOBOBJECT_BASIC_ACCOUNTING_INFORMATION = std::mem::zeroed();
        let size = std::mem::size_of_val(&acct) as u32;
        ok(
            QueryInformationJobObject(
                job.0,
                JobObjectBasicAccountingInformation,
                &mut acct as *mut _ as *mut _,
                size,
                std::ptr::null_mut(),
            ),
            "QueryInformationJobObject (accounting)",
        )?;
        let mut ext: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
        let size = std::mem::size_of_val(&ext) as u32;
        ok(
            QueryInformationJobObject(
                job.0,
                JobObjectExtendedLimitInformation,
                &mut ext as *mut _ as *mut _,
                size,
                std::ptr::null_mut(),
            ),
            "QueryInformationJobObject (limits)",
        )?;
        Ok((
            acct.TotalUserTime as f64 / TICKS_PER_S,
            ext.PeakJobMemoryUsed as u64,
        ))
    }
}

pub fn run(caps: &Caps, argv: &[String]) -> Result<Ended, String> {
    let (job, port) = job(caps)?;
    let mut child = Command::new(&argv[0])
        .args(&argv[1..])
        .creation_flags(CREATE_SUSPENDED)
        .spawn()
        .map_err(|e| format!("cannot start {}: {e}", argv[0]))?;
    // SAFETY: the child's own process handle, owned by `child`.
    let joined = ok(
        unsafe { AssignProcessToJobObject(job.0, child.as_raw_handle() as HANDLE) },
        "AssignProcessToJobObject",
    );
    if let Err(why) = joined.and_then(|_| resume(child.id())) {
        let _ = child.kill();
        return Err(why);
    }
    let cause = watch(&job, &port, caps.wall_s)?;
    let status = child.wait().map_err(|e| format!("wait failed: {e}"))?;
    let (cpu_s, peak_bytes) = used(&job)?;
    let code = status.code().unwrap_or(-1) as i64;
    let crashed = (code as u32) & 0xC000_0000 == 0xC000_0000;
    let (end, why) = match cause {
        "time" => (
            "time",
            format!("stopped after {} s on the clock", caps.wall_s),
        ),
        "cpu" => ("cpu", format!("stopped after {} s of CPU", caps.cpu_s)),
        "memory" => (
            "memory",
            format!("stopped at the memory cap of {} bytes", caps.memory_bytes),
        ),
        _ if crashed => (
            "crash",
            format!("ended with exception code {:#010x}", code as u32),
        ),
        _ => ("exit", String::new()),
    };
    Ok(Ended {
        end: end.into(),
        exit: code,
        cpu_s,
        peak_bytes,
        why,
    })
}

#[cfg(test)]
mod tests {
    #[test]
    fn struct_sizes_match_the_x64_headers() {
        use super::*;
        assert_eq!(
            std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>(),
            144
        );
        assert_eq!(
            std::mem::size_of::<JOBOBJECT_BASIC_ACCOUNTING_INFORMATION>(),
            48
        );
        assert_eq!(
            std::mem::size_of::<JOBOBJECT_ASSOCIATE_COMPLETION_PORT>(),
            16
        );
    }
}

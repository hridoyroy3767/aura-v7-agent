//! Windows Job Object — kill-on-close lifetime isolation for the sidecar child.
//!
//! Honest scope: the runtime child is bound to a Job Object with
//! `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, so when this host exits — crash included —
//! the child cannot outlive it. That is process-lifetime isolation (no orphans),
//! not a restricted-token sandbox: per-tool resource ceilings stay in Python
//! (`myagent.security.sandbox`), where they are observable and tested.
//!
//! The kernel32 calls are declared directly instead of pulled from a crate so the
//! dependency set stays frozen; every path is failure-tolerant — an unassignable
//! child simply runs without a job rather than failing the launch.

use std::ffi::c_void;
use std::os::windows::io::{AsRawHandle, RawHandle};
use std::process::Child;

type Handle = *mut c_void;

/// Kill every process still in the job when the last handle closes.
const JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: u32 = 0x2000;
/// `JobObjectExtendedLimitInformation` — the info class used below.
const JOB_OBJECT_EXTENDED_LIMIT_INFORMATION: u32 = 9;

/// Mirrors `JOBOBJECT_BASIC_LIMIT_INFORMATION` from winnt.h exactly — field
/// sizes and order matter: the kernel validates the byte length it is given.
#[repr(C)]
#[derive(Default)]
struct BasicLimitInformation {
    per_process_user_time_limit: i64,
    per_job_user_time_limit: i64,
    limit_flags: u32,
    minimum_working_set_size: usize,
    maximum_working_set_size: usize,
    active_process_limit: u32,
    affinity: usize,
    priority_class: u32,
    scheduling_class: u32,
}

/// The x64 SDK layout sizes, asserted at compile time so a silent mismatch
/// (which the kernel would only report as a failed call) cannot slip in.
#[cfg(target_pointer_width = "64")]
const _: () = {
    assert!(std::mem::size_of::<BasicLimitInformation>() == 64);
    assert!(std::mem::size_of::<IoCounters>() == 48);
    assert!(std::mem::size_of::<ExtendedLimitInformation>() == 144);
};

#[repr(C)]
#[derive(Default)]
struct IoCounters {
    read_operation_count: u64,
    write_operation_count: u64,
    other_operation_count: u64,
    read_transfer_count: u64,
    write_transfer_count: u64,
    other_transfer_count: u64,
}

#[repr(C)]
#[derive(Default)]
struct ExtendedLimitInformation {
    basic_limit_information: BasicLimitInformation,
    io_counters: IoCounters,
    process_memory_limit: usize,
    job_memory_limit: usize,
    peak_process_memory_used: usize,
    peak_job_memory_used: usize,
}

extern "system" {
    fn CreateJobObjectW(lp_job_attributes: *const c_void, lp_name: *const u16) -> Handle;
    fn SetInformationJobObject(
        h_job: Handle,
        info_class: u32,
        lp_job_object_info: *const c_void,
        cb_job_object_info_length: u32,
    ) -> i32;
    fn AssignProcessToJobObject(h_job: Handle, h_process: Handle) -> i32;
    fn CloseHandle(h_object: Handle) -> i32;
}

/// A kill-on-close Job Object holding the sidecar child.
pub struct Job {
    handle: Handle,
}

impl Job {
    /// Create the job, mark it kill-on-close, and put `child` in it.
    ///
    /// Returns `None` when Windows refuses any step (nested-job limits, access
    /// denied): the child then runs unbound — never fatal to the launch.
    pub fn attach(child: &mut Child) -> Option<Job> {
        let raw: RawHandle = child.as_raw_handle();
        unsafe {
            let handle = CreateJobObjectW(std::ptr::null(), std::ptr::null());
            if handle.is_null() {
                return None;
            }
            let mut info = ExtendedLimitInformation::default();
            info.basic_limit_information.limit_flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            let configured = SetInformationJobObject(
                handle,
                JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                &info as *const ExtendedLimitInformation as *const c_void,
                std::mem::size_of::<ExtendedLimitInformation>() as u32,
            );
            if configured == 0 {
                CloseHandle(handle);
                return None;
            }
            if AssignProcessToJobObject(handle, raw) == 0 {
                CloseHandle(handle);
                return None;
            }
            Some(Job { handle })
        }
    }
}

impl Drop for Job {
    fn drop(&mut self) {
        // The last handle closing is what kills the bound child — that is the point.
        unsafe {
            CloseHandle(self.handle);
        }
    }
}

// SAFETY: the handle is owned exclusively by this value; CloseHandle runs once.
unsafe impl Send for Job {}

#[cfg(test)]
mod tests {
    use super::*;
    use std::process::Command;
    use std::time::{Duration, Instant};

    fn sleeper() -> Child {
        let python = if cfg!(windows) { "python" } else { "python3" };
        Command::new(python)
            .args(["-c", "import time; time.sleep(300)"])
            .spawn()
            .expect("test sleeper process")
    }

    #[test]
    fn closing_the_job_kills_the_assigned_child() {
        let mut child = sleeper();
        assert!(child.try_wait().expect("poll before attach").is_none());
        let job = Job::attach(&mut child).expect("job attach must work on Windows");
        assert!(
            child.try_wait().expect("poll after attach").is_none(),
            "attaching must not disturb a healthy child"
        );
        drop(job); // last handle closes → kill-on-close
        let deadline = Instant::now() + Duration::from_secs(10);
        loop {
            if child.try_wait().expect("poll after job close").is_some() {
                break;
            }
            assert!(
                Instant::now() < deadline,
                "the child outlived its job — kill-on-close is not working"
            );
            std::thread::sleep(Duration::from_millis(50));
        }
        let _ = child.wait();
    }
}

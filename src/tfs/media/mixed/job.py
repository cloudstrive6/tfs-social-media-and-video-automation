"""Mixed format: runs one tool, with everything it starts, in a private Windows job, so all of it is stopped together.

Windows puts every process that a process in the job starts into the same job, and this job lets none of them leave. (It
cannot hold a process that another service starts for a tool, such as WMI.) The tool starts suspended and runs only once
it is in the job. Only TerminateJobObject, on this job's own handle, stops it. No process is ever looked up, opened or
stopped by its id or name. No other process gets the handle, so if this program ends, Windows ends the whole job.

Microsoft's pages used: Job Objects, Nested Jobs, CreateJobObject, SetInformationJobObject, QueryInformationJobObject,
AssignProcessToJobObject, TerminateJobObject, CreateProcess and ResumeThread. Linux uses a new group for the tool
and descendants that stay in the group. It does not provide Windows job containment for detached processes.
"""
from __future__ import annotations

import contextlib
import ctypes
import os
import signal
import subprocess
from pathlib import Path
import sys
import time

GRACE, STOP = 10.0, 30.0          # seconds for the rest to end after the tool does, and after the job is stopped
KILL_ON_CLOSE, SUSPENDED, FAILED = 0x2000, 0x4, 0xFFFFFFFF


class JobError(RuntimeError):
    """The tool was not started, left something running, or could not be shown to have stopped."""


class NotEnded(JobError):
    """Windows cannot confirm that a process or a job has ended. Its handles stay open, and nothing else is tried."""


class Accounting(ctypes.Structure):                       # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
    _fields_ = [(f"time{n}", ctypes.c_int64) for n in range(4)] + [
        (n, ctypes.c_uint32) for n in ("faults", "total", "active", "ended")]


class Limits(ctypes.Structure):                           # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    _fields_ = [("times", ctypes.c_int64 * 2), ("flags", ctypes.c_uint32), ("sets", ctypes.c_size_t * 2),
                ("count", ctypes.c_uint32), ("affinity", ctypes.c_size_t), ("class_", ctypes.c_uint32 * 2),
                ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 3), ("peak", ctypes.c_size_t)]


class Windows:
    """The few Windows calls this needs. Tests can put a made-up one in its place."""

    def __init__(self):
        if os.name != "nt":
            raise JobError("tools can only be run on Windows so far: the Linux way to stop them is not built yet")
        if (sys.implementation.name, tuple(sys.version_info[:3])) != ("cpython", (3, 13, 1)):
            raise JobError("tools can only be started by CPython 3.13.1, so nothing was started")
        import _winapi
        import msvcrt

        self.api, self.msvcrt = _winapi, msvcrt
        self.k = k = ctypes.WinDLL("kernel32", use_last_error=True)
        h, size = ctypes.c_void_p, ctypes.c_uint32
        k.CreateJobObjectW.restype, k.CreateJobObjectW.argtypes = h, [h, h]
        k.SetInformationJobObject.argtypes = [h, ctypes.c_int, h, size]
        k.QueryInformationJobObject.argtypes = [h, ctypes.c_int, h, size, h]
        k.AssignProcessToJobObject.argtypes = [h, h]
        k.IsProcessInJob.argtypes = [h, h, ctypes.POINTER(ctypes.c_int)]
        k.TerminateJobObject.argtypes = k.TerminateProcess.argtypes = [h, ctypes.c_uint32]
        k.ResumeThread.argtypes, k.ResumeThread.restype = [h], ctypes.c_uint32

    def new_job(self) -> int:
        """A job with no name, whose handle no other process can inherit, or 0."""
        return self.k.CreateJobObjectW(None, None) or 0

    def limit(self, job: int) -> bool:
        """Ends with its last handle. With no breakaway flag, nothing in it can leave."""
        limits = Limits(flags=KILL_ON_CLOSE)
        return bool(self.k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)))

    def start(self, args, cwd, env, files) -> tuple[int, int]:
        """(process, thread) of a new process that has not run yet. It only gets these three files."""
        me, start = self.api.GetCurrentProcess(), subprocess.STARTUPINFO()
        given = [self.api.DuplicateHandle(me, self.msvcrt.get_osfhandle(f.fileno()), me, 0, True,
                                          self.api.DUPLICATE_SAME_ACCESS) for f in files]
        try:
            start.dwFlags = subprocess.STARTF_USESTDHANDLES
            start.hStdInput, start.hStdOutput, start.hStdError = given
            start.lpAttributeList = {"handle_list": given}
            process, thread, _process_id, _thread_id = self.api.CreateProcess(
                None, subprocess.list2cmdline(args), None, None, True, SUSPENDED, env,
                os.fspath(cwd) if cwd else None, start)
            return process, thread
        finally:
            for handle in given:
                with contextlib.suppress(OSError):        # that only leaves this program with one handle too many
                    self.api.CloseHandle(handle)

    def put_in(self, job: int, process: int) -> bool:
        inside = ctypes.c_int(0)
        return bool(self.k.AssignProcessToJobObject(job, process) and self.k.IsProcessInJob(
            process, job, ctypes.byref(inside)) and inside.value)

    def resume(self, thread: int) -> bool:
        return self.k.ResumeThread(thread) == 1           # how many times it was suspended before

    def end_suspended(self, process: int) -> bool:
        """Only for a process from `start` that has never run, through the handle `start` gave."""
        with contextlib.suppress(OSError):                # if Windows cannot wait for it, that confirms nothing
            return bool(self.k.TerminateProcess(process, 1)) and self.wait(process, STOP)
        return False

    def wait(self, process: int, seconds: float) -> bool:
        return self.api.WaitForSingleObject(process, max(0, round(seconds * 1000))) == self.api.WAIT_OBJECT_0

    def code(self, process: int) -> int:
        return self.api.GetExitCodeProcess(process)

    def counts(self, job: int) -> tuple[int, int]:
        """How many processes are in the job now, and how many have ever been in it."""
        got = Accounting()
        if not self.k.QueryInformationJobObject(job, 1, ctypes.byref(got), ctypes.sizeof(got), None):
            raise NotEnded("Windows cannot say whether the job has stopped")
        return got.active, got.total

    def peak(self, job: int) -> int:
        got = Limits()
        ok = self.k.QueryInformationJobObject(job, 9, ctypes.byref(got), ctypes.sizeof(got), None)
        return got.peak if ok else 0

    def stop(self, job: int) -> bool:
        return bool(self.k.TerminateJobObject(job, 1))

    def close(self, handle: int) -> None:
        self.api.CloseHandle(handle)


class Job:
    def __init__(self, windows: Windows | None = None):
        self.w = windows or Windows()
        self.job, self.process = self.w.new_job(), 0
        if not self.job:
            raise JobError("Windows could not make a job, so nothing was started")
        if not self.w.limit(self.job):
            self.w.close(self.job)
            raise JobError("the job's limits could not be set, so nothing was started")

    def start(self, args, cwd=None, env=None, files=()) -> None:
        """Starts one tool. It only runs once it is shown to be in the job. A failure after that stops the job."""
        try:
            process, thread = self.w.start(args, cwd, env, files)
        except OSError as e:
            self.w.close(self.job)
            raise JobError(f"{args[0]} could not be started: {e}") from None
        if not self.w.put_in(self.job, process):          # so it is never resumed, and only it is ended
            if not self.w.end_suspended(process):
                raise NotEnded(f"{args[0]} never ran, but Windows could not end it while it was suspended")
            for handle in (thread, process, self.job):
                self.w.close(handle)
            raise JobError(f"{args[0]} could not be put in its job, so it never ran")
        self.process = process
        if not self.w.resume(thread):                     # it may have run, so the whole job is stopped
            self.stop()
            for handle in (thread, process, self.job):
                self.w.close(handle)
            raise JobError(f"{args[0]} could not be started properly, so its job was stopped")
        with contextlib.suppress(OSError):                # the tool is running, so it still has to be watched
            self.w.close(thread)

    def wait(self, seconds: float) -> bool:
        """Whether the tool itself has ended. What it started may still be running (`empty`)."""
        try:
            return self.w.wait(self.process, seconds)
        except OSError:                                   # without Windows' own text, so it can't look temporary
            raise NotEnded("Windows cannot say whether the tool has ended") from None

    def code(self) -> int:
        return self.w.code(self.process)

    def empty(self, seconds: float) -> bool:
        """Whether the job's count is 0 and the tool's own handle says it has ended, both checked each time, within this
        long. The count can be 0 before that. What the tool started has no handle here, so only the count checks it, and
        it may still be closing. The next job's own memory check still has to pass. A tool with no handle never counts
        as ended, and one that cannot be checked is an error."""
        until = time.monotonic() + seconds
        while True:
            active, ended = self.w.counts(self.job)[0], self.process != 0 and self.wait(0)
            if (ended and not active) or time.monotonic() >= until:
                return ended and not active
            time.sleep(0.05)

    def stop(self) -> None:
        """Stops everything in this job. If `empty` cannot confirm it, its handle stays open and this is an error."""
        if not self.w.stop(self.job):
            raise NotEnded("Windows could not stop the job. It may still be running")
        if not self.empty(STOP):
            raise NotEnded("Windows has not confirmed that everything in the job has stopped")

    def close(self) -> None:
        """Only after `empty` or `stop` has confirmed the end, as far as `empty` can."""
        self.w.close(self.process)
        self.w.close(self.job)


def _linux(args, limit, cwd, env, files) -> int | None:
    """Run in a fresh process group. Hold the leader until its group is checked to avoid PID reuse."""
    def running() -> bool:
        for path in Path("/proc").glob("[0-9]*/stat"):
            if path.parent.name == str(process.pid):
                continue
            try:
                fields = path.read_bytes().rsplit(b") ", 1)[1].split()
            except (FileNotFoundError, ProcessLookupError):
                continue
            if fields[0] not in (b"Z", b"X") and int(fields[2]) == process.pid:
                return True
        return False

    def wait_for(check, seconds):
        end = time.monotonic() + seconds
        while not check():
            if time.monotonic() >= end:
                return False
            time.sleep(0.05)
        return True

    stdin, stdout, stderr = files or (None, None, None)
    try:
        process = subprocess.Popen(args, cwd=cwd, env=env, stdin=stdin, stdout=stdout, stderr=stderr,
                                   start_new_session=True)
    except OSError as e:
        message = f"{args[0]} could not be started: {e}"
    else:
        message = ""
    if message:
        raise JobError(message)

    def ended():
        return os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG) is not None

    done = empty = False
    try:
        done = wait_for(ended, limit)
        empty = done and wait_for(lambda: not running(), GRACE)
    finally:
        if not empty:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            if not wait_for(lambda: ended() and not running(), STOP):
                raise NotEnded("Linux cannot confirm that the process group stopped")
        code = process.wait()
    if done and not empty:
        raise JobError(f"{args[0]} left something running after it ended, so its job was stopped")
    return code if done else None


def run(args: list[str], limit: float, cwd=None, env=None, files=(), windows: Windows | None = None) -> int | None:
    """Runs a tool to its end, or stops it and everything it started when its time is up. Returns its exit code, or
    None if its time was up. Anything still running shortly after the tool ends is stopped, and is an error."""
    if windows is None and os.name == "posix" and sys.platform == "linux":
        return _linux(args, limit, cwd, env, files)
    job = Job(windows)
    job.start(args, cwd, env, files)
    ended = rest = False
    try:
        ended = rest = job.wait(limit)                    # until `empty` confirms the end
        rest = ended and not job.empty(GRACE)
    finally:
        if not ended or rest:
            job.stop()
    code = job.code()
    job.close()
    if rest:
        raise JobError(f"{args[0]} left something running after it ended, so its job was stopped")
    return code if ended else None

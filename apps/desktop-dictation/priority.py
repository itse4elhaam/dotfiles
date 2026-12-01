"""Temporarily pause capped-*.scope background jobs during dictation finalization."""
import atexit
from pathlib import Path
import signal
import subprocess
import sys
import threading

MAX_PAUSE_SECONDS = 15.0
SUBPROCESS_TIMEOUT_SECONDS = 2.0


def _default_run(cmd, timeout=SUBPROCESS_TIMEOUT_SECONDS):
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


def _cgroup_is_already_stopped(cgroup_path, cgroup_root=Path("/sys/fs/cgroup"), proc_root=Path("/proc")):
    """Return True if the cgroup is frozen or any process in it is already in stopped state (T/t)."""
    if not cgroup_path:
        return False
    cg_dir = cgroup_root / cgroup_path.lstrip("/")
    try:
        freeze_file = cg_dir / "cgroup.freeze"
        if freeze_file.is_file() and freeze_file.read_text().strip() == "1":
            return True
    except OSError:
        pass
    try:
        pids = [line.strip() for line in (cg_dir / "cgroup.procs").read_text().splitlines() if line.strip()]
    except OSError:
        return False
    for pid in pids:
        try:
            for line in (proc_root / pid / "status").read_text().splitlines():
                if line.startswith("State:"):
                    state = line.split(":", 1)[1].strip()
                    if state and state[0] in ("T", "t"):
                        return True
                    break
        except OSError:
            continue
    return False


class ScopePauseGuard:
    """Pause running capped-*.scope user units with SIGSTOP and always SIGCONT only those paused."""

    def __init__(
        self,
        max_pause_seconds=MAX_PAUSE_SECONDS,
        run_cmd=_default_run,
        is_stopped=_cgroup_is_already_stopped,
    ):
        self.max_pause_seconds = max_pause_seconds
        self._run_cmd = run_cmd
        self._is_stopped = is_stopped
        self._lock = threading.Lock()
        self._paused_units = []
        self._timer = None
        self._atexit_registered = False

    def install_cleanup_handlers(self):
        """Register atexit, SIGTERM, and SIGINT handlers so scopes are never left frozen."""
        if not self._atexit_registered:
            atexit.register(self.resume)
            self._atexit_registered = True
        for sig in (signal.SIGTERM, signal.SIGINT):
            previous = signal.getsignal(sig)

            def _handler(signum, frame, prev=previous):
                self.resume()
                if callable(prev):
                    prev(signum, frame)
                elif prev == signal.SIG_DFL:
                    signal.signal(signum, signal.SIG_DFL)
                    signal.raise_signal(signum)

            signal.signal(sig, _handler)

    def _list_running_capped_scopes(self):
        try:
            result = self._run_cmd([
                "systemctl", "--user", "list-units", "capped-*.scope",
                "--state=running", "--plain", "--no-legend", "--no-pager", "--full",
            ])
        except (OSError, subprocess.SubprocessError):
            return []
        if result.returncode != 0:
            return []
        units = []
        for line in result.stdout.splitlines():
            parts = line.split()
            if parts and parts[0].startswith("capped-") and parts[0].endswith(".scope"):
                units.append(parts[0])
        return units

    def _control_group(self, unit):
        try:
            result = self._run_cmd([
                "systemctl", "--user", "show", "-p", "ControlGroup", "--value", unit,
            ])
        except (OSError, subprocess.SubprocessError):
            return ""
        if result.returncode != 0:
            return ""
        return result.stdout.strip()

    def pause(self):
        """SIGSTOP all currently running, non-stopped capped-*.scope units."""
        with self._lock:
            if self._paused_units:
                return list(self._paused_units)
            units = self._list_running_capped_scopes()
            paused = []
            for unit in units:
                cg = self._control_group(unit)
                if self._is_stopped(cg):
                    continue
                try:
                    res = self._run_cmd([
                        "systemctl", "--user", "kill", "--signal=SIGSTOP", "--kill-who=all", unit,
                    ])
                except (OSError, subprocess.SubprocessError):
                    continue
                if res.returncode == 0:
                    paused.append(unit)
            self._paused_units = paused
            if paused and self.max_pause_seconds and self.max_pause_seconds > 0:
                timer = threading.Timer(self.max_pause_seconds, self.resume)
                timer.daemon = True
                self._timer = timer
                timer.start()
            return list(paused)

    def resume(self):
        """SIGCONT only the units paused by this guard."""
        with self._lock:
            timer, self._timer = self._timer, None
            if timer is not None:
                timer.cancel()
            units, self._paused_units = self._paused_units, []
            resumed = []
            for unit in units:
                try:
                    res = self._run_cmd([
                        "systemctl", "--user", "kill", "--signal=SIGCONT", "--kill-who=all", unit,
                    ])
                    if res.returncode == 0:
                        resumed.append(unit)
                except (OSError, subprocess.SubprocessError) as error:
                    print(f"Failed to resume {unit}: {error}", file=sys.stderr)
            return resumed

    @property
    def paused_units(self):
        with self._lock:
            return list(self._paused_units)

    def __enter__(self):
        self.pause()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.resume()
        return False

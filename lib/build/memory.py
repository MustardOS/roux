"""Keep Roux within the memory, disk space and priority this computer can spare."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

MIB = 1024 * 1024


def available_mib():
    available = next(int(line.split()[1]) * 1024 for line in Path("/proc/meminfo").read_text().splitlines()
                     if line.startswith("MemAvailable:"))
    root = Path("/sys/fs/cgroup")
    for line in Path("/proc/self/cgroup").read_text().splitlines():
        if not line.startswith("0::"):
            continue
        group = root / line[3:].lstrip("/")
        # A container can expose just the root of its delegated hierarchy.
        if not group.is_dir() or ".." in group.parts:
            group = root
        while True:
            for setting in ("memory.high", "memory.max"):
                try:
                    limit = (group / setting).read_text().strip()
                    if limit != "max":
                        used = int((group / "memory.current").read_text())
                        available = min(available, max(0, int(limit) - used))
                except FileNotFoundError:
                    pass
            if group == root:
                break
            group = group.parent
    return available // MIB


def is_cgroup_constrained():
    """Check if we are hitting a tight cgroup limit rather than global memory."""
    root = Path("/sys/fs/cgroup")
    try:
        for line in Path("/proc/self/cgroup").read_text().splitlines():
            if not line.startswith("0::"):
                continue
            group = root / line[3:].lstrip("/")
            if not group.is_dir() or ".." in group.parts:
                group = root
            while True:
                for setting in ("memory.high", "memory.max"):
                    try:
                        limit_str = (group / setting).read_text().strip()
                        if limit_str != "max":
                            limit = int(limit_str)
                            used = int((group / "memory.current").read_text())
                            # If cgroup free space is tighter than global memory
                            if (limit - used) < (available_mib() * MIB):
                                return True
                    except FileNotFoundError:
                        pass
                if group == root:
                    break
                group = group.parent
    except Exception:
        pass
    return False


def no_swap(pid):
    root = Path("/sys/fs/cgroup")
    line = next((line for line in Path("/proc/self/cgroup").read_text().splitlines() if line.startswith("0::")), None)
    if line is None:
        return "no cgroup v2 hierarchy"
    group = root / line[3:].lstrip("/")
    if group.name.startswith("roux-"):
        return None
    parent = group.parent
    if group == root or "memory" not in (parent / "cgroup.subtree_control").read_text().split():
        return "the memory controller is not available here"
    for stale in parent.glob("roux-*"):
        try:
            stale.rmdir()
        except OSError:
            pass
    target = parent / f"roux-{pid}"
    try:
        target.mkdir(exist_ok=True)
        for name in ("memory.swap.max", "memory.zswap.max"):
            if (target / name).exists():
                (target / name).write_text("0")
        (target / "cgroup.procs").write_text(str(pid))
    except OSError as error:
        try:
            target.rmdir()
        except OSError:
            pass
        return f"cannot create {target}: {error.strerror}"
    return None


def low_priority(pid):
    try:
        Path(f"/proc/{pid}/oom_score_adj").write_text("500")
        if os.environ.get("ROUX_PRIORITY") != "normal":
            os.setpriority(os.PRIO_PROCESS, pid, max(10, os.getpriority(os.PRIO_PROCESS, pid)))
            subprocess.run(["ionice", "-c", "2", "-n", "7", "-p", str(pid)], capture_output=True, check=False)
            line = next(line for line in Path(f"/proc/{pid}/cgroup").read_text().splitlines() if line.startswith("0::"))
            group = Path("/sys/fs/cgroup") / line[3:].lstrip("/")
            if group.name.startswith("roux-"):
                (group / "cpu.weight").write_text("20")
    except (OSError, StopIteration):
        pass


def disk_reserve():
    return budget("ROUX_DISK_RESERVE_GIB", 20) * 1024 ** 3


def disk_problem():
    for key in ("ROUX_OUT_ROOT", "ROUX_WORKSPACE", "TMPDIR", "ROUX_SOURCES"):
        path = os.environ.get(key)
        while path and not os.path.isdir(path):
            path = os.path.dirname(path)
        if path and shutil.disk_usage(path).free < disk_reserve():
            return (f"Only {shutil.disk_usage(path).free / 1024 ** 3:.1f} GiB is free at {path}, and Roux keeps {budget('ROUX_DISK_RESERVE_GIB', 20)} GiB free. "
                    "Free some space with ./roux tidy builds, or Information > Disk use and cleanup, or change ROUX_DISK_RESERVE_GIB")
    return None


def budget(key, default):
    try:
        value = int(os.environ.get(key, default))
        if value > 0:
            return value
    except ValueError:
        pass
    sys.exit(f"{key} must be a positive integer")


def memory_problem():
    available = available_mib()
    constrained = is_cgroup_constrained()
    reserve = 100 if constrained else reserve_mib()

    if available < reserve:
        if constrained:
            return f"Only {available} MiB is free in your cgroup slice, and Roux keeps 100 MiB free for cgroups."
        else:
            return f"Only {available} MiB of memory is free, and Roux keeps {reserve} MiB free."
    return None


def wait_until_clear(check):
    problem, until = check(), time.monotonic() + budget("ROUX_PAUSE_MINUTES", 10) * 60
    if not problem:
        return
    print(f"Waiting: {problem}", file=sys.stderr, flush=True)
    while problem:
        if time.monotonic() > until:
            sys.exit(f"Waiting did not help. {problem}")
        time.sleep(2)
        problem = check()
    print("Carrying on", file=sys.stderr, flush=True)


def reserve_mib():
    return budget("ROUX_MEMORY_RESERVE_MIB", 1024)


def job_limit(available, requested):
    constrained = is_cgroup_constrained()
    reserve = 100 if constrained else reserve_mib()
    return max(1, min(requested, (available - reserve) // budget("ROUX_MEMORY_PER_JOB_MIB", 1536)))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "noswap":
        problem = no_swap(int(sys.argv[2]))
        low_priority(int(sys.argv[2]))
        sys.exit(f"Roux may use swap: {problem}" if problem else 0)
    if sys.argv[-1] == "disk":
        sys.exit(disk_problem())
    if sys.argv[-1] == "build":
        wait_until_clear(lambda: disk_problem() or memory_problem())
    print(job_limit(available_mib(), int(sys.argv[1])))

"""Estimate build capacity from free host RAM and enclosing cgroup v2 limits."""
import os
from pathlib import Path
import sys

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


def budget(key, default):
    try:
        value = int(os.environ.get(key, default))
        if value > 0:
            return value
    except ValueError:
        pass
    sys.exit(f"{key} must be a positive integer")


def reserve_mib():
    return budget("ROUX_MEMORY_RESERVE_MIB", 1024)


def job_limit(available, requested):
    return max(1, min(requested, (available - reserve_mib()) // budget("ROUX_MEMORY_PER_JOB_MIB", 1536)))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "noswap":
        problem = no_swap(int(sys.argv[2]))
        sys.exit(f"Roux may use swap: {problem}" if problem else 0)
    available = available_mib()
    if len(sys.argv) > 2 and sys.argv[2] == "build" and available < reserve_mib():
        sys.exit(f"Only {available} MiB of RAM available. Free memory before starting another package.")
    print(job_limit(available, int(sys.argv[1])))

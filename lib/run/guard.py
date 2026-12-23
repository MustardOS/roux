"""Watch one Roux from outside it, and hold back whatever would stop this computer being usable."""
import fcntl
import os
from pathlib import Path
import shutil
import signal
import sys
import time

from idle import idle_seconds
from instance import read, started

GIB = 1024 ** 3
MIB = 1024 ** 2
IO_HIGH, IO_CALM, MEMORY_HIGH = 40, 10, 20
IO_PAUSE, IO_RUN = 60, 30
IDLE_CHECK, BACK_AGAIN = 5, 60
WAITING_SIGNALS = 1 << signal.SIGTERM - 1 | 1 << signal.SIGINT - 1 | 1 << signal.SIGHUP - 1


def number(path):
    try:
        return int(Path(path).read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def fields(path):
    try:
        return {line.split()[0]: int(line.split()[1]) for line in Path(path).read_text().splitlines()}
    except (OSError, ValueError, IndexError):
        return {}


def group_of(pid):
    try:
        for line in Path(f"/proc/{pid}/cgroup").read_text().splitlines():
            if line.startswith("0::") and os.path.basename(line).startswith("roux-"):
                return Path("/sys/fs/cgroup") / line[3:].lstrip("/")
    except OSError:
        pass
    return None


def limit_memory(group, reserve):
    """Hold the run to what is free, and return how full that is."""
    available = fields("/proc/meminfo").get("MemAvailable:", 0) * 1024
    short = 1 if available < reserve // 2 else 0.9 if available < reserve * 3 // 4 else 0
    current, stat = number(group / "memory.current") if group else None, fields(group / "memory.stat") if group else {}
    if current is None:
        return short
    used = current - stat.get("inactive_file", 0) - stat.get("active_file", 0)
    high = max(GIB // 2, used + available - reserve)
    try:
        (group / "memory.high").write_text(str(high))
        (group / "memory.max").write_text(str(high + reserve // 4))
    except OSError:
        return short
    return max(short, used / high)


def others_stalled(group, kind):
    """The share of the last ten seconds that the worst affected other program spent waiting."""
    top = next((one for one in (group.parents if group else ()) if one.name.startswith("user@")), None)
    if not top:
        return 0
    worst = 0
    for other in (top / "session.slice", *(top / "app.slice").glob("*/")):
        if other in group.parents or other.name.startswith("roux-"):
            continue
        try:
            line = next(line for line in (other / f"{kind}.pressure").read_text().splitlines() if line.startswith("full"))
            worst = max(worst, float(line.split()[1].partition("=")[2]))
        except (OSError, StopIteration, ValueError):
            pass
    return worst


def step_aside(group):
    try:
        own = group.parent / f"roux-guard-{os.getpid()}"
        own.mkdir(exist_ok=True)
        (own / "cgroup.procs").write_text(str(os.getpid()))
    except OSError:
        pass


def resident(pid):
    try:
        return int(Path(f"/proc/{pid}/statm").read_text().split()[1])
    except (OSError, ValueError, IndexError):
        return 0


def parents():
    found = {}
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            try:
                found[int(entry)] = int(Path(f"/proc/{entry}/stat").read_text().rsplit(")", 1)[1].split()[1])
            except (OSError, IndexError):
                pass
    return found


def members(group, pid=None):
    if group:
        try:
            return [one for one in map(int, (group / "cgroup.procs").read_text().split()) if one != os.getpid()]
        except OSError:
            return []
    tree, found = parents(), {pid}
    while True:
        more = {one for one, parent in tree.items() if parent in found and one != os.getpid()} - found
        if not more:
            return list(found - {None})
        found |= more


def kept(pid):
    try:
        return b"\0ROUX_KEEP=1\0" in b"\0" + Path(f"/proc/{pid}/environ").read_bytes()
    except OSError:
        return False


def worker(pid, root):
    try:
        words = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return False
    ours = root.encode() + b"/"
    return not kept(pid) and not any(word == ours + b"roux" or word.startswith(ours + b"lib/") for word in words)


def stop(pids, code):
    for pid in pids:
        try:
            os.kill(pid, code)
        except OSError:
            pass


def tell(state, pid, values, message):
    (state / "stopped").write_text(message + "\n")
    if values.get("command"):
        try:
            with open(f"/proc/{pid}/fd/2", "a", encoding="utf-8") as handle:
                handle.write(f"\n{message}\n")
        except OSError:
            pass


def signalled(pid):
    try:
        lines = Path(f"/proc/{pid}/status").read_text().splitlines()
        return any(int(line.split()[1], 16) & WAITING_SIGNALS for line in lines if line.startswith(("SigPnd", "ShdPnd")))
    except (OSError, ValueError, IndexError):
        return False


class Pause:
    def __init__(self, state, pid):
        self.note, self.pid, self.held, self.reason = state / "paused", pid, {}, ""
        self.note.unlink(missing_ok=True)

    def say(self, values, message):
        if values.get("command"):
            try:
                with open(f"/proc/{self.pid}/fd/2", "a", encoding="utf-8") as handle:
                    handle.write(message + "\n")
            except OSError:
                pass

    def hold(self, values, reason, pids):
        for one in set(self.held) - set(pids):
            self.free(one)
        for one in pids:
            if signalled(one):
                self.free(one)
            elif one not in self.held:
                self.held[one] = started(one)
                stop([one], signal.SIGSTOP)
        if reason != self.reason:
            self.reason = reason
            self.note.write_text(reason + "\n")
            self.say(values, f"Paused: {reason}. Roux carries on by itself when this clears.")

    def free(self, one):
        if one in self.held and started(one) == self.held.pop(one):
            stop([one], signal.SIGCONT)

    def release(self, values):
        for one in list(self.held):
            self.free(one)
        if self.reason:
            self.reason = ""
            self.note.unlink(missing_ok=True)
            self.say(values, "Carrying on")


def low_disk(values):
    floor = int(values.get("disk") or 20) * GIB // 4
    for place in {values.get("output"), values.get("workspace"), values.get("temp")} - {None, ""}:
        try:
            free = shutil.disk_usage(place).free
        except OSError:
            continue
        if free < floor:
            return f"only {free / GIB:.1f} GiB is left at {place}"
    return ""


def watch(root, pid, state, pause):
    born, group, killed = started(pid), None, 0
    memory_since = disk_since = io_since = None
    holding, io_after, idle_after, in_use = 0, 0, 0, False
    while started(pid) == born:
        values, now = read(state / "running"), time.monotonic()
        patience = int(values.get("pause") or 10) * 60
        if not group:
            group = group_of(pid)
            if group:
                step_aside(group)
        workers = [one for one in members(group, pid) if one != pid and worker(one, root)]
        largest = max(workers, key=resident, default=None)

        full = limit_memory(group, int(values.get("memory") or 1024) * MIB)
        short = full > (0.85 if memory_since else 0.97) or others_stalled(group, "memory") > MEMORY_HIGH
        if not short or not workers:
            memory_since = None
        elif memory_since is None or largest != holding:
            memory_since, holding = now, largest
        kills = fields(group / "memory.events").get("oom_kill", 0) if group else 0
        overdue = memory_since is not None and now - memory_since > patience
        if overdue:
            stop([largest], signal.SIGKILL)
            memory_since = None
        if overdue or kills > killed:
            killed = kills
            tell(state, pid, values, "A program in this build needed more memory than this computer can spare, and waiting did not help, so it was stopped. "
                 "Lower ROUX_JOBS or ROUX_PARALLEL, or close other programs, then try again.")

        disk = low_disk(values)
        disk_since = (disk_since or now) if disk and workers else None
        if disk_since and now - disk_since > patience:
            pause.release({})
            stop(workers, signal.SIGTERM)
            tell(state, pid, values, f"Roux waited, but {disk}, so it stopped its work to keep this computer usable. Free some space, then try again.")
            time.sleep(1)
            continue

        stalled = others_stalled(group, "io")
        if io_since and (stalled < IO_CALM or now - io_since > IO_PAUSE):
            io_since, io_after = None, now + IO_RUN
        elif not io_since and stalled > IO_HIGH and now > io_after and workers:
            io_since = now

        away = int(values.get("idle") or 0) * 60
        if away and now >= idle_after:
            idle_after, seconds = now + IDLE_CHECK, idle_seconds()
            in_use = seconds is not None and seconds < (away if in_use else BACK_AGAIN)
        elif not away:
            in_use = False

        if disk:
            pause.hold(values, disk, workers)
        elif in_use:
            pause.hold(values, "you are using this computer", workers)
        elif io_since:
            pause.hold(values, "other programs are waiting for the disk", workers)
        elif memory_since is not None:
            pause.hold(values, "memory is short, so one program runs at a time", [one for one in workers if one != largest])
        else:
            pause.release(values)
        time.sleep(1)
    return group


def main():
    root, pid = sys.argv[1], int(sys.argv[2])
    state = Path(root) / ".state"
    lock = open(state / "guard", "w", encoding="utf-8")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return
    try:
        Path("/proc/self/oom_score_adj").write_text("0")
    except OSError:
        pass
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    pause = Pause(state, pid)
    try:
        group = watch(root, pid, state, pause)
    finally:
        pause.release({})
    if group:
        for code, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 1)):
            until = time.time() + wait
            left = [one for one in members(group) if not kept(one)]
            stop(left, code)
            while time.time() < until and [one for one in members(group) if not kept(one)]:
                time.sleep(0.1)
        for name in ("memory.high", "memory.max"):
            try:
                (group / name).write_text("max")
            except OSError:
                pass
        try:
            group.rmdir()
        except OSError:
            pass


if __name__ == "__main__":
    main()

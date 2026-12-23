"""Builds put aside until nobody is using this computer."""
import fcntl
import os
import shlex
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from idle import idle_seconds
from instance import length, read, started

ALLOWED = {"image", "release", "build", "rebuild", "retry", "toolchain", "fetch", "fetch-all", "updates", "rootfs", "overlay", "lib32", "package", "test-image", "shrink",
           "verify", "frontend"}
INSIDE = os.environ.get("ROUX_INSTANCE", "")
TARGET = ("ROUX_ARCH", "ROUX_ARCH_GIVEN", "ROUX_PLATFORM", "ROUX_PLATFORM_GIVEN", "ROUX_BOARD")
OPTIONS = {"-p", "--platform", "-a", "--arch", "-b", "--board"}


class Queue:
    def __init__(self, root):
        self.root, self.path = root, os.path.join(root, ".state/queue")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)

    def change(self, work=None):
        with open(self.path + ".lock", "a", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                with open(self.path, encoding="utf-8") as handle:
                    rows = [line.rstrip("\n") for line in handle if line.strip()]
            except OSError:
                rows = []
            if work:
                work(rows)
                with open(self.path + ".new", "w", encoding="utf-8") as handle:
                    handle.writelines(row + "\n" for row in rows)
                os.replace(self.path + ".new", self.path)
            return rows


def add(queue, words):
    rest = list(words)
    while rest and rest[0] in OPTIONS:
        rest = rest[2:]
    if not rest or rest[0] not in ALLOWED or rest[:2] == ["frontend", "push"] or rest[:2] == ["release", "run"]:
        sys.exit(f"Only builds can be queued: {', '.join(sorted(ALLOWED))}")
    row = shlex.join(words)
    if row in queue.change():
        print(f"./roux {row} is already queued")
        return
    count = len(queue.change(lambda rows: rows.append(row)))
    print(f"Queued ./roux {row}\n{count} waiting. ./roux queue run starts them once this computer is not being used.")


def show(queue):
    rows = queue.change()
    if not rows:
        print("Nothing is queued. Add a build with ./roux queue add, such as ./roux queue add image RG35XX-H")
    for number, row in enumerate(rows, 1):
        print(f"  {number}  ./roux {row}")


def remove(queue, which):
    if which == "all":
        queue.change(lambda rows: rows.clear())
        print("The queue is empty")
        return
    rows = queue.change()
    if not which.isdigit() or not 1 <= int(which) <= len(rows):
        sys.exit("Give the number ./roux queue shows, or all")
    row = rows[int(which) - 1]
    queue.change(lambda rows: rows.remove(row))
    print(f"Removed ./roux {row}")


def busy(root):
    values = read(os.path.join(root, ".state/running"))
    return bool(values.get("pid")) and values["pid"] != INSIDE and started(values["pid"]) == values.get("start")


def say(text, last=[""]):
    if text != last[0]:
        last[0] = text
        print(text if INSIDE else f"{time.strftime('%H:%M:%S')}  {text}", flush=True)


def wait(root, minutes):
    while True:
        seconds = idle_seconds()
        if busy(root):
            say("Waiting for the Roux already running")
        elif seconds is None:
            say("Roux cannot tell when this computer is in use, so it starts now")
            return
        elif seconds < minutes * 60:
            say(f"Waiting until nobody has used this computer for {length(minutes * 60)}")
        elif os.getloadavg()[0] > (os.cpu_count() or 2) / 2:
            say("Waiting for other programs to finish their work")
        else:
            return
        time.sleep(5)


def pause_when_used(root, minutes):
    """The menu's own guard watches builds started from it, so it has to be told."""
    if INSIDE:
        with open(os.path.join(root, ".state/running"), "a", encoding="utf-8") as handle:
            handle.write(f"idle={minutes}\n")


def build(root, row, minutes):
    env = {name: value for name, value in os.environ.items() if not INSIDE or name not in TARGET}
    child = subprocess.Popen([os.path.join(root, "roux"), *shlex.split(row)], env=dict(env, ROUX_WAIT_IDLE=minutes), stdin=subprocess.DEVNULL)
    pause_when_used(root, minutes)
    try:
        return child.wait()
    except KeyboardInterrupt:
        child.wait()
        raise
    finally:
        pause_when_used(root, "")


def run(queue, minutes, now):
    if os.path.exists(queue.path + ".run"):
        pid, _, start = open(queue.path + ".run", encoding="utf-8").read().partition(" ")
        if start and started(pid) == start.strip():
            sys.exit("Another terminal is already running the queue")
    with open(queue.path + ".run", "w", encoding="utf-8") as handle:
        handle.write(f"{os.getpid()} {started(os.getpid())}")
    done, failed = 0, []
    try:
        while row := next((row for row in queue.change() if row not in failed), None):
            if not now:
                wait(queue.root, minutes)
            say(f"Starting ./roux {row}")
            began = time.time()
            code = build(queue.root, row, "" if now else str(minutes))
            if code in (130, -signal.SIGINT):
                raise KeyboardInterrupt
            if code:
                failed.append(row)
            else:
                done += 1
                queue.change(lambda rows: rows.remove(row) if row in rows else None)
            say(f"{'Finished' if code == 0 else 'Failed'}: ./roux {row}, after {length(time.time() - began)}")
    except KeyboardInterrupt:
        print("\nStopped. Whatever had not finished is still queued.")
        return 130
    finally:
        os.remove(queue.path + ".run")
    if failed:
        print(f"\n{done} finished. These failed, and are still queued:\n" + "\n".join(f"  ./roux {row}" for row in failed))
    else:
        print(f"\nThe queue is empty: {done} finished")
    return 1 if failed else 0


def main():
    root, minutes, *words = sys.argv[1:]
    queue = Queue(root)
    action, rest = (words[0], words[1:]) if words else ("list", [])
    if action == "add" and rest:
        add(queue, rest)
    elif action == "list" and not rest:
        show(queue)
    elif action == "rows" and not rest:
        for number, row in enumerate(queue.change(), 1):
            print(f"{number}\t{row}")
    elif action == "remove" and len(rest) == 1:
        remove(queue, rest[0])
    elif action == "run" and rest in ([], ["--now"]):
        return run(queue, int(minutes), bool(rest))
    else:
        sys.exit("Usage: ./roux queue [add COMMAND... | remove NUMBER|all | run [--now]]")
    return 0


if __name__ == "__main__":
    sys.exit(main())

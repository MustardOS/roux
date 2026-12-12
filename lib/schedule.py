import os
import shlex
import subprocess
import sys
import time

from memory import available_mib, job_limit, reserve_mib


def recipe_fields(cache, name):
    path = os.path.join(cache, name + ".sh")
    if not os.path.exists(path):
        sys.exit(f"No recipe named {name}")
    fields = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if "=" not in line or line.startswith((" ", "\t")):
                continue
            key, value = line.rstrip("\n").split("=", 1)
            if key in ("DEPENDS", "HOST_DEPENDS"):
                fields[key] = shlex.split(value)[0].split() if value else []
    return fields.get("DEPENDS", []) + fields.get("HOST_DEPENDS", [])


def closure(cache, targets):
    graph = {}
    pending = list(targets)
    while pending:
        name = pending.pop()
        if name in graph:
            continue
        graph[name] = recipe_fields(cache, name)
        pending.extend(graph[name])
    return graph


def main():
    cache, slots, command = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
    separator = command.index("--")
    targets, command = command[separator + 1:], command[:separator]
    graph = closure(cache, targets)

    session = os.environ.get("ROUX_SESSION", "")
    jobs = int(os.environ["ROUX_JOBS"])
    done = {name for name in graph if session and os.path.exists(os.path.join(session, name))}
    running, failed = {}, []
    durations, longest, predecessor = {}, {}, {}
    while len(done) < len(graph):
        if not failed:
            ready = sorted(name for name, needs in graph.items()
                           if name not in done and name not in running and all(need in done for need in needs))
            free = jobs - sum(count for _, count, _ in running.values())
            if ready and free and len(running) < slots:
                available = available_mib()
                if available < reserve_mib():
                    if not running:
                        sys.exit(f"Only {available} MiB available before starting {ready[0]}")
                    free = 0
                else:
                    free = job_limit(available, free)
            batch = ready[:min(slots - len(running), free)]
            for index, name in enumerate(batch):
                count = free // (len(batch) - index)
                env = dict(os.environ, ROUX_WORKER_JOBS=str(count))
                running[name] = subprocess.Popen(command + [name], env=env), count, time.monotonic()
                free -= count
        if not running:
            break
        # Readiness cannot change until a worker exits.
        while all(process.poll() is None for process, _, _ in running.values()):
            time.sleep(0.05)
        for name, (process, _, started) in list(running.items()):
            code = process.poll()
            if code is None:
                continue
            del running[name]
            if code == 0:
                done.add(name)
                durations[name] = time.monotonic() - started
                parent = max((dep for dep in graph[name] if dep in longest), key=longest.get, default=None)
                predecessor[name] = parent
                longest[name] = durations[name] + longest.get(parent, 0)
            else:
                failed.append(name)

    if longest:
        end = max(longest, key=longest.get)
        chain, step = [], end
        while step is not None:
            chain.append(f"{step} ({durations[step]:.1f}s)")
            step = predecessor[step]
        print(f"Longest completed dependency chain ({longest[end]:.1f}s): " + " -> ".join(reversed(chain)), flush=True)

    if failed:
        sys.exit(f"Failed: {' '.join(failed)}")
    missing = set(graph) - done
    if missing:
        sys.exit(f"Not built because of a dependency loop: {' '.join(sorted(missing))}")


if __name__ == "__main__":
    main()

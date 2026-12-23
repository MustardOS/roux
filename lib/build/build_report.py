import collections
import json
import os
import re
import shutil
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time

# Isolated Python mode excludes the local module directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from schedule import closure


def build(root, workspace, options, command, targets):
    env = dict(os.environ, ROUX_TRACKED_BUILD="1")
    env.pop("ROUX_SESSION_KEY", None)
    env["ROUX_PLATFORM"] = options[3] if len(options) >= 4 else ""
    env["ROUX_BOARD"] = options[5] if len(options) == 6 else ""
    try:
        result = subprocess.run([root + "/roux", *options, command, *targets], env=env)
    except KeyboardInterrupt:
        return 130
    if result.returncode and result.returncode not in (130, -2):
        workspace.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=workspace, delete=False) as handle:
            json.dump([options, command, targets], handle)
        os.replace(handle.name, workspace / "failed-build.json")
        print("Retry these targets with ./roux retry, or see what went wrong with ./roux explain", file=sys.stderr)
    return result.returncode if result.returncode >= 0 else 128 - result.returncode


def why(cache, package, targets):
    graph = closure(cache, targets)
    queue = collections.deque(targets)
    parent = dict.fromkeys(targets)
    while queue:
        name = queue.popleft()
        if name == package:
            path = [name]
            while parent[name] is not None:
                name = parent[name]
                path.append(name)
            print(" -> ".join(reversed(path)))
            return 0
        for dependency in graph[name]:
            if dependency not in parent:
                parent[dependency] = name
                queue.append(dependency)
    print(f"{package} is outside this build's dependency tree")
    return 1


def owns(path, roots, cache):
    parts = Path(path).parts
    if not Path(path).is_absolute() or ".." in parts or len(parts) < 2:
        sys.exit("Enter an absolute installed file path")
    found = False
    for root in dict.fromkeys(filter(None, roots)):
        for tree in sorted((Path(root) / "pkg").glob("*")):
            # Never follow an installed absolute directory symlink into the host.
            candidate = tree
            for part in parts[1:]:
                if candidate.is_symlink():
                    break
                candidate /= part
            else:
                if candidate.is_symlink() or candidate.is_file():
                    cached = Path(cache) / (tree.name + ".sh")
                    origin = ""
                    if cached.is_file():
                        with cached.open() as handle:
                            source = shlex.split(handle.readline().removeprefix("RECIPE="))
                        origin = source[0].removeprefix("$ROUX_ROOT/") if source else ""
                    print(f"{tree.name}  {origin}  ({root})")
                    found = True
    if not found:
        print(f"No built package records {path} for this target")
    return int(not found)


FAULT = re.compile(r"(^|[^a-z])(error|fatal|undefined reference|not found|no such file)\b", re.IGNORECASE)


def save(root, folder, action_log):
    """Gathers what someone helping would ask for, without the user's name or home folder."""
    home, user = str(Path.home()), os.environ.get("USER", "")

    def tidy(text):
        text = re.sub(r"\x1b\[[0-9;]*m", "", text)
        text = text.replace(home, "~") if home != "/" else text
        return re.sub(rf"\b{re.escape(user)}\b", "USER", text) if len(user) > 2 and user != "root" else text

    def lines_of(path):
        try:
            return Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as problem:
            return [f"Could not read it: {problem.strerror}"]

    system = {}
    for line in lines_of("/etc/os-release"):
        key, _, value = line.partition("=")
        system[key] = value.strip('"')
    commit = subprocess.run(["git", "-C", root, "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    action = lines_of(action_log)
    out = [f"Roux report, {time.strftime('%Y-%m-%d %H:%M')}", f"Roux commit: {commit.stdout.strip() or 'unknown'}",
           f"System: {system.get('PRETTY_NAME', 'unknown')}, Linux {os.uname().release} {os.uname().machine}",
           f"Processors: {os.cpu_count()}", f"Memory: {os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 1024 ** 3:.1f} GiB",
           f"Free disk space: {shutil.disk_usage(root).free / 1024 ** 3:.1f} GiB", "", "== What ran", *action[:3], "", "== End of its log", *action[-60:]]
    seen = set()
    for line in action:
        found = re.search(r"Error: (\S+) failed, the full log is (.+)$", line)
        if found and found[1] not in seen:
            seen.add(found[1])
            log = lines_of(found[2])
            first = next((number for number, text in enumerate(log) if FAULT.search(text)), None)
            if first is not None:
                out += ["", f"== {found[1]}, first error", *log[max(0, first - 10):first + 20]]
            out += ["", f"== {found[1]}, end of its log", *log[-60:]]
    os.makedirs(folder, exist_ok=True)
    path = Path(folder) / "report.txt"
    path.write_text(tidy("\n".join(out)) + "\n", encoding="utf-8")
    print(f"Report saved as {path}. Your name and home folder are left out; read it through before sharing it.")
    return 0


def main(action, *args):
    if action == "save":
        return save(*args)
    if action == "owns":
        return owns(args[0], args[2:], args[1])
    if action == "why":
        return why(args[0], args[1], args[2:])
    root, workspace, *rest = args
    directory = Path(workspace) / "var"
    if action == "retry":
        try:
            options, command, targets = json.loads((directory / "failed-build.json").read_text())
        except FileNotFoundError:
            sys.exit("No failed package build has been recorded")
        except (ValueError, TypeError):
            sys.exit("Could not read the saved build")
        if (not isinstance(options, list) or len(options) not in (2, 4, 6) or options[0] != "-a"
                or (len(options) >= 4 and options[2] != "-p") or (len(options) == 6 and options[4] != "-b")
                or not isinstance(targets, list)
                or not targets or not all(isinstance(word, str) for word in options + targets)):
            sys.exit("Invalid saved build arguments")
    else:
        arch, platform, command, *targets = rest
        platform, _, board = platform.partition("@")
        options = ["-a", arch] + (["-p", platform] if platform else []) + (["-b", board] if board else [])
    if command not in ("build", "rebuild"):
        sys.exit("Unknown recorded build command")
    return build(root, directory, options, command, targets)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))

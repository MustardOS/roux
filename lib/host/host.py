import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LIST = os.path.join(ROOT, "lib", "host", "host.list")
MARKS = {"ok": "✓", "warn": "!", "fail": "✗"}
UNSAFE_PATH = re.compile(r"[\s:;'\"\\$`*?\[\]{}()<>|&#!=%]")
TRACE = []
TRACE_LIMIT = 4000
CURRENT = threading.local()


def note(command, result=None, error=None, started=None):
    TRACE.append({"program": getattr(CURRENT, "name", ""), "command": command, "result": result, "error": error,
                  "seconds": time.monotonic() - started if started else 0})


def run(command, source=None, cwd=None):
    started = time.monotonic()
    try:
        result = subprocess.run(command, input=source, capture_output=True, text=True, timeout=120, cwd=cwd)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        note(command, error=str(error), started=started)
        return None
    note(command, result, started=started)
    return result


def outside():
    return not os.environ.get("ROUX_VM_INSIDE")


def vm_folders():
    home = os.environ.get("ROUX_WORKSPACE") or os.path.join(ROOT, "workspace")
    return os.path.join(ROOT, "lib", "vm"), os.path.join(home, "vm")


def vm_ready():
    folder, home = vm_folders()
    found = run([sys.executable, "-I", os.path.join(folder, "system.py"), "ready", home])
    return bool(found) and found.returncode == 0


def vm_row():
    folder, home = vm_folders()
    probe = run([os.path.join(folder, "enter.py"), "--probe"])
    if not probe or probe.returncode:
        return "fail", "Roux's VM", "this computer does not let it start; ./roux setup --check says how to allow it"
    name = run([sys.executable, "-I", os.path.join(folder, "system.py"), "name", home])
    state = "is ready" if vm_ready() else "can run here, and the first build downloads it"
    return "ok", "Roux's VM", f"{name.stdout.strip() if name else 'Debian'} {state}"


def load(path=LIST):
    found, current = {"program": [], "built": []}, None
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            text = line.split("#", 1)[0].strip()
            if text.startswith("[") and text.endswith("]"):
                current = text[1:-1]
            elif text and current in found:
                found[current].append([part.strip() for part in text.split("|")])
    programs = [{"name": row[0], "need": row[1], "minimum": "" if row[2] == "-" else row[2], "purpose": row[3],
                 "problem": ""} for row in found["program"]]
    built = [{"name": row[0], "recipe": row[1], "args": row[2].split()} for row in found["built"]]
    return programs, built


def os_release(path="/etc/os-release"):
    fields = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                key, sep, value = line.strip().partition("=")
                if sep and key:
                    fields[key] = value.strip().strip("\"'")
    except OSError:
        pass
    return fields


def numbers(text):
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "") or re.fullmatch(r"\s*(\d+)()()\s*", text or "")
    return tuple(int(part or 0) for part in match.groups()) if match else None


def version_problem(path, program):
    if not program["minimum"]:
        return ""
    result = run([path, "--version"])
    found = numbers((result.stdout + result.stderr) if result else "")
    if not found:
        return "its version cannot be read"
    if found < numbers(program["minimum"]):
        text = result.stdout + result.stderr
        shown = (re.search(r"\d+\.\d+(?:\.\d+)?", text) or re.search(r"\d+", text)).group(0)
        return f"version {shown} is older than {program['minimum']}"
    return ""


def survey(quick=False):
    programs, built = load()
    for program in programs:
        CURRENT.name = program["name"]
        program["path"] = shutil.which(program["name"]) or ""
        program["problem"] = "missing" if not program["path"] else "" if quick else version_problem(program["path"], program)
    return programs, built


def runs_programs(path):
    try:
        with tempfile.TemporaryDirectory(prefix=".roux-host-", dir=path) as work:
            script = os.path.join(work, "probe")
            with open(script, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\nexit 0\n")
            os.chmod(script, 0o755)
            ran = run([script])
            return bool(ran) and ran.returncode == 0
    except OSError:
        return False


def places():
    names = (("the Roux checkout", "ROUX_ROOT"), ("output/", "ROUX_OUT_ROOT"), ("sources/", "ROUX_SOURCES"),
             ("the workspace", "ROUX_WORKSPACE"), ("the temporary folder", "TMPDIR"), ("the ccache", "ROUX_CCACHE_DIR"))
    return [(label, os.environ[key]) for label, key in names if os.environ.get(key)]


def folder_problems():
    problems, seen = [], set()
    for label, path in places():
        if UNSAFE_PATH.search(path):
            problems.append(f"{label} is at {path}, and build systems break on spaces and shell characters in paths")
            continue
        if not os.path.isdir(path):
            continue
        if mount_options(os.path.realpath(path)).rpartition("(")[2].startswith(("tmpfs", "ramfs")):
            problems.append(f"{label} is at {path}, which is held in memory, so move it to a disk")
            continue
        device = os.stat(path).st_dev
        if device in seen:
            continue
        seen.add(device)
        try:
            with tempfile.TemporaryDirectory(prefix=".roux-host-", dir=path) as work:
                open(os.path.join(work, "probe"), "w").close()
                try:
                    os.symlink("probe", os.path.join(work, "link"))
                except OSError:
                    problems.append(f"{label} is on a file system without symbolic links")
                open(os.path.join(work, "case"), "w").close()
                if os.path.exists(os.path.join(work, "CASE")):
                    problems.append(f"{label} is on a file system that ignores letter case")
        except OSError as error:
            problems.append(f"{label} cannot be written to ({error.strerror})")
            continue
        if not runs_programs(path):
            problems.append(f"{label} is on a file system that cannot run programs (mounted noexec?)")
    return problems


def ccache_state():
    setting = os.environ.get("ROUX_CCACHE", "auto")
    if setting not in ("auto", "0", "1"):
        return "warn", f"ROUX_CCACHE={setting} is not auto, 0 or 1, so Roux treats it as auto"
    if setting == "0":
        return "ok", "turned off (ROUX_CCACHE=0)"
    return "ok", f"in use (ROUX_CCACHE={setting})"


def built_problems(built):
    host_out = os.path.join(os.environ.get("ROUX_OUT_ROOT") or os.path.join(ROOT, "workspace/output"), "host")
    enter = []
    if outside():
        if not vm_ready():
            return []
        folder, home = vm_folders()
        enter = [os.path.join(folder, "enter.py"), home, ROOT, host_out, "--"]
    def broken(tool):
        if not os.path.exists(os.path.join(host_out, "stamp", tool["recipe"])):
            return None
        result = run(enter + [os.path.join(host_out, "usr", "bin", tool["name"])] + tool["args"])
        return tool["recipe"] if not result or result.returncode != 0 else None
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        return [recipe for recipe in pool.map(broken, built) if recipe]


def install_advice(programs, path="/etc/os-release"):
    wanted = [p["name"] for p in programs if p["problem"]]
    if not wanted:
        return []
    script = '. "$ROUX_ROOT/lib/host/host.sh"; ROUX_HOST_ADVICE "$@"'
    env = dict(os.environ, ROUX_ROOT=ROOT, ROUX_OS_RELEASE=path)
    try:
        result = subprocess.run(["sh", "-c", script, "sh"] + wanted, capture_output=True, text=True, env=env, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return [f"Install these programs: {' '.join(wanted)}"]
    return [line for line in result.stdout.splitlines() if line]


def built_tools():
    with open(os.path.join(ROOT, "packages/recipes", "host", "host-tools.roux"), encoding="utf-8") as handle:
        for line in handle:
            key, sep, value = line.partition("=")
            if sep and key.strip() == "host_depends":
                return [name[5:] if name.startswith("host-") else name for name in value.split()]
    return []


def describe(programs, need):
    return [p['name'] if p["problem"] == "missing" else f"{p['name']} ({p['problem']})"
            for p in programs if p["need"] == need and p["problem"]]


def blockers(programs, folders):
    return describe(programs, "required") + folders


def host_rows(programs, built, folders):
    bad = describe(programs, "required")
    gaps = [p for p in programs if p["need"] == "optional" and p["problem"]]
    state, detail = ccache_state()
    rows = [
        ("fail" if bad else "ok", "Programs Roux needs", "missing or broken: " + ", ".join(bad) if bad else "all present and working"),
        ("warn" if gaps else "ok", "Optional programs",
         "; ".join(f"{p['name']} for {p['purpose']}" if p["problem"] == "missing" else f"{p['name']} ({p['problem']}) for {p['purpose']}"
                   for p in gaps) if gaps else "all present"),
        (state, "ccache", detail),
        ("fail" if folders else "ok", "Build folders", "; ".join(folders) if folders else "can run programs, and symbolic links and letter case work"),
    ]
    if outside():
        rows.insert(0, vm_row())
    broken = built_problems(built)
    if broken:
        rows.append(("fail", "Built host tools", f"built but no longer run: {', '.join(broken)}; ./roux rebuild {' '.join(broken)}"))
    if os.geteuid() == 0:
        rows.append(("warn", "User", "running as root is not needed, and leaves root-owned files in output/ and sources/"))
    return rows


def python_report():
    programs, _ = load()
    minimum = next(p["minimum"] for p in programs if p["name"] == "python3")
    if sys.version_info[:3] < numbers(minimum):
        print(f"Roux needs Python {minimum} or newer, and python3 is {sys.version.split()[0]}", file=sys.stderr)
        return 1
    return 0


def mount_options(path):
    best, options = "", ""
    try:
        with open("/proc/self/mountinfo", encoding="utf-8") as handle:
            for line in handle:
                fields = line.split()
                point = fields[4].replace("\\040", " ")
                if (path == point or path.startswith(point.rstrip("/") + "/")) and len(point) >= len(best):
                    kind = fields[fields.index("-") + 1] if "-" in fields else "?"
                    best, options = point, f"{kind} {fields[5]}"
    except (OSError, IndexError, ValueError):
        return "unknown"
    return f"{best} ({options})" if best else "unknown"


def diagnostics_path():
    base = os.environ.get("ROUX_OUT_ROOT") or os.path.join(ROOT, "workspace/output")
    for folder in (os.path.join(base, "diagnostics"), os.path.join(os.environ.get("ROUX_WORKSPACE") or os.path.join(ROOT, "workspace"), "tmp")):
        try:
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, "host-check.txt")
            with open(path, "a", encoding="utf-8"):
                pass
            return path
        except OSError:
            continue
    return ""


def write_diagnostics(programs, folders, rows):
    CURRENT.name = ""
    path = diagnostics_path()
    if not path:
        return ""
    home = os.path.expanduser("~")
    def tidy(text):
        text = str(text)
        return text.replace(home, "~") if home and home != "/" else text
    def clip(text):
        text = (text or "").strip()
        return text if len(text) <= TRACE_LIMIT else text[:TRACE_LIMIT] + f"\n[{len(text) - TRACE_LIMIT} more characters]"
    release = os_release()
    uname = os.uname()
    commit = run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"])
    lines = [
        "Roux host check diagnostics",
        f"Written: {time.strftime('%Y-%m-%d %H:%M:%S %Z')}",
        f"Roux commit: {commit.stdout.strip() if commit and commit.returncode == 0 else 'unknown'}",
        f"Distribution: {release.get('PRETTY_NAME') or release.get('NAME') or 'unknown'}",
        f"Kernel: {uname.sysname} {uname.release} {uname.machine}",
        f"Python: {sys.version.split()[0]} at {tidy(sys.executable)}",
        f"User: {'root' if os.geteuid() == 0 else 'not root'}",
        "",
        "Environment:",
    ]
    for key in sorted(os.environ):
        if key in ("PATH", "CC", "CXX", "CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS", "LIBS", "CPATH", "LIBRARY_PATH",
                   "LD_LIBRARY_PATH", "LD_PRELOAD", "PKG_CONFIG_PATH", "CCACHE_DIR", "TMPDIR", "LANG", "LC_ALL") \
                or key.startswith("ROUX_"):
            lines.append(f"  {key}={tidy(os.environ[key])}")
    lines += ["", "Folders:"]
    for label, folder in places():
        if folder:
            lines.append(f"  {label}: {tidy(folder)} on {tidy(mount_options(os.path.realpath(folder)))}")
    lines += ["", "Report:"]
    lines += [f"  {MARKS[state]} {name}: {tidy(detail)}" for state, name, detail in rows]
    lines += [f"  folder problem: {tidy(problem)}" for problem in folders]
    failed = [p for p in programs if p["problem"]]
    lines += ["", "Programs with problems:" if failed else "Programs with problems: none"]
    for program in failed:
        where = program.get("path") or ""
        lines.append(f"  {program['name']} ({program['need']}): {program['problem']}")
        if where:
            lines.append(f"    found at {tidy(where)}, which is {tidy(os.path.realpath(where))}")
    lines += ["", "Commands run for programs with problems:"]
    names = {p["name"] for p in failed}
    for entry in TRACE:
        if entry["program"] not in names:
            continue
        lines.append(f"  [{entry['program']}] $ {tidy(' '.join(entry['command']))}  ({entry['seconds']:.2f} s)")
        if entry["error"]:
            lines.append(f"    could not run: {tidy(entry['error'])}")
            continue
        result = entry["result"]
        lines.append(f"    exit status {result.returncode}")
        for label, text in (("stdout", result.stdout), ("stderr", result.stderr)):
            if text and text.strip():
                lines.append(f"    {label}:")
                lines += ["      " + tidy(line) for line in clip(text).splitlines()]
    try:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    except OSError:
        return ""
    return path


def report(quick):
    programs, built = survey(quick)
    folders = folder_problems()
    bad = blockers(programs, folders)
    if quick:
        if bad:
            print("The host cannot build yet: " + "; ".join(bad), file=sys.stderr)
            for line in install_advice([p for p in programs if p["need"] == "required"]) or ["./roux setup --check says more"]:
                print(line, file=sys.stderr)
            saved = write_diagnostics(programs, folders, [])
            if saved:
                print(f"Details for a bug report are in {saved}", file=sys.stderr)
        return 1 if bad else 0
    release = os_release()
    print(f"This computer: {release.get('PRETTY_NAME') or release.get('NAME') or 'unknown distribution'}")
    rows = host_rows(programs, built, folders)
    for state, name, detail in rows:
        print(f"{MARKS[state]}  {name}: {detail}")
    for line in install_advice(programs):
        print(line)
    print(f"Roux builds the rest itself into output/host: {', '.join(built_tools())}, and its own cross toolchain")
    if bad or any(state == "fail" for state, _, _ in rows):
        saved = write_diagnostics(programs, folders, rows)
        if saved:
            print(f"Details for a bug report are in {saved}")
    else:
        stale = os.path.join(os.environ.get("ROUX_OUT_ROOT") or os.path.join(ROOT, "workspace/output"), "diagnostics", "host-check.txt")
        try:
            os.remove(stale)
        except OSError:
            pass
    return 1 if bad else 0


def main():
    command = sys.argv[1] if len(sys.argv) == 2 else ""
    if command == "python":
        sys.exit(python_report())
    if command in ("check", "quick"):
        sys.exit(report(command == "quick"))
    sys.exit("Usage: host.py check|quick|python")


if __name__ == "__main__":
    main()

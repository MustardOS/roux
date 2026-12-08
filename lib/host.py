import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIST = os.path.join(ROOT, "config", "host.list")
MARKS = {"ok": "✓", "warn": "!", "fail": "✗"}
UNSAFE_PATH = re.compile(r"[\s:;'\"\\$`*?\[\]{}()<>|&#!=%]")
C_TEST = "#include <stdio.h>\nint main(void) { return puts(\"roux\") < 0; }\n"
CXX_TEST = "#include <cstdio>\n#include <string>\nint main() { return std::puts(std::string(\"roux\").c_str()) < 0; }\n"


def run(command, source=None, cwd=None):
    try:
        return subprocess.run(command, input=source, capture_output=True, text=True, timeout=120, cwd=cwd)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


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
    args = ["-dumpfullversion", "-dumpversion"] if program["name"] in ("cc", "gcc", "g++") else ["--version"]
    result = run([path] + args)
    found = numbers((result.stdout + result.stderr) if result else "")
    if not found:
        return "its version cannot be read"
    if found < numbers(program["minimum"]):
        text = result.stdout + result.stderr
        shown = (re.search(r"\d+\.\d+(?:\.\d+)?", text) or re.search(r"\d+", text)).group(0)
        return f"version {shown} is older than {program['minimum']}"
    return ""


def compiler_probe(language, source):
    def probe(path, work):
        program = os.path.join(work, "probe-" + language.replace("+", "x"))
        built = run([path, "-x", language, "-", "-o", program], source)
        if not built or built.returncode != 0:
            return "cannot build a test program"
        ran = run([program])
        return "" if ran and ran.returncode == 0 else "builds programs that do not run"
    return probe


def perl_probe(path, work):
    result = run([path, "-MIPC::Cmd", "-MFindBin", "-MFile::Compare", "-MFile::Copy", "-e", "1"])
    return "" if result and result.returncode == 0 else "is missing modules OpenSSL needs"


def make_probe(path, work):
    result = run([path, "--version"])
    return "" if result and "GNU Make" in result.stdout else "is not GNU Make"


def curl_probe(path, work):
    result = run([path, "--version"])
    protocols = next((line for line in (result.stdout if result else "").splitlines() if line.startswith("Protocols:")), "")
    return "" if "https" in protocols.split() else "cannot download over HTTPS"


def tar_probe(path, work):
    for mode, suffix in (("w:gz", "tar.gz"), ("w:bz2", "tar.bz2"), ("w:xz", "tar.xz")):
        archive = os.path.join(work, "probe." + suffix)
        target = os.path.join(work, "unpack-" + suffix)
        try:
            with tarfile.open(archive, mode) as handle:
                info = tarfile.TarInfo("probe/roux")
                info.size = 4
                handle.addfile(info, io.BytesIO(b"roux"))
        except (OSError, tarfile.TarError, ImportError):
            continue
        os.makedirs(target)
        result = run([path, "--no-same-owner", "-xf", archive, "-C", target])
        try:
            with open(os.path.join(target, "probe", "roux"), "rb") as handle:
                good = handle.read() == b"roux"
        except OSError:
            good = False
        if not result or result.returncode != 0 or not good:
            return f"cannot unpack a .{suffix} archive"
    return ""


PROBES = {
    "cc": compiler_probe("c", C_TEST),
    "gcc": compiler_probe("c", C_TEST),
    "g++": compiler_probe("c++", CXX_TEST),
    "perl": perl_probe,
    "make": make_probe,
    "curl": curl_probe,
    "tar": tar_probe,
}


def survey(quick=False):
    programs, built = load()
    scratch = os.environ.get("ROUX_OUT_ROOT")
    if not scratch or not os.path.isdir(scratch) or not runs_programs(scratch):
        scratch = None
    with tempfile.TemporaryDirectory(prefix=".roux-host-", dir=scratch) as work:
        for program in programs:
            path = shutil.which(program["name"])
            if not path:
                program["problem"] = "missing"
            elif not quick:
                probe = PROBES.get(program["name"])
                program["problem"] = (probe(path, work) if probe else "") or version_problem(path, program)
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
             ("the workspace", "ROUX_WORKSPACE"))
    return [(label, os.environ[key]) for label, key in names if os.environ.get(key)]


def folder_problems():
    problems, seen = [], set()
    for label, path in places():
        if UNSAFE_PATH.search(path):
            problems.append(f"{label} is at {path}, and build systems break on spaces and shell characters in paths")
            continue
        if not os.path.isdir(path):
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


def ccache_state(programs):
    setting = os.environ.get("ROUX_CCACHE", "auto")
    present = not next(p for p in programs if p["name"] == "ccache")["problem"]
    if setting not in ("auto", "0", "1"):
        return "warn", f"ROUX_CCACHE={setting} is not auto, 0 or 1, so Roux treats it as auto" + ("" if present else "; ccache is not installed")
    if setting == "0":
        return "ok", "turned off (ROUX_CCACHE=0)"
    if present:
        return "ok", f"in use (ROUX_CCACHE={setting})"
    if setting == "1":
        return "fail", "ROUX_CCACHE=1 but ccache is not installed"
    return "warn", "not installed; rebuilds are slower"


def built_problems(built):
    host_out = os.path.join(os.environ.get("ROUX_OUT_ROOT") or os.path.join(ROOT, "output"), "host")
    broken = []
    for tool in built:
        if not os.path.exists(os.path.join(host_out, "stamp", tool["recipe"])):
            continue
        result = run([os.path.join(host_out, "usr", "bin", tool["name"])] + tool["args"])
        if not result or result.returncode != 0:
            broken.append(tool["recipe"])
    return broken


def install_advice(programs, path="/etc/os-release"):
    wanted = [p["name"] for p in programs
              if p["problem"] and not (p["name"] == "ccache" and os.environ.get("ROUX_CCACHE") == "0")]
    if not wanted:
        return []
    script = '. "$ROUX_ROOT/lib/host.sh"; ROUX_HOST_ADVICE "$@"'
    env = dict(os.environ, ROUX_ROOT=ROOT, ROUX_OS_RELEASE=path)
    try:
        result = subprocess.run(["sh", "-c", script, "sh"] + wanted, capture_output=True, text=True, env=env, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return [f"Install these programs: {' '.join(wanted)}"]
    return [line for line in result.stdout.splitlines() if line]


def built_tools():
    with open(os.path.join(ROOT, "recipes", "host", "host-tools.roux"), encoding="utf-8") as handle:
        for line in handle:
            key, sep, value = line.partition("=")
            if sep and key.strip() == "host_depends":
                return [name[5:] if name.startswith("host-") else name for name in value.split()]
    return []


def describe(programs, need):
    return [p["name"] if p["problem"] == "missing" else f"{p['name']} ({p['problem']})"
            for p in programs if p["need"] == need and p["problem"]]


def blockers(programs, folders):
    found = describe(programs, "bootstrap") + folders
    if ccache_state(programs)[0] == "fail":
        found.append("ccache (ROUX_CCACHE=1)")
    return found


def host_rows(programs, built, folders):
    bad = describe(programs, "bootstrap")
    gaps = [p for p in programs if p["need"] == "optional" and p["problem"] and p["name"] != "ccache"]
    state, detail = ccache_state(programs)
    rows = [
        ("fail" if bad else "ok", "Host bootstrap programs", "missing or broken: " + ", ".join(bad) if bad else "all present and working"),
        ("warn" if gaps else "ok", "Optional host programs",
         "; ".join(f"{p['name']} for {p['purpose']}" if p["problem"] == "missing" else f"{p['name']} ({p['problem']}) for {p['purpose']}"
                   for p in gaps) if gaps else "all present"),
        (state, "ccache", detail),
        ("fail" if folders else "ok", "Build folders", "; ".join(folders) if folders else "can run programs, and symbolic links and letter case work"),
    ]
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


def report(quick):
    programs, built = survey(quick)
    folders = folder_problems()
    bad = blockers(programs, folders)
    if quick:
        if bad:
            print("The host cannot build yet: " + "; ".join(bad) + ". ./roux setup says how to fix it", file=sys.stderr)
        return 1 if bad else 0
    release = os_release()
    print(f"Host: {release.get('PRETTY_NAME') or release.get('NAME') or 'unknown distribution'}")
    for state, name, detail in host_rows(programs, built, folders):
        print(f"{MARKS[state]}  {name}: {detail}")
    for line in install_advice(programs):
        print(line)
    print(f"Roux builds the rest itself into output/host: {', '.join(built_tools())}, and its own cross toolchain")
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

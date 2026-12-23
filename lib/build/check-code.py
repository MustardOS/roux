import glob
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

ROOT = sys.argv[1]
FOLDERS = ("lib", "config")
problems = []
kinds = {}
shells, programs = [os.path.join(ROOT, "roux")], []
for folder in FOLDERS:
    for directory, inner, files in os.walk(os.path.join(ROOT, folder)):
        inner[:] = [name for name in inner if name != "__pycache__"]
        shells += [os.path.join(directory, name) for name in files if name.endswith(".sh")]
        programs += [os.path.join(directory, name) for name in files if name.endswith(".py")]

for path in sorted(shells):
    with open(path, "rb") as handle:
        kinds[path] = "bash" if b"bash" in handle.readline() else "sh"
    result = subprocess.run([kinds[path], "-n", path], capture_output=True, text=True)
    if result.returncode:
        problems.append(result.stderr.strip())
for path in sorted(programs):
    with open(path, encoding="utf-8") as handle:
        try:
            compile(handle.read(), path, "exec")
        except SyntaxError as error:
            problems.append(f"{path}:{error.lineno}: {error.msg}")
    if os.path.splitext(os.path.basename(path))[0] in getattr(sys, "stdlib_module_names", ()):
        problems.append(f"{path}: Python has its own module of this name, so programs beside this file would load the wrong one; rename it")

systems = {os.path.basename(path)[:-5] for path in glob.glob(os.path.join(ROOT, "packages/recipes/**/*.roux"), recursive=True)} | {"*"}
for path in glob.glob(os.path.join(ROOT, "packages/files/libretro/*/manifest.json")):
    with open(path, encoding="utf-8") as handle:
        systems |= {name for members in json.load(handle).get("systems", {}).values() for name in members}
with open(os.path.join(ROOT, "lib/extras/facts.list"), encoding="utf-8") as handle:
    for number, line in enumerate(handle, 1):
        if line.strip() and not line.startswith("#") and line.partition("|")[0].strip() not in systems:
            problems.append(f"lib/extras/facts.list:{number}: no system or package is called {line.partition('|')[0].strip()}")

guides = [path for folder in ("", "docs/", "config/**/", "lib/**/", "device/**/", "packages/recipes/libretro/") for path in glob.glob(os.path.join(ROOT, folder + "*.md"), recursive=True)]
for path in sorted(set(guides)):
    with open(path, encoding="utf-8") as handle:
        for link in re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", handle.read()):
            if not os.path.exists(os.path.join(os.path.dirname(path), link)):
                problems.append(f"{path}: the link to {link} leads nowhere")

linted = ""
if shutil.which("shellcheck"):
    def lint(path):
        return subprocess.run(["shellcheck", "-s", kinds[path], "-S", "error", "-f", "gcc", path], capture_output=True, text=True).stdout.splitlines()

    with ThreadPoolExecutor(max(1, (os.cpu_count() or 2) // 2)) as pool:
        for found in pool.map(lint, sorted(shells)):
            problems += found
    linted = ", with shellcheck"

if problems:
    print("\n".join(line.replace(ROOT + "/", "") for line in problems), file=sys.stderr)
    sys.exit(1)
print(f"{len(shells)} shell scripts and {len(programs)} Python programs have no mistakes{linted}")

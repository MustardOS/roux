import glob
import json
import os
import re
import sys

ROOT = sys.argv[1]
REPOS = sys.argv[2]
ONLY = sys.argv[3:]
sys.path.insert(0, os.path.join(ROOT, "lib", "build"))
import recipe as parser

RECIPES = os.path.join(ROOT, "packages/recipes/libretro")
FILES = os.path.join(ROOT, "packages/files/libretro")
PATCHES = os.path.join(ROOT, "packages/patches/libretro")
DEFINITION = ("catalogue", "lookup", "default", "friendly", "bios", "runtime")
SYSTEM_KEYS = set(DEFINITION) | {"extra"}
SET = os.path.join(ROOT, "packages/sets/libretro.list")
SPECIAL = set()
problems = []


def problem(where, message):
    problems.append(f"{where}: {message}")


def rel(path):
    return os.path.relpath(path, ROOT)


def read(path):
    try:
        return parser.read_roux(path)
    except parser.RecipeError as error:
        problem(rel(path), str(error).split(": ", 1)[-1])
        return None


def repo_of(recipe):
    url = (recipe.get("source") or {}).get("url", "")
    found = re.search(r"(?:github\.com|codeload\.github\.com)/([^/]+)/([^/]+?)(?:/|\.git|$)", url)
    return f"{found.group(1)}/{found.group(2)}".lower() if found else None


folders = sorted(entry for entry in os.listdir(RECIPES) if os.path.isdir(os.path.join(RECIPES, entry)))
cores = [entry for entry in folders if entry not in SPECIAL]
for entry in sorted(os.listdir(RECIPES)):
    if os.path.isfile(os.path.join(RECIPES, entry)) and entry != "README.md":
        problem(f"packages/recipes/libretro/{entry}", "move it into its core's folder, packages/recipes/libretro/<core>/")

sources = {}
for folder in folders:
    for entry in sorted(os.listdir(os.path.join(RECIPES, folder))):
        path = os.path.join(RECIPES, folder, entry)
        if os.path.isdir(path):
            problem(rel(path), "a core folder holds recipes only, with no folders inside")
            continue
        if not entry.endswith(".roux"):
            problem(rel(path), "only .roux recipes belong here; patches go in packages/patches/libretro/<core>/ and other files in packages/files/libretro/<core>/")
            continue
        name = entry[:-5]
        if name != f"libretro-{folder}" and not name.startswith(f"{folder}-"):
            problem(rel(path), f"name it libretro-{folder}.roux for the core, or {folder}-<repository>.roux for one of its sources")
        if name == f"libretro-{folder}":
            continue
        data = read(path)
        if data is None:
            continue
        if data.get("kind") != "source":
            problem(rel(path), "a core's extra sources are source-only recipes, so add kind = source")
        source = data.get("source") or {}
        if not source.get("url") or not source.get("sha256"):
            problem(rel(path), "a source recipe needs url and sha256")
        sources[name] = folder

used = {}
selected = [core for core in cores if not ONLY or core in ONLY or f"libretro-{core}" in ONLY]
for unknown in sorted(set(ONLY) - set(cores) - {f"libretro-{core}" for core in cores}):
    problem(unknown, "no such core in packages/recipes/libretro")

listed = set()
if os.path.exists(SET):
    listed = {line.split("#")[0].strip() for line in open(SET) if line.split("#")[0].strip()}
for entry in sorted(listed):
    if not entry.startswith("libretro-") or entry[len("libretro-"):] not in cores:
        problem("packages/sets/libretro.list", f"{entry} has no recipe at packages/recipes/libretro/<core>/{entry}.roux")

built = set()
entry_owner = {}
definers = {}
defaults = {}
provided = {}


def check_systems(where, owner, systems, section):
    if not isinstance(systems, dict) or not systems:
        problem(where, "\"systems\" must name at least one namespace holding a system, such as \"Atari\": {\"Atari 2600\": {...}}")
        return
    flat = {}
    for namespace, members in systems.items():
        if "/" in namespace or not isinstance(members, dict) or not members or not all(isinstance(block, dict) for block in members.values()):
            problem(where, f"{namespace}: systems sit inside their namespace, as \"Atari\": {{\"Atari 2600\": {{...}}}}")
            continue
        for name, block in members.items():
            flat[f"{namespace}/{name}"] = block
    for system, block in flat.items():
        allowed = SYSTEM_KEYS | {section}
        for key in block:
            if key not in allowed:
                problem(where, f"{system}: {key} does not belong here; a {'core' if section == 'libretro' else 'program'} adds \"{section}\" entries" + " and, for the one system it defines, the system keys")
        if "catalogue" in block:
            for key in DEFINITION:
                if key not in block:
                    problem(where, f"{system}: the system definition needs \"{key}\"")
            if system in definers:
                problem(where, f"{system} is already defined by {definers[system]}; define each system once, in its default core's manifest, and only add entries elsewhere")
            definers[system] = owner
            defaults[system] = (where, block.get("default"))
        else:
            stray = [key for key in block if key in SYSTEM_KEYS]
            if stray:
                problem(where, f"{system}: {', '.join(stray)} only appear where the system is defined, alongside \"catalogue\"")
        found = block.get(section, {})
        if "catalogue" not in block and not found:
            problem(where, f"{system} needs at least one \"{section}\" entry")
        for key, entry in found.items():
            provided.setdefault(system, set()).add(key)
            yield system, key, entry


for core in cores:
    name = f"libretro-{core}"
    path = os.path.join(RECIPES, core, f"{name}.roux")
    if not os.path.exists(path):
        problem(f"packages/recipes/libretro/{core}", f"the core recipe {name}.roux is missing")
        continue
    data = read(path)
    if data is None:
        continue
    for word in data.get("extra", []):
        used.setdefault(word.split("@", 1)[0], set()).add(core)
    built.update(os.path.basename(output)[:-3] for output in data.get("outputs", []) if output.endswith("_libretro.so"))
    if core not in selected:
        continue
    where = rel(path)
    if data.get("style") != "libretro":
        problem(where, "core recipes use style = libretro")
    source = data.get("source") or {}
    if not data.get("version") or not source.get("url") or not source.get("sha256"):
        problem(where, "pin the core with version, url and sha256")
    if "toolchain" not in data.get("depends", []):
        problem(where, "core recipes depend on toolchain")
    outputs = [os.path.basename(output) for output in data.get("outputs", [])]
    if not any(output.endswith("_libretro.so") for output in outputs):
        problem(where, "outputs must include the core library, <name>_libretro.so")
    if not data.get("makefile"):
        problem(where, "set makefile, or makefile = none when [configure] builds the core")
    for word in data.get("extra", []):
        if "@" not in word:
            problem(where, f"extra {word} needs a path to unpack at: <recipe>@<path>")
            continue
        other = word.split("@", 1)[0]
        if other not in sources:
            problem(where, f"extra {other} is not a source recipe in packages/recipes/libretro/{core}/")
        elif sources[other] != core:
            problem(where, f"extra {other} belongs to {sources[other]}; give {core} its own copy, named {core}-<repository>")
    if name not in listed:
        problem("packages/sets/libretro.list", f"add {name} so the core reaches the image")

    manifest_path = os.path.join(FILES, core, "manifest.json")
    if not os.path.exists(manifest_path):
        problem(rel(manifest_path), "every core needs a manifest naming the systems it serves")
        continue
    try:
        manifest = json.load(open(manifest_path, encoding="utf-8"))
    except json.JSONDecodeError as error:
        problem(rel(manifest_path), f"not valid JSON ({error})")
        continue
    where = rel(manifest_path)
    for key in ("source", "commit", "outputs", "systems"):
        if key not in manifest:
            problem(where, f"missing \"{key}\"")
    if sorted(manifest.get("outputs", [])) != sorted(set(outputs)):
        problem(where, f"\"outputs\" must match the recipe's outputs: {sorted(set(outputs))}")
    version = data.get("version", "")
    if re.fullmatch(r"[0-9a-f]{40}", version) and manifest.get("commit") != version:
        problem(where, f"\"commit\" must be the recipe's version, {version}")
    if repo_of(data) and repo_of({"source": {"url": manifest.get("source", "")}}) != repo_of(data):
        problem(where, f"\"source\" must be the repository the recipe downloads, https://github.com/{repo_of(data)}")
    for system, key, entry in check_systems(where, name, manifest.get("systems", {}), "libretro"):
        if key != key.lower():
            problem(where, f"{system}: entry keys are lower case, so use {key.lower()!r}")
        for field in ("name", "core", "config"):
            if not entry.get(field):
                problem(where, f"{system}: {key} needs \"{field}\"")
        if entry.get("core") and entry["core"] not in outputs:
            problem(where, f"{system}: {key} uses {entry['core']}, which this core does not build")
        if "bios_required" in entry and entry["bios_required"] not in (0, 1):
            problem(where, f"{system}: {key} bios_required is 0 or 1")
        owner = entry_owner.get((system, key))
        if owner and owner != core:
            problem(where, f"{system}: {key} is already added by {owner}")
        entry_owner[(system, key)] = core

standalone = sorted(glob.glob(os.path.join(ROOT, "packages/files/*/manifest.json")))
if REPOS:
    standalone += sorted(glob.glob(os.path.join(REPOS, "internal/share/emulator/*/manifest.json")))
for path in standalone:
    where = os.path.relpath(path, REPOS) if REPOS and path.startswith(REPOS) else rel(path)
    try:
        manifest = json.load(open(path, encoding="utf-8"))
    except json.JSONDecodeError as error:
        problem(where, f"not valid JSON ({error})")
        continue
    if set(manifest) != {"systems"}:
        problem(where, "a program's manifest holds only \"systems\"")
    for system, key, entry in check_systems(where, where, manifest.get("systems", {}), "external"):
        for field in ("name", "core", "launcher"):
            if not entry.get(field):
                problem(where, f"{system}: {key} needs \"{field}\"")

if not ONLY and os.path.isdir(os.path.join(REPOS, "internal")):
    for system in sorted(provided):
        if system not in definers:
            problem(system, "has entries but no core or program defines it; add \"catalogue\" and the other system keys to its default core's manifest")
    for system, (where, default) in sorted(defaults.items()):
        if default not in provided.get(system, set()):
            problem(where, f"{system}: default {default!r} is not an entry any core or program adds")

for path in glob.glob(os.path.join(ROOT, "packages/recipes", "*", "*.roux")):
    if os.sep + "libretro" + os.sep in path:
        continue
    for line in open(path, encoding="utf-8"):
        if line.startswith("extra"):
            for entry in line.partition("=")[2].split():
                used[entry.split("@", 1)[0]] = True

for name, folder in sorted(sources.items()):
    if not used.get(name):
        problem(f"packages/recipes/libretro/{folder}/{name}.roux", "no core uses it in extra, so remove it")

for folder, label in ((FILES, "packages/files/libretro"), (PATCHES, "packages/patches/libretro")):
    if os.path.isdir(folder):
        for entry in sorted(os.listdir(folder)):
            if entry not in cores:
                problem(f"{label}/{entry}", f"no core named {entry} in packages/recipes/libretro")
if os.path.isdir(PATCHES):
    for core in sorted(os.listdir(PATCHES)):
        for directory, _, files in os.walk(os.path.join(PATCHES, core)):
            for entry in files:
                if not entry.endswith(".patch"):
                    problem(rel(os.path.join(directory, entry)), "patch files end in .patch")

if REPOS and not ONLY and not problems:
    for path in sorted(glob.glob(os.path.join(REPOS, "internal/share/emulator/retroarch/info/*.info"))):
        if os.path.basename(path)[:-5] not in built:
            print(f"Note: {os.path.relpath(path, REPOS)} is for a core Roux does not build, so it can be removed")

if problems:
    print(f"{len(problems)} problem{'s' if len(problems) != 1 else ''} with the libretro cores:", file=sys.stderr)
    for line in problems:
        print(f"  - {line}", file=sys.stderr)
    sys.exit(1)
print(f"{len(selected)} core{'s' if len(selected) != 1 else ''} checked, all in order")

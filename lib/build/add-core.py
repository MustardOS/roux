import configparser
import difflib
import glob
import json
import os
import re
import shutil
import sys
import tarfile
import tempfile
import urllib.parse

# Roux invokes this script with -I, which excludes its own directory from sys.path.
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import recipes
import sources as hashes

ROOT = recipes.ROOT
RECIPES = os.path.join(ROOT, "packages/recipes/libretro")
FILES = os.path.join(ROOT, "packages/files/libretro")
SET = os.path.join(ROOT, "packages/sets/libretro.list")
MAKEFILES = ("Makefile.libretro", "makefile.libretro", "Makefile", "makefile")
PLACES = ("", "libretro/", "platforms/libretro/", "platform/libretro/", "src/libretro/")


def systems(repos):
    found = {}
    paths = glob.glob(os.path.join(ROOT, "packages/files/**/manifest.json"), recursive=True)
    paths += glob.glob(os.path.join(repos, "internal/share/emulator/*/manifest.json")) if repos else []
    for path in paths:
        with open(path, encoding="utf-8") as handle:
            for namespace, members in json.load(handle).get("systems", {}).items():
                for name, block in members.items():
                    keys = found.setdefault(name, {"namespace": namespace, "keys": set()})
                    keys["keys"].update(block.get("libretro", {}))
    return found


def existing():
    found = []
    for path in sorted(glob.glob(os.path.join(RECIPES, "*", "libretro-*.roux"))):
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        outputs = (recipes.top_value(text, "outputs") or "").split()
        found.append({"name": os.path.basename(path)[:-5], "repo": (recipes.git_repo(recipes.top_value(text, "url") or "") or "").lower(),
                      "version": recipes.top_value(text, "version"), "outputs": {os.path.basename(output).lower() for output in outputs}})
    return found


def refuse(cores, why):
    names = ", ".join(core["name"] for core in cores)
    raise ValueError(f"{why} {names}, so nothing was added. ./roux updates {cores[0]['name']} looks for a newer version")


def pick_system(wanted, known):
    for name in known:
        if name.lower() == wanted.lower():
            return name
    lowered = {name.lower(): name for name in known}
    near = [lowered[key] for key in difflib.get_close_matches(wanted.lower(), lowered, 5, 0.4)]
    near += [name for key, name in lowered.items() if wanted.lower() in key and name not in near]
    raise ValueError(f"No system is called {wanted}" + (f". Did you mean: {'; '.join(near[:8])}?" if near else "")
                     + "\nA new system needs its own block; see packages/recipes/libretro/README.md")


def archive(repo, commit, store):
    project = urllib.parse.urlsplit(repo).path.strip("/")
    name = project.split("/")[1]
    file = f"{name}-{commit[:12]}.tar.gz"
    url = f"https://codeload.github.com/{project}/tar.gz/{commit}"
    path = os.path.join(store, file)
    if os.path.exists(path):
        print(f"Using {file}, already downloaded", flush=True)
        sha = hashes.file_sha256(path)
    else:
        print(f"Downloading {url}", flush=True)
        sha = recipes.save(url, path)
    return {"name": name, "file": file, "url": url.replace(commit, "{version}"), "version": commit, "sha": sha, "path": path}


def members(path):
    with tarfile.open(path) as handle:
        return {entry.name.partition("/")[2]: entry.name for entry in handle if entry.isfile()}


def text_of(path, inner):
    with tarfile.open(path) as handle:
        return handle.extractfile(inner).read().decode("utf-8", "replace")


def submodules(repo, source, prefix, store, found):
    pins = recipes.upstream_gitlinks(urllib.parse.urlsplit(repo).path, source["version"])
    listed = members(source["path"])
    if not pins or ".gitmodules" not in listed:
        return
    parser = configparser.RawConfigParser(strict=False)
    parser.read_string("\n".join(line.strip() for line in text_of(source["path"], listed[".gitmodules"]).splitlines()))
    for section in parser.sections():
        path, url = parser[section].get("path", "").strip("/"), parser[section].get("url", "")
        if path not in pins:
            continue
        if url.startswith("../"):
            url = urllib.parse.urljoin(repo + "/", url)
        url = re.sub(r"^git@github\.com:", "https://github.com/", url)
        inner = recipes.git_repo(url)
        if not inner or not inner.startswith("https://github.com/"):
            raise ValueError(f"The submodule {prefix}{path} comes from {url}, and only GitHub is handled here. Write its recipe by hand")
        module = archive(inner, pins[path], store)
        found.append((prefix + path, module))
        submodules(inner, module, prefix + path + "/", store, found)


def makefile(source):
    listed = members(source["path"])
    for place in PLACES:
        for name in MAKEFILES:
            if place + name not in listed:
                continue
            text = text_of(source["path"], listed[place + name])
            if "libretro" not in text:
                continue
            target = re.search(r"^\s*(?:TARGET_NAME|CORE_NAME)\s*[:?]?=\s*([A-Za-z0-9_+-]+)\s*$", text, re.M)
            return place.rstrip("/"), name, target.group(1) if target else ""
    raise ValueError("No libretro makefile was found in it. A core built with CMake needs its recipe written by hand; "
                     "see packages/recipes/libretro/README.md")


def source_lines(source):
    return [f"version = {source['version']}", f"url = {source['url']}", f"file = {source['file']}", f"sha256 = {source['sha']}"]


def add(repos, store, url, wanted, name):
    repo = recipes.git_repo(url)
    if not repo or not repo.startswith("https://github.com/"):
        raise ValueError("Give the core's GitHub address, such as https://github.com/libretro/gambatte-libretro")
    cores = existing()
    same = [core for core in cores if core["repo"] == repo.lower()]
    if same:
        refuse(same, f"{repo} is already used by")
    known = systems(repos)
    system = pick_system(wanted, known)
    commit = recipes.git_refs(repo).get("HEAD")
    if not commit:
        raise ValueError(f"{repo} did not say what its newest commit is")
    same = [core for core in cores if core["version"] == commit]
    if same:
        refuse(same, f"{repo} is at the same commit as")
    core = archive(repo, commit, store)
    folder, build, target = makefile(core)
    plain = re.sub(r"^libretro-|[-_]libretro$|_core$", "", core["name"], flags=re.I)
    target = target or plain.lower()
    same = [other for other in cores if f"{target}_libretro.so".lower() in other["outputs"]]
    if same:
        refuse(same, f"{target}_libretro.so is already built by")
    name = (name or target).lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9.+_-]*", name):
        raise ValueError(f"{name} cannot be a core's name; add one of lower-case letters, digits, dots, underscores or hyphens")
    if os.path.exists(os.path.join(RECIPES, name)) or os.path.exists(os.path.join(FILES, name)):
        raise ValueError(f"There is already a core called {name}. ./roux bump libretro-{name} updates it")
    key = plain.lower()
    if key in known[system]["keys"]:
        key = name
    if key in known[system]["keys"]:
        raise ValueError(f"{system} already has a core called {key}")

    modules = []
    submodules(repo, core, "", store, modules)
    recipes_text, extra = {}, []
    for path, module in modules:
        label = f"{name}-{module['name'].lower()}"
        if label in recipes_text:
            label = f"{name}-{re.sub(r'[^a-z0-9.+_-]', '-', path.lower())}"
        recipes_text[label] = "\n".join(source_lines(module) + ["kind = source"]) + "\n"
        extra.append(f"{label}@{path}")
    output = f"{target}_libretro.so"
    lines = source_lines(core) + ["style = libretro", "depends = toolchain", "sysroot = no", f"makefile = {build}", f"outputs = {output}"]
    lines += [f"extra = {' '.join(extra)}"] if extra else []
    lines += ["", "[configure]", "set +u", f'cd "$SRC/{folder}"'] if folder else []
    recipes_text[f"libretro-{name}"] = "\n".join(lines) + "\n"
    manifest = {"source": repo, "commit": commit, "outputs": [output],
                "systems": {known[system]["namespace"]: {system: {"libretro": {key: {"name": plain, "core": output, "config": plain, "bios_required": 0}}}}}}

    with open(SET, encoding="utf-8") as handle:
        entries = handle.read().splitlines()
    place = next((index for index, line in enumerate(entries) if line.startswith("libretro-") and line > f"libretro-{name}"), len(entries))
    entries.insert(place, f"libretro-{name}")

    with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, "packages"), prefix=".add-core.") as work:
        for part in ("recipes", "files"):
            os.mkdir(os.path.join(work, part))
        for label, text in recipes_text.items():
            with open(os.path.join(work, "recipes", label + ".roux"), "w", encoding="utf-8") as handle:
                handle.write(text)
        with open(os.path.join(work, "files", "manifest.json"), "w", encoding="utf-8") as handle:
            json.dump(manifest, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        with open(os.path.join(work, "set"), "w", encoding="utf-8") as handle:
            handle.write("\n".join(entries) + "\n")
        shutil.copymode(SET, os.path.join(work, "set"))
        os.rename(os.path.join(work, "files"), os.path.join(FILES, name))
        os.rename(os.path.join(work, "recipes"), os.path.join(RECIPES, name))
        os.replace(os.path.join(work, "set"), SET)

    print(f"\nAdded {plain} for {system}:")
    print(f"  packages/recipes/libretro/{name}/  {len(recipes_text)} recipe{'s' if len(recipes_text) != 1 else ''}")
    print(f"  packages/files/libretro/{name}/manifest.json")
    print("  packages/sets/libretro.list")
    print("\nCheck the display name and bios_required in the manifest, then:")
    print(f"  ./roux check-cores {name}\n  ./roux build libretro-{name}\n  ./roux sources-index")


def main():
    if sys.argv[1:2] == ["--systems"] and len(sys.argv) == 3:
        try:
            print("\n".join(f"{name}\t{len(entry['keys'])} core{'' if len(entry['keys']) == 1 else 's'}" for name, entry in sorted(systems(sys.argv[2]).items())))
        except (ValueError, OSError) as error:
            print(error)
            sys.exit(1)
        return
    if len(sys.argv) not in (5, 6):
        sys.exit("Usage: add-core.py REPOS SOURCES URL SYSTEM [NAME]")
    try:
        add(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5] if len(sys.argv) == 6 else "")
    except (ValueError, OSError, tarfile.TarError, configparser.Error) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()

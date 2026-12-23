import json
import os
import re
import shlex
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

KINDS = {"target", "host", "toolchain", "source", "meta"}
STYLES = {"autotools", "meson", "cmake", "make", "custom", "libretro"}
STEPS = ["configure", "build", "install", "post_install"]
SECTIONS = set(STEPS) | {"options"}
KEYS = {"version", "version_from", "commit", "url", "file", "sha256", "kind", "style", "depends", "host_depends", "extra", "optimise", "lto", "per_platform", "strip", "rootfs", "repo", "sysroot", "makefile", "target", "outputs", "upstream", "hold", "optional"}
OPTIMISE = {"default", "speed"}
SECTION = re.compile(r"^\[([a-z_]+)(?:@([a-z0-9_-]+))?\]$")
SHA_FOR = re.compile(r"^sha256@([0-9A-Za-z.+_-]+)$")


def scopes():
    root = os.environ.get("ROUX_ROOT", ".")
    found = set()
    directory = os.path.join(root, "config", "arch")
    if os.path.isdir(directory):
        found |= {entry[:-5] for entry in os.listdir(directory) if entry.endswith(".conf")}
    return found | named(os.path.join(root, "device", "platform"), "platform.conf") | boards(root)


def boards(root):
    return named(os.path.join(root, "device"), "device.conf")


def named(folder, wanted):
    if not os.path.isdir(folder):
        return set()
    return {entry for entry in os.listdir(folder) if os.path.isfile(os.path.join(folder, entry, wanted))}


KNOWN_SCOPES = scopes()


def expandable(word):
    return '"' + word.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`") + '"'


class RecipeError(Exception):
    pass


def fail(path, message):
    raise RecipeError(f"{path}: {message}")


def read_roux(path):
    fields = {}
    hashes = {}
    sections = {}
    current = None

    with open(path, encoding="utf-8") as handle:
        for number, raw in enumerate(handle, 1):
            line = raw.rstrip("\n")
            match = SECTION.match(line)
            if match:
                if match.group(2) and match.group(1) != "options":
                    fail(path, f"line {number}: only [options] can be limited to an architecture or platform")
                if match.group(1) not in SECTIONS:
                    fail(path, f"line {number}: unknown section [{match.group(1)}]")
                current = match.group(1) + (f"@{match.group(2)}" if match.group(2) else "")
                if current in sections:
                    fail(path, f"line {number}: section [{current}] appears twice")
                sections[current] = []
                continue

            if current is not None:
                sections[current].append(line)
                continue

            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if "=" not in line:
                fail(path, f"line {number}: expected key = value")
            key, value = (part.strip() for part in line.split("=", 1))
            sha_for = SHA_FOR.match(key)
            if sha_for:
                hashes[sha_for.group(1)] = value
                continue
            if key.startswith("extra@"):
                scope = key.partition("@")[2]
                if not re.fullmatch(r"[a-z0-9_-]+", scope) or not (Path(os.environ.get("ROUX_ROOT", ".")) / "config" / "arch" / (scope + ".conf")).is_file():
                    fail(path, f"line {number}: {key} names an unknown architecture")
            elif key not in KEYS:
                fail(path, f"line {number}: unknown key {key}")
            if key in fields:
                fail(path, f"line {number}: {key} appears twice")
            fields[key] = value

    for name, lines in sections.items():
        while lines and not lines[-1].strip():
            lines.pop()
        while lines and not lines[0].strip():
            lines.pop(0)

    recipe = {key: fields[key] for key in ("version", "version_from", "kind", "style", "upstream", "optimise", "lto", "per_platform", "strip", "rootfs", "repo", "sysroot", "makefile", "target", "optional") if key in fields}
    for key in ("depends", "host_depends", "extra", "outputs"):
        if key in fields:
            recipe[key] = fields[key].split()
    for key, value in fields.items():
        if key.startswith("extra@"):
            recipe[key] = value.split()
    source = {key: fields[key] for key in ("url", "file", "sha256", "commit") if key in fields}
    if hashes:
        if "sha256" in source:
            fail(path, "use either sha256 or sha256@VERSION, not both")
        source["sha256"] = hashes
    if source:
        recipe["source"] = source
    for section, lines in sections.items():
        if section == "options" or section.startswith("options@"):
            recipe[section] = [line.strip() for line in lines if line.strip()]
    steps = {step: sections[step] for step in STEPS if step in sections}
    if steps:
        recipe["steps"] = steps
    return recipe


def read_json(path):
    try:
        with open(path, encoding="utf-8") as handle:
            recipe = json.load(handle)
    except json.JSONDecodeError as error:
        fail(path, f"invalid JSON: {error}")
    if not isinstance(recipe, dict):
        fail(path, "a recipe must be a JSON object")
    return recipe


def words(path, value, field):
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        fail(path, f"{field} must be a list of strings")
    return value


def source_name(template, version, commit=""):
    return (template.replace("{version}", version)
            .replace("{commit}", commit)
            .replace("{version_underscore}", version.replace(".", "_"))
            .replace("{version_compact}", version.replace(".", ""))
            .replace("{major}", version.split(".")[0])
            .replace("{series}", ".".join(version.split(".")[:2])))


def recipe_sources(path):
    name = os.path.splitext(os.path.basename(path))[0]
    recipe = read_json(path) if path.endswith(".json") else read_roux(path)
    source = recipe.get("source") or {}
    template = source.get("url", "")
    sha256 = source.get("sha256", "")
    versions = list(sha256) if isinstance(sha256, dict) else [recipe.get("version", "")]
    found = []
    commit = source.get("commit", "")
    for version in versions:
        url = source_name(template, version, commit)
        file = source_name(source.get("file", url.rsplit("/", 1)[-1]), version, commit)
        if file:
            found.append((name, url, file, sha256.get(version, "") if isinstance(sha256, dict) else sha256))
    return found


def parse(path):
    lines = []
    base = os.path.basename(path)
    name, extension = os.path.splitext(base)
    recipe = read_json(path) if extension == ".json" else read_roux(path)

    version = recipe.get("version", "")
    if "version_from" in recipe:
        version = os.environ.get(recipe["version_from"], "")
        if not version:
            fail(path, f"{recipe['version_from']} is not set by the architecture config")

    kind = recipe.get("kind", "target")
    if kind not in KINDS:
        fail(path, f"kind must be one of {', '.join(sorted(KINDS))}")

    style = recipe.get("style", "custom" if set(recipe.get("steps") or {}) & {"configure", "build", "install"} else "autotools")
    if style not in STYLES:
        fail(path, f"style must be one of {', '.join(sorted(STYLES))}")

    source = recipe.get("source") or {}
    commit = source.get("commit", "")
    if commit and not re.fullmatch(r"[0-9a-f]{40}", commit):
        fail(path, "commit must be a full 40 character commit hash")
    if "{commit}" in source.get("url", "") + source.get("file", "") and not commit:
        fail(path, "the source uses {commit} but the recipe has no commit")
    url = source_name(source.get("url", ""), version, commit)
    if url and not url.startswith("https://"):
        fail(path, "the source url must use https")
    file = source_name(source.get("file", url.rsplit("/", 1)[-1]), version, commit)
    sha256 = source.get("sha256", "")
    if isinstance(sha256, dict):
        sha256 = sha256.get(version, "")
    if file and len(sha256) != 64:
        fail(path, f"no sha256 for {file}")

    arch = os.environ.get("ROUX_ARCH", "")
    extra = words(path, recipe.get("extra"), "extra") + words(path, recipe.get(f"extra@{arch}"), f"extra@{arch}")
    platform = os.environ.get("ROUX_PLATFORM", "")
    board = os.environ.get("ROUX_BOARD", "")
    options = words(path, recipe.get("options"), "options")
    for scope in (arch, platform, board):
        if scope:
            options = options + words(path, recipe.get(f"options@{scope}"), f"options@{scope}")
    for key in recipe:
        if key.startswith("options@") and key[8:] not in KNOWN_SCOPES:
            fail(path, f"[{key}] names no known architecture, platform or board")

    values = {
        "NAME": name,
        "VERSION": version,
        "SOURCE": url,
        "FILE": file,
        "SHA256": sha256,
        "KIND": kind,
        "STYLE": style,
        "DEPENDS": " ".join(words(path, recipe.get("depends"), "depends")),
        "HOST_DEPENDS": " ".join(words(path, recipe.get("host_depends"), "host_depends")),
        "EXTRA": " ".join(extra),
        "OPTS": " ".join(expandable(word) for word in options),
        "PLATFORM_OPTIONS": "1" if platform and (f"options@{platform}" in recipe or recipe.get("per_platform") == "yes") else "0",
    }
    if board and f"options@{board}" in recipe:
        values["BOARD_OPTIONS"] = "1"
    optimise = recipe.get("optimise", "default")
    if optimise not in OPTIMISE:
        fail(path, f"optimise must be one of {', '.join(sorted(OPTIMISE))}")
    lto = recipe.get("lto", "no")
    if lto not in ("yes", "no"):
        fail(path, "lto must be yes or no")
    if optimise != "default":
        values["OPTIMISE"] = optimise
    if lto == "yes":
        values["LTO"] = "1"
    if recipe.get("sysroot", "yes") not in ("yes", "no"):
        fail(path, "sysroot must be yes or no")
    if recipe.get("sysroot") == "no":
        values["NO_SYSROOT"] = "1"
    if recipe.get("repo"):
        if url:
            fail(path, "a recipe takes its source from url or from repo, not both")
        if not re.fullmatch(r"[a-z0-9._-]+", recipe["repo"]):
            fail(path, "repo must name a repository folder under ROUX_REPO_ROOT")
        values["REPO"] = recipe["repo"]
    if recipe.get("rootfs", "yes") not in ("yes", "no"):
        fail(path, "rootfs must be yes or no")
    if recipe.get("rootfs") == "no":
        values["BUILD_ONLY"] = "1"
    if recipe.get("strip", "yes") not in ("yes", "no"):
        fail(path, "strip must be yes or no")
    if recipe.get("strip") == "no":
        values["NO_STRIP"] = "1"
    if style == "libretro":
        values["MAKEFILE"] = recipe.get("makefile", "")
        values["MAKE_TARGET"] = recipe.get("target", "")
        values["OUTPUTS"] = " ".join(words(path, recipe.get("outputs"), "outputs"))
        if not recipe.get("makefile"):
            fail(path, "a libretro recipe names its makefile, or none when its own steps build it")
        if not recipe.get("outputs"):
            fail(path, "a libretro recipe lists its outputs")
    elif any(key in recipe for key in ("makefile", "target", "outputs")):
        fail(path, "makefile, target and outputs belong to libretro recipes")
    for word in extra:
        if "@" in word and not re.fullmatch(r"[A-Za-z0-9._+-]+@[A-Za-z0-9._/+-]+", word):
            fail(path, f"extra {word} must be recipe@path")
        if "@" in word and (".." in word.split("@", 1)[1].split("/") or word.split("@", 1)[1].startswith("/")):
            fail(path, f"extra {word} must unpack inside the source")
    for word in recipe.get("optional", "").split():
        if word not in values["DEPENDS"].split():
            fail(path, f"optional {word} must also be in depends")
    upstream = recipe.get("upstream", "").split()
    if upstream and not (upstream == ["none"] or (upstream[0] == "release-monitoring" and len(upstream) == 2)
                         or (upstream[0].startswith("https://") and len(upstream) <= 2)):
        fail(path, "upstream is none, release-monitoring NAME, or a git URL with an optional tag prefix or branch:NAME")
    if recipe.get("per_platform", "no") not in ("yes", "no"):
        fail(path, "per_platform must be yes or no")
    if "buildroot.net" in url or "buildroot.org" in url:
        fail(path, "sources come from upstream, never Buildroot's mirror")
    banned = [item for item in [name] + values["DEPENDS"].split() + values["HOST_DEPENDS"].split() if "systemd" in item]
    if banned:
        fail(path, "systemd is never part of MustardOS")

    for key, value in values.items():
        lines.append(f"{key}={shlex.quote(value)}")

    steps = recipe.get("steps") or {}
    if not isinstance(steps, dict) or set(steps) - set(STEPS):
        fail(path, f"steps may only hold {', '.join(STEPS)}")
    for step in STEPS:
        if step not in steps:
            continue
        body = "\n".join(words(path, steps[step], f"steps.{step}")) or ":"
        lines.append(f"do_{step}() {{\n{body}\n}}")
    return "\n".join(lines) + "\n"


def refresh(cache, root, depends):
    os.makedirs(cache, exist_ok=True)
    newest = max([os.path.getmtime(__file__)] + [os.path.getmtime(item) for item in depends if os.path.exists(item)])
    seen = {}
    groups = os.listdir(os.path.join(root, "packages/recipes"))
    for group in sorted(groups, key=lambda group: (group != "custom", group)):
        folder = os.path.join(root, "packages/recipes", group)
        if not os.path.isdir(folder):
            continue
        entries = []
        for directory, folders, files in os.walk(folder):
            folders.sort()
            entries += [os.path.join(directory, entry) for entry in files if entry.endswith(".roux")]
        for path in sorted(entries):
            name = os.path.basename(path)[:-5]
            if name in seen:
                if os.path.relpath(seen[name], os.path.join(root, "packages/recipes")).split(os.sep)[0] == "custom":
                    continue
                raise RecipeError(f"{path}: another recipe is already named {name} ({seen[name]})")
            seen[name] = path
    for name, path in seen.items():
        target = os.path.join(cache, name + ".sh")
        relative = os.path.relpath(path, root)
        origin = 'RECIPE="$ROUX_ROOT"/' + shlex.quote(relative) + "\n"
        if os.path.exists(target) and os.path.getmtime(target) >= max(newest, os.path.getmtime(path)):
            with open(target, encoding="utf-8") as handle:
                if handle.readline() == origin:
                    continue
        text = parse(path)
        temporary = f"{target}.{os.getpid()}"
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(origin + text)
        os.replace(temporary, target)
    for entry in os.listdir(cache):
        if entry.endswith(".sh") and entry[:-3] not in seen:
            os.remove(os.path.join(cache, entry))


def create(root, fields):
    name = fields["name"].strip()
    group = fields["group"]
    recipes = Path(root) / "packages" / "recipes"
    if not re.fullmatch(r"[a-z0-9][a-z0-9.+_-]*", name):
        raise RecipeError("Use lowercase letters, digits, dots, underscores or hyphens for the package name")
    if group not in {path.name for path in recipes.iterdir() if path.is_dir()}:
        raise RecipeError("Choose an existing recipe category")
    if any(recipes.rglob(name + ".roux")):
        raise RecipeError(f"A recipe named {name} already exists")
    url = urlsplit(fields["url"])
    if url.scheme != "https" or not url.hostname:
        raise RecipeError("Enter an HTTPS source archive URL")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", fields["sha256"]):
        raise RecipeError("Enter the source archive's 64-digit SHA256")
    fields["sha256"] = fields["sha256"].lower()
    if not re.fullmatch(r"[A-Za-z0-9.+_-]+", fields["version"]):
        raise RecipeError("Enter a package version")
    if not re.fullmatch(r"[A-Za-z0-9{][A-Za-z0-9.{}_+-]*", fields["file"] or url.path.rsplit("/", 1)[-1]):
        raise RecipeError("Enter a simple archive filename, such as package-{version}.tar.gz")
    if not fields["file"]:
        fields["file"] = url.path.rsplit("/", 1)[-1]
    for dep in fields["depends"].split():
        if not re.fullmatch(r"[a-z0-9][a-z0-9.+_-]*", dep) or not any(recipes.rglob(dep + ".roux")):
            raise RecipeError(f"Unknown dependency {dep}")
    fields["kind"] = "host" if group == "host" else "target"
    dest = recipes / group / (name + ".roux")
    with tempfile.TemporaryDirectory(dir=dest.parent) as directory:
        # Avoid the .roux extension while another process may be indexing recipes.
        draft = Path(directory) / name
        draft.write_text("".join(f"{key} = {fields[key]}\n" for key in
                                 ("version", "commit", "url", "file", "sha256", "kind", "style", "depends") if fields.get(key)))
        parse(str(draft))
        os.link(draft, dest)
    print(dest)


def main():
    try:
        if sys.argv[1] == "--archive-styles":
            # These two styles require recipe-specific steps or core metadata.
            print("|".join(sorted(STYLES - {"custom", "libretro"})))
        elif sys.argv[1] == "--create":
            create(sys.argv[2], dict(line.rstrip("\n").split("=", 1) for line in sys.stdin))
        elif sys.argv[1] == "--cache":
            refresh(sys.argv[2], sys.argv[3], sys.argv[4:])
        else:
            sys.stdout.write(parse(sys.argv[1]))
    except (RecipeError, ValueError, OSError, KeyError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()

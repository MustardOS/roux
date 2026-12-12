import fnmatch
import glob
import os
import re
import shlex
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FULL = "mustardos"
GROUPS = ("emulator", "application", "libretro")
CAPABILITIES = ("network", "bluetooth", "hdmi", "portmaster", "theme", "application", "external", "retroarch", "pipewire", "device",
                "catalogue", "wallpaper", "background_play", "stage_overlay", "extra_cores", "hook")
# Settings for the image itself, in a cookbook's [image] section, with their defaults
IMAGE_OPTIONS = {"lib32": "yes", "libpack": "yes"}
TITLES = {"emulator": "Emulators", "application": "Applications", "libretro": "Libretro cores"}
SINGLE = {"emulator": "emulator", "application": "application", "libretro": "libretro core"}


def count(group, number):
    return f"{number} {SINGLE[group]}{'' if number == 1 else 's'}"


def sections(path):
    found, current = {"packages": []}, "packages"
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            text = line.split("#", 1)[0].strip()
            if text.startswith("[") and text.endswith("]"):
                current = text[1:-1]
                found.setdefault(current, [])
            elif text:
                found.setdefault(current, []).append(text)
    return found


def set_lines(name, section="packages"):
    for folder in ("sets", "cookbooks"):
        path = os.path.join(ROOT, folder, name + ".list")
        if os.path.exists(path):
            return sections(path).get(section, [])
    sys.exit(f"No set or cookbook named {name}")


def fixed():
    return [line for line in set_lines(FULL) if line.lstrip("@") not in GROUPS]


def members(group):
    return [line for line in set_lines(group) if not line.startswith("@")]


def recipe(cache, name):
    path = os.path.join(cache, name + ".sh")
    fields = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                key, sep, value = line.rstrip("\n").partition("=")
                if sep and key in ("DEPENDS", "NAME") and key not in fields:
                    fields[key] = " ".join(shlex.split(value)) if value else ""
    return fields


def chosen(name):
    if name == FULL:
        return {group: members(group) for group in GROUPS}
    lines = set_lines(name)
    result = {group: [] for group in GROUPS}
    for group in GROUPS:
        if "@" + group in lines:
            result[group] = members(group)
    every = {package: group for group in GROUPS for package in members(group)}
    for line in lines:
        if line in every and line not in result[every[line]]:
            result[every[line]].append(line)
    return result


def make(cache, name, picks, invert):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) or name in GROUPS or name == FULL or os.path.exists(os.path.join(ROOT, "sets", name + ".list")):
        sys.exit(f"{name} cannot be a cookbook name: use lower case letters, numbers and dashes, and no set's name")
    every = {package: group for group in GROUPS for package in members(group)}
    selected = set()
    for pattern in picks:
        matched = [package for package in every if fnmatch.fnmatch(package, pattern)]
        if not matched:
            sys.exit(f"Nothing in {', '.join(GROUPS)} matches {pattern}")
        selected.update(matched)
    if invert:
        selected = set(every) - selected
    added = []
    pending = sorted(selected)
    while pending:
        package = pending.pop()
        for need in recipe(cache, package).get("DEPENDS", "").split():
            if need in every and need not in selected:
                selected.add(need)
                pending.append(need)
                added.append(f"{need} (for {package})")
    os.makedirs(os.path.join(ROOT, "cookbooks"), exist_ok=True)
    existing = os.path.join(ROOT, "cookbooks", name + ".list")
    kept, extra = [], {}
    if os.path.exists(existing):
        found = sections(existing)
        kept = [line for line in found["packages"] if line.startswith("-")]
        extra = {key: value for key, value in found.items() if key != "packages" and value}
    lines = [f"# Roux cookbook {name}: the MustardOS system with the packages below. Made with ./roux cookbook.", ""]
    lines += fixed()
    if kept:
        lines += ["", "# Left out of the system"] + kept
    for group in GROUPS:
        picked = [package for package in members(group) if package in selected]
        if picked:
            lines += ["", f"# {TITLES[group]}"] + picked
    for key, value in extra.items():
        lines += ["", f"[{key}]"] + value
    path = os.path.join(ROOT, "cookbooks", name + ".list")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    counts = ", ".join(count(g, len([p for p in members(g) if p in selected])) for g in GROUPS)
    print(f"Saved cookbooks/{name}.list: {counts}")
    for line in added:
        print(f"Added {line}")


def show(name):
    picked = chosen(name)
    print(f"{name}: the MustardOS system ({' '.join(fixed())}) with")
    for group in GROUPS:
        total = len(members(group))
        print(f"  {TITLES[group]}: {len(picked[group])} of {total}")
        if len(picked[group]) < total:
            for package in picked[group]:
                print(f"    {package}")


def rows(name):
    picked = chosen(name)
    for group in GROUPS:
        for package in members(group):
            print(f"{group}\t{package}\t{'on' if package in picked[group] else 'off'}")


def summary(name):
    picked = chosen(name)
    if name == FULL:
        return "everything: every emulator, application and libretro core"
    return ", ".join(count(group, len(picked[group])) for group in GROUPS)


def names(tabs):
    found = [FULL] + [os.path.basename(path)[:-5] for path in sorted(glob.glob(os.path.join(ROOT, "cookbooks", "*.list")))]
    width = max(len(name) for name in found)
    for name in found:
        print(f"{name}\t{summary(name)}" if tabs else f"{name:<{width}}  {summary(name)}")


def side_file(name, kind):
    for folder in ("sets", "cookbooks"):
        path = os.path.join(ROOT, folder, name + ".list")
        if os.path.exists(path):
            return sections(path).get(kind, [])
    return []


def size_option(key):
    platforms = [n[:-5] for n in os.listdir(os.path.join(ROOT, "config", "platform")) if n.endswith(".conf")]
    for base in ("rootfs_size", "rootfs_min_free"):
        if key == base or (key.startswith(base + "_") and key[len(base) + 1:] in platforms):
            return base
    return None


def image_option(name, key):
    if key not in IMAGE_OPTIONS and not size_option(key):
        sys.exit(f"[image] has no setting {key}; it takes {', '.join(IMAGE_OPTIONS)}, rootfs_size[_PLATFORM] or rootfs_min_free[_PLATFORM]")
    value = IMAGE_OPTIONS.get(key, "")
    for line in side_file(name, "image"):
        found, sep, given = (part.strip() for part in line.partition("="))
        if sep and size_option(found):
            least = 256 if size_option(found) == "rootfs_size" else 0
            if not given.isdigit() or int(given) < least:
                sys.exit(f"cookbooks/{name}.list [image]: {line!r} needs a size in MiB, {least} or more")
        elif not sep or found not in IMAGE_OPTIONS or given not in ("yes", "no"):
            sys.exit(f"cookbooks/{name}.list [image]: {line!r} is not one of {', '.join(IMAGE_OPTIONS)} = yes or no, "
                     "or rootfs_size[_PLATFORM] or rootfs_min_free[_PLATFORM] = MiB")
        if found == key:
            value = given
    return value


def remove_paths(name, section, root, prefix="", quiet=False):
    removed = 0
    for pattern in side_file(name, section):
        if not pattern.startswith(prefix):
            continue
        if pattern.startswith("/") or ".." in pattern.split("/"):
            sys.exit(f"cookbooks/{name}.list [{section}]: {pattern} must be a path inside the image")
        matches = sorted(glob.glob(os.path.join(root, pattern)))
        if not matches and not quiet:
            print(f"cookbook {name}: nothing matches {pattern}", file=sys.stderr)
        for path in matches:
            if not os.path.realpath(os.path.dirname(path)).startswith(root):
                sys.exit(f"cookbooks/{name}.list [{section}]: {pattern} leaves the image")
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
            removed += 1
    return removed


def apply(name, root):
    root = os.path.realpath(root)
    removed = remove_paths(name, "prune", root)
    linked = 0
    for line in side_file(name, "link"):
        path, sep, target = (part.strip() for part in line.partition("="))
        if not sep or not path or not target or path.startswith("/") or ".." in path.split("/") or target.startswith("/"):
            sys.exit(f"cookbooks/{name}.list [link]: {line!r} must be PATH = TARGET, a path inside the image and a relative target")
        link = os.path.join(root, path)
        resolved = os.path.realpath(os.path.join(os.path.dirname(link), target))
        if not resolved.startswith(root + os.sep) or not os.path.exists(resolved):
            sys.exit(f"cookbooks/{name}.list [link]: {target} is not in the image next to {path}")
        if os.path.lexists(link):
            if os.path.isdir(link) and not os.path.islink(link):
                sys.exit(f"cookbooks/{name}.list [link]: {path} is a folder")
            os.remove(link)
        os.symlink(target, link)
        linked += 1
    copied = 0
    assets = os.path.join(ROOT, "cookbooks", name)
    if os.path.isdir(assets):
        for folder, _, files in os.walk(assets):
            relative = os.path.relpath(folder, assets)
            target = os.path.normpath(os.path.join(root, relative))
            if not (target + os.sep).startswith(root + os.sep):
                sys.exit(f"cookbooks/{name}/{relative} leaves the image")
            os.makedirs(target, exist_ok=True)
            for file in files:
                source = os.path.join(folder, file)
                destination = os.path.join(target, file)
                if os.path.lexists(destination) and (os.path.isdir(destination) and not os.path.islink(destination)):
                    sys.exit(f"cookbooks/{name}/{os.path.join(relative, file)} would replace a folder in the image")
                if os.path.lexists(destination):
                    os.remove(destination)
                shutil.copy2(source, destination, follow_symlinks=False)
                copied += 1
    settings = {}
    for line in side_file(name, "capability"):
        key, sep, value = (part.strip() for part in line.partition("="))
        if not sep or key not in CAPABILITIES or value not in ("yes", "no"):
            sys.exit(f"cookbooks/{name}.list [capability]: {line!r} is not one of {', '.join(CAPABILITIES)} = yes or no")
        settings[key] = value
    if settings:
        folder = os.path.join(root, "opt/muos/capability")
        os.makedirs(folder, exist_ok=True)
        for key, value in settings.items():
            with open(os.path.join(folder, key), "w", encoding="utf-8") as handle:
                handle.write("1\n" if value == "yes" else "0\n")
    if removed or linked or copied or settings:
        off = sorted(key for key, value in settings.items() if value == "no")
        print(f"cookbook {name}: removed {removed} paths" + (f", relinked {linked}" if linked else "")
              + (f", added {copied} files" if copied else "") + (f"; without {', '.join(off)}" if off else ""))


def main():
    usage = "Usage: cookbook.py CACHE list | show NAME | rows NAME | make NAME [--except] PACKAGE... | remove NAME | option NAME KEY | apply NAME ROOT | modules NAME ROOT | init NAME DIR"
    if len(sys.argv) < 3:
        sys.exit(usage)
    cache, command, args = sys.argv[1], sys.argv[2], sys.argv[3:]
    if command in ("list", "summary"):
        names(command == "summary")
    elif command == "show" and args:
        show(args[0])
    elif command == "rows" and args:
        rows(args[0])
    elif command == "make" and args:
        invert = "--except" in args
        make(cache, args[0], [arg for arg in args[1:] if arg != "--except"], invert)
    elif command == "option" and len(args) == 2:
        print(image_option(args[0], args[1]))
    elif command == "apply" and len(args) == 2:
        apply(args[0], args[1])
    elif command == "modules" and len(args) == 2:
        removed = remove_paths(args[0], "prune", os.path.realpath(args[1]), "lib/modules/", True)
        if removed:
            print(f"cookbook {args[0]}: removed {removed} module paths from the kernel")
    elif command == "prune" and len(args) == 2:
        remove_paths(args[0], "prune", os.path.realpath(args[1]), "", True)
    elif command == "init" and len(args) == 2:
        removed = remove_paths(args[0], "init", os.path.realpath(args[1]))
        if removed:
            print(f"cookbook {args[0]}: left {removed} paths out of the initial user data")
    elif command == "remove" and args:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args[0]):
            sys.exit(f"No cookbook named {args[0]}")
        path = os.path.join(ROOT, "cookbooks", args[0] + ".list")
        if not os.path.exists(path):
            sys.exit(f"No cookbook named {args[0]}")
        os.remove(path)
        assets = os.path.join(ROOT, "cookbooks", args[0])
        had_assets = os.path.isdir(assets)
        if had_assets:
            shutil.rmtree(assets)
        print(f"Removed cookbooks/{args[0]}.list" + (f" and cookbooks/{args[0]}/" if had_assets else ""))
    else:
        sys.exit(usage)


if __name__ == "__main__":
    main()

"""Write release notes from the manifests of two images."""
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "lib/build"))
from recipe import RecipeError, read_roux

COMMIT = re.compile(r"[0-9a-f]{40}")
NAME = re.compile(r"(.+)\.(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)\d\dZ\.\d+\.manifest\.json")


def human(size):
    size = abs(size)
    for unit in ("B", "KiB", "MiB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GiB"


def load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def core_names():
    names = {}
    for path in glob.glob(os.path.join(ROOT, "packages/files/libretro/*/manifest.json")):
        found = [entry.get("name") for members in load(path).get("systems", {}).values() for block in members.values()
                 for entry in block.get("libretro", {}).values()]
        if found:
            names["libretro-" + os.path.basename(os.path.dirname(path))] = found[0]
    return names


def repository(name):
    for path in glob.glob(os.path.join(ROOT, "packages/recipes", "libretro" if name.startswith("libretro-") else "*",
                                       "*" if name.startswith("libretro-") else "", name + ".roux")):
        try:
            url = (read_roux(path).get("source") or {}).get("url", "")
        except RecipeError:
            continue
        found = re.search(r"(?:codeload\.)?github\.com/([^/]+/[^/]+?)(?:/|\.git|$)", url)
        if found:
            return "https://github.com/" + found[1]
    return ""


def kept(folder):
    """Each device's manifests, oldest first, from the cookbook of its newest image only."""
    found = {}
    for path in glob.glob(os.path.join(glob.escape(folder), "*.manifest.json")):
        match = NAME.fullmatch(os.path.basename(path))
        if match and match[1].count("_") >= 2:
            cookbook, device = match[1].split("_")[:2]
            found.setdefault(device, []).append(("".join(match.groups()[1:]), cookbook, path))
    return {device: [path for _, cookbook, path in sorted(rows) if cookbook == max(rows)[1]] for device, rows in found.items()}


def pick(folder, device):
    paths = kept(folder).get(device.upper(), [])
    if len(paths) < 2:
        raise ValueError(f"Roux needs two kept images of {device} from one cookbook to compare, and has {len(paths)}")
    return paths[-2:]


def short(version):
    return version[:7] if COMMIT.fullmatch(version) else version


def updated(name, title, old, new):
    link = ""
    if COMMIT.fullmatch(old) and COMMIT.fullmatch(new) and not os.environ.get("ROUX_COLOUR"):
        repo = repository(name)
        link = f" ([changes]({repo}/compare/{old[:12]}...{new[:12]}))" if repo else ""
    return f"- {title}: {short(old)} to {short(new)}{link}"


def notes(old_path, new_path):
    old, new = load(old_path), load(new_path)
    names = core_names()
    title = lambda name: names.get(name) or name.removeprefix("libretro-")
    a, b = old["packages"], new["packages"]
    out = [f"# {re.sub(r'[.]img$', '', new['image']).replace('_', ' ')}", ""]
    match = NAME.fullmatch(os.path.basename(old_path))
    if match:
        out += [f"Compared with the image built on {match[2]}-{match[3]}-{match[4]}.", ""]
    groups = (("cores", lambda name: name.startswith("libretro-")), ("packages", lambda name: not name.startswith("libretro-")))
    for label, wanted in groups:
        added = sorted((name for name in b if name not in a and wanted(name)), key=lambda name: title(name).lower())
        removed = sorted((name for name in a if name not in b and wanted(name)), key=lambda name: title(name).lower())
        moved = sorted((name for name in b if name in a and a[name] != b[name] and wanted(name)), key=lambda name: title(name).lower())
        for heading, rows in ((f"New {label}", [f"- {title(name)}" + (f" {short(b[name])}" if label == "packages" else "") for name in added]),
                              (f"Updated {label}", [updated(name, title(name), a[name], b[name]) for name in moved]),
                              (f"Removed {label}", [f"- {title(name)}" for name in removed])):
            if rows:
                out += [f"## {heading}", "", *rows, ""]
    files_a, files_b = old["files"], new["files"]
    total_a, total_b = (sum(value[0] for value in files.values() if len(value) == 1) for files in (files_a, files_b))
    fresh, gone = sum(name not in files_a for name in files_b), sum(name not in files_b for name in files_a)
    changed = sum(files_a[name] != value for name, value in files_b.items() if name in files_a)
    out += ["## Size", "", f"- {human(total_b)} of files, {human(total_b - total_a)} {'more' if total_b >= total_a else 'less'} than before.",
            f"- {fresh:,} files added, {gone:,} removed and {changed:,} changed size."]
    if a == b and not fresh and not gone and not changed:
        out += ["", "Nothing differs between these two images."]
    return "\n".join(out) + "\n"


def main():
    folder, *args = sys.argv[1:]
    target = ""
    if "--out" in args:
        at = args.index("--out")
        target = args[at + 1]
        del args[at:at + 2]
    if args == ["--devices"]:
        for device, paths in sorted(kept(folder).items()):
            if len(paths) > 1:
                print(f"{device}\t{len(paths)} images, the last from {'-'.join(NAME.fullmatch(os.path.basename(paths[-1])).groups()[1:4])}")
        return
    if len(args) == 1:
        args = pick(folder, args[0])
    if len(args) != 2:
        raise ValueError("Usage: ./roux changes DEVICE, or ./roux changes OLD NEW with two manifests")
    text = notes(*args)
    if target:
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(text)
        print(f"Wrote {target}")
    else:
        print(text, end="")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, IndexError) as error:
        sys.exit(str(error))

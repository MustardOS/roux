import collections
import os
import shlex
import shutil
import subprocess
import sys


def read_depends(cache):
    depends = {}
    for name in os.listdir(cache):
        if not name.endswith(".sh"):
            continue
        with open(os.path.join(cache, name), encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("DEPENDS="):
                    value = line[len("DEPENDS="):].strip()
                    depends[name[:-3]] = shlex.split(value)[0].split() if value else []
                    break
            else:
                depends[name[:-3]] = []
    return depends


def closure(depends, name, seen=None):
    seen = set() if seen is None else seen
    for need in depends.get(name, []):
        if need not in seen:
            seen.add(need)
            closure(depends, need, seen)
    return seen


def package_roots(out):
    roots = []
    for base in [os.path.join(out, "pkg")] + [os.path.join(out, "platform", p, "pkg")
                                              for p in sorted(os.listdir(os.path.join(out, "platform")))
                                              if os.path.isdir(os.path.join(out, "platform", p, "pkg"))]:
        if os.path.isdir(base):
            roots += [(name, os.path.join(base, name)) for name in sorted(os.listdir(base))]
    return roots


def is_elf(path):
    try:
        with open(path, "rb") as handle:
            return handle.read(4) == b"\x7fELF"
    except OSError:
        return False


def needed(path):
    result = subprocess.run(["readelf", "-dW", path], capture_output=True, text=True)
    return [line.split("[", 1)[1].split("]", 1)[0] for line in result.stdout.splitlines() if "(NEEDED)" in line]


def main():
    if len(sys.argv) < 3:
        sys.exit("Usage: check-deps.py RECIPE_CACHE OUT [PACKAGE]...")
    cache, out, wanted = sys.argv[1], sys.argv[2], set(sys.argv[3:])
    if not shutil.which("readelf"):
        sys.exit("check-deps needs readelf from binutils")
    depends = read_depends(cache)
    allowed_always = closure(depends, "toolchain") | {"toolchain"}
    owners = collections.defaultdict(set)
    elfs = collections.defaultdict(list)
    for name, root in package_roots(out):
        for folder, _, files in os.walk(root):
            for file in files:
                path = os.path.join(folder, file)
                if ".so" in file:
                    owners[file].add(name)
                if not os.path.islink(path) and os.path.isfile(path) and is_elf(path):
                    elfs[name].append(path)
    problems = {}
    checked = 0
    for name in sorted(elfs):
        if name not in depends or "toolchain" not in closure(depends, name) or (wanted and name not in wanted):
            continue
        checked += 1
        allowed = closure(depends, name) | allowed_always | {name}
        missing = set()
        for path in elfs[name]:
            for library in needed(path):
                found = owners.get(library, set())
                if found and not found & allowed:
                    missing.add((library, " or ".join(sorted(found))))
        if missing:
            problems[name] = missing
    for name, missing in problems.items():
        print(f"{name} links libraries it does not depend on:")
        for library, owner in sorted(missing):
            print(f"  {library}, from {owner}")
    print(f"{checked} built package{'' if checked == 1 else 's'} checked, {len(problems)} with undeclared dependencies")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

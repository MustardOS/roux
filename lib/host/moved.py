import concurrent.futures
import glob
import os
import subprocess
import sys

ELF_64 = b"\x7fELF\x02"
CROSS = ("binutils", "gcc")


def broken(path):
    try:
        with open(path, "rb") as handle:
            if handle.read(5) != ELF_64:
                return False
    except OSError:
        return False
    return "not found" in subprocess.run(["ldd", path], capture_output=True, text=True).stdout


def programs(*folders):
    found = set()
    for folder in folders:
        for directory, _, names in os.walk(folder):
            found |= {os.path.realpath(os.path.join(directory, name)) for name in names}
    return sorted(path for path in found if os.access(path, os.X_OK) and os.path.isfile(path))


def stamps(folder, names):
    found = {path for name in names for path in glob.glob(os.path.join(folder, "stamp", name)) if "." not in os.path.basename(path)}
    return [(os.path.basename(folder), os.path.basename(path), path, os.stat(path).st_mtime) for path in sorted(found)]


def main():
    output, repairs = sys.argv[1:]
    if os.path.exists(repairs):
        return
    found = []
    host = os.path.join(output, "host")
    recipes = sorted((name[5:] for name in os.listdir(os.path.join(host, "stamp")) if name.startswith("host-") and "." not in name),
                     key=len, reverse=True)
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        paths = programs(os.path.join(host, "usr/bin"), os.path.join(host, "usr/sbin"))
        bad = [os.path.basename(path) for path, result in zip(paths, pool.map(broken, paths)) if result]
        owners = {next((name for name in recipes if one.startswith(name)), "") for one in bad}
        if "" in owners:
            owners = set(recipes)
        found += stamps(host, ["host-" + name for name in owners])
        if owners:
            print(f"These were built on another system and build again: {', '.join(sorted(owners))}")
        for folder in glob.glob(os.path.join(output, "*/toolchain")):
            paths = programs(os.path.join(folder, "bin"), os.path.join(folder, "libexec"))
            if any(pool.map(broken, paths)):
                found += stamps(os.path.dirname(folder), [name + "*" for name in CROSS])
                print(f"The {os.path.basename(os.path.dirname(folder))} toolchain was built on another system and builds again")
    if found:
        with open(repairs + ".new", "w", encoding="utf-8") as handle:
            handle.writelines(f"{arch} {name} {path} {when:.0f}\n" for arch, name, path, when in found)
        os.replace(repairs + ".new", repairs)
        for _, _, path, _ in found:
            os.remove(path)


if __name__ == "__main__":
    main()

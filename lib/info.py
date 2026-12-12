import concurrent.futures
import glob
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import host


def platforms():
    table = {}
    with open(os.path.join(ROOT, "config/release/platforms.conf"), encoding="utf-8") as handle:
        for line in handle:
            parts = line.split("#", 1)[0].strip().split("|")
            if len(parts) >= 2 and parts[0]:
                table[parts[0].lower()] = parts[1]
    return table


CHIPS = platforms()


def human(size):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


SIZES = {}


def measure(parents):
    def walk(parent):
        found = {}
        try:
            out = subprocess.run(["du", "-b", "--max-depth=1", parent], capture_output=True, text=True, timeout=1800).stdout
        except subprocess.TimeoutExpired:
            return found
        for line in out.splitlines():
            size, _, path = line.partition("\t")
            if size.isdigit():
                found[path] = int(size)
        return found
    todo = [p for p in parents if os.path.isdir(p) and p not in SIZES]
    if not todo:
        return
    print(f"Measuring {len(todo)} folders; the largest build trees take longest on a busy disk", file=sys.stderr, flush=True)
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(walk, path): path for path in todo}
        for future in concurrent.futures.as_completed(futures):
            found = future.result()
            SIZES.update(found)
            done += 1
            path = futures[future]
            where = os.path.relpath(path, ROOT) if path.startswith(ROOT) else path
            print(f"Measured {where}: {human(found.get(path, 0))} ({done} of {len(todo)}, {done * 100 // len(todo)}%)",
                  file=sys.stderr, flush=True)


def size_of(path):
    if path in SIZES:
        return SIZES[path]
    if os.path.isfile(path) or os.path.islink(path):
        return os.lstat(path).st_size
    return du(path)


def du(path):
    if not os.path.exists(path):
        return 0
    try:
        out = subprocess.run(["du", "-sb", path], capture_output=True, text=True, timeout=600).stdout
        return int(out.split()[0]) if out else 0
    except (subprocess.TimeoutExpired, ValueError):
        return 0


def table(rows, header):
    widths = [max(len(header[i]), *(len(str(row[i])) for row in rows)) if rows else len(header[i]) for i in range(len(header))]
    lines = ["  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(header)).rstrip(),
             "  ".join("-" * width for width in widths)]
    lines += ["  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(row)).rstrip() for row in rows]
    return "\n".join(lines)


def devices_conf():
    rows = []
    with open(os.path.join(ROOT, "config/release/image.conf"), encoding="utf-8") as handle:
        for line in handle:
            line = line.split("#", 1)[0].strip()
            parts = line.split("|")
            if len(parts) >= 3 and parts[0]:
                rows.append({"platform": parts[0].lower(), "device": parts[1], "partition": parts[2]})
    return rows


def release_name():
    values = {}
    for path in ("config/release/release.conf", "config/local/builder.conf"):
        try:
            with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
                for line in handle:
                    key, sep, value = line.strip().partition("=")
                    if sep and key in ("MUOS_VERSION", "MUOS_CODENAME"):
                        values[key] = value.strip("'\"")
        except OSError:
            pass
    return (os.environ.get("ROUX_RELEASE_VERSION") or values.get("MUOS_VERSION", ""),
            os.environ.get("ROUX_RELEASE_CODENAME") or values.get("MUOS_CODENAME", ""))


def device_state(entry, workspace):
    name = entry["device"]
    lower = name.lower()
    kit = os.path.join(ROOT, "images/base", lower)
    boot = os.path.join(ROOT, "boot", lower, "boot.json")
    version, codename = release_name()
    found = glob.glob(os.path.join(workspace, "device", f"*_{name}_{version}_{codename}.img"))
    image = max(found, key=os.path.getmtime) if found else ""
    state = {**entry, "chip": CHIPS.get(entry["platform"], entry["platform"]), "kit": os.path.isdir(kit),
             "boot": os.path.exists(boot), "image": image}
    if state["image"]:
        info = os.stat(image)
        state["image_size"], state["image_time"] = info.st_size, info.st_mtime
    return state


def devices(workspace):
    rows = []
    for entry in devices_conf():
        state = device_state(entry, workspace)
        built = time.strftime("%Y-%m-%d %H:%M", time.localtime(state["image_time"])) if state["image"] else "-"
        rows.append([state["device"], state["platform"], state["chip"], state["partition"], "yes" if state["kit"] else "no",
                     "yes" if state["boot"] else "no", built])
    print(table(rows, ["DEVICE", "PLATFORM", "CHIP", "ROOTFS", "BASE KIT", "BOOT", "IMAGE BUILT"]))
    extra = sorted(set(os.path.basename(os.path.dirname(p)) for p in glob.glob(os.path.join(ROOT, "boot/*/boot.json")))
                   - {e["device"].lower() for e in devices_conf()})
    if extra:
        print(f"\nBoot sources for devices not in config/release/image.conf yet: {', '.join(extra)}")


def menu_rows(workspace):
    for entry in devices_conf():
        state = device_state(entry, workspace)
        built = time.strftime("%Y-%m-%d", time.localtime(state["image_time"])) if state["image"] else "no image yet"
        print(f"{state['device']}\t{state['platform']:<7} {state['chip']:<16} {built}")


def device(workspace, name):
    match = [e for e in devices_conf() if e["device"].lower() == name.lower()]
    if not match:
        sys.exit(f"No device named {name} in config/release/image.conf")
    state = device_state(match[0], workspace)
    lower = state["device"].lower()
    lines = [f"Platform  {state['platform']}, {state['chip']}", f"Rootfs    partition {state['partition']}"]
    kit = os.path.join(ROOT, "images/base", lower, "layout.json")
    if os.path.exists(kit):
        with open(kit, encoding="utf-8") as handle:
            layout = json.load(handle)
        scheme = "GPT" if "gpt" in layout else "MBR"
        parts = []
        for part in layout.get("partitions", []):
            first, last = part.get("first_lba", 0), part.get("last_lba", 0)
            size = (last - first + 1) * 512 if last else 0
            parts.append(f"{part['number']} {part.get('label') or part.get('type', '')}{' ' + human(size) if size else ''}")
        lines.append(f"Base kit  {scheme}: {', '.join(parts)}")
        if layout.get("rootfs_filesystem"):
            fs = layout["rootfs_filesystem"]
            lines.append(f"Rootfs id {fs.get('kind', '')} {fs.get('value', '')}".rstrip())
    else:
        lines.append("Base kit  none yet; ./roux base rip can make one from a stock card")
    boot = os.path.join(ROOT, "boot", lower, "boot.json")
    if os.path.exists(boot):
        with open(boot, encoding="utf-8") as handle:
            info = json.load(handle)
        what = f"kernel {info['kernel']}" if info.get("kernel") else "vendor kernel, device tree, boot package"
        lines.append(f"Boot      boot/{lower}: {what}")
        built = os.path.join(workspace, "boot", lower, "SHA256SUMS")
        if os.path.exists(built):
            lines.append(f"          built {time.strftime('%Y-%m-%d %H:%M', time.localtime(os.stat(built).st_mtime))} into workspace/boot/{lower}")
    internal = os.path.join(os.path.dirname(ROOT), "internal", "device", lower)
    lines.append(f"Internal  {'internal/device/' + lower if os.path.isdir(internal) else 'no internal/device folder'}")
    if state["image"]:
        lines.append(f"Image     {os.path.basename(state['image'])}, {human(state['image_size'])}, "
                     f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(state['image_time']))}")
    else:
        lines.append("Image     not built yet")
    rip = os.path.join(workspace, "rip", lower, "report.txt")
    if os.path.exists(rip):
        lines.append(f"Rip       workspace/rip/{lower}/report.txt")
    print("\n".join(lines))
    actions = ["image"] + (["boot"] if os.path.exists(boot) else []) + (["unpack"] if os.path.exists(kit) and os.path.exists(boot) else [])
    if os.environ.get("ROUX_MENU_ACTIONS"):
        print("ACTIONS " + " ".join(actions), file=sys.stderr)


def recipe_names():
    names = set()
    for path in glob.glob(os.path.join(ROOT, "recipes/**/*.roux"), recursive=True):
        names.add(os.path.basename(path)[:-5])
    return names


def source_files(out_root):
    used = set()
    for cache in glob.glob(os.path.join(out_root, "*/.recipes/*")):
        for path in glob.glob(os.path.join(cache, "*.sh")):
            with open(path, encoding="utf-8") as handle:
                for line in handle:
                    if line.startswith("FILE="):
                        used.add(line[5:].strip().strip("'\""))
                        break
    return used


def candidates(out_root, workspace):
    names = recipe_names()
    found = {"sources": [], "builds": [], "orphans": [], "base": []}
    used = source_files(out_root)
    sources = os.path.join(ROOT, "sources")
    for entry in os.scandir(sources) if os.path.isdir(sources) else []:
        if entry.is_file() and (entry.name not in used or entry.name.endswith(".part")):
            found["sources"].append(entry.path)
    for kind_out in glob.glob(os.path.join(out_root, "*")) + glob.glob(os.path.join(out_root, "*/platform/*")):
        if not os.path.isdir(os.path.join(kind_out, "stamp")):
            continue
        for entry in os.scandir(os.path.join(kind_out, "build")) if os.path.isdir(os.path.join(kind_out, "build")) else []:
            if entry.name not in names:
                found["orphans"].append(entry.path)
            elif os.path.exists(os.path.join(kind_out, "stamp", entry.name)) and not entry.name.startswith("linux-"):
                found["builds"].append(entry.path)
        for folder in ("pkg", "stamp", "log", "runtime"):
            for entry in os.scandir(os.path.join(kind_out, folder)) if os.path.isdir(os.path.join(kind_out, folder)) else []:
                base = entry.name
                for suffix in (".log", ".files", ".lock", ".key"):
                    base = base.removesuffix(suffix)
                if base not in names:
                    found["orphans"].append(entry.path)
    for path in glob.glob(os.path.join(workspace, "base", "*.img")):
        found["base"].append(path)
    # Downloaded libretro cores from before they became recipes; nothing reads this folder now.
    if os.path.isdir(os.path.join(workspace, "core")):
        found["orphans"].append(os.path.join(workspace, "core"))
    return found


WHAT = {
    "sources": "Source archives no recipe names any more, and unfinished downloads",
    "builds": "Build trees of packages already built; their installed files stay, and kernel trees are kept for modules",
    "orphans": "Build trees, installs, stamps and logs of recipes that no longer exist, and the old downloaded core cache",
    "base": "Base images joined from images/base; the next image build joins them again",
}


def disk_cache(out_root):
    return os.path.join(out_root, "disk.json")


def load_disk_cache(out_root):
    try:
        with open(disk_cache(out_root), encoding="utf-8") as handle:
            data = json.load(handle)
        SIZES.update(data["sizes"])
        return data["when"]
    except (OSError, ValueError, KeyError):
        return None


def ago(when):
    minutes = int((time.time() - when) // 60)
    if minutes < 1:
        return "just now"
    if minutes < 120:
        return f"{minutes} min ago"
    return f"{minutes // 60} h ago" if minutes < 2880 else f"{minutes // 1440} days ago"


def disk(out_root, workspace, cached=False):
    when = None
    if cached:
        when = load_disk_cache(out_root)
        if when is None:
            print("Not measured yet. Run ./roux disk to measure.")
            sys.exit(2)
    places = [
        ("Sources", os.path.join(ROOT, "sources")),
        ("Host tools", os.path.join(out_root, "host")),
        ("ccache", os.path.join(out_root, "ccache")),
    ]
    for arch in sorted(glob.glob(os.path.join(out_root, "*", "stamp"))):
        arch = os.path.dirname(arch)
        name = os.path.basename(arch)
        if name == "host":
            continue
        places += [(f"{name} build trees", os.path.join(arch, "build")), (f"{name} installs", os.path.join(arch, "pkg")),
                   (f"{name} toolchain", os.path.join(arch, "toolchain")), (f"{name} platforms", os.path.join(arch, "platform")),
                   (f"{name} rootfs trees", os.path.join(arch, "rootfs"))]
    for name in ("device", "compress", "torrent", "base", "base-edit", "boot", "rip", "log"):
        places.append((f"workspace/{name}", os.path.join(workspace, name)))
    found = candidates(out_root, workspace)
    parents = {path for _, path in places}
    parents |= {os.path.dirname(p) for paths in found.values() for p in paths if not os.path.isfile(p)}
    if when is None:
        measure(sorted(parents))
        when = time.time()
        try:
            with open(disk_cache(out_root) + ".new", "w", encoding="utf-8") as handle:
                json.dump({"when": when, "sizes": SIZES}, handle)
            os.replace(disk_cache(out_root) + ".new", disk_cache(out_root))
        except OSError:
            pass
    print(f"Measured {time.strftime('%Y-%m-%d %H:%M', time.localtime(when))} ({ago(when)})\n")
    rows = [[label, human(SIZES.get(path, 0)) if cached else human(size_of(path))] for label, path in places if os.path.exists(path)]
    print(table(rows, ["WHERE", "SIZE"]))
    total, free = shutil.disk_usage(out_root)[0], shutil.disk_usage(out_root)[2]
    print(f"\nFree space where output/ lives: {human(free)} of {human(total)}")
    print("\nCould be removed (./roux tidy KIND --yes, or the menu):\n")
    rows = [[kind, str(len(paths)), human(sum(SIZES.get(p, 0) if cached else size_of(p) for p in paths)), WHAT[kind]]
            for kind, paths in found.items()]
    print(table(rows, ["KIND", "ITEMS", "SIZE", "WHAT"]))


def tidy(out_root, workspace, kind, really):
    found = candidates(out_root, workspace)
    if kind not in found:
        sys.exit(f"KIND is one of {', '.join(found)}")
    paths = found[kind]
    load_disk_cache(out_root)
    measure(sorted({os.path.dirname(p) for p in paths if not os.path.isfile(p)}))
    size = sum(size_of(p) for p in paths)
    print(f"{WHAT[kind]}: {len(paths)} items, {human(size)}")
    for path in paths[:40]:
        print(f"  {os.path.relpath(path, ROOT)}")
    if len(paths) > 40:
        print(f"  and {len(paths) - 40} more")
    if not really:
        print("\nNothing was removed. Add --yes to remove them.")
        return
    for path in paths:
        if os.path.isdir(path) and not os.path.islink(path):
            subprocess.run(["chmod", "-R", "u+w", path], check=False)
            shutil.rmtree(path, ignore_errors=True)
        elif os.path.exists(path) or os.path.islink(path):
            os.remove(path)
    if os.path.exists(disk_cache(out_root)):
        os.remove(disk_cache(out_root))
    if kind == "base":
        record = os.path.join(workspace, "var", "images.sha256")
        if os.path.exists(record):
            os.remove(record)
    print(f"\nRemoved {len(paths)} items, {human(size)}")


def history_rows(out_root):
    rows = []
    path = os.path.join(out_root, "history.tsv")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                parts = line.rstrip("\n").split("\t")
                if len(parts) == 8:
                    rows.append(dict(zip(("when", "result", "name", "version", "kind", "arch", "platform", "seconds"), parts)))
    return rows


def log_path(out_root, row):
    if row["arch"] == "host":
        return os.path.join(out_root, "host", "log", row["name"] + ".log")
    if row["platform"]:
        return os.path.join(out_root, row["arch"], "platform", row["platform"], "log", row["name"] + ".log")
    return os.path.join(out_root, row["arch"], "log", row["name"] + ".log")


def duration(seconds):
    seconds = int(seconds)
    return f"{seconds // 60}m {seconds % 60:02d}s" if seconds >= 60 else f"{seconds}s"


def history(out_root, view):
    rows = history_rows(out_root)
    if not rows:
        print("No builds recorded yet. Roux records each package it builds in output/history.tsv.")
        return
    where = lambda r: r["arch"] + (f"/{r['platform']}" if r["platform"] else "")
    if view == "failed":
        last = {}
        for row in rows:
            last[(row["name"], row["arch"], row["platform"])] = row
        failed = [r for r in last.values() if r["result"] == "failed"]
        if not failed:
            print("Nothing is failing: every package's last build succeeded.")
            return
        print(table([[r["when"], r["name"], where(r), os.path.relpath(log_path(out_root, r), ROOT)] for r in failed],
                    ["WHEN", "PACKAGE", "FOR", "LOG"]))
    elif view == "slow":
        best = {}
        for row in rows:
            if row["result"] == "built":
                key = (row["name"], where(row))
                if int(row["seconds"]) > int(best.get(key, {"seconds": -1})["seconds"]):
                    best[key] = row
        top = sorted(best.values(), key=lambda r: -int(r["seconds"]))[:30]
        total = sum(int(r["seconds"]) for r in best.values())
        print(table([[duration(r["seconds"]), r["name"], where(r), r["when"]] for r in top], ["TIME", "PACKAGE", "FOR", "LAST"]))
        print(f"\nThe slowest 30 of {len(best)} packages; building every recorded package once takes about {duration(total)}.")
    else:
        recent = rows[-40:][::-1]
        print(table([[r["when"], r["result"], r["name"], where(r), duration(r["seconds"])] for r in recent],
                    ["WHEN", "RESULT", "PACKAGE", "FOR", "TIME"]))
        built = sum(1 for r in rows if r["result"] == "built")
        print(f"\n{len(rows)} builds recorded, {built} succeeded, {len(rows) - built} failed.")


def failed_rows(out_root):
    last = {}
    for row in history_rows(out_root):
        last[(row["name"], row["arch"], row["platform"])] = row
    for row in last.values():
        if row["result"] == "failed":
            where = row["arch"] + (f"/{row['platform']}" if row["platform"] else "")
            print(f"{log_path(out_root, row)}\t{row['name']:<28} {where:<14} {row['when']}")


def check(results, state, label, detail="", fix=""):
    results.append((state, label, detail, fix))


def health(out_root, workspace, repo_root):
    results = []
    programs, built = host.survey()
    advice = " ".join(host.install_advice(programs))
    host_fixes = {
        "Host bootstrap programs": advice,
        "Optional host programs": advice,
        "ccache": "Install ccache, or set ccache to Never in Settings > Builder settings",
        "Build folders": "Keep Roux and its folders on a Linux file system, in paths without spaces; "
                         "Settings > Builder settings can move the workspace",
        "Built host tools": "",
        "User": "Run Roux as your own user",
    }
    for state, label, detail in host.host_rows(programs, built, host.folder_problems()):
        fix = host_fixes.get(label, "")
        if label == "Built host tools":
            detail, _, fix = detail.partition("; ")
        check(results, state, label, detail, fix if state != "ok" else "")
    sections = [("This workstation", 0)]
    tools = bool(glob.glob(os.path.join(out_root, "*", "stamp", "host-tools")))
    sections.append(("Roux's tools and space", len(results)))
    check(results, "ok" if tools else "warn", "Roux's host tools", "built" if tools else "not built yet",
          "./roux setup, or Get started in the main menu")
    free = shutil.disk_usage(out_root)[2]
    check(results, "ok" if free > 50 << 30 else "warn" if free > 15 << 30 else "fail", "Free space", f"{human(free)} where output/ lives",
          "Free space with ./roux tidy builds and ./roux tidy sources, or Information > Disk use and cleanup")
    for arch in ("aarch64", "x86_64"):
        built = os.path.exists(os.path.join(out_root, arch, "stamp", "toolchain"))
        if arch == "aarch64" or built:
            check(results, "ok" if built else "warn", f"{arch} toolchain", "built" if built else "not built yet",
                  "./roux toolchain, or System > Build the cross toolchain; image builds also build it when needed")
    repos = []
    with open(os.path.join(ROOT, "config/repos.list"), encoding="utf-8") as handle:
        for line in handle:
            words = line.split("#", 1)[0].split()
            if words:
                repos.append(words[0])
    sections.append(("Sources", len(results)))
    absent = [name for name in repos if not os.path.isdir(os.path.join(repo_root, name, ".git"))]
    check(results, "warn" if absent else "ok", "MustardOS repositories",
          f"missing {' '.join(absent)}" if absent else f"{len(repos)} present in {repo_root}",
          "./roux repos, or Settings > Update the MustardOS repositories")
    cores = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "tools/check-cores.py"), ROOT, repo_root],
                           capture_output=True, text=True)
    check(results, "ok" if cores.returncode == 0 else "fail", "Libretro cores", (cores.stdout or cores.stderr).strip().splitlines()[0] if (cores.stdout or cores.stderr).strip() else "",
          "./roux check-cores lists every problem")
    kits_bad = []
    for layout in glob.glob(os.path.join(ROOT, "images/base/*/layout.json")):
        folder = os.path.dirname(layout)
        try:
            with open(layout, encoding="utf-8") as handle:
                data = json.load(handle)
        except ValueError:
            kits_bad.append(os.path.basename(folder))
            continue
        wanted = [r["file"] for r in data.get("regions", [])] + [p["file"] for p in data.get("partitions", []) if p.get("file")]
        if any(not os.path.exists(os.path.join(folder, name)) for name in wanted):
            kits_bad.append(os.path.basename(folder))
    kits = len(glob.glob(os.path.join(ROOT, "images/base/*/layout.json")))
    check(results, "fail" if kits_bad else "ok", "Base kits", f"parts missing in {' '.join(kits_bad)}" if kits_bad else f"{kits} kits complete",
          "Restore the missing files in images/base from the Roux repository")
    boots_bad = []
    for meta in glob.glob(os.path.join(ROOT, "boot/*/boot.json")):
        try:
            with open(meta, encoding="utf-8") as handle:
                info = json.load(handle)
        except ValueError:
            boots_bad.append(os.path.basename(os.path.dirname(meta)))
            continue
        folder = os.path.dirname(meta)
        needed = info.get("files", [])
        if any(not os.path.exists(os.path.join(folder, name)) for name in needed):
            boots_bad.append(os.path.basename(folder))
    boots = len(glob.glob(os.path.join(ROOT, "boot/*/boot.json")))
    check(results, "fail" if boots_bad else "ok", "Boot sources", f"pieces missing in {' '.join(boots_bad)}" if boots_bad else f"{boots} devices complete",
          "Restore the missing files in boot/ from the Roux repository")
    sections.append(("Builds and updates", len(results)))
    updates = os.path.join(out_root, "updates.json")
    if os.path.exists(updates):
        with open(updates, encoding="utf-8") as handle:
            data = json.load(handle)
        versions = {}
        for path in glob.glob(os.path.join(out_root, "*", ".recipes", "all", "*.sh")):
            with open(path, encoding="utf-8") as handle:
                for line in handle:
                    if line.startswith("VERSION="):
                        versions[os.path.basename(path)[:-3]] = line[8:].strip().strip("'")
                        break
        # As the update notice counts: a recipe already moved since the check is not counted.
        count = sum(1 for name, r in data.get("results", {}).items()
                    if r.get("status") in ("update", "major") and r.get("current") == versions.get(name, r.get("current")))
        age = (time.time() - os.stat(updates).st_mtime) / 86400
        when = "today" if age < 1 else "1 day ago" if age < 2 else f"{age:.0f} days ago"
        check(results, "ok" if age < 14 else "warn", "Upstream check",
              f"{count} recipe{'' if count == 1 else 's'} could be updated, checked {when}",
              "./roux updates, or Package updates in the main menu")
    else:
        check(results, "warn", "Upstream check", "never run", "./roux updates, or Package updates in the main menu")
    last = {}
    for row in history_rows(out_root):
        last[(row["name"], row["arch"], row["platform"])] = row
    failing = sorted(row["name"] for row in last.values() if row["result"] == "failed")
    check(results, "warn" if failing else "ok", "Package builds", f"last build failed: {' '.join(failing)}" if failing else "no package is failing",
          "./roux history failed, or Information > Build history")
    marks = {"ok": "✓", "warn": "!", "fail": "✗"}
    width = max(len(label) for _, label, _, _ in results)
    bad = sum(1 for state, *_ in results if state == "fail")
    warn = sum(1 for state, *_ in results if state == "warn")
    things = lambda n, word: f"{n} {word}{'' if n == 1 else 's'}"
    if bad:
        print(f"✗ Not ready to build: {things(bad, 'problem')} to fix" + (f" and {things(warn, 'thing')} to look at" if warn else ""))
    elif warn:
        print(f"! Ready to build, with {things(warn, 'thing')} to look at")
    else:
        print(f"✓ Ready to build: all {len(results)} checks are fine")
    print("  Each problem has a Fix line below it.\n" if bad or warn else "")
    starts = dict((start, name) for name, start in sections)
    for index, (state, label, detail, fix) in enumerate(results):
        if index in starts:
            print(("" if index == 0 else "\n") + starts[index])
        print(f"  {marks[state]}  {label:<{width}}  {detail}")
        if state != "ok" and fix:
            print(f"     {'':<{width}}  Fix: {fix}")
    return 1 if bad else 0


def main():
    usage = "Usage: info.py OUT_ROOT WORKSPACE REPO_ROOT devices|device NAME|device-rows|disk|tidy KIND [--yes]|history [recent|failed|slow]|failed-rows|health|table"
    if len(sys.argv) < 5:
        sys.exit(usage)
    out_root, workspace, repo_root, command, args = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]
    if command == "devices":
        devices(workspace)
    elif command == "device-rows":
        menu_rows(workspace)
    elif command == "device" and args:
        device(workspace, args[0])
    elif command == "disk":
        disk(out_root, workspace, "--cached" in args)
    elif command == "tidy" and args:
        tidy(out_root, workspace, args[0], "--yes" in args)
    elif command == "history":
        history(out_root, args[0] if args else "recent")
    elif command == "failed-rows":
        failed_rows(out_root)
    elif command == "table":
        # Tab separated rows on stdin, the first being the header, printed like every other Roux table.
        rows = [line.rstrip("\n").split("\t") for line in sys.stdin if line.strip()]
        if rows:
            print(table(rows[1:], rows[0]))
    elif command == "health":
        sys.exit(health(out_root, workspace, repo_root))
    else:
        sys.exit(usage)


if __name__ == "__main__":
    main()

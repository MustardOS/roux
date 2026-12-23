"""Trophies and the year in review, both worked out from the build history."""
import collections
import datetime
import glob
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "lib/core"))
from info import history_rows

IMAGE = re.compile(r"(MustardOS_.+)\.(\d{8})T\d{6}Z\.\d+\.manifest\.json")
SAVED = os.path.join(ROOT, ".state/trophies.json")
COLOUR = sys.stdout.isatty() or bool(os.environ.get("ROUX_COLOUR"))
BOLD, DIM, GOLD, PLAIN = ("\x1b[1m", "\x1b[2m", "\x1b[38;5;220m", "\x1b[0m") if COLOUR else ("",) * 4


def plural(count, word):
    return f"{count:,} {word}{'' if count == 1 else 's'}"


def spent(seconds):
    hours, minutes = seconds // 3600, seconds // 60 % 60
    return f"{hours:,} h {minutes:02d} min" if hours else f"{minutes} min"


def platforms():
    return {name for name in os.listdir(os.path.join(ROOT, "device/platform"))
            if os.path.isfile(os.path.join(ROOT, "device/platform", name, "platform.conf")) and name != "qemu"}


def devices():
    return {os.path.basename(os.path.dirname(path)).upper() for path in glob.glob(os.path.join(ROOT, "device/*/device.conf"))} - {"QEMU-X86_64"}


def cores():
    return {os.path.basename(path)[:-5] for path in glob.glob(os.path.join(ROOT, "packages/recipes/libretro/*/libretro-*.roux"))}


def images(workspace):
    found = {match for name in os.listdir(os.path.join(workspace, "manifest")) if (match := IMAGE.fullmatch(name))} \
        if os.path.isdir(os.path.join(workspace, "manifest")) else set()
    return sorted((match[2], match[1]) for match in found)


def trophies(rows, made):
    """Each is (id, name, how to earn it, done, goal, when it was earned)."""
    built = [row for row in rows if row["result"] == "built"]
    failed = [row for row in rows if row["result"] == "failed"]
    nth = lambda some, count: some[count - 1]["when"][:10] if len(some) >= count else ""
    out = [("first", "First taste", "Build a package", len(built), 1, nth(built, 1)),
           ("image", "Dinner is served", "Build a device image", len(made), 1, f"{made[0][0][:4]}-{made[0][0][4:6]}-{made[0][0][6:]}" if made else ""),
           ("burnt", "Everyone burns the first one", "Have a build fail", len(failed), 1, nth(failed, 1))]
    for count, name in ((100, "Line cook"), (1000, "Head chef"), (5000, "Michelin star"), (10000, "Three Michelin stars")):
        out.append((f"built{count}", name, f"Build {count:,} packages", len(built), count, nth(built, count)))

    streak = best = 0
    clean = ""
    losses, lost, stubborn = collections.Counter(), 0, ""
    everywhere, day, reached = platforms(), collections.defaultdict(set), ""
    busy, long_day = collections.Counter(), ""
    seen, pantry, wanted = set(), "", cores()
    arches, tour = set(), ""
    slow = night = None
    for row in rows:
        when, key = row["when"][:10], (row["name"], row["arch"], row["platform"])
        if row["result"] == "failed":
            streak = 0
            losses[key] += 1
            continue
        streak += 1
        best = max(best, streak)
        clean = clean or (when if streak == 250 else "")
        lost = max(lost, losses[key])
        stubborn = stubborn or (when if losses[key] >= 5 else "")
        losses[key] = 0
        if row["platform"] in everywhere:
            day[when].add(row["platform"])
            reached = reached or (when if day[when] == everywhere else "")
        busy[when] += int(row["seconds"])
        long_day = long_day or (when if busy[when] >= 86400 else "")
        if row["name"] in wanted:
            seen.add(row["name"])
            pantry = pantry or (when if seen == wanted else "")
        arches.add(row["arch"])
        tour = tour or (when if len(arches - {"host"}) >= 4 else "")
        slow = slow or (when if int(row["seconds"]) >= 3600 else None)
        night = night or (when if row["when"][11:13] in ("02", "03", "04") else None)
    supported, served, banquet = devices(), set(), ""
    for when, name in made:
        served |= {name.split("_")[1]} & supported
        banquet = banquet or (f"{when[:4]}-{when[4:6]}-{when[6:]}" if served == supported else "")
    out += [("banquet", "Banquet", "Build an image for every device", len(served), len(supported), banquet),
            ("clean", "Clean plates", "Build 250 packages in a row without a failure", best, 250, clean),
            ("stubborn", "Try, try again", "Fix a package that failed five times in a row", max([lost, *losses.values()], default=0) if not stubborn else 5, 5, stubborn),
            ("platforms", "Full menu", "Build for every platform in one day", max(map(len, day.values()), default=0), len(everywhere), reached),
            ("cores", "Full pantry", "Build every libretro core", len(seen), len(wanted), pantry),
            ("tour", "World cuisine", "Build for four architectures", len(arches - {"host"}), 4, tour),
            ("slow", "Slow cooker", "Build a package that takes an hour", int(bool(slow)), 1, slow or ""),
            ("busy", "All hands", "Fit 24 hours of building into one day", max(busy.values(), default=0) // 3600, 24, long_day),
            ("night", "Midnight snack", "Build something between 2 and 5 in the morning", int(bool(night)), 1, night or "")]
    return remember(out)


def saved():
    try:
        with open(SAVED, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def remember(found):
    """A trophy stays earned after the manifests or history behind it are gone."""
    known = saved() or {}
    return [(*one[:5], known.get(one[0]) or one[5]) for one in found]


def bar(done, goal, width=20):
    filled = min(width, width * done // max(1, goal))
    return f"{GOLD}{'█' * filled}{PLAIN}{DIM}{'░' * (width - filled)}{PLAIN}"


def show_trophies(rows, workspace):
    found = trophies(rows, images(workspace))
    earned = [one for one in found if one[5]]
    print(f"{BOLD}Trophies{PLAIN}  {len(earned)} of {len(found)}\n")
    for _, name, how, _, _, when in sorted(earned, key=lambda one: one[5]):
        print(f"  {GOLD}★{PLAIN} {BOLD}{name:<30}{PLAIN} {DIM}{when}{PLAIN}  {how}")
    waiting = [one for one in found if not one[5]]
    if waiting:
        print(f"\n{BOLD}Still to earn{PLAIN}\n")
    for _, name, how, done, goal, _ in sorted(waiting, key=lambda one: -one[3] / max(1, one[4])):
        print(f"  {DIM}☆{PLAIN} {name:<30} {how}\n    {bar(done, goal)} {min(done, goal):,} of {goal:,}")


def new_trophies(rows, workspace):
    """Name what was earned since last time. The first time only says how many there already are."""
    known = saved()
    found = [one for one in trophies(rows, images(workspace)) if one[5]]
    now = {one[0]: one[5] for one in found}
    if known is None or now.keys() - known.keys():
        with open(SAVED + ".new", "w", encoding="utf-8") as handle:
            json.dump(now, handle, indent=1)
        os.replace(SAVED + ".new", SAVED)
    if known is None:
        if len(now) > 1:
            print(f"Your past builds have earned {len(now)} trophies. Information > Trophies shows them.")
        return
    for one in found:
        if one[0] not in known:
            print(f"★ New trophy: {one[1]}. {one[2]}.")


def cache_use(folder):
    try:
        text = subprocess.run([os.environ.get("ROUX_CCACHE_BIN", "ccache"), "--print-stats"], capture_output=True, text=True, env=dict(os.environ, CCACHE_DIR=folder), check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return ""
    stats = {key: int(value) for key, _, value in (line.partition("\t") for line in text.splitlines()) if value.isdigit()}
    hits = stats.get("direct_cache_hit", 0) + stats.get("preprocessed_cache_hit", 0)
    total = hits + stats.get("cache_miss", 0)
    return f"{hits:,} of {total:,} files came from the compiler cache instead of being compiled again ({hits * 100 // total}%)" if total else ""


def year(rows, workspace, wanted):
    wanted = wanted or str(datetime.date.today().year)
    rows = [row for row in rows if row["when"].startswith(wanted + "-")]
    if not re.fullmatch(r"\d{4}", wanted) or not rows:
        sys.exit(f"No builds are recorded for {wanted}.")
    built = [row for row in rows if row["result"] == "built"]
    total = sum(int(row["seconds"]) for row in rows)
    made = [one for one in images(workspace) if one[0].startswith(wanted)]
    names, days, months = collections.Counter(row["name"] for row in built), collections.Counter(), collections.Counter()
    for row in built:
        days[row["when"][:10]] += 1
        months[row["when"][:7]] += 1
    slowest = max(built, key=lambda row: int(row["seconds"]), default=None)
    print(f"{BOLD}Your {wanted} in Roux{PLAIN}  {DIM}since {rows[0]['when'][:10]}{PLAIN}\n")
    facts = [("Packages built", f"{len(built):,}, of {plural(len(names), 'kind')}"), ("Failed on the way", f"{len(rows) - len(built):,}"),
             ("Time building", f"{spent(total)}, adding up packages built side by side"), ("Images kept on record", f"{len(made):,}")]
    if built:
        most, count = names.most_common(1)[0]
        core = next(((name, times) for name, times in names.most_common() if name.startswith("libretro-")), None)
        busiest, times = days.most_common(1)[0]
        facts += [("Built most often", f"{most}, {plural(count, 'time')}")]
        facts += [("Favourite core", f"{core[0].removeprefix('libretro-')}, {plural(core[1], 'time')}")] if core else []
        facts += [("Slowest build", f"{slowest['name']}, {spent(int(slowest['seconds']))}"), ("Busiest day", f"{busiest}, {plural(times, 'package')}")]
    for label, value in facts:
        print(f"  {label:<23} {BOLD}{value}{PLAIN}")
    chart = months if len(months) > 1 else days
    label = "month" if chart is months else "day"
    print(f"\n{BOLD}Packages built each {label}{PLAIN}\n")
    most = max(chart.values(), default=1)
    first, last = datetime.date.fromisoformat(min(days)), datetime.date.fromisoformat(max(days))
    keys = sorted(months) if chart is months else [str(first + datetime.timedelta(one)) for one in range((last - first).days + 1)]
    for key in keys:
        value = chart[key]
        width = 48 * value // most
        name = datetime.date.fromisoformat(key + "-01").strftime("%B") if chart is months else datetime.date.fromisoformat(key).strftime("%a %d %b")
        print(f"  {name:<10} {GOLD}{'█' * width}{'▏' if value and not width else ''}{PLAIN} {value:,}" if value else f"  {name:<10} {DIM}·{PLAIN}")
    cached = cache_use(os.environ.get("ROUX_CCACHE_DIR", ""))
    if cached:
        print(f"\n  Since the cache was made, {cached}.")


def main():
    command, out_root, workspace, *rest = sys.argv[1:]
    rows = [row for row in history_rows(out_root) if row["seconds"].isdigit()]
    if command == "new":
        new_trophies(rows, workspace)
    elif command == "trophies":
        show_trophies(rows, workspace)
    else:
        year(rows, workspace, rest[0] if rest else "")


if __name__ == "__main__":
    main()

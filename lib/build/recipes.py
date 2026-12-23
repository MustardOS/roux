from contextlib import contextmanager
import concurrent.futures
import fcntl
import glob
import hashlib
import http.client
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zlib

# Roux invokes this script with -I, which excludes its own directory from sys.path.
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import sources as downloads
from recipe import source_name

GROUPS = ["toolchain", "host", "kernel", "base", "application", "mustardos", "emulator", "libretro", "custom"]
AGENT = {"User-Agent": "roux-updates"}
PRERELEASE = re.compile(r"[a-z]", re.I)
NUMBER = re.compile(r"\d+(?:\.\d+)*")
COMMIT = re.compile(r"^[0-9a-f]{7,40}$")
PACKAGE_SITES = ("crates.io", "pypi.org", "rubygems.org", "hackage.haskell.org", "metacpan.org", "npmjs", "pub.dev")
FIELDS = ("RECIPE", "NAME", "VERSION", "SOURCE", "KIND", "EXTRA", "DEPENDS", "HOST_DEPENDS", "FILE")


def read_recipe(path):
    fields = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            key, sep, value = line.rstrip("\n").partition("=")
            if not sep or key not in FIELDS or key in fields:
                continue
            fields[key] = " ".join(shlex.split(value.replace('"$ROUX_ROOT"', "ROOT"))) if value else ""
    recipe = fields.get("RECIPE", "")
    match = re.search(r"/recipes/([^/]+)/", recipe)
    fields["GROUP"] = match.group(1) if match else "?"
    hints = upstream_fields(recipe.replace("ROOT", ROOT))
    fields["UPSTREAM"] = hints.get("upstream", [])
    fields["HOLD"] = " ".join(hints.get("hold", []))
    fields["CORE"] = bool(re.search(r"/recipes/libretro/[^/]+/libretro-[^/]+\.roux$", recipe))
    return fields


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def upstream_fields(path):
    fields = {}
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("["):
                    break
                key, sep, value = line.partition("=")
                if sep and key.strip() in ("upstream", "hold"):
                    fields.setdefault(key.strip(), value.split())
    except OSError:
        pass
    return fields


def recipes(cache):
    found = [read_recipe(path) for path in glob.glob(os.path.join(cache, "*.sh"))]
    unpacked = {word.split("@", 1)[0] for recipe in found for word in recipe.get("EXTRA", "").split()}
    for recipe in found:
        recipe["PINNED"] = recipe["NAME"] in unpacked
    order = {group: index for index, group in enumerate(GROUPS)}
    return sorted(found, key=lambda r: (order.get(r["GROUP"], len(GROUPS)), r["NAME"]))


def short(version):
    return version[:12] if COMMIT.match(version or "") and len(version) == 40 else (version or "-")


def load(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def note(result, version):
    if result and result.get("current") != version:
        return ""
    if result and result.get("status") == "held":
        return f"held ({short(result['latest'])} upstream)"
    if not result or result.get("status") not in ("update", "major"):
        return ""
    if result["status"] == "major":
        return f"{result['latest']} (new major)"
    if result.get("commits"):
        return f"newer commits ({short(result['latest'])})"
    return f"{result['latest']} available"


def table(rows, header, cap=36):
    widths = []
    for column in range(len(header)):
        longest = max((len(row[column]) for row in rows), default=0)
        widths.append(max(len(header[column]), min(cap, longest)))

    def line(cells):
        out, drift = "", 0
        for column, cell in enumerate(cells):
            room = max(0, widths[column] - drift)
            out += cell.ljust(room) + "  "
            drift = max(0, len(cell) - room)
        return out.rstrip()

    return "\n".join([line(header), line(["-" * width for width in widths])] + [line(row) for row in rows])


def list_recipes(cache, state_path):
    saved = load(state_path)
    state = saved.get("results", {})
    rows = [[r["GROUP"], r["NAME"], short(r.get("VERSION", "")), r.get("KIND", "target"), note(state.get(r["NAME"]), r.get("VERSION"))]
            for r in recipes(cache)]
    header = ["GROUP", "NAME", "VERSION", "KIND", "UPDATE" if any(row[4] for row in rows) else ""]
    print(table(rows, header))
    checked = saved.get("checked")
    if checked:
        print(f"\nUpdates last checked {checked}. Run ./roux updates to check again.")
    else:
        print("\nRun ./roux updates to check upstream for newer versions.")


@contextmanager
def open_request(request, timeout):
    host = os.environ.get("ROUX_HOST")
    curl = os.path.join(host, "bin", "curl") if host else None
    try:
        if not curl or not os.access(curl, os.X_OK) or subprocess.run([curl, "--version"], capture_output=True).returncode != 0:
            curl = None
    except OSError:
        curl = None
    if curl is None and hasattr(urllib.request, "HTTPSHandler"):
        with urllib.request.urlopen(request, timeout=timeout) as response:
            yield response
        return

    # The Roux curl has a pinned CA bundle. Bootstrap Python can also lack _ssl.
    args = [curl or "curl", "--disable", "--fail", "--silent", "--show-error", "--location",
            "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", str(timeout),
            "--speed-limit", "1", "--speed-time", str(timeout)]
    for name, value in request.header_items():
        args.extend(["--header", f"{name}: {value}"])
    if request.data is not None:
        args.extend(["--data-binary", "@-"])
    with subprocess.Popen([*args, "--", request.full_url], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            if request.data is not None:
                proc.stdin.write(request.data)
            proc.stdin.close()
            yield proc.stdout
            if proc.wait():
                raise OSError(f"curl failed with exit code {proc.returncode}")
        finally:
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()


def fetch(url, timeout=25):
    request = urllib.request.Request(url, headers=AGENT)
    with open_request(request, timeout=timeout) as response:
        return response.read()


def git_repo(source):
    parts = urllib.parse.urlsplit(source)
    path = [segment for segment in parts.path.split("/") if segment]
    if parts.netloc in ("github.com", "codeload.github.com") and len(path) >= 2:
        return f"https://github.com/{path[0]}/{path[1].removesuffix('.git')}"
    if parts.netloc.startswith("gitlab.") and "-" in path:
        return f"https://{parts.netloc}/" + "/".join(path[: path.index("-")])
    return None


REFS = {}
REFS_LOCK = threading.Lock()


def git_refs(repo):
    with REFS_LOCK:
        if repo in REFS:
            return REFS[repo]
    refs = {}
    data = fetch(f"{repo}.git/info/refs?service=git-upload-pack")
    position = 0
    while position + 4 <= len(data):
        size = int(data[position:position + 4], 16)
        if size == 0:
            position += 4
            continue
        line = data[position + 4:position + size].decode("utf-8", "replace").split("\0")[0].strip()
        position += size
        if line.startswith("#") or " " not in line:
            continue
        sha, ref = line.split(" ", 1)
        refs[ref] = sha
    with REFS_LOCK:
        REFS[repo] = refs
    return refs


def version_of(text):
    clean = text.replace("_", ".")
    match = NUMBER.search(clean)
    if not match:
        return None
    number = tuple(int(part) for part in match.group(0).split("."))
    tail = clean[match.end():]
    patch = re.match(r"p(\d+)$|([a-z])$", tail)
    if patch:
        return clean[: match.start()], number + (int(patch.group(1)) if patch.group(1) else ord(patch.group(2)) - 96,)
    if PRERELEASE.search(tail.lstrip("-.").split("-")[0] or ""):
        return None
    return clean[: match.start()], number


def newest_tag(refs, current, only=""):
    mine = version_of(current)
    if not mine:
        return None
    tags = {}
    for ref in refs:
        if ref.startswith("refs/tags/" + only):
            tag = ref[len("refs/tags/"):].removesuffix("^{}")
            parsed = version_of(tag)
            if parsed:
                tags[tag] = parsed
    prefixes = {prefix for prefix, number in tags.values() if number == mine[1]}
    candidates = [(number, tag) for tag, (prefix, number) in tags.items()
                  if (prefix in prefixes if prefixes else prefix.lower() in ("", "v", "release-", "version-"))
                  and len(number) >= min(2, len(mine[1]))]
    if not candidates:
        return None
    number, tag = max(candidates)
    return number, re.sub(r"^\D*", "", tag).replace("_", "."), tag


def anitya(name, source):
    query = urllib.parse.urlencode({"name": name})
    items = json.loads(fetch(f"https://release-monitoring.org/api/v2/projects/?{query}")).get("items", [])
    host = ".".join(urllib.parse.urlsplit(source).netloc.split(".")[-2:])
    ranked = []
    for item in items:
        if not item.get("stable_versions"):
            continue
        score = 0
        if item.get("name", "").lower() == name.lower():
            score += 2
        where = (item.get("homepage") or "") + (item.get("version_url") or "")
        if host and host in where:
            score += 1
        if any(site in where for site in PACKAGE_SITES) and not any(site in source for site in PACKAGE_SITES):
            score -= 3
        ranked.append((score, item))
    if not ranked:
        return None
    ranked.sort(key=lambda pair: -pair[0])
    return ranked[0][1]["stable_versions"][0]


def compare(mine, theirs):
    if theirs <= mine:
        return "current"
    return "major" if theirs[0] > mine[0] else "update"


def check(recipe):
    result = check_upstream(recipe)
    if recipe.get("HOLD") and result.get("status") in ("update", "major"):
        return {**result, "status": "held", "why": recipe["HOLD"]}
    return result


def check_upstream(recipe):
    name, version, source = recipe["NAME"], recipe.get("VERSION", ""), recipe.get("SOURCE", "")
    base = {"current": version}
    if recipe.get("KIND") in ("meta",) or not source or not version:
        return {**base, "status": "skipped", "why": "no upstream source"}
    if recipe.get("PINNED"):
        return {**base, "status": "skipped", "why": "pinned by the recipe that unpacks it"}
    upstream = recipe.get("UPSTREAM", [])
    # Crates a lock file pins are never bumped alone; a program shipped as a crate names its upstream.
    if "crates.io" in source and not upstream:
        return {**base, "status": "skipped", "why": "pinned by Cargo.lock"}
    if upstream == ["none"]:
        return {**base, "status": "skipped", "why": "upstream = none"}
    only = ""
    repo = git_repo(source)
    if upstream and upstream[0].startswith("https://"):
        repo = upstream[0].removesuffix(".git")
        only = upstream[1] if len(upstream) > 1 else ""
    try:
        if repo:
            refs = git_refs(repo)
            if COMMIT.match(version):
                branch = only[len("branch:"):] if only.startswith("branch:") else ""
                head = refs.get(f"refs/heads/{branch}" if branch else "HEAD")
                if not head:
                    return {**base, "status": "unknown", "why": f"no {branch or 'HEAD'} branch", "via": repo}
                if head.startswith(version) or version.startswith(head):
                    return {**base, "status": "current", "latest": head, "via": repo}
                other = [] if branch else [ref for ref, commit in refs.items() if ref.startswith("refs/heads/") and commit == version]
                if other:
                    return {**base, "status": "unknown", "via": repo,
                            "why": f"pinned on the {other[0][len('refs/heads/'):]} branch; add upstream = {repo} branch:NAME to follow one"}
                return {**base, "status": "update", "latest": head, "commits": True, "via": repo}
            found = newest_tag(refs, version, only)
            if found:
                return {**base, "status": compare(version_of(version)[1], found[0]), "latest": found[1], "tag": found[2], "via": repo}
            if upstream:
                return {**base, "status": "unknown", "why": "no matching release tag"}
        project = upstream[1] if upstream and upstream[0] == "release-monitoring" else re.sub(r"^host-", "", name)
        latest = anitya(project, source)
        if not latest:
            return {**base, "status": "unknown", "why": "no release found"}
        mine, theirs = version_of(version), version_of(latest)
        if not mine or not theirs:
            return {**base, "status": "unknown", "why": f"cannot compare with {latest}"}
        return {**base, "status": compare(mine[1], theirs[1]), "latest": latest, "via": "release-monitoring.org"}
    except Exception as error:
        return {**base, "status": "unknown", "why": f"{type(error).__name__}: {error}"[:120]}


def check_all(every, state_path, names):
    state = load(state_path)
    results = state.get("results", {})
    if names == ["--failed"]:
        names = [r["NAME"] for r in every if results.get(r["NAME"], {}).get("status") == "unknown"]
        if not names:
            print("No failed checks to retry.")
            return results
    chosen = [r for r in every if not names or r["NAME"] in names]
    missing = set(names) - {r["NAME"] for r in chosen}
    if missing:
        sys.exit(f"No recipe named {' '.join(sorted(missing))}")
    total, done = len(chosen), 0
    print(f"Checking {total} recipes against upstream", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        futures = {pool.submit(check, recipe): recipe for recipe in chosen}
        for future in concurrent.futures.as_completed(futures):
            recipe = futures[future]
            results[recipe["NAME"]] = {**future.result(), "checked": time.strftime("%Y-%m-%d %H:%M")}
            done += 1
            if done % 25 == 0 or done == total:
                print(f"Checked {done} of {total} ({done * 100 // total}%)", flush=True)
    print()
    stamp = time.strftime("%Y-%m-%d %H:%M")
    os.makedirs(os.path.dirname(state_path), exist_ok=True)
    with open(state_path + ".new", "w", encoding="utf-8") as handle:
        json.dump({"checked": stamp, "results": results}, handle, indent=1, sort_keys=True)
    os.replace(state_path + ".new", state_path)
    report(chosen, results)
    return results


def report(chosen, results):
    majors = [r for r in chosen if results[r["NAME"]]["status"] == "major"]
    updates = [r for r in chosen if results[r["NAME"]]["status"] == "update"]
    unknown = [r for r in chosen if results[r["NAME"]]["status"] == "unknown"]
    current = [r for r in chosen if results[r["NAME"]]["status"] == "current"]
    skipped = [r for r in chosen if results[r["NAME"]]["status"] == "skipped"]
    held = [r for r in chosen if results[r["NAME"]]["status"] == "held"]
    if updates:
        print("These recipes could be updated:\n")
        rows = [[r["GROUP"], r["NAME"], short(r["VERSION"]), short(results[r["NAME"]]["latest"]),
                 "new commits" if results[r["NAME"]].get("commits") else "release"] for r in updates]
        print(table(rows, ["GROUP", "NAME", "RECIPE", "UPSTREAM", "KIND"]))
        print("\nRun ./roux bump NAME to update a recipe, then rebuild it.")
    elif current and len(current) == len(chosen):
        print("All checked recipes are current.")
    if majors:
        print("\nNew major versions, which may break what depends on them:\n")
        rows = [[r["GROUP"], r["NAME"], short(r["VERSION"]), results[r["NAME"]]["latest"]] for r in majors]
        print(table(rows, ["GROUP", "NAME", "RECIPE", "UPSTREAM"]))
    if held:
        print("\nHeld at their pin by the recipe's hold line:\n")
        print(table([[r["GROUP"], r["NAME"], short(r["VERSION"]), short(results[r["NAME"]]["latest"]), results[r["NAME"]]["why"]]
                     for r in held], ["GROUP", "NAME", "RECIPE", "UPSTREAM", "WHY"], cap=60))
    if unknown:
        print("\nCould not check:\n")
        print(table([[r["GROUP"], r["NAME"], results[r["NAME"]].get("why", "")] for r in unknown], ["GROUP", "NAME", "WHY"]))
    print(f"\n{len(updates)} to update, {len(majors)} new major versions, {len(current)} current, "
          f"{len(held)} held, {len(unknown)} not checked, {len(skipped)} skipped")
    if unknown:
        print("Run ./roux updates --failed to retry the failed checks.")


def menu_rows(cache, state_path, group=""):
    state = load(state_path).get("results", {})
    for r in recipes(cache):
        if group and r["GROUP"] != group:
            continue
        update = note(state.get(r["NAME"]), r.get("VERSION"))
        print(f"{r['NAME']}\t{short(r.get('VERSION', '')):<15} {r['GROUP']:<9} {update}".rstrip())


def pending(cache, state_path):
    results = load(state_path).get("results", {})
    found = []
    for path in glob.glob(os.path.join(cache, "*.sh")):
        name = os.path.basename(path)[:-3]
        result = results.get(name, {})
        if result.get("status") in ("update", "major"):
            r = read_recipe(path)
            if result.get("current") == r.get("VERSION") and not r.get("HOLD"):
                found.append((r, result))
    found.sort(key=lambda item: (item[1]["status"] == "major", item[0]["NAME"]))
    return found


def pending_rows(cache, state_path):
    for r, result in pending(cache, state_path):
        print(f"{r['NAME']}\t{short(r.get('VERSION', '')):<15} {r['GROUP']:<9} {note(result, r.get('VERSION'))}")


def toast(cache, state_path):
    found = pending(cache, state_path)
    if not found:
        return
    majors = sum(1 for _, result in found if result["status"] == "major")
    updates = len(found) - majors
    parts = []
    if updates:
        parts.append(f"{updates} recipe{'s' if updates != 1 else ''} can be updated")
    if majors:
        parts.append(f"{majors} new major version{'s' if majors != 1 else ''}")
    print("Package updates")
    print(", ".join(parts))
    print(f"Checked {load(state_path).get('checked', 'once')}")


def roux_text(recipe):
    path = recipe["RECIPE"].replace("ROOT", ROOT)
    with open(path, encoding="utf-8") as handle:
        return path, handle.read()


def top_value(text, key):
    for line in text.split("\n"):
        if line.startswith("["):
            break
        name, sep, value = line.partition("=")
        if sep and name.strip() == key:
            return value.strip()
    return ""


def show(cache, state_path, name):
    catalogue = recipes(cache)
    recipe = next((r for r in catalogue if r["NAME"] == name), None)
    if recipe is None:
        sys.exit(f"No recipe named {name}")
    path, text = roux_text(recipe)
    result = load(state_path).get("results", {}).get(name)
    if result and result.get("current") != recipe.get("VERSION"):
        result = None
    lines = [
        f"Version   {recipe.get('VERSION') or '-'}",
        f"Group     {recipe['GROUP']}" + ("" if recipe.get("KIND", "target") == recipe["GROUP"] else f", {recipe.get('KIND', 'target')}"),
        f"Recipe    {os.path.relpath(path, ROOT)}",
    ]
    if recipe.get("SOURCE"):
        lines.append(f"Source    {recipe['SOURCE']}")
    needs = " ".join(word for word in (recipe.get("DEPENDS", "") + " " + recipe.get("HOST_DEPENDS", "")).split() if word != "toolchain")
    if needs:
        lines.append(f"Needs     {fit_words(needs, 12)}")
    if recipe.get("EXTRA"):
        lines.append(f"Unpacks   {len(recipe['EXTRA'].split())} pinned sources")
    users = sorted(other["NAME"] for other in catalogue
                   if name in (other.get("DEPENDS", "") + " " + other.get("HOST_DEPENDS", "")).split()
                   or name in [word.split("@", 1)[0] for word in other.get("EXTRA", "").split()])
    if users:
        lines.append(f"Needed by {fit_words(' '.join(users), 12)}")
    if recipe.get("PINNED"):
        lines.append("Pinned    by the recipe that unpacks it")
    if result:
        checked = result.get("checked")
        status = {"update": f"{short(result.get('latest', ''))} is available",
                  "major": f"{result.get('latest')} is a new major version",
                  "held": f"held at {short(recipe['VERSION'])}, {short(result.get('latest'))} upstream",
                  "current": "up to date", "skipped": f"not checked, {result.get('why', '')}",
                  "unknown": f"could not check, {result.get('why', '')}"}[result["status"]]
        if result.get("commits") and result["status"] == "update":
            status = f"newer commits upstream, {short(result['latest'])}"
        lines.append(f"Upstream  {status}" + (f" (checked {checked})" if checked else ""))
    else:
        lines.append("Upstream  not checked yet")
    hold = top_value(text, "hold")
    if hold:
        lines.append("")
        lines.append(f"Held      {hold}")
    print("\n".join(lines))
    if os.environ.get("ROUX_MENU_ACTIONS"):
        print(f"FILE {path}", file=sys.stderr)
        print(f"ACTIONS {' '.join(actions(recipe, result, text))}", file=sys.stderr)


def fit_words(text, limit):
    words = text.split()
    return " ".join(words[:limit]) + (f" and {len(words) - limit} more" if len(words) > limit else "")


def actions(recipe, result, text):
    out = ["check", "view"]
    if result and result["status"] in ("update", "major") and not recipe.get("HOLD") and top_value(text, "version") and not top_value(text, "repo"):
        out.append("update")
    if recipe.get("KIND") in ("target", "host", "toolchain") and not recipe.get("PINNED"):
        out.append("build")
    return out


def bump(cache, state_path, name, sources):
    packages = fresh({recipe["NAME"]: recipe for recipe in recipes(cache)})
    if name not in packages:
        sys.exit(f"No recipe named {name}")
    recipe = packages[name]
    state = load(state_path)
    result = state.get("results", {}).get(name)
    if recipe.get("HOLD"):
        sys.exit(f"{name} is held at its pin: {recipe['HOLD']}")
    if not result or result["status"] not in ("update", "major"):
        sys.exit(f"No update is known for {name}. Run ./roux updates {name} first")
    try:
        changed = update_together(recipe, result, packages, sources)
    except ValueError as error:
        sys.exit(str(error))
    record_update(state_path, state, name, result)
    print(f"Rebuild with ./roux build {' '.join(changed)}")


def tag_commit(url, tag):
    repo = git_repo(url)
    refs = git_refs(repo) if repo and tag else {}
    return refs.get(f"refs/tags/{tag}^{{}}") or refs.get(f"refs/tags/{tag}")


def prepare_update(recipe, old_expected, new, sources, tag=""):
    name = recipe["NAME"]
    path, text = roux_text(recipe)
    old = top_value(text, "version")
    if old != old_expected:
        raise ValueError(f"{name} changed since the update check")
    url = top_value(text, "url")
    if not old or not url:
        raise ValueError(f"{name} has no version and url to change")
    old_commit = top_value(text, "commit")
    new_commit = ""
    if old_commit:
        new_commit = tag_commit(source_name(url, old, old_commit), tag) or ""
        if not new_commit:
            raise ValueError(f"{name}: cannot find the commit of release tag {tag or new}; run ./roux updates {name} again")
        url = url.replace("{commit}", "{__commit__}")
    if source_name(url, new) == source_name(url, old) and not new_commit:
        raise ValueError(f"{name}'s source URL is identical for both versions; review the recipe")
    file_template = top_value(text, "file") or url.rsplit("/", 1)[1]
    old_file = source_name(file_template, old)
    if re.fullmatch("[0-9a-f]{40}", old):
        file_template = file_template.replace(old[:12], new[:12])
    manifest = data = None
    if recipe["CORE"]:
        manifest = os.path.join(ROOT, "packages/files", "libretro", name.removeprefix("libretro-"), "manifest.json")
        with open(manifest, encoding="utf-8") as handle:
            data = json.load(handle)
        if data.get("commit") != old:
            raise ValueError(f"{name}'s manifest differs from its recipe pin")
    new_file = source_name(file_template, new)
    if old_file == new_file:
        raise ValueError(f"{name}: both versions use the cache file {old_file}; give each version its own filename")
    target = os.path.join(sources, new_file)
    link = source_name(url, new).replace("{__commit__}", new_commit) if new_commit else source_name(url, new)
    sha = download(link, target, name, old, new)
    if sha == top_value(text, "sha256"):
        raise ValueError(f"{name}: {new} has the same source checksum as {old}; verify the upstream release")
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if line.startswith("["):
            break
        key = line.partition("=")[0].strip()
        if key == "version":
            lines[index] = f"version = {new}"
        elif key == "commit" and new_commit:
            lines[index] = f"commit = {new_commit}"
        elif key == "file":
            lines[index] = f"file = {file_template}"
        elif key == "sha256":
            lines[index] = f"sha256 = {sha}"
    return {"name": name, "path": path, "text": "\n".join(lines), "manifest": manifest, "data": data,
            "new": new, "sha": sha}


def download(link, target, name, old, new):
    # Pin the bytes served by the recipe URL even when a cache file already exists.
    print(f"Updating {name} from {short(old)} to {short(new)}", flush=True)
    print(f"Downloading {link}", flush=True)
    try:
        return save(link, target)
    except ValueError as error:
        raise ValueError(f"{error}. The recipe is unchanged; its url may need changing by hand") from error


def save(link, target):
    digest = hashlib.sha256()
    try:
        return fetch_archive(link, target, digest)
    except Exception as error:
        part = f"{target}.git"
        try:
            if downloads.git_archive(link, part):
                os.replace(part, target)
                return downloads.file_sha256(target)
        finally:
            if os.path.exists(part):
                os.remove(part)
        raise ValueError(f"Could not download {link}: {error}") from error


def fetch_archive(link, target, digest):
    request = urllib.request.Request(link, headers=AGENT)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(target), prefix=".download.") as work:
        part = os.path.join(work, "archive")
        with open_request(request, timeout=60) as response, open(part, "wb") as out:
            total = int(getattr(response, "headers", {}).get("Content-Length") or 0)
            got, shown = 0, -1
            while True:
                block = response.read(1 << 20)
                if not block:
                    break
                out.write(block)
                digest.update(block)
                got += len(block)
                if total >= 4 << 20 and got * 100 // total != shown:
                    shown = got * 100 // total
                    if shown % 5 == 0:
                        print(f"Downloaded {got >> 20} of {total >> 20} MiB ({shown}%)", flush=True)
            if not got or (total and got != total):
                raise ValueError(f"incomplete archive ({got} bytes)")
        os.replace(part, target)
    return digest.hexdigest()


def write_update(prepared):
    with open(prepared["path"] + ".new", "w", encoding="utf-8") as handle:
        handle.write(prepared["text"])
    os.replace(prepared["path"] + ".new", prepared["path"])
    print(f"{prepared['name']}: version = {short(prepared['new'])}, sha256 = {prepared['sha']}")
    if prepared["manifest"]:
        prepared["data"]["commit"] = prepared["new"]
        with open(prepared["manifest"] + ".new", "w", encoding="utf-8") as handle:
            json.dump(prepared["data"], handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(prepared["manifest"] + ".new", prepared["manifest"])
        print(f"Updated the commit in {os.path.relpath(prepared['manifest'], ROOT)}")


def submodule_changes(recipe, commit, packages):
    extras = [entry.split("@", 1) for entry in recipe.get("EXTRA", "").split()]
    changes = []
    unpinned = []

    def walk(source, old_commit, new_commit, prefix):
        repo = git_repo(source)
        if not repo or not repo.startswith("https://github.com/"):
            raise ValueError(f"cannot verify the submodule pins of {source}")
        project = urllib.parse.urlsplit(repo).path
        pins, previous = upstream_gitlinks(project, new_commit), None
        if prefix == "":
            previous = upstream_gitlinks(project, old_commit)
            listed = {path for _, path in extras}
            for path in sorted(set(pins) - set(previous) - listed):
                print(f"Note: upstream {recipe['NAME']} added the submodule {path} at {short(pins[path])}; "
                      f"add a source recipe to extra if the build needs it", flush=True)
        for name, path in extras:
            if not path.startswith(prefix):
                continue
            inner = path[len(prefix):]
            if any(path.startswith(other + "/") and other.startswith(prefix) and len(other) > len(prefix.rstrip("/"))
                   for _, other in extras if other != path):
                continue
            if inner not in pins:
                if previous is None:
                    previous = upstream_gitlinks(project, old_commit)
                if inner in previous:
                    raise ValueError(f"upstream no longer uses the submodule at {path}; review {name}")
                if prefix == "":
                    unpinned.append(name)
                continue
            if name not in packages:
                raise ValueError(f"no recipe named {name} for the submodule at {path}")
            current = packages[name]["VERSION"]
            if current != pins[inner]:
                if packages[name].get("HOLD"):
                    raise ValueError(f"upstream moves {name}, which is held: {packages[name]['HOLD']}")
                changes.append((packages[name], pins[inner]))
                walk(packages[name]["SOURCE"], current, pins[inner], path + "/")

    walk(recipe["SOURCE"], recipe["VERSION"], commit, "")
    if unpinned and commit != recipe["VERSION"]:
        print(f"Warning: {recipe['NAME']} moves to {short(commit)}, but {len(unpinned)} extra source(s) are not "
              f"submodules and stay pinned, so check they still match: {' '.join(unpinned)}", flush=True)
    return changes


def followers(recipe, packages):
    url = top_value(roux_text(recipe)[1], "url")
    found = []
    for other in packages.values():
        if other["NAME"] == recipe["NAME"] or other["CORE"] or other.get("KIND") == "source":
            continue
        if top_value(roux_text(other)[1], "url") == url:
            found.append(other)
    return found


def fresh(packages):
    for recipe in packages.values():
        try:
            version = top_value(roux_text(recipe)[1], "version")
        except OSError:
            continue
        if version:
            recipe["VERSION"] = version
    return packages


def sync(packages, names, sources):
    cores = [r for r in packages.values() if r["CORE"] and r.get("EXTRA") and (not names or r["NAME"] in names)]
    missing = set(names) - {r["NAME"] for r in cores}
    if missing:
        sys.exit(f"Not a core with submodules: {' '.join(sorted(missing))}")
    changed, failed = [], []
    for recipe in cores:
        try:
            plan = submodule_changes(recipe, recipe["VERSION"], packages)
            prepared = [prepare_update(sub, sub["VERSION"], pin, sources) for sub, pin in plan]
        except ValueError as error:
            print(f"{recipe['NAME']}: {error}", flush=True)
            failed.append(recipe["NAME"])
            continue
        for item in prepared:
            write_update(item)
        if prepared:
            print(f"{recipe['NAME']}: {len(prepared)} submodule recipe(s) now match {short(recipe['VERSION'])}", flush=True)
            changed.append(recipe["NAME"])
    print(f"{len(cores)} cores checked, {len(changed)} synced" + (f", {len(failed)} could not be checked" if failed else ""))
    return changed


def update_together(recipe, result, packages, sources):
    new = result["latest"]
    plan = [(sub, sub["VERSION"], pin, "") for sub, pin in (submodule_changes(recipe, new, packages) if recipe["CORE"] and recipe.get("EXTRA") else [])]
    plan.append((recipe, result["current"], new, result.get("tag", "")))
    for other in followers(recipe, packages) if recipe["CORE"] else []:
        if other.get("HOLD"):
            print(f"Leaving {other['NAME']} at {short(other['VERSION'])}, which is held: {other['HOLD']}", flush=True)
        elif other["VERSION"] != new:
            planned = {item["NAME"] for item, _, _, _ in plan}
            if other.get("EXTRA"):
                for sub, pin in submodule_changes({**other, "VERSION": other["VERSION"]}, new, packages):
                    if sub["NAME"] not in planned:
                        plan.insert(0, (sub, sub["VERSION"], pin, ""))
                        planned.add(sub["NAME"])
            plan.append((other, other["VERSION"], new, ""))
    prepared = [prepare_update(item, old, pin, sources, tag) for item, old, pin, tag in plan]
    for item in prepared:
        write_update(item)
    return [item["name"] for item in prepared]


def record_update(state_path, state, name, result):
    new = result["latest"]
    state["results"][name] = {**result, "current": new, "latest": new, "status": "current"}
    with open(state_path + ".new", "w", encoding="utf-8") as handle:
        json.dump(state, handle, indent=1, sort_keys=True)
    os.replace(state_path + ".new", state_path)


GITLINKS = os.path.join(os.environ.get("ROUX_OUT_ROOT") or os.path.join(ROOT, "workspace/output"), "gitlinks.json")


def pkt(line):
    data = line.encode() if isinstance(line, str) else line
    return f"{len(data) + 4:04x}".encode() + data


def pack_objects(pack):
    if pack[:4] != b"PACK":
        raise ValueError("not a packfile")
    count = int.from_bytes(pack[8:12], "big")
    position, by_offset, objects = 12, {}, {}
    names = {1: b"commit", 2: b"tree", 3: b"blob", 4: b"tag"}
    for _ in range(count):
        start = position
        byte = pack[position]
        kind, size, shift = (byte >> 4) & 7, byte & 15, 4
        position += 1
        while byte & 0x80:
            byte = pack[position]
            size |= (byte & 0x7F) << shift
            shift += 7
            position += 1
        base = None
        if kind == 6:
            byte = pack[position]
            offset = byte & 0x7F
            position += 1
            while byte & 0x80:
                byte = pack[position]
                offset = ((offset + 1) << 7) | (byte & 0x7F)
                position += 1
            base = by_offset[start - offset]
        elif kind == 7:
            base = objects[pack[position:position + 20].hex()]
            position += 20
        inflate = zlib.decompressobj()
        data = inflate.decompress(pack[position:])
        position = len(pack) - len(inflate.unused_data)
        if base is not None:
            kind_name, source = base
            data = apply_delta(source, data)
        else:
            kind_name = names.get(kind, b"")
        sha = hashlib.sha1(kind_name + b" " + str(len(data)).encode() + b"\0" + data).hexdigest()
        objects[sha] = by_offset[start] = (kind_name, data)
    return objects


def apply_delta(source, delta):
    def varint(position):
        value, shift = 0, 0
        while True:
            byte = delta[position]
            position += 1
            value |= (byte & 0x7F) << shift
            shift += 7
            if not byte & 0x80:
                return value, position
    _, position = varint(0)
    _, position = varint(position)
    out = bytearray()
    while position < len(delta):
        op = delta[position]
        position += 1
        if op & 0x80:
            offset = size = 0
            for bit in range(4):
                if op & (1 << bit):
                    offset |= delta[position] << (8 * bit)
                    position += 1
            for bit in range(3):
                if op & (0x10 << bit):
                    size |= delta[position] << (8 * bit)
                    position += 1
            out += source[offset:offset + (size or 0x10000)]
        else:
            out += delta[position:position + op]
            position += op
    return bytes(out)


def smart_gitlinks(project, commit):
    body = pkt("command=fetch\n") + b"0001" + b"".join(pkt(line) for line in (
        "ofs-delta\n", "no-progress\n", "deepen 1\n", "filter blob:none\n", f"want {commit}\n", "done\n")) + b"0000"
    request = urllib.request.Request(f"https://github.com{project}.git/git-upload-pack", data=body, headers={
        **AGENT, "Git-Protocol": "version=2", "Content-Type": "application/x-git-upload-pack-request",
        "Accept": "application/x-git-upload-pack-result"})
    with open_request(request, timeout=120) as response:
        data = response.read()
    position, pack, in_pack = 0, bytearray(), False
    while position + 4 <= len(data):
        size = int(data[position:position + 4], 16)
        if size < 4:
            position += 4
            continue
        payload = data[position + 4:position + size]
        position += size
        if in_pack:
            if payload[:1] == b"\x01":
                pack += payload[1:]
            elif payload[:1] == b"\x03":
                raise ValueError(payload[1:].decode("utf-8", "replace").strip())
        elif payload.rstrip(b"\n") == b"packfile":
            in_pack = True
    objects = pack_objects(bytes(pack))
    kind, data = objects[commit]
    root = data.split(b"\n", 1)[0].split()[1].decode()
    links = {}

    def walk(tree, prefix):
        _, data = objects[tree]
        position = 0
        while position < len(data):
            space = data.index(b" ", position)
            zero = data.index(b"\0", space)
            mode, name = data[position:space], data[space + 1:zero].decode("utf-8", "replace")
            sha = data[zero + 1:zero + 21].hex()
            position = zero + 21
            if mode == b"160000":
                links[prefix + name] = sha
            elif mode == b"40000":
                walk(sha, prefix + name + "/")

    walk(root, "")
    return links


def upstream_gitlinks(project, commit):
    key = f"{project}@{commit}"
    try:
        with open(GITLINKS, encoding="utf-8") as handle:
            cache = json.load(handle)
    except (OSError, ValueError):
        cache = {}
    if key in cache:
        return cache[key]
    try:
        links = smart_gitlinks(project, commit)
    except Exception as smart_error:
        try:
            tree = json.loads(fetch(f"https://api.github.com/repos{project}/git/trees/{commit}?recursive=1"))
            if tree["truncated"]:
                raise ValueError("upstream returned a partial Git tree")
            links = {item["path"]: item["sha"] for item in tree["tree"] if item["mode"] == "160000"}
        except (OSError, http.client.HTTPException, ValueError, KeyError) as error:
            raise ValueError(f"could not verify submodule pins: {smart_error}; {error}") from error
    with REFS_LOCK:
        try:
            with open(GITLINKS, encoding="utf-8") as handle:
                cache = json.load(handle)
        except (OSError, ValueError):
            cache = {}
        cache[key] = links
        os.makedirs(os.path.dirname(GITLINKS), exist_ok=True)
        with open(GITLINKS + ".new", "w", encoding="utf-8") as handle:
            json.dump(cache, handle, indent=1, sort_keys=True)
        os.replace(GITLINKS + ".new", GITLINKS)
    return links

def refresh_cores(cache, state_path, sources):
    packages = fresh({recipe["NAME"]: recipe for recipe in recipes(cache)})
    sync(packages, [], sources)
    packages = fresh(packages)
    cores = [recipe for recipe in packages.values() if recipe["CORE"]]
    results = check_all(cores, state_path, [])
    state = load(state_path)
    for recipe in cores:
        name = recipe["NAME"]
        result = results[name]
        if result["status"] != "update":
            continue
        try:
            update_together(recipe, result, packages, sources)
        except ValueError as error:
            print(f"Keeping {name} at {short(recipe['VERSION'])}: {error}", flush=True)
            continue
        record_update(state_path, state, name, result)


def main():
    if len(sys.argv) < 4 or sys.argv[1] not in ("list", "check", "report", "rows", "pending", "toast", "show", "bump", "sync", "refresh-cores"):
        sys.exit("Usage: recipes.py list|check|report|rows|pending|toast|show|bump|sync|refresh-cores CACHE STATE [RECIPE]... [SOURCES]")
    command, cache, state_path, names = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
    if command in ("check", "bump", "sync", "refresh-cores"):
        with open(state_path + ".lock", "a", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if command == "check":
                check_all(recipes(cache), state_path, names)
            elif command == "bump":
                bump(cache, state_path, names[0], names[1])
            elif command == "sync":
                sync(fresh({recipe["NAME"]: recipe for recipe in recipes(cache)}), names[:-1], names[-1])
            else:
                refresh_cores(cache, state_path, names[0])
        return
    if command == "rows":
        menu_rows(cache, state_path, names[0] if names else "")
    elif command == "pending":
        pending_rows(cache, state_path)
    elif command == "toast":
        toast(cache, state_path)
    elif command == "show":
        show(cache, state_path, names[0])
    elif command == "list":
        list_recipes(cache, state_path)
    else:
        results = load(state_path).get("results", {})
        chosen = [r for r in recipes(cache) if r["NAME"] in results and (not names or r["NAME"] in names)]
        if not chosen:
            sys.exit("No update check yet. Run ./roux updates")
        report(chosen, results)


if __name__ == "__main__":
    main()

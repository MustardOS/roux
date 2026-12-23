"""Copies the licence files of every package in a rootfs out of its source archives, into /usr/share/licenses."""
import concurrent.futures
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tarfile
import zipfile

FORMAT = 2
LARGEST = 400 * 1024
NAMED = re.compile(r"^(un)?(licen[cs]e|copying|copyright|notice|ofl|gpl)s?([-_. ].*)?$|.*[-_.](licen[cs]e|copying|ofl)(\.txt|\.md)?$", re.I)
FOLDER = re.compile(r"(^|/)licen[cs]es/[^/]+$", re.I)
OTHER = re.compile(r"\.(c|cc|cpp|cxx|h|hh|hpp|inl|m|mm|s|asm|py|pyc|js|ts|tsx|jsx|css|scss|java|kt|go|rs|lua|rb|pl|pm|sh|bat|ps1|cmake|in|am|ac|m4"
                   r"|json|xml|yml|yaml|toml|ini|cfg|po|pot|svg|png|jpg|jpeg|gif|bmp|ico|webp|ttf|otf|pdf|rtf|odt|doc|docx|html|htm|tex|texi"
                   r"|patch|diff|sum|template|tmpl|erb|plist|strings|nsi|rc|vcxproj|sln|gz|xz|zip|so|a|o|d|t|exp|spdx)$", re.I)
SKIP = re.compile(r"(^|/)(tests?|testsuite|testdata|fuzz(ing)?|corpus|node_modules|benchmarks?)/", re.I)


def wanted(path):
    name = path.rsplit("/", 1)[-1]
    return not SKIP.search(path) and not OTHER.search(name) and bool(NAMED.match(name) or FOLDER.search(path))


def inside(path):
    """A path without the archive's own top folder."""
    path = os.path.normpath(path)
    return path.split("/", 1)[1] if "/" in path else path


def members(archive, named):
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as handle:
            for info in handle.infolist():
                if not info.is_dir() and info.file_size <= LARGEST and (wanted(info.filename) or inside(info.filename) in named):
                    yield info.filename, handle.read(info)
        return
    unpack = subprocess.Popen(["lzip", "-dc", archive], stdout=subprocess.PIPE) if archive.endswith(".lz") else None
    try:
        with tarfile.open(archive, "r|*") if not unpack else tarfile.open(fileobj=unpack.stdout, mode="r|") as handle:
            for info in handle:
                if info.isfile() and info.size <= LARGEST and (wanted(info.name) or inside(info.name) in named):
                    yield info.name, handle.extractfile(info).read()
    finally:
        if unpack:
            unpack.stdout.close()
            unpack.wait()


def collect(archive, saved, named):
    """The licence files in one archive, as {path: text}, kept so each archive is only read once."""
    if os.path.exists(saved):
        with open(saved, encoding="utf-8") as handle:
            return json.load(handle)
    found = {}
    try:
        for path, data in members(archive, named):
            path = os.path.normpath(path).lstrip("./")
            if b"\0" not in data and data.strip():
                found[path] = data.decode("latin-1")
    except (tarfile.ReadError, zipfile.BadZipFile, EOFError):
        pass
    except FileNotFoundError as error:
        print(f"licences: could not read {os.path.basename(archive)} without {error.filename}", file=sys.stderr)
        return found
    tops = {path.split("/", 1)[0] for path in found if "/" in path}
    if len(tops) == 1 and all("/" in path for path in found):
        found = {path.split("/", 1)[1]: text for path, text in found.items()}
    os.makedirs(os.path.dirname(saved), exist_ok=True)
    with open(f"{saved}.{os.getpid()}", "w", encoding="utf-8") as handle:
        json.dump(found, handle)
    os.replace(f"{saved}.{os.getpid()}", saved)
    return found


def recipe(cache, name):
    fields = {}
    with open(os.path.join(cache, name + ".sh"), encoding="utf-8") as handle:
        for line in handle:
            match = re.match(r"([A-Z][A-Z0-9_]*)=(.*)", line)
            if match:
                try:
                    value = shlex.split(match[2])
                except ValueError:
                    continue
                fields[match[1]] = value[0] if value else ""
    return fields


def notes(path):
    """packages/licences.list says where to look for packages that have no licence file of their own."""
    found = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.split("#", 1)[0].strip()
                if line:
                    name, _, value = (part.strip() for part in line.partition("|"))
                    found[name] = value.split()
    return found


def main():
    root, store, sources, cache, repositories, listing, *packages = sys.argv[1:]
    where = notes(listing)
    wants, archives, recipes = {}, {}, {}

    def add(owner, name, place, seen):
        if name in seen or not os.path.exists(os.path.join(cache, name + ".sh")):
            return
        seen.add(name)
        fields = recipes.setdefault(name, recipe(cache, name))
        if fields.get("REPO"):
            wants[owner].append((place, None, os.path.join(repositories, fields["REPO"], "LICENSE")))
        elif fields.get("FILE"):
            key = f"{FORMAT}-{fields.get('SHA256') or hashlib.sha256(fields['FILE'].encode()).hexdigest()}"
            archives[key] = os.path.join(sources, fields["FILE"])
            wants[owner].append((place, key, None))
        for extra in fields.get("EXTRA", "").split():
            extra, _, path = extra.partition("@")
            add(owner, extra, os.path.join(place, path or extra), seen)

    named = {}
    for name in packages:
        wants[name] = []
        add(name, name, "", set())
        for item in where.get(name, []):
            if item == "roux":
                wants[name].append(("", None, os.path.join(os.path.dirname(os.path.dirname(listing)), "LICENSE")))
                continue
            owner, path = name, item
            if item.startswith("recipe:"):
                owner, _, path = item[7:].partition("/")
            fields = recipes.setdefault(owner, recipe(cache, owner))
            key = f"{FORMAT}-{fields['SHA256']}"
            archives[key] = os.path.join(sources, fields["FILE"])
            named.setdefault(key, set()).add(path)
            wants[name].append((f"={path}", key, None))

    texts = {}
    with concurrent.futures.ProcessPoolExecutor(max_workers=max(1, min(6, int(os.environ.get("ROUX_JOBS", "4"))))) as pool:
        jobs = {}
        for key, path in archives.items():
            extra = sorted(named.get(key, ()))
            suffix = "-" + hashlib.sha256(" ".join(extra).encode()).hexdigest()[:12] if extra else ""
            saved = os.path.join(store, f"{key}{suffix}.json")
            if os.path.exists(saved) or os.path.exists(path):
                jobs[key] = pool.submit(collect, path, saved, extra)
        for key, job in jobs.items():
            texts[key] = job.result()

    base = os.path.join(root, "usr/share/licenses")
    first, missing, bundled, count = {}, [], [], 0
    for name in sorted(wants):
        folder, used, own = os.path.join(base, name), set(), False
        for place, key, plain in wants[name]:
            if plain:
                found = {}
                if os.path.exists(plain):
                    with open(plain, encoding="latin-1") as handle:
                        found["LICENSE"] = handle.read()
            elif place.startswith("="):
                found = {path: text for path, text in texts.get(key, {}).items() if path == place[1:]}
                if not found:
                    sys.exit(f"licences: packages/licences.list names {place[1:]} for {name}, which is not in {archives[key]}")
                place = ""
            else:
                found = {path: text for path, text in texts.get(key, {}).items() if path not in named.get(key, ()) or wanted(path)}
            own = own or any(not place and (plain or "/" not in path or path in named.get(key, ()) or re.match(r"(docs?|src|licen[cs]es)/[^/]+$|.*/licen[cs]es/", path, re.I)) for path in found)
            for path, text in sorted(found.items(), key=lambda item: (item[0].count("/"), item[0])):
                digest = hashlib.sha256(" ".join(text.split()).encode()).hexdigest()
                if digest in used:
                    continue
                used.add(digest)
                target = os.path.join(folder, place, path)
                if os.path.lexists(target):
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                if digest in first:
                    os.symlink(os.path.relpath(first[digest], os.path.dirname(target)), target)
                else:
                    with open(target, "w", encoding="latin-1", newline="") as handle:
                        handle.write(text)
                    os.chmod(target, 0o644)
                    first[digest] = target
                count += 1
        if not used and not os.path.isdir(folder):
            missing.append(name)
        elif not own:
            bundled.append(name)
    os.makedirs(base, exist_ok=True)
    with open(os.path.join(base, "sources.tsv"), "w", encoding="utf-8") as handle:
        for name in sorted(wants):
            fields = recipes.get(name, {})
            if fields.get("SOURCE"):
                handle.write(f"{name}\t{fields.get('VERSION', '')}\t{fields['SOURCE']}\n")
    print(f"licences: {count} files for {len(wants) - len(missing)} of {len(wants)} packages")
    if missing:
        print(f"licences: no licence file found for {' '.join(missing)}", file=sys.stderr)
    if bundled:
        print(f"licences: only found the licences of libraries inside {' '.join(bundled)}", file=sys.stderr)


if __name__ == "__main__":
    main()

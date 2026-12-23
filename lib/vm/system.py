import concurrent.futures
import hashlib
import io
import lzma
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request

LIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "packages.list")
ENTER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "enter.py")
MIRROR = "https://deb.debian.org/debian/"
SNAPSHOT = "https://snapshot.debian.org/archive/debian/"
AGENT = {"User-Agent": "Roux"}
MERGED = ("bin", "sbin", "lib", "lib32", "lib64")
SKIPPED = re.compile(r"usr/(share/(doc|man|info|locale|lintian|bug)|libx32)/|(boot|dev|proc|sys|run|media|mnt|srv|home|root)(/|$)")
LINKS = {"usr/lib/ld-linux.so.2": "../lib32/ld-linux.so.2",
         "usr/bin/awk": "gawk", "usr/bin/nawk": "gawk", "usr/bin/which": "which.debianutils", "usr/bin/cc": "gcc", "usr/bin/c++": "g++",
         "usr/bin/lzma": "xz", "usr/bin/unlzma": "xz", "usr/bin/lzcat": "xz", "usr/lib/ssl/cert.pem": "/etc/ssl/certs/ca-certificates.crt"}
WORKERS = 6
TRIAL = """cd /tmp
echo 'int main(void) { return 0; }' >one.c
echo 'int main() { return 0; }' >two.cc
cc one.c -o one && ./one
c++ two.cc -o two && ./two
cc -m32 one.c -o three && ./three
python3 -c 'import ssl, venv'
for name in awk git make patch curl xz fuse2fs unshare; do command -v $name >/dev/null; done"""


def fail(text):
    sys.exit(f"\033[1;31mError:\033[0m {text}")


def say(text):
    print(f"\033[1;34m>>>\033[0m {text}", flush=True)


def load(path=LIST):
    found, section = {"release": {}, "wanted": [], "without": [], "package": []}, None
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            words = line.split("#", 1)[0].split()
            if not words:
                continue
            if words[0].startswith("["):
                section = words[0].strip("[]")
            elif section == "release":
                found[section][words[0]] = words[1]
            elif section in ("wanted", "without"):
                found[section] += words
            else:
                found[section].append(dict(zip(("name", "version", "size", "sum", "path"), words)))
    return found


def title(release):
    if release["version"][0].isdigit():
        return f"Debian {release['version']} ({release['suite']})"
    return f"Debian {release['suite']} ({release['version']})"


def key():
    total = hashlib.sha256(f"{os.getuid()} {os.getgid()}\n".encode())
    for path in (LIST, os.path.abspath(__file__)):
        with open(path, "rb") as handle:
            total.update(handle.read())
    return total.hexdigest()


def ready(home):
    try:
        with open(os.path.join(home, "key"), encoding="utf-8") as handle:
            return handle.read().strip() == key()
    except OSError:
        return False


def get(url, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=timeout) as answer:
        return answer.read()


def fetch(package, folder, bases):
    path = os.path.join(folder, os.path.basename(package["path"]))
    try:
        with open(path, "rb") as handle:
            if hashlib.sha256(handle.read()).hexdigest() == package["sum"]:
                return path
    except OSError:
        pass
    problem = "no address to fetch it from"
    for attempt in range(3):
        for base, flat in bases:
            url = base + (os.path.basename(path) if flat else package["path"])
            try:
                data = get(url)
            except (OSError, ValueError) as error:
                problem = f"{url}: {error}"
                continue
            if hashlib.sha256(data).hexdigest() != package["sum"]:
                problem = f"{url} does not match its checksum"
                continue
            with open(path + ".new", "wb") as handle:
                handle.write(data)
            os.replace(path + ".new", path)
            return path
        time.sleep(1 + 2 * attempt)
    raise RuntimeError(problem)


def contents(path):
    with open(path, "rb") as handle:
        blob = handle.read()
    at = 8
    while at < len(blob):
        name, size = blob[at:at + 16].decode("ascii").strip(" /"), int(blob[at + 48:at + 58])
        at += 60
        if name.startswith("data.tar"):
            return tarfile.open(fileobj=io.BytesIO(blob[at:at + size]))
        at += size + size % 2
    raise RuntimeError(f"{os.path.basename(path)} is not a Debian package")


def unpack(path, root):
    extra = {"filter": "fully_trusted"} if hasattr(tarfile, "fully_trusted_filter") else {}
    with contents(path) as archive:
        for member in archive:
            member.name = re.sub(r"^\./?", "", member.name)
            if member.name.split("/")[0] in MERGED:
                member.name = "usr/" + member.name
            if not member.name or ".." in member.name.split("/") or member.isdev() or SKIPPED.match(member.name):
                continue
            target = os.path.join(root, member.name)
            if member.isdir():
                os.makedirs(target, exist_ok=True)
                continue
            if member.islnk():
                member.linkname = re.sub(r"^\./", "", member.linkname)
            member.mode = member.mode & 0o777 | 0o200
            member.uid, member.gid = os.getuid(), os.getgid()
            archive.extract(member, root, numeric_owner=True, **extra)


def finish(root):
    for name, target in LINKS.items():
        path = os.path.join(root, name)
        if not os.path.lexists(path):
            os.symlink(target, path)
    for name in ("dev", "proc", "sys", "tmp", "var/tmp", "run", "etc/ssl/certs"):
        os.makedirs(os.path.join(root, name), exist_ok=True)
    folder = os.path.join(root, "usr/share/ca-certificates/mozilla")
    with open(os.path.join(root, "etc/ssl/certs/ca-certificates.crt"), "w", encoding="utf-8") as bundle:
        for name in sorted(os.listdir(folder)):
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                bundle.write(handle.read().rstrip("\n") + "\n")
    user, group = os.getuid(), os.getgid()
    for name, own in (("passwd", f"roux:x:{user}:{group}:Roux:/:/bin/bash\n"), ("group", f"roux:x:{group}:\n")):
        with open(os.path.join(root, "usr/share/base-passwd", name + ".master"), encoding="utf-8") as handle:
            lines = handle.readlines()
        number = str(user if name == "passwd" else group)
        with open(os.path.join(root, "etc", name), "w", encoding="utf-8") as handle:
            handle.writelines(line for line in lines if line.split(":")[2] != number)
            handle.write(own)
    for name in ("resolv.conf", "hosts", "localtime"):
        with open(os.path.join(root, "etc", name), "a", encoding="utf-8"):
            pass


def remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.remove(path)


def download(wanted, packages):
    mirror = os.environ.get("ROUX_MIRROR", "").rstrip("/")
    bases = [(mirror + "/", True)] if mirror else []
    if os.environ.get("ROUX_UPSTREAM", "1") == "1":
        bases += [(MIRROR, False), (f"{SNAPSHOT}{wanted['release']['snapshot']}/", False)]
    name, count = title(wanted["release"]), len(wanted["package"])
    size = sum(int(one["size"]) for one in wanted["package"])
    say(f"Downloading {name}: {count} packages, {size // 10**6} MB")
    paths, done, told = [], 0, time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        work = {pool.submit(fetch, one, packages, bases): one for one in wanted["package"]}
        for item in concurrent.futures.as_completed(work):
            try:
                paths.append(item.result())
            except (RuntimeError, OSError) as error:
                for other in work:
                    other.cancel()
                raise RuntimeError(f"Could not download {work[item]['name']} for {name}. Check the internet connection, then try again\n{error}") from error
            done += int(work[item]["size"])
            if time.monotonic() - told > 2:
                say(f"Downloading {name}: {done // 10**6} of {size // 10**6} MB, {100 * done // size}%")
                told = time.monotonic()
    return sorted(paths)


def build(home, wanted, packages):
    """Sets up a complete system in home/root and tries it. Whatever was there stays until the new one is unpacked."""
    paths, name = download(wanted, packages), title(wanted["release"])
    say(f"Setting up {name}")
    fresh, root = os.path.join(home, "root.new"), os.path.join(home, "root")
    remove(fresh)
    os.makedirs(os.path.join(fresh, "usr"))
    for folder in MERGED:
        os.makedirs(os.path.join(fresh, "usr", folder))
        os.symlink("usr/" + folder, os.path.join(fresh, folder))
    for path in paths:
        unpack(path, fresh)
    finish(fresh)
    remove(os.path.join(home, "key"))
    remove(root)
    os.rename(fresh, root)
    for command in (["ldconfig"], ["sh", "-ec", TRIAL]):
        ran = subprocess.run([ENTER, "--writable", home, "--", *command], capture_output=True, text=True)
        if ran.returncode:
            raise RuntimeError(f"{name} did not pass its test:\n{(ran.stderr or ran.stdout).strip()}")


def tidy(packages, wanted):
    current = {os.path.basename(one["path"]) for one in wanted["package"]}
    for name in os.listdir(packages):
        if name not in current:
            os.remove(os.path.join(packages, name))


def install(home):
    if os.uname().machine != "x86_64":
        fail("Roux's VM is for 64-bit Intel and AMD computers.")
    wanted, packages = load(), os.path.join(home, "packages")
    for name in ("packages", "home"):
        os.makedirs(os.path.join(home, name), exist_ok=True)
    say(f"Roux builds inside its own VM, running {title(wanted['release'])}. It stays in {home}, and nothing is installed on this computer")
    try:
        build(home, wanted, packages)
    except RuntimeError as error:
        fail(str(error))
    tidy(packages, wanted)
    finished(home)


def finished(home):
    with open(os.path.join(home, "key"), "w", encoding="utf-8") as handle:
        handle.write(key() + "\n")
    say(f"{title(load()['release'])} is ready")


class Incomplete(RuntimeError):
    pass


def fields(text):
    for block in text.split("\n\n"):
        found = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line and line[0] != " ")
        if "Package" in found:
            yield found


def order(version):
    return [(int(number or 0), text) for text, number in re.findall(r"(\D*)(\d*)", version)]


def resolve(wanted, without, index):
    packages, provides = {}, {}
    for one in index:
        if one["Package"] not in packages or order(one["Version"]) > order(packages[one["Package"]]["Version"]):
            packages[one["Package"]] = one
        for item in one.get("Provides", "").split(","):
            if item.strip():
                provides.setdefault(item.split()[0], []).append(one["Package"])

    def named(name):
        found = [name] if name in packages else provides.get(name, [])
        return next((one for one in found if one in chosen or one in wanted), found[0] if found else "")

    chosen, queue = {}, list(wanted)
    while queue:
        name = named(queue.pop())
        if not name:
            fail("Debian has no package for a name in [wanted]")
        if name in chosen or name in without:
            continue
        chosen[name] = packages[name]
        for kind in ("Pre-Depends", "Depends"):
            for group in chosen[name].get(kind, "").split(","):
                options = [re.split(r"[\s:(]", one.strip())[0] for one in group.split("|") if one.strip()]
                known = [one for one in map(named, options) if one]
                if known and not any(one in chosen or one in wanted for one in known):
                    queue.append(known[0])
    return [chosen[name] for name in sorted(chosen)]


def about(suite):
    text = get(f"{MIRROR}dists/{suite}/Release").decode("utf-8")
    found = dict(re.findall(r"(?m)^(Suite|Version|Codename): (\S+)$", text))
    return {"suite": found["Codename"], "version": found.get("Version", found["Suite"])}


def suite_for(name):
    if not name.isdigit():
        return about(name)["suite"]
    for one in ("stable", "testing", "oldstable"):
        found = about(one)
        if found["version"].split(".")[0] == name:
            return found["suite"]
    fail(f"Debian {name} is not released. ./roux vm check shows what is")


def listed(total, urls):
    for url in urls:
        try:
            data = get(url, 300)
        except (OSError, ValueError):
            continue
        if hashlib.sha256(data).hexdigest() == total:
            return data
    raise Incomplete("Debian's copy of that day is not complete, so its package index does not match its signature. Try an earlier date")


def newest(suite, days, work):
    """Debian's archive of the current day may still be filling, so an earlier one is tried after it."""
    for number, date in enumerate(days, 1):
        say(f"Reading Debian {suite} as it was on {date[:4]}-{date[4:6]}-{date[6:]}")
        try:
            return date, *read(suite, date, work)
        except Incomplete:
            if number == len(days):
                raise


def read(suite, date, work):
    """The packages Debian had on a date, once its signature and checksum are checked."""
    base, folder = f"{SNAPSHOT}{date}T000000Z/", f"dists/{suite}/"
    for name in ("Release", "Release.gpg"):
        with open(os.path.join(work, name), "wb") as handle:
            handle.write(get(base + folder + name))
    signed = subprocess.run([ENTER, os.path.dirname(work), "--", "gpgv", "--keyring", "/usr/share/keyrings/debian-archive-keyring.gpg",
                             os.path.join(work, "Release.gpg"), os.path.join(work, "Release")], capture_output=True, text=True)
    if signed.returncode:
        raise RuntimeError(f"Debian's signature is not valid:\n{signed.stderr.strip()}")
    with open(os.path.join(work, "Release"), encoding="utf-8") as handle:
        release = handle.read()
    wanted = re.search(r"^ ([0-9a-f]{64}) +\d+ main/binary-amd64/Packages\.xz$", release, re.M)
    if not wanted:
        raise RuntimeError("Debian's signed list names no package index")
    index = listed(wanted.group(1), [start + folder + "main/binary-amd64/" + name for start in (base, MIRROR)
                                     for name in ("by-hash/SHA256/" + wanted.group(1), "Packages.xz")])
    version = re.search(r"^Version: (\S+)$", release, re.M) or re.search(r"^Suite: (\S+)$", release, re.M)
    return version.group(1), fields(lzma.decompress(index).decode("utf-8"))


def written(release, chosen):
    with open(LIST, encoding="utf-8") as handle:
        head = handle.read().split("\n[package]\n")[0]
    for name in ("suite", "version", "snapshot"):
        head = re.sub(rf"(?m)^{name} .*$", f"{name} {release[name]}", head)
    return head + "\n[package]\n" + "".join(f"{one['name']} {one['version']} {one['size']} {one['sum']} {one['path']}\n" for one in chosen)


def replace(path, text):
    with open(path + ".new", "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(path + ".new", path)


def update(home, words):
    now = load()
    days = [one for one in words if re.fullmatch(r"\d{8}", one)]
    names = [one for one in words if one not in days]
    days = days or [time.strftime("%Y%m%d", time.gmtime(time.time() - back * 86400)) for back in range(4)]
    if len(names) > 1:
        fail("Name one Debian version, such as 14, and one date, such as 20261215")
    trial = os.path.join(home, "next")
    remove(trial)
    work = os.path.join(home, "index")
    os.makedirs(trial)
    os.makedirs(work, exist_ok=True)
    try:
        suite = suite_for(names[0]) if names else now["release"]["suite"]
        date, version, index = newest(suite, days, work)
        chosen = [{"name": one["Package"], "version": one["Version"], "size": one["Size"], "sum": one["SHA256"], "path": one["Filename"]}
                  for one in resolve(now["wanted"], now["without"], index)]
        release = {"suite": suite, "version": version, "snapshot": date + "T000000Z"}
        before = {one["name"]: one["version"] for one in now["package"]}
        changed = [one for one in chosen if before.get(one["name"]) != one["version"]]
        gone = len(before.keys() - {one["name"] for one in chosen})
        if not changed and not gone and suite == now["release"]["suite"]:
            say(f"{title(now['release'])} is already up to date")
            return
        build(trial, dict(now, release=release, package=chosen), os.path.join(home, "packages"))
        fresh, text = os.path.join(trial, "packages.list"), written(release, chosen)
        replace(fresh, text)
        if load(fresh) != dict(now, release=release, package=chosen):
            raise RuntimeError("The new package list did not read back correctly")
        with open(LIST, encoding="utf-8") as handle:
            replace(os.path.join(home, "previous.list"), handle.read())
        replace(LIST, text)
        remove(os.path.join(home, "key"))
        remove(os.path.join(home, "root"))
        os.rename(os.path.join(trial, "root"), os.path.join(home, "root"))
        tidy(os.path.join(home, "packages"), load())
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        fail(f"Roux stays on {title(now['release'])}. {error}")
    finally:
        remove(trial)
        remove(work)
    for one in changed[:20]:
        print(f"  {one['name']}  {before.get(one['name'], 'new')} -> {one['version']}")
    if len(changed) > 20:
        print(f"  and {len(changed) - 20} more")
    finished(home)
    old, new = title(now["release"]), title(release)
    say(f"{f'Updated {new}' if old == new else f'Moved from {old} to {new}'}, {len(changed)} packages changed. ./roux vm undo goes back")
    say("Build an image to try it. To share it, commit lib/vm/packages.list")


def undo(home):
    path = os.path.join(home, "previous.list")
    if not os.path.exists(path):
        fail("There is no earlier Debian to go back to")
    with open(path, encoding="utf-8") as handle:
        earlier = handle.read()
    with open(LIST, encoding="utf-8") as handle:
        replace(path, handle.read())
    replace(LIST, earlier)
    say(f"Back to {title(load()['release'])}, which the next build sets up. ./roux vm undo again reverses this")


def check():
    release = load()["release"]
    print(f"Roux builds inside {title(release)}, as it was on {release['snapshot'][:8]}.")
    try:
        same, newest = about(release["suite"]), about("stable")
    except (OSError, ValueError, KeyError) as error:
        fail(f"Could not ask Debian what is new: {error}")
    if same["version"] != release["version"]:
        print(f"{title(same)} is out. To move to it: ./roux vm update")
    if newest["suite"] != release["suite"] and newest["version"].split(".")[0] > release["version"].split(".")[0]:
        print(f"{title(newest)} is out. To move to it: ./roux vm update {newest['version'].split('.')[0]}")
    elif same["version"] == release["version"]:
        print("That is the newest Debian. ./roux vm update brings in any single packages updated since.")


def used(path):
    total = 0
    for folder, _, names in os.walk(path):
        for name in names:
            total += os.lstat(os.path.join(folder, name)).st_blocks * 512
    return total


def status(home):
    release = load()["release"]
    print(f"System: {title(release)}, as it was on {release['snapshot'][:8]}")
    print(f"State: {'ready' if ready(home) else 'the next build downloads it and sets it up'}")
    print(f"Folder: {home}")
    if os.path.isdir(home):
        print(f"Size: {used(home) / 2**20:.0f} MiB")


def main():
    command, home, *rest = sys.argv[1:]
    if command == "ready":
        return 0 if ready(home) else 1
    if command == "install":
        install(home)
    elif command == "update":
        update(home, rest)
    elif command == "undo":
        undo(home)
    elif command == "check":
        check()
    elif command == "version":
        print(next(f"{one['name']} {one['version']}" for one in load()["package"] if one["name"] == rest[0]))
    elif command == "name":
        print(title(load()["release"]))
    elif command == "reset":
        for name in ("key", "root", "root.new"):
            remove(os.path.join(home, name))
    elif command == "status":
        status(home)
    elif command == "files":
        for one in load()["package"]:
            print(f"{one['sum']}  {os.path.basename(one['path'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

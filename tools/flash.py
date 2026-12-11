import hashlib
import json
import lzma
import mmap
import os
import subprocess
import sys
import time

CHUNK = 8 * 1024 * 1024
SYNC_EVERY = 64 * 1024 * 1024
REMOVABLE_TRANSPORTS = ("usb", "mmc", "sdio")
MEDIA_MOUNTS = ("/run/media/", "/media/")
LSBLK_COLUMNS = "NAME,PATH,TYPE,SIZE,RM,RO,TRAN,MODEL,VENDOR,LABEL,FSTYPE,MOUNTPOINTS"


def die(message):
    print(f"\033[1;31mError:\033[0m {message}", file=sys.stderr)
    sys.exit(1)


def human(size):
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def duration(seconds):
    seconds = int(max(0, seconds))
    if seconds >= 3600:
        return f"{seconds // 3600}h{seconds % 3600 // 60:02d}m"
    if seconds >= 60:
        return f"{seconds // 60}m{seconds % 60:02d}s"
    return f"{seconds}s"


def image_size(path):
    if not path.endswith(".xz"):
        return os.path.getsize(path)
    result = subprocess.run(["xz", "--robot", "--list", path], capture_output=True, text=True)
    if result.returncode != 0:
        die(f"Could not read the size inside {path}")
    for line in result.stdout.splitlines():
        fields = line.split("\t")
        if fields[0] == "totals":
            return int(fields[4])
    die(f"Could not read the size inside {path}")


def open_image(path):
    return lzma.open(path, "rb") if path.endswith(".xz") else open(path, "rb", buffering=0)


def lsblk(*targets):
    result = subprocess.run(
        ["lsblk", "--json", "--bytes", "--output", LSBLK_COLUMNS, *targets],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        die(f"{' '.join(targets) or 'lsblk'}: {result.stderr.strip() or 'not a disk lsblk knows'}")
    return json.loads(result.stdout).get("blockdevices") or []


def mountpoints(node):
    return [m for m in (node.get("mountpoints") or []) if m]


def descendants(node):
    for child in node.get("children") or []:
        yield child
        yield from descendants(child)


def problem(disk, size):
    path = disk.get("path")
    if disk.get("type") != "disk":
        return f"{path} is a {disk.get('type')}, not a whole disk; name the card itself, such as /dev/sdd"
    transport = (disk.get("tran") or "").lower()
    removable = str(disk.get("rm")).lower() in ("1", "true")
    if not removable and transport not in REMOVABLE_TRANSPORTS:
        return f"{path} is not a removable or USB/SD disk ({transport or 'internal'}), so Roux will not write to it"
    if str(disk.get("ro")).lower() in ("1", "true"):
        return f"{path} is read-only; check the card's lock switch"
    for node in [disk, *descendants(disk)]:
        if node.get("type") not in ("disk", "part"):
            return f"{node['path']} ({node.get('type')}) is built on {path}, so the host is using it"
        for mount in mountpoints(node):
            if not mount.startswith(MEDIA_MOUNTS):
                return f"{node['path']} is mounted at {mount}, so {path} holds a host filesystem"
    if int(disk.get("size") or 0) <= 0:
        return f"{path} has no media; put a card in the reader"
    if int(disk.get("size") or 0) < size:
        return f"{path} holds {human(disk.get('size') or 0)}, smaller than the image ({human(size)})"
    return None


def describe(disk):
    model = " ".join(p for p in ((disk.get("vendor") or "").strip(), (disk.get("model") or "").strip()) if p)
    return model or "unknown model", (disk.get("tran") or "removable").lower()


def check(target, size):
    if not os.path.exists(target):
        die(f"No such device: {target}")
    devices = lsblk(target)
    if not devices:
        die(f"{target} is not a disk lsblk knows")
    disk = devices[0]
    reason = problem(disk, size)
    if reason:
        die(reason)
    model, transport = describe(disk)
    print(f"DISK\t{disk['path']}\t{human(disk['size'])}\t{model}\t{transport}")
    for node in disk.get("children") or []:
        mounts = ",".join(mountpoints(node))
        print(f"PART\t{node['path']}\t{human(node.get('size') or 0)}\t{node.get('label') or ''}\t{node.get('fstype') or ''}\t{mounts}")


def cards(size):
    for disk in lsblk():
        if problem(disk, size):
            continue
        model, transport = describe(disk)
        labels = ", ".join(n.get("label") for n in disk.get("children") or [] if n.get("label"))
        print(f"{disk['path']}\t{human(disk['size'])}  {model}  {transport}{'  ' + labels if labels else ''}")


def images(folder):
    rows = []
    for name in os.listdir(folder):
        if not (name.endswith(".img") or name.endswith(".img.xz")):
            continue
        parts = name.split("_")
        if len(parts) < 4:
            continue
        path = os.path.join(folder, name)
        stat = os.stat(path)
        rows.append((parts[1], -stat.st_mtime, path, parts[0], stat.st_size, stat.st_mtime))
    for device, _, path, prefix, length, when in sorted(rows):
        print(f"{device}\t{path}\t{prefix}\t{human(length)}\t{time.strftime('%Y-%m-%d %H:%M', time.localtime(when))}")


class Progress:
    def __init__(self, label, total):
        self.label = label
        self.total = max(total, 1)
        self.start = time.monotonic()
        self.last = 0.0
        self.last_line = 0.0
        self.tty = sys.stderr.isatty()

    def update(self, done, final=False):
        now = time.monotonic()
        if not final and now - self.last < 0.5:
            return
        self.last = now
        elapsed = max(now - self.start, 1e-6)
        rate = done / elapsed
        fraction = min(done / self.total, 1.0)
        remaining = (self.total - done) / rate if rate > 0 else 0
        if self.tty:
            width = 28
            filled = int(width * fraction)
            bar = "#" * filled + "-" * (width - filled)
            tail = f"in {duration(elapsed)}" if final else f"ETA {duration(remaining)}"
            line = (f"\r\033[K{self.label:<9} [{bar}] {fraction * 100:5.1f}%  {human(done)} / {human(self.total)}"
                    f"  {human(rate)}/s  {tail}")
            sys.stderr.write(line + ("\n" if final else ""))
            sys.stderr.flush()
            return
        if final or now - self.last_line >= 2:
            self.last_line = now
            tail = f"in {duration(elapsed)}" if final else f"ETA {duration(remaining)}"
            print(f"{self.label} {fraction * 100:5.1f}%  {human(done)} / {human(self.total)}  {human(rate)}/s  {tail}",
                  file=sys.stderr, flush=True)


def write(image, target, size):
    digest = hashlib.sha256()
    try:
        fd = os.open(target, os.O_WRONLY | os.O_EXCL)
    except OSError as error:
        die(f"Could not open {target} for writing: {error.strerror}")
    progress = Progress("Writing", size)
    done = 0
    since_sync = 0
    try:
        with open_image(image) as source:
            while True:
                block = source.read(CHUNK)
                if not block:
                    break
                digest.update(block)
                view = memoryview(block)
                while view:
                    written = os.write(fd, view)
                    view = view[written:]
                done += len(block)
                since_sync += len(block)
                if since_sync >= SYNC_EVERY:
                    os.fdatasync(fd)
                    since_sync = 0
                progress.update(done)
        sys.stderr.write("\r\033[KSyncing the last writes to the card" if progress.tty else "")
        os.fsync(fd)
        progress.update(done, final=True)
    except OSError as error:
        die(f"Writing {target} failed at {human(done)}: {error.strerror}")
    finally:
        os.close(fd)
    if done != size:
        die(f"Wrote {done} bytes but the image holds {size}")
    return digest.hexdigest()


def verify(target, size, expected):
    digest = hashlib.sha256()
    try:
        fd = os.open(target, os.O_RDONLY | os.O_DIRECT)
    except OSError:
        fd = os.open(target, os.O_RDONLY)
    try:
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    except OSError:
        pass
    buffer = mmap.mmap(-1, CHUNK)
    progress = Progress("Verifying", size)
    done = 0
    try:
        while done < size:
            want = min(CHUNK, size - done)
            aligned = (want + 4095) // 4096 * 4096
            count = os.preadv(fd, [memoryview(buffer)[:aligned]], done)
            if count <= 0:
                die(f"{target} ended at {human(done)}, before the end of the image")
            take = min(count, want)
            digest.update(memoryview(buffer)[:take])
            done += take
            progress.update(done)
        progress.update(done, final=True)
    except OSError as error:
        die(f"Reading {target} back failed at {human(done)}: {error.strerror}")
    finally:
        os.close(fd)
        buffer.close()
    if digest.hexdigest() != expected:
        die(f"{target} does not match the image: the card may be faulty or was removed while writing")


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "size" and len(sys.argv) == 3:
        print(image_size(sys.argv[2]))
        return
    if len(sys.argv) >= 2 and sys.argv[1] == "check" and len(sys.argv) == 4:
        check(sys.argv[2], int(sys.argv[3]))
        return
    if len(sys.argv) >= 2 and sys.argv[1] == "cards" and len(sys.argv) == 3:
        cards(int(sys.argv[2]))
        return
    if len(sys.argv) >= 2 and sys.argv[1] == "images" and len(sys.argv) == 3:
        images(sys.argv[2])
        return
    if len(sys.argv) >= 2 and sys.argv[1] == "write" and len(sys.argv) in (4, 5):
        image, target = sys.argv[2], sys.argv[3]
        size = image_size(image)
        expected = write(image, target, size)
        print(f"SHA-256 {expected}", file=sys.stderr)
        if len(sys.argv) == 5 and sys.argv[4] == "verify":
            verify(target, size, expected)
        return
    die("Usage: flash.py size IMAGE | check TARGET SIZE | cards SIZE | images FOLDER | write IMAGE TARGET [verify]")


if __name__ == "__main__":
    main()

import json
import os
import re
import struct
import tempfile
from pathlib import Path
import subprocess
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import basekit

SECTOR = 512
with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "rip.json"), encoding="utf-8") as _handle:
    SETTINGS = json.load(_handle)
ROOTFS_NAMES = tuple(SETTINGS["rootfs_labels"])
VENDOR_LIBRARIES = re.compile(r"^lib(" + "|".join(re.escape(p) for p in SETTINGS["vendor_library_prefixes"]) + r")[^/]*\.so[0-9.]*$")
KEEP_ETC = tuple(SETTINGS["etc_keep"])
FOREIGN_OS = re.compile(r"(" + "|".join(re.escape(n) for n in SETTINGS.get("foreign_os_names", [])) + r")", re.I) if SETTINGS.get("foreign_os_names") else None


def kind(handle, offset):
    handle.seek(offset)
    head = handle.read(0x100000)
    if len(head) < 2048:
        return "unknown"
    if head[:8] == b"ANDROID!":
        return "android boot image"
    if head[:4] == b"hsqs":
        return "squashfs"
    if struct.unpack_from("<H", head, 1080)[0] == 0xEF53:
        return "ext4"
    if struct.unpack_from("<I", head, 1024)[0] == 0xE0F5E1E2:
        return "erofs"
    if head[510:512] == b"\x55\xaa" and (head[82:87] == b"FAT32" or head[54:59] in (b"FAT12", b"FAT16")):
        return "fat"
    if head[510:512] == b"\x55\xaa" and head[3:11] == b"EXFAT   ":
        return "exfat"
    if not head.strip(b"\0"):
        return "empty"
    if uboot_env(head) is not None:
        return "u-boot environment"
    return "raw"


ENV_SIZES = (0x2000, 0x4000, 0x8000, 0x10000, 0x20000, 0x40000, 0x80000, 0x100000)


def uboot_env(head):
    if len(head) < 8:
        return None
    stored = struct.unpack_from("<I", head, 0)[0]
    for size in ENV_SIZES:
        if size > len(head):
            break
        for start in (4, 5):
            if stored != zlib.crc32(head[start:size]) & 0xFFFFFFFF:
                continue
            values = {}
            for entry in head[start:size].split(b"\0"):
                if not entry:
                    break
                key, sep, value = entry.decode("utf-8", "replace").partition("=")
                if sep:
                    values[key] = value
            return values
    return None


def expand_env(values):
    expanded = dict(values)
    for _ in range(4):
        changed = False
        for key, value in expanded.items():
            new = re.sub(r"\$\{?([A-Za-z0-9_]+)\}?", lambda m: expanded.get(m.group(1), m.group(0)), value)
            if new != value:
                expanded[key] = new
                changed = True
        if not changed:
            break
    return expanded


def android_boot(handle, offset, details=True):
    handle.seek(offset)
    head = handle.read(4096)
    if head[:8] != b"ANDROID!":
        return None
    version = struct.unpack_from("<I", head, 40)[0]
    if version >= 3:
        kernel_size, ramdisk_size = struct.unpack_from("<II", head, 8)
        page = 4096
        cmdline = head[44:44 + 1536]
    else:
        kernel_size, _, ramdisk_size = struct.unpack_from("<III", head, 8)
        page = struct.unpack_from("<I", head, 36)[0] or 2048
        cmdline = head[64:64 + 512] + head[608:608 + 1024]
    info = {"version": version, "kernel_size": kernel_size, "ramdisk_size": ramdisk_size,
            "cmdline": cmdline.split(b"\0")[0].decode("utf-8", "replace").strip()}
    if not details:
        return info
    handle.seek(offset + page)
    kernel = handle.read(min(kernel_size, 64 << 20))
    if kernel[:2] == b"\x1f\x8b":
        try:
            kernel = zlib.decompressobj(31).decompress(kernel, 96 << 20)
        except zlib.error:
            kernel = b""
    match = re.search(rb"Linux version (\S+)", kernel)
    if match:
        info["kernel_version"] = match.group(1).decode("utf-8", "replace")
    if info["ramdisk_size"]:
        handle.seek(offset + page + -(-kernel_size // page) * page)
        files = cpio_files(unpack_ramdisk(handle.read(min(info["ramdisk_size"], 256 << 20))), ("init",))
        if "init" in files:
            info["ramdisk_init"] = files["init"].decode("utf-8", "replace")
    return info


def unpack_ramdisk(data):
    if data[:2] == b"\x1f\x8b":
        try:
            return zlib.decompressobj(31).decompress(data, 512 << 20)
        except zlib.error:
            return b""
    if data[:6] == b"\xfd7zXZ\x00":
        import lzma
        try:
            return lzma.decompress(data)
        except lzma.LZMAError:
            return b""
    tools = {b"\x02\x21\x4c\x18": ["lz4", "-dc"], b"\x04\x22\x4d\x18": ["lz4", "-dc"], b"\x28\xb5\x2f\xfd": ["zstd", "-dc"]}
    command = tools.get(data[:4])
    if command:
        try:
            return subprocess.run(command, input=data, capture_output=True).stdout
        except OSError:
            return b""
    return data


def cpio_files(data, wanted):
    found = {}
    pos = 0
    while pos + 110 <= len(data) and data[pos:pos + 6] in (b"070701", b"070702"):
        try:
            fields = [int(data[pos + 6 + 8 * i:pos + 14 + 8 * i], 16) for i in range(13)]
        except ValueError:
            break
        name_size, file_size = fields[11], fields[6]
        name = data[pos + 110:pos + 110 + name_size - 1].decode("utf-8", "replace")
        pos = (pos + 110 + name_size + 3) & ~3
        body = data[pos:pos + file_size]
        pos = (pos + file_size + 3) & ~3
        if name == "TRAILER!!!":
            break
        key = name.lstrip("./")
        if key in wanted:
            found[key] = body
    return found


def foreign_names(text):
    if not FOREIGN_OS or not text:
        return []
    return sorted({match.group(1).lower() for match in FOREIGN_OS.finditer(text)})


BOOT_FILES = ("uEnv.txt", "boot.cmd", "boot.ini", "extlinux/extlinux.conf", "extlinux.conf", "cmdline.txt", "config.ini")


def mtools(source, offset, *command):
    result = subprocess.run([command[0], "-i", f"{source}@@{offset}"] + list(command[1:]), capture_output=True)
    return result.stdout if result.returncode == 0 else None


def boot_config(source, partitions):
    found = {}
    with open(source, "rb") as handle:
        for part in partitions:
            offset = part["first_lba"] * SECTOR
            found_kind = kind(handle, offset)
            if found_kind == "u-boot environment":
                handle.seek(offset)
                values = uboot_env(handle.read(ENV_SIZES[-1]))
                if values:
                    expanded = expand_env(values)
                    found[(part["number"], "u-boot-env.txt")] = "".join(f"{key}={value}\n" for key, value in expanded.items())
                continue
            if found_kind == "android boot image":
                info = android_boot(handle, offset, details=False)
                if info and info["cmdline"]:
                    found[(part["number"], "android-boot-cmdline.txt")] = info["cmdline"] + "\n"
                continue
            if found_kind != "fat":
                continue
            for name in BOOT_FILES:
                text = mtools(source, offset, "mtype", f"::/{name}")
                if text:
                    found[(part["number"], name)] = text.decode("utf-8", "replace")
    return found


def superblock(handle, offset):
    handle.seek(offset + 1024)
    block = handle.read(1024)
    if len(block) < 136 or struct.unpack_from("<H", block, 56)[0] != 0xEF53:
        return None
    import uuid as uuidlib
    return str(uuidlib.UUID(bytes=block[104:120])), block[120:136].rstrip(b"\0").decode("utf-8", "replace")


def root_from_boot(source, table, partitions, configs):
    wanted = None
    for text in configs.values():
        match = re.search(r"\broot=(\S+)", text) or re.search(r"^rootuuid=(\S+)", text, re.M)
        if match:
            wanted = match.group(1) if "root=" in match.group(0) else f"UUID={match.group(1)}"
            if "${" not in wanted:
                break
        uuid = re.search(r"^rootuuid=(\S+)", text, re.M)
        if uuid:
            wanted = f"UUID={uuid.group(1)}"
    if not wanted:
        return None, None
    with open(source, "rb") as handle:
        for part in partitions:
            if wanted.startswith("PARTUUID="):
                if table["scheme"] == "mbr":
                    signature = struct.unpack_from("<I", bytes.fromhex(table["mbr"]), 440)[0]
                    part_id = f"{signature:08x}-{part['number']:02x}"
                else:
                    part_id = part["guid"]
                if part_id.lower() == wanted[9:].lower():
                    return part, wanted
            info = superblock(handle, part["first_lba"] * SECTOR)
            if wanted.startswith("UUID=") and info and info[0] == wanted[5:].lower():
                return part, wanted
            if wanted.startswith("LABEL=") and info and info[1] == wanted[6:]:
                return part, wanted
    if wanted.startswith("/dev/") and not re.search(r"\d$", wanted):
        return None, wanted
    device = re.search(r"p?(\d+)$", wanted)
    if wanted.startswith("/dev/") and device:
        for part in partitions:
            if part["number"] == int(device.group(1)):
                return part, wanted
    return None, wanted


def plan(source, rootfs_key):
    table, partitions = basekit.read_table(source)
    configs = boot_config(source, partitions)
    rootfs, root_spec = root_from_boot(source, table, partitions, configs)
    if rootfs_key:
        rootfs = basekit.by_key(partitions, rootfs_key)
    elif rootfs is None:
        named = [part for part in partitions if part["label"].lower() in ROOTFS_NAMES]
        if len(named) == 1:
            rootfs = named[0]
    rows = []
    with open(source, "rb") as handle:
        for part in partitions:
            rows.append((part["number"], part["label"], part["first_lba"] * SECTOR,
                         (part["last_lba"] - part["first_lba"] + 1) * SECTOR, kind(handle, part["first_lba"] * SECTOR)))
    if rootfs is None:
        linux = [row for row in rows if row[4] in ("ext4", "squashfs", "erofs")]
        if len(linux) == 1:
            rootfs = basekit.by_key(partitions, str(linux[0][0]))
    return rows, rootfs, partitions, configs, root_spec, table


def trial(source, replacement, destination, rootfs_key):
    source, replacement, destination = map(Path, (source, replacement, destination))
    if not source.is_file():
        raise ValueError("Trial needs an uncompressed stock disk image file")
    if os.path.lexists(destination):
        raise ValueError(f"Output already exists: {destination}")
    rows, selected, _, _, spec, _ = plan(str(source), rootfs_key)
    if not selected:
        raise ValueError("Cannot identify the rootfs; run base probe and specify its partition")
    number, _, offset, capacity, filesystem = next(row for row in rows if row[0] == selected["number"])
    if filesystem != "ext4":
        raise ValueError(f"Partition {number} is {filesystem}; trial requires a directly booted ext4 rootfs")
    size = source.stat().st_size
    if any(start + length > size for _, _, start, length, _ in rows):
        raise ValueError("Stock image ends before the end of its partition table's data")
    if any(n != number and start < offset + capacity and start + length > offset for n, _, start, length, _ in rows):
        raise ValueError("Rootfs overlaps another partition")
    with source.open("rb") as handle:
        stock_uuid, label = superblock(handle, offset)
    print(f"Replacing partition {number} ({capacity // 1048576} MiB), stock root={spec or 'unspecified'}", flush=True)
    with tempfile.TemporaryDirectory(prefix=".roux-trial-", dir=destination.parent) as temp:
        work = Path(temp)
        root = work / "root.ext4"
        if replacement.is_dir():
            if replacement.resolve() in (work.resolve(), *work.resolve().parents):
                raise ValueError("Choose an output outside the supplied rootfs tree")
            tree = work / "tree"
            subprocess.run(["cp", "-a", "--reflink=auto", "--", replacement.resolve(), tree], check=True)
            if (tree / "dev").is_symlink():
                raise ValueError("The rootfs /dev must be a directory")
            (tree / "dev").mkdir(exist_ok=True)
            subprocess.run(["sh", Path(__file__).with_name("rootfs-ext4.sh"), tree, root,
                            str(capacity // 1048576), stock_uuid, label], check=True)
            if not label:
                subprocess.run(["tune2fs", "-L", "", root], check=True)
        elif replacement.is_file():
            if replacement.stat().st_size > capacity:
                raise ValueError("The supplied filesystem image exceeds the stock partition")
            with replacement.open("rb") as handle:
                current = superblock(handle, 0)
            if not current:
                raise ValueError("Supply a rootfs directory or a standalone ext4 filesystem image")
            subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--", replacement, root], check=True)
            if current != (stock_uuid, label):
                subprocess.run(["tune2fs", "-U", stock_uuid, "-L", label, root], check=True)
            subprocess.run(["e2fsck", "-fn", root], check=True)
        else:
            raise ValueError(f"No rootfs directory or image at {replacement}")
        # A brand new sparse file leaves the unused end of the replaced partition zeroed.
        result = work / "trial.img"
        with result.open("xb") as out:
            os.fchmod(out.fileno(), 0o600)
            out.truncate(size)
            clone = basekit.headtool.clone
            if offset:
                clone(source, 0, offset, out, 0)
            clone(root, 0, root.stat().st_size, out, offset)
            end = offset + capacity
            if end < size:
                clone(source, end, size - end, out, end)
            out.flush()
            os.fsync(out.fileno())
        os.link(result, destination)
    print(f"Trial image: {destination} (includes the stock image's other partitions)")


def unpack_tree(image, fstype, tree):
    if fstype == "ext4":
        os.makedirs(tree, exist_ok=True)
        subprocess.run(["debugfs", "-R", "rdump / .", os.path.abspath(image)], cwd=tree, stdout=subprocess.DEVNULL, check=True)
    elif fstype == "squashfs":
        subprocess.run(["unsquashfs", "-q", "-n", "-d", tree, image], stdout=subprocess.DEVNULL, check=True)
    else:
        return False
    return True


def resolve(tree, path):
    current = tree
    for part in [part for part in path.split("/") if part]:
        candidate = os.path.join(current, part)
        for _ in range(8):
            if not os.path.islink(candidate):
                break
            target = os.readlink(candidate)
            candidate = os.path.join(tree, target.lstrip("/")) if target.startswith("/") else os.path.join(os.path.dirname(candidate), target)
        current = os.path.normpath(candidate)
    return current


def keep(tree, out):
    import shutil
    for wanted in ("lib/modules", "lib/firmware", "usr/lib/modules", "usr/lib/firmware"):
        real = resolve(tree, wanted)
        target = os.path.join(out, wanted)
        if os.path.isdir(real) and not os.path.exists(target):
            shutil.copytree(real, target, symlinks=True)
    etc = resolve(tree, "etc")
    if os.path.isdir(etc):
        for name in os.listdir(etc):
            if name in KEEP_ETC or name.startswith("rc"):
                source = os.path.join(etc, name)
                target = os.path.join(out, "etc", name)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                if os.path.isdir(source) and not os.path.islink(source):
                    shutil.copytree(source, target, symlinks=True)
                else:
                    shutil.copy2(source, target, follow_symlinks=False)
    seen = set()
    for folder in ("lib", "usr/lib", "usr/lib/aarch64-linux-gnu", "vendor/lib", "usr/local/lib"):
        real = resolve(tree, folder)
        if not os.path.isdir(real) or real in seen:
            continue
        seen.add(real)
        for name in os.listdir(real):
            if VENDOR_LIBRARIES.match(name):
                os.makedirs(os.path.join(out, "vendor-lib"), exist_ok=True)
                shutil.copy2(os.path.join(real, name), os.path.join(out, "vendor-lib", name), follow_symlinks=False)
    for wanted in ("sbin/init", "bin/busybox", "bin/sh", "lib/libc.so.6", "usr/lib/libc.so.6"):
        real = resolve(tree, wanted)
        if os.path.isfile(real):
            os.makedirs(os.path.join(out, "probe"), exist_ok=True)
            shutil.copy2(real, os.path.join(out, "probe", wanted.replace("/", "_")))
    loads = {}
    pattern = re.compile(rb"\b(?:insmod|modprobe)\s+(?:-[a-zA-Z]+\s+)*([^\s;|&\"')]+)")
    for directory, folders, files in os.walk(tree):
        rel = os.path.relpath(directory, tree)
        if rel.startswith(("lib/modules", "usr/lib/modules", "lib/firmware", "usr/lib/firmware", "proc", "sys", "dev")):
            folders[:] = []
            continue
        for name in files:
            path = os.path.join(directory, name)
            try:
                if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > 512 * 1024:
                    continue
                with open(path, "rb") as handle:
                    data = handle.read()
            except OSError:
                continue
            if b"\0" in data[:4096]:
                continue
            for match in pattern.finditer(data):
                module = os.path.basename(match.group(1).decode("utf-8", "replace")).replace(".ko", "")
                if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", module):
                    loads.setdefault(module, set()).add("/" + os.path.relpath(path, tree))
    with open(os.path.join(out, "module-loads.json"), "w") as handle:
        json.dump({module: sorted(paths) for module, paths in sorted(loads.items())}, handle, indent=2)
    return loads


def file_text(path):
    try:
        with open(path, "rb") as handle:
            return handle.read(4 << 20).decode("utf-8", "replace")
    except OSError:
        return ""


def is_system(tree):
    for folder in ("lib", "usr/lib", "lib64", "usr/lib64"):
        path = os.path.join(tree, folder)
        if os.path.isdir(path) and any(name.startswith(("ld-linux", "ld-musl", "libc.so")) for name in os.listdir(path)):
            return True
    return False


def embedded(source, partitions, before_lba, out):
    best = None
    with open(source, "rb") as handle:
        for part in partitions:
            offset = part["first_lba"] * SECTOR
            if part["first_lba"] >= before_lba or kind(handle, offset) != "fat":
                continue
            listing = mtools(source, offset, "mdir", "-/", "-b", "::/")
            for name in (listing or b"").decode("utf-8", "replace").splitlines():
                name = name.strip()
                if not name or name.endswith("/"):
                    continue
                target = os.path.join(out, "embedded.img")
                subprocess.run(["mcopy", "-o", "-n", "-i", f"{source}@@{offset}", name, target], capture_output=True)
                if os.path.exists(target):
                    with open(target, "rb") as image:
                        magic = image.read(4)
                    if magic == b"hsqs" and (best is None or os.path.getsize(target) > best[2]):
                        os.replace(target, os.path.join(out, "system.img"))
                        best = (part["number"], name, os.path.getsize(os.path.join(out, "system.img")), offset)
                    elif os.path.exists(target):
                        os.remove(target)
    return best


def scrub(head, before_lba, system_part=None, system_file=None):
    table, partitions = basekit.read_table(head)
    removed = []
    with open(head, "rb") as handle:
        for part in partitions:
            offset = part["first_lba"] * SECTOR
            if part["first_lba"] >= before_lba or kind(handle, offset) != "fat":
                continue
            listing = mtools(head, offset, "mdir", "-/", "-b", "::/")
            names = [line.strip() for line in (listing or b"").decode("utf-8", "replace").splitlines() if line.strip()]
            targets = []
            if system_part == part["number"] and system_file:
                folder = os.path.dirname(system_file.rstrip("/"))
                if folder not in ("::", "::/", ""):
                    targets.append(folder + "/")
            for name in names:
                base = name.rstrip("/").split("/")[-1]
                if foreign_names(base) and not any(name.startswith(target) for target in targets):
                    targets.append(name)
            for target in targets:
                command = "mdeltree" if target.endswith("/") else "mdel"
                if mtools(head, offset, command, target.rstrip("/")) is not None:
                    removed.append(f"partition {part['number']}: {target.rstrip('/')}")
    return removed


def report(out, fstype):
    lines = []
    modules_root = None
    for base in ("lib/modules", "usr/lib/modules"):
        if os.path.isdir(os.path.join(out, base)):
            modules_root = os.path.join(out, base)
            break
    kernels = sorted(os.listdir(modules_root)) if modules_root else []
    lines.append(f"Rootfs filesystem: {fstype}")
    lines.append(f"Kernel versions: {', '.join(kernels) or 'none found'}")
    for kernel in kernels:
        count = sum(1 for _, _, files in os.walk(os.path.join(modules_root, kernel)) for name in files if name.endswith((".ko", ".ko.xz", ".ko.gz", ".ko.zst")))
        lines.append(f"  {kernel}: {count} modules")
    loads = json.load(open(os.path.join(out, "module-loads.json"))) if os.path.exists(os.path.join(out, "module-loads.json")) else {}
    present = set()
    if modules_root:
        for _, _, files in os.walk(modules_root):
            present.update(name.split(".ko")[0].replace("-", "_") for name in files if ".ko" in name)
    lines.append(f"Modules the stock scripts load ({len(loads)}): {', '.join(loads) or 'none found'}")
    for module, paths in loads.items():
        missing = "" if module.replace("-", "_") in present else "  (not among this kernel's modules)"
        lines.append(f"  {module}: {', '.join(paths[:3])}{' and more' if len(paths) > 3 else ''}{missing}")
    vendor = sorted(os.listdir(os.path.join(out, "vendor-lib"))) if os.path.isdir(os.path.join(out, "vendor-lib")) else []
    gpu = next((family for family, prefixes in SETTINGS["gpu"].items()
                if any(name.startswith(tuple(prefixes)) for name in vendor)), "unknown")
    lines.append(f"GPU: {gpu}")
    lines.append(f"Vendor libraries kept: {', '.join(vendor) or 'none'}")
    firmware = os.path.join(out, "lib", "firmware")
    if os.path.isdir(firmware):
        count = sum(len(files) for _, _, files in os.walk(firmware))
        lines.append(f"Firmware files kept: {count}")
    probe = os.path.join(out, "probe")
    if os.path.isdir(probe):
        for name in sorted(os.listdir(probe)):
            described = subprocess.run(["file", "-b", os.path.join(probe, name)], capture_output=True, text=True).stdout.strip()
            lines.append(f"{name.replace('_', '/')}: {described}")
    for name in ("asound.state", "asound.conf"):
        if os.path.exists(os.path.join(out, "etc", name)):
            controls = re.findall(r"name '([^']+)'", file_text(os.path.join(out, "etc", name)))
            lines.append(f"etc/{name}: {len(controls)} mixer controls" + (f", such as {', '.join(controls[:8])}" if controls else ""))
    release = file_text(os.path.join(out, "etc", "os-release"))
    if release:
        name = re.search(r'^PRETTY_NAME="?([^"\n]+)', release, re.M)
        lines.append(f"Stock system: {name.group(1) if name else 'unnamed'}")
    init = os.path.join(out, "etc", "init.d")
    if os.path.isdir(init):
        lines.append(f"Init scripts: {', '.join(sorted(os.listdir(init)))}")
    return lines


def main():
    arguments = sys.argv[1:]
    try:
        if arguments and arguments[0] == "trial" and len(arguments) in (4, 5):
            trial(*arguments[1:4], arguments[4] if len(arguments) == 5 else None)
        elif arguments and arguments[0] in ("plan", "probe") and len(arguments) in (2, 3):
            rows, rootfs, partitions, configs, root_spec, table = plan(arguments[1], arguments[2] if len(arguments) == 3 else None)
            for number, label, offset, size, found in rows:
                mark = "  <- rootfs" if rootfs and rootfs["number"] == number else ""
                print(f"# {number:>2} {label:<16} {offset // 1048576:>7} MiB {size // 1048576:>7} MiB  {found}{mark}", file=sys.stderr)
            if not rootfs:
                print("rip: no rootfs partition found; name it as the last argument (its number or label)", file=sys.stderr)
                return 1
            if arguments[0] == "probe":
                print(f"{table['scheme'].upper()} disk, selected rootfs partition {rootfs['number']}, "
                      f"boot root={root_spec or 'unspecified'}")
                return 0
            later = [part for part in partitions if part["first_lba"] > rootfs["first_lba"]]
            makes = 1 if later or (table["scheme"] == "mbr" and len(partitions) < 4) else 0
            print(rootfs["number"], rootfs["first_lba"] * SECTOR, (rootfs["last_lba"] - rootfs["first_lba"] + 1) * SECTOR, makes)
        elif arguments and arguments[0] == "embedded" and len(arguments) == 4:
            table, partitions = basekit.read_table(arguments[1])
            found = embedded(arguments[1], partitions, int(arguments[2]) // SECTOR, arguments[3])
            if not found:
                return 1
            print(found[0], found[3], found[1])
        elif arguments and arguments[0] == "scrub" and len(arguments) in (3, 5):
            removed = scrub(arguments[1], int(arguments[2]) // SECTOR,
                            int(arguments[3]) if len(arguments) == 5 else None, arguments[4] if len(arguments) == 5 else None)
            for line in removed:
                print(line)
        elif arguments and arguments[0] == "boot" and len(arguments) == 3:
            source, out = arguments[1], arguments[2]
            table, partitions = basekit.read_table(source)
            configs = boot_config(source, partitions)
            os.makedirs(os.path.join(out, "boot"), exist_ok=True)
            lines = [f"Partition table: {table['scheme'].upper()}"]
            for (number, name), text in configs.items():
                with open(os.path.join(out, "boot", name.replace("/", "_")), "w") as handle:
                    handle.write(text)
                lines.append(f"Boot file on partition {number}: {name}")
            joined = "\n".join(configs.values())
            runtime = {"partition_table": table["scheme"]}
            foreign = []
            with open(source, "rb") as handle:
                for part in partitions:
                    found_kind = kind(handle, part["first_lba"] * SECTOR)
                    if found_kind == "u-boot environment":
                        runtime["env_partition"] = part["number"]
                    info = android_boot(handle, part["first_lba"] * SECTOR)
                    if not info:
                        continue
                    runtime["boot_partition"] = part["number"]
                    runtime["kernel_version"] = info.get("kernel_version", "")
                    lines.append(f"Partition {part['number']} ({part['label'] or 'unnamed'}): Android boot image v{info['version']}, "
                                 f"kernel {info['kernel_size'] // 1024} KiB" + (f" ({info['kernel_version']})" if info.get("kernel_version") else "")
                                 + (f", ramdisk {info['ramdisk_size'] // 1024} KiB" if info["ramdisk_size"] else ", no ramdisk"))
                    if info["cmdline"]:
                        lines.append(f"  built-in command line: {info['cmdline']}")
                    init_text = info.get("ramdisk_init")
                    if init_text:
                        with open(os.path.join(out, "boot", "ramdisk-init"), "w") as init_file:
                            init_file.write(init_text)
                        runs_root = bool(re.search(r"-x\s+\"?\S*\$\{?\w*INIT", init_text) and re.search(r"switch_root\s+\S+\s+\"?\$\{?\w*INIT", init_text))
                        runtime["ramdisk_runs_root_init"] = runs_root
                        lines.append(f"  ramdisk /init saved as boot/ramdisk-init" + (
                            "; it mounts root= and switches to init= on it when that file is executable, so a MustardOS rootfs "
                            "on that partition boots through the stock kernel and ramdisk unchanged" if runs_root else ""))
                        names = foreign_names(init_text)
                        if names:
                            foreign.append(f"partition {part['number']} ramdisk /init ({', '.join(names)})")
            for key in ("bootcmd", "boot_normal", "bootargs"):
                match = re.search(rf"^{key}=(.*)$", joined, re.M)
                if match:
                    lines.append(f"{key}: {match.group(1).strip()}")
            match = re.search(r"\binit=(\S+)", joined)
            if match and "${" not in match.group(1):
                lines.append(f"init: {match.group(1)}")
            for key in ("kernelversion", "kernelimg", "fdtfile", "fdtfilehdmi", "console", "rootfstype", "overlays"):
                match = re.search(rf"^{key}=(.*)$", joined, re.M)
                if match:
                    lines.append(f"{key}: {match.group(1).strip()}")
            root, spec = root_from_boot(source, table, partitions, configs)
            with open(os.path.join(out, "root.json"), "w") as handle:
                json.dump({"spec": spec or ""}, handle)
            runtime["root"] = spec or ""
            if root:
                runtime["rootfs_partition"] = root["number"]
            match = re.search(r"\binit=(\S+)", joined)
            if match and "${" not in match.group(1):
                runtime["init"] = match.group(1)
            match = re.search(r"\bconsole=(\S+)", joined)
            if match and "${" not in match.group(1):
                runtime["console"] = match.group(1)
            if spec:
                lines.append(f"The bootloader mounts the rootfs as {spec}" + (f", partition {root['number']} on this card" if root else ""))
                if spec.startswith("UUID="):
                    lines.append(f"  MustardOS's rootfs must be made with this UUID (mke2fs -U {spec[5:]}), or the boot files changed to match it")
                if spec.startswith("LABEL="):
                    lines.append(f"  MustardOS's rootfs must carry the label {spec[6:]}, or the boot files changed to match it")
            with open(source, "rb") as handle:
                for part in partitions:
                    if kind(handle, part["first_lba"] * SECTOR) == "fat":
                        listing = mtools(source, part["first_lba"] * SECTOR, "mdir", "-/", "-b", "::/")
                        if listing:
                            names = [line.strip() for line in listing.decode("utf-8", "replace").splitlines()]
                            kernels = [name for name in names if os.path.basename(name).lower() in ("image", "zimage", "uimage", "kernel.img", "image.gz", "boot.img")]
                            trees = [name for name in names if name.lower().endswith(".dtb")]
                            lines.append(f"Partition {part['number']} (FAT): kernels {', '.join(kernels) or 'none'}; {len(trees)} device trees" + (f", such as {', '.join(os.path.basename(t) for t in trees[:4])}" if trees else ""))
                            named = [name for name in names if foreign_names(name)]
                            if named:
                                foreign.append(f"partition {part['number']} files {', '.join(named[:8])}" + (" and more" if len(named) > 8 else ""))
            if foreign:
                runtime["foreign_os"] = foreign
                lines.append("Third-party OS references: " + "; ".join(foreign))
            with open(os.path.join(out, "boot.json"), "w") as handle:
                json.dump(runtime, handle, indent=2)
                handle.write("\n")
            with open(os.path.join(out, "boot.txt"), "w") as handle:
                handle.write("\n".join(lines) + "\n")
            print("\n".join(lines))
        elif arguments and arguments[0] == "analyse" and len(arguments) == 3:
            image, out = arguments[1], arguments[2]
            os.makedirs(out, exist_ok=True)
            with open(image, "rb") as handle:
                fstype = kind(handle, 0)
            tree = out + ".tree"
            if unpack_tree(image, fstype, tree):
                subprocess.run(["chmod", "-R", "u+rwX", tree], capture_output=True)
                if not is_system(tree):
                    subprocess.run(["rm", "-rf", tree])
                    with open(os.path.join(out, "not-a-system"), "w") as handle:
                        handle.write("no C library or dynamic loader in /lib or /usr/lib\n")
                    print("rip: that partition holds no system", file=sys.stderr)
                    return 3
                keep(tree, out)
                subprocess.run(["chmod", "-R", "u+w", tree], capture_output=True)
                subprocess.run(["rm", "-rf", tree])
            else:
                print(f"rip: the rootfs is {fstype}, which rip cannot read yet; the base image is still made", file=sys.stderr)
            lines = report(out, fstype)
            with open(os.path.join(out, "report.txt"), "w") as handle:
                handle.write("\n".join(lines) + "\n")
            print("\n".join(lines))
        else:
            print("rip.py probe SOURCE [ROOTFS] | trial STOCK.img ROOTFS OUTPUT.img [PARTITION] | plan SOURCE [ROOTFS] | boot SOURCE OUTPUT | analyse ROOTFS-IMAGE OUTPUT | scrub HEAD ROOTFS-OFFSET [PART FILE]", file=sys.stderr)
            return 2
    except (basekit.KitError, basekit.headtool.LayoutError, OSError, ValueError, struct.error, subprocess.CalledProcessError) as error:
        print(f"rip: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

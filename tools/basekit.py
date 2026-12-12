import hashlib
import json
import lzma
import os
import shutil
import re
import struct
import subprocess
import sys
import tempfile
import uuid
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "release", "script"))
import image as headtool

SECTOR = 512
LAYOUT = "layout.json"
XZ = [{"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME}]


class KitError(Exception):
    pass


def guid(raw):
    return str(uuid.UUID(bytes_le=bytes(raw)))


def guid_bytes(text):
    return uuid.UUID(text).bytes_le


def slug(label, number):
    clean = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in label).strip("-").lower()
    return f"{number:02d}-{clean or 'part'}"


def read_mbr(path, mbr):
    if mbr[510:512] != b"\x55\xaa":
        raise KitError(f"{path} has neither a GPT nor an MBR partition table")
    partitions = []
    for index in range(4):
        entry = mbr[446 + 16 * index:462 + 16 * index]
        first, count = struct.unpack_from("<II", entry, 8)
        if entry[4] == 0 or count == 0:
            continue
        if entry[4] in (0x05, 0x0F, 0x85):
            raise KitError(f"{path} uses an extended MBR partition, which basekit does not read")
        partitions.append({"number": index + 1, "label": "", "type": f"{entry[4]:02x}", "active": entry[0] == 0x80,
                           "first_lba": first, "last_lba": first + count - 1, "entry": entry.hex()})
    return {"scheme": "mbr", "mbr": mbr.hex()}, partitions


def read_table(path):
    with open(path, "rb") as handle:
        mbr = handle.read(SECTOR)
        header = handle.read(SECTOR)
        if header[:8] != b"EFI PART":
            return read_mbr(path, mbr)
        size = struct.unpack_from("<I", header, 12)[0]
        entries_lba, count, entry_size = struct.unpack_from("<QII", header, 72)
        handle.seek(entries_lba * SECTOR)
        entries = handle.read(count * entry_size)
    table = {
        "scheme": "gpt",
        "mbr": mbr.hex(),
        "revision": struct.unpack_from("<I", header, 8)[0],
        "header_size": size,
        "alternate_lba": struct.unpack_from("<Q", header, 32)[0],
        "first_usable_lba": struct.unpack_from("<Q", header, 40)[0],
        "last_usable_lba": struct.unpack_from("<Q", header, 48)[0],
        "disk_guid": guid(header[56:72]),
        "entries_lba": entries_lba,
        "entry_count": count,
        "entry_size": entry_size,
        "header_tail": header[92:size].hex(),
    }
    partitions = []
    for index in range(count):
        entry = entries[index * entry_size:(index + 1) * entry_size]
        if entry[:16] == b"\0" * 16:
            continue
        first, last, attributes = struct.unpack_from("<QQQ", entry, 32)
        partitions.append({
            "number": index + 1,
            "label": entry[56:128].decode("utf-16-le", "replace").split("\0")[0],
            "type": guid(entry[0:16]),
            "guid": guid(entry[16:32]),
            "attributes": attributes,
            "first_lba": first,
            "last_lba": last,
            "label_raw": entry[56:128].hex(),
            "entry_tail": entry[128:].hex(),
        })
    return table, partitions


def build_table(layout):
    table = layout["gpt"]
    if table["scheme"] == "mbr":
        mbr = bytearray.fromhex(table["mbr"])
        mbr[446:510] = bytes(64)
        for part in layout["partitions"]:
            entry = bytearray.fromhex(part["entry"]) if part.get("entry") else bytearray(16)
            entry[0] = 0x80 if part.get("active") else 0
            entry[4] = int(part["type"], 16)
            struct.pack_into("<II", entry, 8, part["first_lba"], part["last_lba"] - part["first_lba"] + 1)
            base = 446 + 16 * (part["number"] - 1)
            mbr[base:base + 16] = entry
        return bytes(mbr), b"", b""
    entries = bytearray(table["entry_count"] * table["entry_size"])
    for part in layout["partitions"]:
        base = (part["number"] - 1) * table["entry_size"]
        entries[base:base + 16] = guid_bytes(part["type"])
        entries[base + 16:base + 32] = guid_bytes(part["guid"])
        struct.pack_into("<QQQ", entries, base + 32, part["first_lba"], part["last_lba"], part["attributes"])
        entries[base + 56:base + 128] = bytes.fromhex(part["label_raw"])
        tail = bytes.fromhex(part["entry_tail"])
        entries[base + 128:base + 128 + len(tail)] = tail
    header = bytearray(table["header_size"])
    header[:8] = b"EFI PART"
    struct.pack_into("<II", header, 8, table["revision"], table["header_size"])
    struct.pack_into("<QQQQ", header, 24, 1, table["alternate_lba"], table["first_usable_lba"], table["last_usable_lba"])
    header[56:72] = guid_bytes(table["disk_guid"])
    struct.pack_into("<QII", header, 72, table["entries_lba"], table["entry_count"], table["entry_size"])
    struct.pack_into("<I", header, 88, zlib.crc32(bytes(entries)) & 0xFFFFFFFF)
    tail = bytes.fromhex(table["header_tail"])
    header[92:92 + len(tail)] = tail
    struct.pack_into("<I", header, 16, zlib.crc32(bytes(header)) & 0xFFFFFFFF)
    return bytes.fromhex(table["mbr"]), bytes(header) + bytes(SECTOR - len(header)), bytes(entries)


GPT_ENTRIES = 128
FAT_TYPES = {"01", "04", "06", "07", "0b", "0c", "0e"}
BASIC_DATA = "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"
LINUX_DATA = "0fc63daf-8483-4772-8e79-3d69d8477de4"


def convert_to_gpt(head, table, partitions, rootfs):
    entry_sectors = GPT_ENTRIES * 128 // SECTOR
    if any(head[SECTOR:(2 + entry_sectors) * SECTOR]):
        return None
    if min(part["first_lba"] for part in partitions) < 2 + entry_sectors:
        return None
    mbr = bytearray.fromhex(table["mbr"])
    seed = uuid.UUID(bytes=hashlib.sha256(bytes(mbr[440:444]) + bytes(mbr[446:510])).digest()[:16])
    converted = []
    userdata = max((part for part in partitions if part["first_lba"] > rootfs["first_lba"]), key=lambda part: part["first_lba"])
    for part in sorted(partitions, key=lambda part: part["first_lba"]):
        if part is rootfs:
            label, kind = "rootfs", LINUX_DATA
        elif part is userdata:
            label, kind = "ROMS", BASIC_DATA
        elif part["type"] in FAT_TYPES:
            label, kind = "BOOT" if not any(p["label"] == "BOOT" for p in converted) else f"part{part['number']}", BASIC_DATA
        else:
            label, kind = f"part{part['number']}", LINUX_DATA if part["type"] == "83" else BASIC_DATA
        converted.append({
            "number": len(converted) + 1,
            "label": label,
            "type": kind,
            "guid": str(uuid.uuid5(seed, f"partition {part['number']}")),
            "attributes": 4 if part.get("active") else 0,
            "first_lba": part["first_lba"],
            "last_lba": part["last_lba"],
            "label_raw": label.encode("utf-16-le").ljust(72, b"\0").hex(),
            "entry_tail": "",
            "source": part["number"],
        })
    last = max(part["last_lba"] for part in converted)
    alternate = last + entry_sectors + 1
    protective = bytearray(mbr)
    protective[446:510] = bytes(64)
    protective[446:462] = bytes([0, 0, 2, 0, 0xEE, 0xFF, 0xFF, 0xFF]) + struct.pack("<II", 1, min(alternate, 0xFFFFFFFF))
    gpt = {
        "scheme": "gpt",
        "mbr": bytes(protective).hex(),
        "revision": 0x00010000,
        "header_size": 92,
        "alternate_lba": alternate,
        "first_usable_lba": 2 + entry_sectors,
        "last_usable_lba": last,
        "disk_guid": str(seed),
        "entries_lba": 2,
        "entry_count": GPT_ENTRIES,
        "entry_size": 128,
        "header_tail": "",
    }
    return gpt, converted


def by_key(partitions, key):
    key = str(key)
    for part in partitions:
        if (key.isdigit() and part["number"] == int(key)) or part["label"].lower() == key.lower():
            return part
    raise KitError(f"no partition {key}")


def compress(source, start, end, path):
    encoder = lzma.LZMACompressor(format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC64, filters=XZ)
    with open(path + ".part", "wb") as handle:
        source.seek(start)
        left = end - start
        while left:
            block = source.read(min(left, 8 << 20))
            if not block:
                raise KitError(f"{path} would run past the end of the image")
            handle.write(encoder.compress(block))
            left -= len(block)
        handle.write(encoder.flush())
    os.replace(path + ".part", path)


def has_data(source, start, end):
    source.seek(start)
    while start < end:
        block = source.read(min(end - start, 8 << 20))
        if not block:
            return False
        if block.strip(b"\0"):
            return True
        start += len(block)
    return False


def split(image, kit, rootfs_key="rootfs", clean=True, keep_mbr=False):
    table, partitions = read_table(image)
    rootfs = by_key(partitions, rootfs_key)
    relabel = table["scheme"] == "gpt" and rootfs["label"].lower() != "rootfs"
    if relabel:
        rootfs["label"] = "rootfs"
        rootfs["label_raw"] = "rootfs".encode("utf-16-le").ljust(72, b"\0").hex()
    after = [part for part in partitions if part["first_lba"] > rootfs["first_lba"]]
    if not after:
        if table["scheme"] != "mbr" or len(partitions) == 4:
            raise KitError("the rootfs partition must be followed by a userdata partition")
        number = next(n for n in range(1, 5) if n not in {part["number"] for part in partitions})
        start = rootfs["last_lba"] + 1
        partitions.append({"number": number, "label": "", "type": "07", "active": False,
                           "first_lba": start, "last_lba": start + 8191, "entry": None})
        after = [partitions[-1]]
    userdata = max(after, key=lambda part: part["first_lba"])
    head_end = rootfs["first_lba"] * SECTOR
    converted_from = None
    work = kit + ".work"
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    temporary = os.path.join(work, "head.img")
    with open(image, "rb") as source, open(temporary, "wb") as target:
        left = head_end
        while left:
            block = source.read(min(left, 8 << 20))
            if not block:
                raise KitError(f"{image} ends before its rootfs partition")
            target.write(block)
            left -= len(block)
    if table["scheme"] == "mbr" and not keep_mbr and os.environ.get("ROUX_BASE_KEEP_MBR") != "1":
        with open(temporary, "rb") as handle:
            start = handle.read((2 + GPT_ENTRIES * 128 // SECTOR) * SECTOR)
        result = convert_to_gpt(start, table, partitions, rootfs)
        if result:
            converted_from = "mbr"
            table, partitions = result
            rootfs = next(part for part in partitions if part["label"] == "rootfs")
            userdata = next(part for part in partitions if part["label"] == "ROMS")
            relabel = True
    if relabel:
        mbr, header, entries = build_table({"gpt": table, "partitions": partitions})
        with open(temporary, "r+b") as handle:
            handle.seek(0)
            handle.write(mbr + header)
            handle.seek(table["entries_lba"] * SECTOR)
            handle.write(entries)
    if clean:
        clean_partitions(temporary, [part for part in partitions if part["first_lba"] < rootfs["first_lba"]])
    head = open(temporary, "rb")
    if table["scheme"] == "mbr":
        table_end = SECTOR
    else:
        table_end = (table["entries_lba"] * SECTOR) + -(-table["entry_count"] * table["entry_size"] // SECTOR) * SECTOR
    before = sorted((part for part in partitions if part["first_lba"] < rootfs["first_lba"]), key=lambda part: part["first_lba"])
    layout = {"gpt": table, "rootfs": rootfs["number"], "userdata": userdata["number"], "regions": [], "partitions": []}
    cursor = table_end
    for part in before:
        offset = part["first_lba"] * SECTOR
        if offset > cursor and has_data(head, cursor, offset):
            name = "loader" if cursor == table_end else f"gap-{cursor}"
            compress(head, cursor, offset, os.path.join(work, name + ".img.xz"))
            layout["regions"].append({"offset": cursor, "size": offset - cursor, "file": name + ".img.xz"})
        end = (part["last_lba"] + 1) * SECTOR
        name = slug(part["label"], part["number"])
        compress(head, offset, end, os.path.join(work, name + ".img.xz"))
        layout["partitions"].append(dict(part, file=name + ".img.xz"))
        cursor = max(cursor, end)
    if head_end > cursor and has_data(head, cursor, head_end):
        name = f"gap-{cursor}"
        compress(head, cursor, head_end, os.path.join(work, name + ".img.xz"))
        layout["regions"].append({"offset": cursor, "size": head_end - cursor, "file": name + ".img.xz"})
    for part in partitions:
        if part["first_lba"] >= rootfs["first_lba"]:
            layout["partitions"].append(dict(part, file=None))
    layout["partitions"].sort(key=lambda part: part["number"])
    digest = hashlib.sha256()
    head.seek(0)
    for block in iter(lambda: head.read(8 << 20), b""):
        digest.update(block)
    head.close()
    layout["head_sha256"] = digest.hexdigest()
    if converted_from:
        layout["converted_from"] = converted_from
    os.remove(temporary)
    with open(os.path.join(work, LAYOUT), "w") as handle:
        json.dump(layout, handle, indent=2)
        handle.write("\n")
    shutil.rmtree(kit, ignore_errors=True)
    os.replace(work, kit)
    return layout


def clean_partitions(path, partitions):
    with open(path, "r+b") as handle:
        for part in partitions:
            offset = part["first_lba"] * SECTOR
            size = (part["last_lba"] - part["first_lba"] + 1) * SECTOR
            if headtool.clear_free(handle, offset, size) == -1:
                raise KitError(f"partition {part['number']} changed while clearing its free space")


def stream_digest(path, packed):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in xz_blocks(handle) if packed else iter(lambda: handle.read(8 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def xz_blocks(handle):
    decoder = lzma.LZMADecompressor()
    pending = b""
    while True:
        if decoder.eof:
            pending = decoder.unused_data + handle.read(1 << 20)
            if not pending.strip(b"\0"):
                return
            decoder = lzma.LZMADecompressor()
        elif decoder.needs_input:
            pending = handle.read(1 << 20)
            if not pending:
                raise lzma.LZMAError("the xz stream ends early")
        else:
            pending = b""
        block = decoder.decompress(pending, 8 << 20)
        if block:
            yield block


def stream_chunk(kit, name, out, offset, limit, sparse_from):
    path = os.path.join(kit, name)
    packed = os.path.exists(path)
    if not packed:
        path = path[:-3] if path.endswith(".xz") else path
    written = 0
    out.seek(offset)
    with open(path, "rb") as handle:
        blocks = xz_blocks(handle) if packed else iter(lambda: handle.read(8 << 20), b"")
        for block in blocks:
            if written + len(block) > limit:
                raise KitError(f"{name} is more than the {limit} bytes it has room for")
            if offset + written >= sparse_from and block.count(0) == len(block):
                out.seek(len(block), os.SEEK_CUR)
            else:
                out.write(block)
            written += len(block)
    return written


def join(kit, output):
    layout = json.load(open(os.path.join(kit, LAYOUT)))
    parts = {part["number"]: part for part in layout["partitions"]}
    rootfs = parts[layout["rootfs"]]
    head_end = rootfs["first_lba"] * SECTOR
    previous = 0
    for part in sorted(layout["partitions"], key=lambda part: part["first_lba"]):
        if part["first_lba"] * SECTOR < previous:
            raise KitError(f"partition {part['number']} ({part['label']}) overlaps the one before it")
        previous = (part["last_lba"] + 1) * SECTOR
    mbr, header, entries = build_table(layout)
    with open(output + ".part", "wb") as handle:
        handle.truncate(head_end)
        handle.write(mbr)
        written = SECTOR
        if header:
            handle.seek(SECTOR)
            handle.write(header)
            handle.seek(layout["gpt"]["entries_lba"] * SECTOR)
            handle.write(entries)
            written = handle.tell()
        for region in layout["regions"]:
            size = stream_chunk(kit, region["file"], handle, region["offset"],
                                min(region["size"], head_end - region["offset"]), written)
            written = max(written, region["offset"] + size)
            if size != region["size"]:
                raise KitError(f"{region['file']} is {size} bytes, but its region is {region['size']}")
        for part in layout["partitions"]:
            if not part["file"]:
                continue
            offset = part["first_lba"] * SECTOR
            size = (part["last_lba"] - part["first_lba"] + 1) * SECTOR
            size = stream_chunk(kit, part["file"], handle, offset, min(size, max(0, head_end - offset)), written)
            written = max(written, offset + size)
    digest = hashlib.sha256()
    with open(output + ".part", "rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            digest.update(block)
    os.replace(output + ".part", output)
    return digest.hexdigest()


def unpack(kit, folder):
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    shutil.copy(os.path.join(kit, LAYOUT), folder)
    for entry in sorted(os.listdir(kit)):
        if entry.endswith(".img.xz"):
            with open(os.path.join(folder, entry[:-3]), "wb") as handle:
                stream_chunk(kit, entry, handle, 0, float("inf"), 0)
                handle.truncate()


def pack(folder, kit):
    changed = []
    layout_new = open(os.path.join(folder, LAYOUT)).read()
    if not os.path.exists(os.path.join(kit, LAYOUT)) or open(os.path.join(kit, LAYOUT)).read() != layout_new:
        os.makedirs(kit, exist_ok=True)
        open(os.path.join(kit, LAYOUT), "w").write(layout_new)
        changed.append(LAYOUT)
    for entry in sorted(os.listdir(folder)):
        if not entry.endswith(".img"):
            continue
        source = os.path.join(folder, entry)
        target = os.path.join(kit, entry + ".xz")
        if os.path.exists(target) and stream_digest(target, True) == stream_digest(source, False):
            continue
        with open(source, "rb") as handle:
            compress(handle, 0, os.path.getsize(source), target)
        changed.append(entry + ".xz")
    return changed


def mtools(*command):
    run = subprocess.run(command, capture_output=True, text=True, env=dict(os.environ, MTOOLS_SKIP_CHECK="1"))
    if run.returncode != 0:
        raise KitError(f"{command[0]} failed: {(run.stderr or run.stdout).strip()}")
    return run.stdout


def bootfs(kit, number, size_mib, label, drop):
    layout = json.load(open(os.path.join(kit, LAYOUT)))
    parts = {part["number"]: part for part in layout["partitions"]}
    part = parts.get(number)
    if not part or not part["file"]:
        raise KitError(f"partition {number} has no image in {kit}")
    if not re.fullmatch(r"[A-Z0-9_ -]{1,11}", label):
        raise KitError(f"{label} is not a FAT volume label")

    sectors = size_mib * 1048576 // SECTOR
    later = [other for other in layout["partitions"] if other["first_lba"] > part["first_lba"]]
    new_last = part["first_lba"] + sectors - 1
    if sectors > part["last_lba"] - part["first_lba"] + 1:
        raise KitError(f"partition {number} is already smaller than {size_mib} MiB")

    with tempfile.TemporaryDirectory(dir=kit) as work:
        old = os.path.join(work, "old.img")
        new = os.path.join(work, "new.img")
        files = os.path.join(work, "files")
        os.makedirs(files)
        with open(old, "wb") as handle:
            stream_chunk(kit, part["file"], handle, 0, float("inf"), 0)
            handle.truncate()

        serial = re.search(r"serial number:\s*([0-9A-Fa-f]{8})", mtools("minfo", "-i", old, "::"))
        if not serial:
            raise KitError(f"no volume serial in partition {number}")
        if mtools("mdir", "-i", old, "-b", "::/").strip():
            mtools("mcopy", "-s", "-n", "-m", "-i", old, "::/*", files)
        for path in drop:
            target = os.path.normpath(os.path.join(files, path.strip("/")))
            if not target.startswith(files + os.sep):
                raise KitError(f"{path} is outside the partition")
            if os.path.isdir(target):
                shutil.rmtree(target)
            elif os.path.exists(target):
                os.remove(target)

        with open(new, "wb") as handle:
            handle.truncate(sectors * SECTOR)
        mtools("mformat", "-i", new, "-T", str(sectors), "-v", label, "-N", serial.group(1).upper(), "::")
        entries = sorted(os.listdir(files))
        if entries:
            mtools("mcopy", "-s", "-m", "-i", new, *[os.path.join(files, entry) for entry in entries], "::/")

        with open(new, "rb") as handle:
            compress(handle, 0, sectors * SECTOR, os.path.join(kit, part["file"]))

    if later:
        shift = min(other["first_lba"] for other in later) - (new_last + 1)
        for other in later:
            other["first_lba"] -= shift
            other["last_lba"] -= shift
    part["last_lba"] = new_last
    with open(os.path.join(kit, LAYOUT), "w") as handle:
        json.dump(layout, handle, indent=2)
        handle.write("\n")
    return part


def name(kit, number, label):
    layout = json.load(open(os.path.join(kit, LAYOUT)))
    table = layout.get("gpt") if isinstance(layout.get("gpt"), dict) else layout
    if table.get("scheme") != "gpt":
        raise KitError(f"{kit} has an MBR table, whose partitions have no names")
    if not label or len(label) > 36:
        raise KitError(f"{label} is not a GPT partition name")
    part = next((p for p in layout["partitions"] if p["number"] == number), None)
    if not part:
        raise KitError(f"{kit} has no partition {number}")
    part["label"] = label
    part["label_raw"] = label.encode("utf-16-le").ljust(72, b"\0").hex()
    with open(os.path.join(kit, LAYOUT), "w") as handle:
        json.dump(layout, handle, indent=2)
        handle.write("\n")
    return part


def record_root(kit, spec_file):
    spec = json.load(open(spec_file)).get("spec", "")
    path = os.path.join(kit, LAYOUT)
    layout = json.load(open(path))
    filesystem = {}
    if spec.startswith("UUID="):
        filesystem["uuid"] = spec[5:].lower()
    elif spec.startswith("LABEL="):
        filesystem["label"] = spec[6:]
    elif spec.startswith("PARTUUID=") and layout["gpt"]["scheme"] == "gpt":
        rootfs = next(part for part in layout["partitions"] if part["number"] == layout["rootfs"])
        wanted = spec[9:].lower()
        try:
            uuid.UUID(wanted)
        except ValueError:
            print(f"basekit: {spec} is an MBR partition id, which GPT cannot keep; change the boot files to UUID= or LABEL=", file=sys.stderr)
            return
        rootfs["guid"] = wanted
    if filesystem:
        layout["rootfs_filesystem"] = filesystem
    with open(path, "w") as handle:
        json.dump(layout, handle, indent=2)
        handle.write("\n")
    if filesystem or spec.startswith("PARTUUID="):
        print(f"basekit: the rootfs keeps {spec} for the stock bootloader")


def main():
    arguments = sys.argv[1:]
    try:
        if len(arguments) in (3, 4) and arguments[0] == "split":
            layout = split(arguments[1], arguments[2], arguments[3] if len(arguments) == 4 else "rootfs")
            print(f"{len(layout['regions'])} raw regions and {sum(1 for p in layout['partitions'] if p['file'])} partitions in {arguments[2]}")
        elif len(arguments) == 5 and arguments[0] == "from-rip":
            _, head, kit, partition, metadata = arguments
            if os.path.lexists(kit):
                raise KitError(f"{kit} already exists")
            with open(metadata) as handle:
                spec = json.load(handle).get("spec", "")
            with tempfile.TemporaryDirectory(dir=os.path.dirname(kit)) as stage:
                prepared = os.path.join(stage, "kit")
                split(head, prepared, partition, keep_mbr=bool(re.fullmatch(r"PARTUUID=[0-9a-fA-F]{8}-[0-9a-fA-F]{2}", spec)))
                record_root(prepared, metadata)
                os.rename(prepared, kit)
        elif len(arguments) == 3 and arguments[0] == "join":
            print(join(arguments[1], arguments[2]))
        elif len(arguments) == 3 and arguments[0] == "root":
            record_root(arguments[1], arguments[2])
        elif len(arguments) == 3 and arguments[0] == "unpack":
            unpack(arguments[1], arguments[2])
        elif len(arguments) >= 5 and arguments[0] == "bootfs":
            part = bootfs(arguments[1], int(arguments[2]), int(arguments[3]), arguments[4], arguments[5:])
            print(f"partition {part['number']} is {(part['last_lba'] - part['first_lba'] + 1) * SECTOR // 1048576} MiB, labelled {arguments[4]}")
        elif len(arguments) == 4 and arguments[0] == "name":
            part = name(arguments[1], int(arguments[2]), arguments[3])
            print(f"partition {part['number']} is named {part['label']}")
        elif len(arguments) == 3 and arguments[0] == "pack":
            changed = pack(arguments[1], arguments[2])
            print("\n".join(changed) if changed else "nothing changed")
        else:
            print("basekit.py split IMAGE KIT [ROOTFS] | join KIT HEAD | unpack KIT FOLDER | pack FOLDER KIT | bootfs KIT PART MIB LABEL [DROP]... | name KIT PART NAME", file=sys.stderr)
            return 2
    except (KitError, headtool.LayoutError, OSError, ValueError, KeyError) as error:
        print(f"basekit: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

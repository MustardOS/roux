import hashlib
import json
import lzma
import os
import shutil
import struct
import sys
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


def compress(data, path):
    with open(path + ".part", "wb") as handle:
        handle.write(lzma.compress(data, format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC64, filters=XZ))
    os.replace(path + ".part", path)


def split(image, kit, rootfs_key="rootfs", clean=True):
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
    if table["scheme"] == "mbr" and os.environ.get("ROUX_BASE_KEEP_MBR") != "1":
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
    with open(temporary, "rb") as handle:
        head = handle.read()
    if table["scheme"] == "mbr":
        table_end = SECTOR
    else:
        table_end = (table["entries_lba"] * SECTOR) + -(-table["entry_count"] * table["entry_size"] // SECTOR) * SECTOR
    before = sorted((part for part in partitions if part["first_lba"] < rootfs["first_lba"]), key=lambda part: part["first_lba"])
    layout = {"gpt": table, "rootfs": rootfs["number"], "userdata": userdata["number"], "regions": [], "partitions": []}
    cursor = table_end
    for part in before:
        offset = part["first_lba"] * SECTOR
        if offset > cursor and head[cursor:offset].strip(b"\0"):
            name = "loader" if cursor == table_end else f"gap-{cursor}"
            compress(head[cursor:offset], os.path.join(work, name + ".img.xz"))
            layout["regions"].append({"offset": cursor, "size": offset - cursor, "file": name + ".img.xz"})
        end = (part["last_lba"] + 1) * SECTOR
        name = slug(part["label"], part["number"])
        compress(head[offset:end], os.path.join(work, name + ".img.xz"))
        layout["partitions"].append(dict(part, file=name + ".img.xz"))
        cursor = max(cursor, end)
    if head_end > cursor and head[cursor:head_end].strip(b"\0"):
        name = f"gap-{cursor}"
        compress(head[cursor:head_end], os.path.join(work, name + ".img.xz"))
        layout["regions"].append({"offset": cursor, "size": head_end - cursor, "file": name + ".img.xz"})
    for part in partitions:
        if part["first_lba"] >= rootfs["first_lba"]:
            layout["partitions"].append(dict(part, file=None))
    layout["partitions"].sort(key=lambda part: part["number"])
    layout["head_sha256"] = hashlib.sha256(head).hexdigest()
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
            handle.seek(offset)
            data = handle.read(size)
            end = headtool.android_end(data)
            if end is not None:
                ranges = [(end, len(data))] if end < len(data) else []
            else:
                ranges = headtool.fat_free(data)
                if ranges is None:
                    found = headtool.env_size(data)
                    ranges = [(found, len(data))] if found else []
            ranges = [(start, stop) for start, stop in ranges if data[start:stop].strip(b"\0")]
            if not ranges:
                continue
            before = headtool.kept(data, ranges)
            for start, stop in ranges:
                handle.seek(offset + start)
                headtool.zeros(stop - start, handle)
            handle.flush()
            handle.seek(offset)
            if headtool.kept(handle.read(size), ranges) != before:
                raise KitError(f"partition {part['number']} changed while clearing its free space")


def chunk(kit, name):
    path = os.path.join(kit, name)
    if os.path.exists(path):
        with open(path, "rb") as handle:
            return lzma.decompress(handle.read())
    raw = path[:-3] if path.endswith(".xz") else path
    with open(raw, "rb") as handle:
        return handle.read()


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
    data = bytearray(head_end)
    data[0:SECTOR] = mbr
    if header:
        data[SECTOR:2 * SECTOR] = header
        start = layout["gpt"]["entries_lba"] * SECTOR
        data[start:start + len(entries)] = entries
    for region in layout["regions"]:
        blob = chunk(kit, region["file"])
        if len(blob) != region["size"]:
            raise KitError(f"{region['file']} is {len(blob)} bytes, but its region is {region['size']}")
        data[region["offset"]:region["offset"] + len(blob)] = blob
    for part in layout["partitions"]:
        if not part["file"]:
            continue
        blob = chunk(kit, part["file"])
        size = (part["last_lba"] - part["first_lba"] + 1) * SECTOR
        if len(blob) > size:
            raise KitError(f"{part['file']} is {len(blob)} bytes, more than partition {part['label']} holds ({size})")
        offset = part["first_lba"] * SECTOR
        data[offset:offset + len(blob)] = blob
    with open(output + ".part", "wb") as handle:
        handle.write(data)
    os.replace(output + ".part", output)
    return hashlib.sha256(data).hexdigest()


def unpack(kit, folder):
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    shutil.copy(os.path.join(kit, LAYOUT), folder)
    for entry in sorted(os.listdir(kit)):
        if entry.endswith(".img.xz"):
            with open(os.path.join(folder, entry[:-3]), "wb") as handle:
                handle.write(chunk(kit, entry))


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
        raw = open(os.path.join(folder, entry), "rb").read()
        target = os.path.join(kit, entry + ".xz")
        if os.path.exists(target) and chunk(kit, entry + ".xz") == raw:
            continue
        compress(raw, target)
        changed.append(entry + ".xz")
    return changed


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
        elif len(arguments) == 3 and arguments[0] == "join":
            print(join(arguments[1], arguments[2]))
        elif len(arguments) == 3 and arguments[0] == "root":
            record_root(arguments[1], arguments[2])
        elif len(arguments) == 3 and arguments[0] == "unpack":
            unpack(arguments[1], arguments[2])
        elif len(arguments) == 3 and arguments[0] == "pack":
            changed = pack(arguments[1], arguments[2])
            print("\n".join(changed) if changed else "nothing changed")
        else:
            print("basekit.py split IMAGE KIT [ROOTFS] | join KIT HEAD | unpack KIT FOLDER | pack FOLDER KIT", file=sys.stderr)
            return 2
    except (KitError, headtool.LayoutError, OSError, ValueError, KeyError) as error:
        print(f"basekit: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

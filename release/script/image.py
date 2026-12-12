#!/usr/bin/env python3
"""Read the GPT of a device head image and assemble full release images.

    image.py locate HEAD NUMBER|LABEL
    image.py check HEAD ROOTFS USERDATA
    image.py size HEAD
    image.py resize HEAD BYTES
    image.py stream HEAD ROOTFS USERDATA
    image.py assemble HEAD ROOTFS USERDATA OUTPUT
    image.py split IMAGE HEAD [USERDATA]
    image.py clean HEAD
    image.py journal ROOTFS

A head image holds everything before the rootfs partition. GPT heads find the rootfs by
its name; MBR heads have no names, so the rootfs is the partition before userdata. The rootfs comes
from the specialised rootfs image, the last partition from the shared
userdata image, and the backup GPT is rebuilt from the primary table.
"""

import fcntl
import hashlib
import mmap
import os
import re
import subprocess
import struct
import sys
import zlib

SECTOR = 512
CHUNK = 8 * 1024 * 1024
FICLONERANGE = 0x4020940D


class LayoutError(Exception):
    pass


def read_mbr(path):
    with open(path, "rb") as image:
        mbr = image.read(SECTOR)
    if mbr[510:512] != b"\x55\xaa":
        raise LayoutError(f"{path} has neither a GPT nor an MBR")
    partitions = []
    for index in range(4):
        entry = mbr[446 + 16 * index:462 + 16 * index]
        first, count = struct.unpack_from("<II", entry, 8)
        if entry[4] and count:
            partitions.append({"number": index + 1, "first": first, "last": first + count - 1, "label": "",
                               "offset": first * SECTOR, "size": count * SECTOR})
    ordered = sorted(partitions, key=lambda partition: partition["first"])
    if len(ordered) >= 2:
        ordered[-2]["label"] = "rootfs"
    return {"scheme": "mbr", "mbr": mbr, "partitions": partitions}


def read_gpt(path):
    with open(path, "rb") as image:
        image.seek(SECTOR)
        header = image.read(SECTOR)
        if header[:8] != b"EFI PART":
            return read_mbr(path)
        header_size = struct.unpack_from("<I", header, 12)[0]
        alternate_lba = struct.unpack_from("<Q", header, 32)[0]
        entries_lba, count, entry_size = struct.unpack_from("<QII", header, 72)
        image.seek(entries_lba * SECTOR)
        entries = image.read(count * entry_size)
    if len(entries) != count * entry_size:
        raise LayoutError(f"{path} has a truncated partition table")
    partitions = []
    for index in range(count):
        entry = entries[index * entry_size:(index + 1) * entry_size]
        if entry[:16] == b"\0" * 16:
            continue
        first, last = struct.unpack_from("<QQ", entry, 32)
        label = entry[56:128].decode("utf-16-le", "replace").split("\0")[0]
        partitions.append({"number": index + 1, "first": first, "last": last, "label": label,
                           "offset": first * SECTOR, "size": (last - first + 1) * SECTOR})
    return {"scheme": "gpt", "header": header[:header_size], "entries": entries, "alternate": alternate_lba,
            "entry_sectors": -(-len(entries) // SECTOR), "partitions": partitions}


def find(gpt, key):
    for partition in gpt["partitions"]:
        if key.isdigit() and partition["number"] == int(key):
            return partition
        if not key.isdigit() and partition["label"].lower() == key.lower():
            return partition
    raise LayoutError(f"partition {key} not found")


def layout(head_path):
    gpt = read_gpt(head_path)
    rootfs = find(gpt, "rootfs")
    last = max(gpt["partitions"], key=lambda partition: partition["first"])
    if last is rootfs:
        raise LayoutError("rootfs is the last partition, there is no userdata partition")
    if gpt["scheme"] == "mbr":
        disk_size = last["offset"] + last["size"]
        if rootfs["offset"] + rootfs["size"] > last["offset"]:
            raise LayoutError("the rootfs overlaps the userdata partition")
        return gpt, rootfs, last, disk_size, disk_size
    disk_size = (gpt["alternate"] + 1) * SECTOR
    backup_entries = (gpt["alternate"] - gpt["entry_sectors"]) * SECTOR
    if rootfs["offset"] + rootfs["size"] > last["offset"] or last["offset"] + last["size"] > backup_entries:
        raise LayoutError("partitions overlap the backup GPT")
    return gpt, rootfs, last, disk_size, backup_entries


def resize(head_path, rootfs_bytes):
    rootfs_bytes = int(rootfs_bytes)
    if rootfs_bytes <= 0 or rootfs_bytes % (1024 * 1024):
        raise LayoutError("the rootfs size must be a whole number of MiB")
    gpt, rootfs, last, disk_size, backup_entries = layout(head_path)
    if last["first"] != rootfs["last"] + 1:
        raise LayoutError("the last partition does not follow the rootfs, so it cannot be moved")
    delta = rootfs_bytes // SECTOR - (rootfs["last"] - rootfs["first"] + 1)
    if delta == 0:
        return 0
    if gpt["scheme"] == "mbr":
        mbr = bytearray(gpt["mbr"])
        for partition, first_shift in ((rootfs, 0), (last, delta)):
            base = 446 + 16 * (partition["number"] - 1)
            first, count = struct.unpack_from("<II", mbr, base + 8)
            struct.pack_into("<II", mbr, base + 8, first + first_shift, count + (delta if partition is rootfs else 0))
        with open(head_path, "r+b") as image:
            image.write(bytes(mbr))
            image.flush()
            os.fsync(image.fileno())
        return delta * SECTOR
    header = bytearray(gpt["header"])
    entries = bytearray(gpt["entries"])
    entry_size = struct.unpack_from("<I", header, 84)[0]
    for partition, first_shift in ((rootfs, 0), (last, delta)):
        base = (partition["number"] - 1) * entry_size
        first, end = struct.unpack_from("<QQ", entries, base + 32)
        struct.pack_into("<QQ", entries, base + 32, first + first_shift, end + delta)
    alternate = gpt["alternate"] + delta
    struct.pack_into("<Q", header, 32, alternate)
    struct.pack_into("<Q", header, 48, struct.unpack_from("<Q", header, 48)[0] + delta)
    struct.pack_into("<I", header, 88, zlib.crc32(bytes(entries)) & 0xFFFFFFFF)
    struct.pack_into("<I", header, 16, 0)
    struct.pack_into("<I", header, 16, zlib.crc32(bytes(header)) & 0xFFFFFFFF)
    entries_lba = struct.unpack_from("<Q", header, 72)[0]
    with open(head_path, "r+b") as image:
        image.seek(0)
        mbr = bytearray(image.read(SECTOR))
        if mbr[510:512] == b"\x55\xaa" and mbr[450] == 0xEE:
            struct.pack_into("<I", mbr, 458, min(alternate, 0xFFFFFFFF))
            image.seek(0)
            image.write(mbr)
        image.seek(SECTOR)
        image.write(bytes(header))
        image.seek(entries_lba * SECTOR)
        image.write(bytes(entries))
        image.flush()
        os.fsync(image.fileno())
    return delta * SECTOR


def check(head_path, rootfs_path, userdata_path):
    gpt, rootfs, last, disk_size, backup_entries = layout(head_path)
    head_size = os.path.getsize(head_path)
    if head_size != rootfs["offset"]:
        raise LayoutError(f"head is {head_size} bytes but the rootfs partition starts at {rootfs['offset']}")
    rootfs_size = os.path.getsize(rootfs_path)
    if rootfs_size != rootfs["size"]:
        raise LayoutError(f"rootfs image is {rootfs_size} bytes but the partition is {rootfs['size']}")
    userdata_size = os.path.getsize(userdata_path)
    if userdata_size > last["size"]:
        raise LayoutError(f"userdata image is {userdata_size} bytes but the partition is {last['size']}")
    return gpt, rootfs, last, disk_size, backup_entries


def backup_header(gpt):
    header = bytearray(gpt["header"])
    struct.pack_into("<Q", header, 24, gpt["alternate"])
    struct.pack_into("<Q", header, 32, 1)
    struct.pack_into("<Q", header, 72, gpt["alternate"] - gpt["entry_sectors"])
    struct.pack_into("<I", header, 16, 0)
    struct.pack_into("<I", header, 16, zlib.crc32(bytes(header)) & 0xFFFFFFFF)
    return bytes(header) + b"\0" * (SECTOR - len(header))


def copy(source, offset, length, output):
    with open(source, "rb") as handle:
        handle.seek(offset)
        left = length
        while left:
            block = handle.read(min(CHUNK, left))
            if not block:
                raise LayoutError(f"{source} ended early")
            output.write(block)
            left -= len(block)


def zeros(length, output):
    block = b"\0" * CHUNK
    while length:
        step = min(CHUNK, length)
        output.write(block[:step])
        length -= step


def stream(head_path, rootfs_path, userdata_path, output, rootfs_offset=0):
    gpt, rootfs, last, disk_size, backup_entries = layout(head_path)
    copy(head_path, 0, rootfs["offset"], output)
    copy(rootfs_path, rootfs_offset, rootfs["size"], output)
    zeros(last["offset"] - rootfs["offset"] - rootfs["size"], output)
    userdata_size = os.path.getsize(userdata_path)
    copy(userdata_path, 0, userdata_size, output)
    zeros(last["size"] - userdata_size, output)
    zeros(backup_entries - last["offset"] - last["size"], output)
    if gpt["scheme"] == "gpt":
        output.write(gpt["entries"] + b"\0" * (gpt["entry_sectors"] * SECTOR - len(gpt["entries"])))
        output.write(backup_header(gpt))
    return disk_size


def sectors(size, page):
    return -(-size // page)


def android_end(data):
    if data[:8] != b"ANDROID!":
        return None
    kernel, ramdisk, second = (struct.unpack_from("<I", data, offset)[0] for offset in (8, 16, 24))
    page = struct.unpack_from("<I", data, 36)[0]
    version = struct.unpack_from("<I", data, 40)[0]
    total = 1 + sectors(kernel, page) + sectors(ramdisk, page) + sectors(second, page)
    if version >= 1:
        total += sectors(struct.unpack_from("<I", data, 1632)[0], page)
    if version >= 2:
        total += sectors(struct.unpack_from("<I", data, 1648)[0], page)
    return total * page


def fat_free(data):
    if len(data) < 512 or data[510:512] != b"\x55\xaa":
        return None
    bytes_per_sector = struct.unpack_from("<H", data, 11)[0]
    per_cluster = data[13]
    reserved = struct.unpack_from("<H", data, 14)[0]
    fats = data[16]
    root_entries = struct.unpack_from("<H", data, 17)[0]
    total = struct.unpack_from("<H", data, 19)[0] or struct.unpack_from("<I", data, 32)[0]
    fat_size = struct.unpack_from("<H", data, 22)[0] or struct.unpack_from("<I", data, 36)[0]
    if bytes_per_sector not in (512, 1024, 2048, 4096) or not per_cluster or not fats or not fat_size:
        return None
    data_start = reserved + fats * fat_size + (root_entries * 32 + bytes_per_sector - 1) // bytes_per_sector
    clusters = (total - data_start) // per_cluster
    table = data[reserved * bytes_per_sector:(reserved + fat_size) * bytes_per_sector]
    if clusters < 4085:
        entry = lambda n: (struct.unpack_from("<H", table, n + n // 2)[0] >> (4 if n & 1 else 0)) & 0xFFF
    elif clusters < 65525:
        entry = lambda n: struct.unpack_from("<H", table, n * 2)[0]
    else:
        entry = lambda n: struct.unpack_from("<I", table, n * 4)[0] & 0x0FFFFFFF
    size = per_cluster * bytes_per_sector
    ranges = []
    for number in range(2, clusters + 2):
        if entry(number) == 0:
            start = (data_start + (number - 2) * per_cluster) * bytes_per_sector
            if ranges and ranges[-1][1] == start:
                ranges[-1][1] = start + size
            else:
                ranges.append([start, start + size])
    return ranges


def env_size(data):
    stored = struct.unpack_from("<I", data, 0)[0]
    for size in (0x2000, 0x4000, 0x8000, 0x10000, 0x20000, 0x40000, 0x80000, 0x100000):
        if size <= len(data) and zlib.crc32(data[4:size]) & 0xFFFFFFFF == stored:
            return size
    return None


def has_data(data, start, end):
    for at in range(start, end, CHUNK):
        if data[at:min(end, at + CHUNK)].tobytes().strip(b"\0"):
            return True
    return False


def kept(handle, offset, size, ranges):
    ranges = sorted(ranges)
    digest = hashlib.sha256()
    first = 0
    position = 0
    handle.seek(offset)
    while position < size:
        block = bytearray(handle.read(min(CHUNK, size - position)))
        if not block:
            raise LayoutError("the image ended inside a partition")
        stop = position + len(block)
        while first < len(ranges) and ranges[first][1] <= position:
            first += 1
        for start, end in ranges[first:]:
            if start >= stop:
                break
            start, end = max(start, position), min(end, stop)
            block[start - position:end - position] = bytes(end - start)
        digest.update(block)
        position = stop
    return digest.hexdigest()


def free_ranges(handle, offset, size):
    base = offset - offset % mmap.ALLOCATIONGRANULARITY
    with mmap.mmap(handle.fileno(), offset - base + size, access=mmap.ACCESS_READ, offset=base) as mapped:
        view = memoryview(mapped)
        data = view[offset - base:offset - base + size]
        try:
            end = android_end(data)
            if end is not None:
                ranges = [(end, size)] if end < size else []
            else:
                ranges = fat_free(data)
                if ranges is None:
                    found = env_size(data)
                    ranges = [(found, size)] if found else []
            return [(start, end) for start, end in ranges if has_data(data, start, end)]
        finally:
            data.release()
            view.release()


def clear_free(handle, offset, size):
    ranges = free_ranges(handle, offset, size)
    if not ranges:
        return None
    before = kept(handle, offset, size, ranges)
    for start, end in ranges:
        handle.seek(offset + start)
        zeros(end - start, handle)
    handle.flush()
    if kept(handle, offset, size, ranges) != before:
        return -1
    return sum(end - start for start, end in ranges)


def clean(head_path):
    gpt = read_gpt(head_path)
    rootfs = find(gpt, "rootfs")
    cleared = 0
    with open(head_path, "r+b") as handle:
        for partition in gpt["partitions"]:
            if partition["offset"] >= rootfs["offset"]:
                continue
            result = clear_free(handle, partition["offset"], partition["size"])
            if result == -1:
                raise LayoutError(f"partition {partition['label']} changed while clearing free space")
            cleared += result or 0
    return cleared


def clone(source, source_offset, length, output, output_offset):
    with open(source, "rb") as handle:
        try:
            fcntl.ioctl(output.fileno(), FICLONERANGE,
                        struct.pack("<qQQQ", handle.fileno(), source_offset, length, output_offset))
            return True
        except OSError:
            pass
    output.seek(output_offset)
    with open(source, "rb") as handle:
        handle.seek(source_offset)
        left = length
        while left:
            block = handle.read(min(CHUNK, left))
            if not block:
                raise LayoutError(f"{source} ended early")
            if block.strip(b"\0"):
                output.write(block)
            else:
                output.seek(len(block), 1)
            left -= len(block)
    return False


def assemble(head_path, rootfs_path, userdata_path, output_path):
    gpt, rootfs, last, disk_size, backup_entries = check(head_path, rootfs_path, userdata_path)
    temporary = output_path + ".partial"
    with open(temporary, "wb") as output:
        output.truncate(disk_size)
        clone(head_path, 0, rootfs["offset"], output, 0)
        clone(rootfs_path, 0, rootfs["size"], output, rootfs["offset"])
        output.seek(last["offset"])
        copy(userdata_path, 0, os.path.getsize(userdata_path), output)
        if gpt["scheme"] == "gpt":
            output.seek(backup_entries)
            output.write(gpt["entries"] + b"\0" * (gpt["entry_sectors"] * SECTOR - len(gpt["entries"])))
            output.write(backup_header(gpt))
        output.flush()
        os.fsync(output.fileno())
    os.replace(temporary, output_path)
    return disk_size


def clear_journal(path):
    with open(path, "r+b") as handle:
        handle.seek(1024)
        superblock = handle.read(1024)
        if struct.unpack_from("<H", superblock, 56)[0] != 0xEF53:
            raise LayoutError(f"{path} is not an ext4 filesystem")
        block = 1024 << struct.unpack_from("<I", superblock, 24)[0]
        compat, incompat = struct.unpack_from("<II", superblock, 92)
        if not compat & 0x4:
            return 0
        if incompat & 0x4:
            raise LayoutError(f"{path} has a journal that needs recovery")
        if struct.unpack_from("<I", superblock, 224)[0] != 8:
            raise LayoutError(f"{path} keeps its journal outside inode 8")
        listing = subprocess.run(["debugfs", "-R", "stat <8>", path], capture_output=True, text=True).stdout
        extents = [(int(start), int(end), int(physical)) for start, end, physical, _ in
                   re.findall(r"\((\d+)-(\d+)\):(\d+)-(\d+)", listing)]
        if not extents or extents[0][0] != 0:
            raise LayoutError(f"{path} has an unexpected journal layout")
        handle.seek(extents[0][2] * block)
        journal = handle.read(1024)
        if struct.unpack_from(">I", journal, 0)[0] != 0xC03B3998:
            raise LayoutError(f"{path} has no journal superblock")
        if struct.unpack_from(">I", journal, 28)[0] != 0:
            raise LayoutError(f"{path} has a journal that is not clean")
        cleared = 0
        for start, end, physical in extents:
            for index in range(end - start + 1):
                if start + index == 0:
                    continue
                handle.seek((physical + index) * block)
                handle.write(bytes(block))
                cleared += block
        handle.flush()
        os.fsync(handle.fileno())
    return cleared


def split(image_path, head_path, userdata_path=None):
    gpt = read_gpt(image_path)
    rootfs = find(gpt, "rootfs")
    last = max(gpt["partitions"], key=lambda partition: partition["first"])
    with open(head_path, "wb") as output:
        copy(image_path, 0, rootfs["offset"], output)
    if userdata_path:
        with open(userdata_path, "wb") as output:
            copy(image_path, last["offset"], last["size"], output)


def main():
    arguments = sys.argv[1:]
    try:
        if len(arguments) == 3 and arguments[0] == "locate":
            partition = find(read_gpt(arguments[1]), arguments[2])
            print(partition["offset"], partition["size"])
        elif len(arguments) == 4 and arguments[0] == "check":
            check(*arguments[1:])
        elif len(arguments) == 3 and arguments[0] == "resize":
            print(resize(arguments[1], arguments[2]))
        elif len(arguments) == 2 and arguments[0] == "size":
            print(layout(arguments[1])[3])
        elif len(arguments) == 4 and arguments[0] == "stream":
            check(*arguments[1:])
            stream(*arguments[1:], sys.stdout.buffer)
            sys.stdout.buffer.flush()
        elif len(arguments) == 5 and arguments[0] == "assemble":
            print(assemble(*arguments[1:]))
        elif len(arguments) == 2 and arguments[0] == "journal":
            print(clear_journal(arguments[1]))
        elif len(arguments) == 2 and arguments[0] == "clean":
            print(clean(arguments[1]))
        elif len(arguments) in (3, 4) and arguments[0] == "split":
            split(*arguments[1:])
        else:
            print(__doc__.strip(), file=sys.stderr)
            return 2
    except (LayoutError, OSError) as error:
        print(f"image.py: {error}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

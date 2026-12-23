#!/usr/bin/env python3
"""Keep the Rockchip resource partition's rk-kernel.dtb in step with the device package.

Rockchip U-Boot brings the panel up from rk-kernel.dtb in the "resource"
partition. The supplied DTB may intentionally differ from the kernel's boot
partition copy when initial panel power-up and Linux handoff need distinct
sequencing.

    rkresource.py IMAGE DTB

Exits 0 when the image has no resource partition or is already up to date.
"""

import hashlib
import struct
import sys

SECTOR = 512
ENTRY_NAME = "rk-kernel.dtb"


def find_partition(image, name):
    image.seek(SECTOR)
    header = image.read(92)
    if header[:8] != b"EFI PART":
        return None
    entries_lba, count, size = struct.unpack_from("<QII", header, 72)
    image.seek(entries_lba * SECTOR)
    table = image.read(count * size)
    for i in range(count):
        entry = table[i * size:(i + 1) * size]
        if entry[:16] == b"\0" * 16:
            continue
        first, last = struct.unpack_from("<QQ", entry, 32)
        label = entry[56:128].decode("utf-16-le").split("\0")[0]
        if label == name:
            return first * SECTOR, (last - first + 1) * SECTOR
    return None


def main():
    if len(sys.argv) != 3:
        print(__doc__.strip(), file=sys.stderr)
        return 2

    image_path, dtb_path = sys.argv[1:]
    dtb = open(dtb_path, "rb").read()

    with open(image_path, "r+b") as image:
        partition = find_partition(image, "resource")
        if partition is None:
            print("\t- No resource partition, skipping U-Boot device tree")
            return 0
        base, length = partition

        image.seek(base)
        header = image.read(SECTOR)
        if header[:4] != b"RSCE":
            print("Resource partition has no RSCE header", file=sys.stderr)
            return 1
        table_block, entry_blocks = header[9], header[10]

        entries = []
        index = 0
        while True:
            offset = base + (table_block + index * entry_blocks) * SECTOR
            image.seek(offset)
            entry = image.read(entry_blocks * SECTOR)
            if entry[:4] != b"ENTR":
                break
            name = entry[4:224].split(b"\0")[0].decode()
            hash_size, block, size = struct.unpack_from("<III", entry, 256)
            entries.append((name, offset, entry, hash_size, block, size))
            index += 1

        target = next((e for e in entries if e[0] == ENTRY_NAME), None)
        if target is None:
            print("Resource partition has no %s entry" % ENTRY_NAME, file=sys.stderr)
            return 1
        name, entry_offset, entry, hash_size, block, size = target

        following = [e[4] for e in entries if e[4] > block]
        end_block = min(following) if following else length // SECTOR
        capacity = (end_block - block) * SECTOR

        image.seek(base + block * SECTOR)
        if size == len(dtb) and image.read(size) == dtb:
            print("\t- U-Boot device tree already matches the package")
            return 0

        if len(dtb) > capacity:
            print("Package dtb is %d bytes but the resource slot holds %d" % (len(dtb), capacity),
                  file=sys.stderr)
            return 1

        image.seek(base + block * SECTOR)
        image.write(dtb + b"\0" * (capacity - len(dtb)))

        entry = bytearray(entry)
        struct.pack_into("<I", entry, 264, len(dtb))
        if hash_size == 20:
            entry[224:244] = hashlib.sha1(dtb).digest()
        elif hash_size == 32:
            entry[224:256] = hashlib.sha256(dtb).digest()
        elif hash_size:
            print("Unsupported resource hash size %d" % hash_size, file=sys.stderr)
            return 1
        image.seek(entry_offset)
        image.write(entry)

    print("\t- Updated the U-Boot device tree in the resource partition")
    return 0


if __name__ == "__main__":
    sys.exit(main())

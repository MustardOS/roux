import gzip
import hashlib
import io
import json
import os
import struct
import sys
import zlib


def fail(message):
    print(f"bootimg: {message}", file=sys.stderr)
    raise SystemExit(1)


def align(value, page):
    return -(-value // page) * page


def read_image(path):
    data = open(path, "rb").read()
    if data[:8] != b"ANDROID!":
        fail(f"{path} is not an Android boot image")
    version = struct.unpack_from("<I", data, 40)[0]
    if version > 2:
        fail(f"{path} is a version {version} boot image; only versions 0 to 2 are handled")
    kernel_size, kernel_addr, ramdisk_size, ramdisk_addr, second_size, second_addr, tags_addr, page = struct.unpack_from("<8I", data, 8)
    sections = {"kernel": [kernel_size], "ramdisk": [ramdisk_size], "second": [second_size]}
    offset = page
    order = ["kernel", "ramdisk", "second"]
    extra = {}
    if version >= 1:
        recovery_size, recovery_offset, header_size = struct.unpack_from("<IQI", data, 1632)
        sections["recovery_dtbo"] = [recovery_size]
        order.append("recovery_dtbo")
        extra["recovery"] = recovery_offset
    if version == 2:
        dtb_size, dtb_addr = struct.unpack_from("<IQ", data, 1648)
        sections["dtb"] = [dtb_size]
        order.append("dtb")
        extra["dtb_addr"] = dtb_addr
    for name in order:
        size = sections[name][0]
        sections[name].append(data[offset:offset + size])
        offset += align(size, page)
    return data, version, page, order, sections


def unpack_ramdisk(blob):
    if blob[:2] == b"\x1f\x8b":
        return zlib.decompressobj(31).decompress(blob), "gzip"
    if blob[:6] == b"070701":
        return blob, "none"
    fail("the ramdisk is not gzip or a plain newc archive")


def parse_cpio(data):
    entries = []
    pos = 0
    while pos + 110 <= len(data):
        if data[pos:pos + 6] not in (b"070701", b"070702"):
            fail("unexpected data in the ramdisk archive")
        fields = [int(data[pos + 6 + 8 * i:pos + 14 + 8 * i], 16) for i in range(13)]
        name_size, file_size = fields[11], fields[6]
        name = data[pos + 110:pos + 110 + name_size - 1]
        pos = (pos + 110 + name_size + 3) & ~3
        body = data[pos:pos + file_size]
        pos = (pos + file_size + 3) & ~3
        if name == b"TRAILER!!!":
            break
        entries.append([fields, name, body])
    return entries


def build_cpio(entries):
    out = io.BytesIO()
    for fields, name, body in entries + [[[0] * 13, b"TRAILER!!!", b""]]:
        fields = list(fields)
        fields[6] = len(body)
        fields[11] = len(name) + 1
        fields[12] = 0
        if name == b"TRAILER!!!":
            fields[4] = 1
        out.write(b"070701" + b"".join(b"%08X" % value for value in fields) + name + b"\0")
        out.write(b"\0" * (-out.tell() % 4))
        out.write(body)
        out.write(b"\0" * (-out.tell() % 4))
    out.write(b"\0" * (-out.tell() % 512))
    return out.getvalue()


def pack_ramdisk(data, method):
    if method == "none":
        return data
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", compresslevel=9, mtime=0) as handle:
        handle.write(data)
    return buffer.getvalue()


def replace_files(path, replacements, out_path):
    data, version, page, order, sections = read_image(path)
    archive, method = unpack_ramdisk(sections["ramdisk"][1])
    entries = parse_cpio(archive)
    names = {entry[1].decode("utf-8", "replace").lstrip("./"): entry for entry in entries}
    for target, source in replacements:
        if target not in names:
            fail(f"the ramdisk has no {target}")
        names[target][2] = open(source, "rb").read()
    ramdisk = pack_ramdisk(build_cpio(entries), method)
    sections["ramdisk"] = [len(ramdisk), ramdisk]

    header = bytearray(data[:page])
    struct.pack_into("<I", header, 16, len(ramdisk))
    digest = hashlib.sha1()
    for name in order:
        size, blob = sections[name]
        digest.update(blob)
        digest.update(struct.pack("<I", size))
    header[576:576 + 32] = digest.digest().ljust(32, b"\0")

    out = io.BytesIO()
    out.write(header)
    for name in order:
        size, blob = sections[name]
        out.write(blob)
        out.write(b"\0" * (align(size, page) - size))
    image = out.getvalue()
    if len(image) < len(data):
        image += b"\0" * (len(data) - len(image))
    open(out_path, "wb").write(image)
    return len(image)


HEADER_FIELDS = ("kernel_addr", "ramdisk_addr", "second_addr", "tags_addr")
SECTION_FILES = {"kernel": "kernel", "ramdisk": "ramdisk", "second": "second", "recovery_dtbo": "recovery_dtbo", "dtb": "dtb"}


def text_field(data, start, size):
    return data[start:start + size].split(b"\0")[0].decode("utf-8", "replace")


def unpack_image(path, out_dir):
    data, version, page, order, sections = read_image(path)
    kernel_addr = struct.unpack_from("<I", data, 12)[0]
    ramdisk_addr = struct.unpack_from("<I", data, 20)[0]
    second_addr, tags_addr = struct.unpack_from("<2I", data, 28)
    info = {
        "version": version,
        "page_size": page,
        "os_version": struct.unpack_from("<I", data, 44)[0],
        "name": text_field(data, 48, 16),
        "cmdline": text_field(data, 64, 512),
        "extra_cmdline": text_field(data, 608, 1024),
        "kernel_addr": kernel_addr,
        "ramdisk_addr": ramdisk_addr,
        "second_addr": second_addr,
        "tags_addr": tags_addr,
        "id": "",
    }
    if version >= 1:
        info["recovery_dtbo_offset"] = struct.unpack_from("<Q", data, 1636)[0]
    if version == 2:
        info["dtb_addr"] = struct.unpack_from("<Q", data, 1652)[0]
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "bootimg.json"), "w", encoding="utf-8") as handle:
        json.dump(info, handle, indent=1)
        handle.write("\n")
    for name in order:
        size, blob = sections[name]
        if size:
            open(os.path.join(out_dir, SECTION_FILES[name]), "wb").write(blob)
    return order


def pack_image(src_dir, out_path):
    with open(os.path.join(src_dir, "bootimg.json"), encoding="utf-8") as handle:
        info = json.load(handle)
    version = int(info.get("version", 0))
    if version > 2:
        fail(f"version {version} boot images are not handled")
    page = int(info.get("page_size", 2048))
    order = ["kernel", "ramdisk", "second"] + (["recovery_dtbo"] if version >= 1 else []) + (["dtb"] if version == 2 else [])
    blobs = {}
    for name in order:
        path = os.path.join(src_dir, SECTION_FILES[name])
        if name == "kernel" and not os.path.isfile(path):
            fail(f"{src_dir} has no kernel")
        blobs[name] = open(path, "rb").read() if os.path.isfile(path) else b""

    header = bytearray(page)
    header[0:8] = b"ANDROID!"
    struct.pack_into(
        "<10I", header, 8,
        len(blobs["kernel"]), int(info["kernel_addr"]),
        len(blobs["ramdisk"]), int(info["ramdisk_addr"]),
        len(blobs["second"]), int(info["second_addr"]),
        int(info["tags_addr"]), page, version, int(info.get("os_version", 0)),
    )
    for start, size, key in ((48, 16, "name"), (64, 512, "cmdline"), (608, 1024, "extra_cmdline")):
        value = str(info.get(key, "")).encode("utf-8")
        if len(value) >= size:
            fail(f"{key} is longer than {size - 1} bytes")
        header[start:start + len(value)] = value
    if version >= 1:
        header_size = 1660 if version == 2 else 1648
        struct.pack_into("<IQI", header, 1632, len(blobs["recovery_dtbo"]), int(info.get("recovery_dtbo_offset", 0)), header_size)
    if version == 2:
        struct.pack_into("<IQ", header, 1648, len(blobs["dtb"]), int(info.get("dtb_addr", 0)))
    if info.get("id"):
        header[576:576 + 32] = bytes.fromhex(info["id"]).ljust(32, b"\0")[:32]
    else:
        digest = hashlib.sha1()
        for name in order:
            digest.update(blobs[name])
            digest.update(struct.pack("<I", len(blobs[name])))
        header[576:576 + 32] = digest.digest().ljust(32, b"\0")

    out = io.BytesIO()
    out.write(header)
    for name in order:
        out.write(blobs[name])
        out.write(b"\0" * (align(len(blobs[name]), page) - len(blobs[name])))
    open(out_path, "wb").write(out.getvalue())
    return out.tell()


def list_files(path):
    data, version, page, order, sections = read_image(path)
    archive, method = unpack_ramdisk(sections["ramdisk"][1])
    for fields, name, body in parse_cpio(archive):
        print(f"{fields[1]:06o} {len(body):>9} {name.decode('utf-8', 'replace')}")


def main():
    args = sys.argv[1:]
    if len(args) == 3 and args[0] == "unpack":
        unpack_image(args[1], args[2])
        return
    if len(args) == 3 and args[0] == "pack":
        size = pack_image(args[1], args[2])
        print(f"wrote {args[2]} ({size} bytes)")
        return
    if len(args) == 2 and args[0] == "list":
        list_files(args[1])
        return
    if len(args) >= 5 and args[0] == "replace" and (len(args) - 3) % 2 == 0:
        pairs = [(args[i], args[i + 1]) for i in range(2, len(args) - 1, 2)]
        size = replace_files(args[1], pairs, args[-1])
        print(f"wrote {args[-1]} ({size} bytes)")
        return
    print("Usage: bootimg.py unpack IMAGE DIR | pack DIR IMAGE | list IMAGE | replace IMAGE RAMDISK-PATH FILE [RAMDISK-PATH FILE ...] OUTPUT", file=sys.stderr)
    raise SystemExit(2)


if __name__ == "__main__":
    main()

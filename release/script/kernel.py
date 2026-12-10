#!/usr/bin/env python3
"""Apply MustardOS patches to an H700 or RK3326 kernel Image in place.

    kernel.py KERNEL [KERNEL...]

H700 patches are located through the kernel's own compressed symbol table.
RK3326 patches are located by an instruction sequence that must occur once in
the whole Image. Either way a site is only written when the instruction there
is exactly the stock or patched one.
A kernel that is already patched is left untouched, so this is safe to rerun.
"""

import re
import struct
import sys

TEXT = 0xffffff8008080000
R_AARCH64_RELATIVE = 0x403


def MOVZ(register, value):
    return 0xd2800000 | (value << 5) | register


def MOVZ_W(register, value):
    return 0x52800000 | (value << 5) | register


# symbol, instruction context before the site, stock word, patched word, earlier patched words
PATCHES = (
    ("pktgen_thread_worker", (), MOVZ(20, 10), MOVZ(20, 100), (MOVZ(20, 6000),)),
    ("allen_my_led_poll", (), MOVZ(3, 50), MOVZ(3, 200), ()),
    ("input_register_polled_device", (0xb9402660, 0x35000060), 0xb9402260, MOVZ_W(0, 1000), ()),
)


RK3326_MARKER = b"delay init for %i ms to enable UHS mode"

# instruction context before the site, stock word, patched word
RK3326_PATCHES = (
    ((0xd2912b16, 0xf2a00836), MOVZ(21, 6000), MOVZ(21, 1)),
    ((0xf9402e61, 0xb5000041, 0xf9400661), MOVZ_W(2, 6000), MOVZ_W(2, 1)),
)


def U32(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def U64(data, offset):
    return struct.unpack_from("<Q", data, offset)[0]


def RELOCATED(data, offset):
    value = U64(data, offset)
    if value:
        return value
    index = data.find(struct.pack("<QQ", TEXT + offset, R_AARCH64_RELATIVE))
    if index < 0:
        raise ValueError("no relocation for the symbol base")
    return U64(data, index + 16)


def TOKEN_TABLE(data):
    for match in re.finditer(rb"\x00\x00[\x02-\x20]\x00", data):
        index = match.start()
        if index % 256 or index + 512 > len(data):
            continue
        offsets = struct.unpack_from("<256H", data, index)
        if offsets[255] > 8192 or any(offsets[i] <= offsets[i - 1] for i in range(1, 256)):
            continue
        table = index - 256
        while table > index - 0x4000:
            if data[table] and all(data[table + offsets[i] - 1] == 0 and data[table + offsets[i]] for i in range(1, 256)):
                return table, offsets
            table -= 256
    raise ValueError("symbol token table not found")


def NAMES_END(data, start, count, limit):
    position = start
    for _ in range(count):
        position += data[position] + 1
        if position > limit:
            return None
    return position


def SYMBOLS(data):
    table, offsets = TOKEN_TABLE(data)
    tokens = [data[table + offsets[i]:data.index(b"\0", table + offsets[i])].decode("latin1") for i in range(256)]

    for count_offset in range(table - 256, max(table - 0x2000000, 0), -256):
        count = U64(data, count_offset)
        if not 1000 <= count <= 1000000:
            continue
        end = NAMES_END(data, count_offset + 256, count, table)
        if end is None:
            continue
        markers = (end + 255) & ~255
        if U64(data, markers) == 0 and U64(data, markers + 8) and markers + ((count + 255) // 256) * 8 <= table:
            break
    else:
        raise ValueError("symbol count not found")

    base_offset = count_offset - 256
    base = RELOCATED(data, base_offset)
    addresses = struct.unpack_from("<%dI" % count, data, (base_offset - count * 4) & ~255)

    symbols, position = {}, count_offset + 256
    ordered = sorted(base + address for address in addresses)
    for i in range(count):
        length = data[position]
        name = "".join(tokens[b] for b in data[position + 1:position + 1 + length])[1:]
        position += length + 1
        symbols.setdefault(name, []).append(base + addresses[i])
    return symbols, ordered


def FUNCTION_WORDS(data, symbols, ordered, name):
    found = symbols.get(name, [])
    if len(found) != 1:
        raise ValueError("%s has %d symbols" % (name, len(found)))
    start = found[0]
    end = next(address for address in ordered if address > start)
    offset = start - TEXT
    return offset, struct.unpack_from("<%dI" % ((end - start) // 4), data, offset)


def PATCH_SEQUENCES(data):
    words = struct.unpack_from("<%dI" % (len(data) // 4), data)
    changed = 0
    for context, stock, patched in RK3326_PATCHES:
        size = len(context)
        sites = [i for i in range(size, len(words))
                 if words[i] in (stock, patched) and words[i - size:i] == context]
        if len(sites) != 1:
            raise ValueError("RK3326 site %#x has %d matches" % (stock, len(sites)))
        if words[sites[0]] != patched:
            struct.pack_into("<I", data, sites[0] * 4, patched)
            changed += 1
    return changed


def PATCH(path):
    with open(path, "rb") as kernel_file:
        data = bytearray(kernel_file.read())
    if data[0x38:0x3c] != b"ARMd":
        raise ValueError("not an arm64 kernel Image")

    if RK3326_MARKER in data:
        changed = PATCH_SEQUENCES(data)
        if changed:
            with open(path, "r+b") as kernel_file:
                kernel_file.write(data)
        return changed

    symbols, ordered = SYMBOLS(bytes(data))
    changed = 0
    for name, context, stock, patched, earlier in PATCHES:
        offset, words = FUNCTION_WORDS(data, symbols, ordered, name)
        size = len(context)
        known = (stock, patched) + earlier
        sites = [i for i in range(size, len(words))
                 if words[i] in known and tuple(words[i - size:i]) == context]
        if len(sites) != 1:
            raise ValueError("%s has %d matching sites" % (name, len(sites)))
        site = offset + sites[0] * 4
        if U32(data, site) != patched:
            struct.pack_into("<I", data, site, patched)
            changed += 1

    if changed:
        with open(path, "r+b") as kernel_file:
            kernel_file.write(data)
    return changed


def MAIN():
    if len(sys.argv) < 2:
        print("usage: %s KERNEL [KERNEL...]" % sys.argv[0], file=sys.stderr)
        return 2

    status = 0
    for path in sys.argv[1:]:
        try:
            changed = PATCH(path)
            print("%s: %s" % (path, "patched %d sites" % changed if changed else "already patched"))
        except ValueError as error:
            print("%s: %s" % (path, error), file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(MAIN())

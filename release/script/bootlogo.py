#!/usr/bin/env python3
import json
import os
import re
import struct
import sys
import zlib


def read_value(path, default=""):
    try:
        with open(path) as handle:
            return handle.readline().strip()
    except OSError:
        return default


def paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def read_png(path):
    with open(path, "rb") as handle:
        data = handle.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path} is not a PNG")

    pos, idat, palette, trns = 8, [], b"", b""
    width = height = depth = colour = interlace = 0
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            palette = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break

    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour)
    if depth != 8 or interlace or channels is None:
        raise ValueError(f"{path} is a PNG this renderer does not read (depth {depth}, type {colour}, interlace {interlace})")

    raw = zlib.decompress(b"".join(idat))
    stride = width * channels
    rows, prev, pos = [], bytearray(stride), 0
    for _ in range(height):
        kind = raw[pos]
        line = bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        for i in range(stride):
            left = line[i - channels] if i >= channels else 0
            up = prev[i]
            corner = prev[i - channels] if i >= channels else 0
            if kind == 1:
                line[i] = (line[i] + left) & 255
            elif kind == 2:
                line[i] = (line[i] + up) & 255
            elif kind == 3:
                line[i] = (line[i] + ((left + up) >> 1)) & 255
            elif kind == 4:
                line[i] = (line[i] + paeth(left, up, corner)) & 255
        rows.append(line)
        prev = line

    pixels = []
    for line in rows:
        out = []
        for x in range(width):
            p = line[x * channels:(x + 1) * channels]
            if colour == 6:
                out.append((p[0], p[1], p[2], p[3]))
            elif colour == 2:
                out.append((p[0], p[1], p[2], 255))
            elif colour == 4:
                out.append((p[0], p[0], p[0], p[1]))
            elif colour == 0:
                out.append((p[0], p[0], p[0], 255))
            else:
                i = p[0]
                alpha = trns[i] if i < len(trns) else 255
                out.append((palette[i * 3], palette[i * 3 + 1], palette[i * 3 + 2], alpha))
        pixels.append(out)
    return width, height, pixels


def hex_colour(value):
    value = str(value or "").lstrip("#")
    if re.fullmatch(r"[0-9A-Fa-f]{6}", value):
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
    return None


def role_settings(theme, role):
    background, gradient, recolour, alpha = (0, 0, 0), None, (255, 255, 255), 0
    path = os.path.join(theme, f"{role}.json")
    active = read_value(os.path.join(theme, "active.txt"))
    if active and os.path.exists(os.path.join(theme, "alternate", f"{active}_{role}.json")):
        path = os.path.join(theme, "alternate", f"{active}_{role}.json")
    if os.path.exists(path):
        with open(path) as handle:
            settings = json.load(handle)
        background = hex_colour(settings.get("background_colour")) or background
        gradient = hex_colour(settings.get("background_gradient_colour"))
        recolour = hex_colour(settings.get("png_recolour")) or recolour
        raw = settings.get("png_recolour_alpha")
        if raw not in (None, ""):
            try:
                alpha = max(0, min(255, int(raw)))
            except (TypeError, ValueError):
                alpha = 0
            alpha = alpha * 100 // 255
    return background, gradient or background, recolour, alpha


def render(theme, role, source, width, height):
    background, gradient, recolour, percent = role_settings(theme, role)
    src_w, src_h, src = read_png(source)

    canvas = []
    for y in range(height):
        t = y / (height - 1) if height > 1 else 0
        colour = tuple(round(background[c] + (gradient[c] - background[c]) * t) for c in range(3))
        canvas.append([colour] * width)

    left, top = (width - src_w) // 2, (height - src_h) // 2
    for y in range(src_h):
        cy = top + y
        if not 0 <= cy < height:
            continue
        row = list(canvas[cy])
        for x in range(src_w):
            cx = left + x
            if not 0 <= cx < width:
                continue
            r, g, b, a = src[y][x]
            if a == 0:
                continue
            if percent > 0:
                r, g, b = (round(v + (recolour[i] - v) * percent / 100) for i, v in enumerate((r, g, b)))
            base = row[cx]
            row[cx] = tuple(round((v * a + base[i] * (255 - a)) / 255) for i, v in enumerate((r, g, b)))
        canvas[cy] = row
    return canvas


def rotate(canvas, degrees):
    for _ in range((degrees // 90) % 4):
        height, width = len(canvas), len(canvas[0])
        canvas = [[canvas[height - 1 - x][y] for x in range(height)] for y in range(width)]
    return canvas


def write_bmp(path, canvas):
    height, width = len(canvas), len(canvas[0])
    pad = (4 - width * 3 % 4) % 4
    body = bytearray()
    for row in reversed(canvas):
        for r, g, b in row:
            body += bytes((b, g, r))
        body += b"\0" * pad
    header = struct.pack("<2sIHHI", b"BM", 54 + len(body), 0, 0, 54)
    info = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0, len(body), 2835, 2835, 0, 0)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path + ".part", "wb") as handle:
        handle.write(header + info + body)
    os.replace(path + ".part", path)


def find_role(theme, resolution, role):
    for base in (os.path.join(theme, resolution, "image", role), os.path.join(theme, "image", role)):
        if os.path.isfile(base + ".png"):
            return base + ".png"
    return None


def main(argv):
    if len(argv) not in (4, 5):
        sys.exit("Usage: bootlogo.py ROOTFS OUT_DIR LOGO [CHARGE]")
    rootfs, out_dir, logo = argv[1:4]
    charge = argv[4] if len(argv) == 5 else ""

    device = os.path.join(rootfs, "opt/muos/device/config/screen")
    width = read_value(os.path.join(device, "internal/width")) or read_value(os.path.join(device, "width"))
    height = read_value(os.path.join(device, "internal/height")) or read_value(os.path.join(device, "height"))
    if not (width.isdigit() and height.isdigit()):
        sys.exit("The device has no screen size in opt/muos/device/config/screen")
    width, height = int(width), int(height)
    turn = read_value(os.path.join(device, "bootlogo_rotate"), "0")
    turn = int(turn) if turn in ("90", "180", "270") else 0

    active = read_value(os.path.join(rootfs, "opt/muos/config/theme/active"))
    if active != "MustardOS":
        sys.exit(f"The active theme is {active or 'unset'}, which lives on the storage card, not in the image")
    theme = os.path.join(rootfs, "opt/muos/share/theme/MustardOS")
    resolution = f"{width}x{height}"

    source = find_role(theme, resolution, "bootlogo")
    if not source:
        sys.exit(f"The {active} theme has no bootlogo.png for {resolution}")
    canvas = rotate(render(theme, "bootlogo", source, width, height), turn)
    write_bmp(os.path.join(out_dir, logo), canvas)
    print(f"{logo} from {os.path.relpath(source, rootfs)}")

    if charge:
        source = find_role(theme, resolution, "charge")
        if source:
            canvas = rotate(render(theme, "charge", source, width, height), turn)
            print(f"{charge} from {os.path.relpath(source, rootfs)}")
        else:
            print(f"{charge} from the boot logo")
        write_bmp(os.path.join(out_dir, charge), canvas)


if __name__ == "__main__":
    main(sys.argv)

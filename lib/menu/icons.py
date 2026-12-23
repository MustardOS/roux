"""Menu icons, drawn from the MustardOS theme as Sixel pictures or as a font of only these symbols."""
import json
import os
import re
import select
import shutil
import struct
import subprocess
import sys
import time

# Which theme icon stands for each menu entry. The order fixes each one's place in the font.
THEME = {
    "setup": "muxconfig/custom", "image": "muxspace/system", "flash": "muxtask/sdcard", "emulation": "muxinfo/tester",
    "updates": "muxretro/download", "packages": "muxapp/app", "system": "muxspace/device", "info": "muxlaunch/info",
    "settings": "muxlaunch/config", "quit": "muxretro/exit", "watch": "muxapp/terminal", "stop": "muxlaunch/shutdown",
    "again": "muxinfo/reload",
}
# Near the end of the last private-use plane, away from the icon fonts people already have.
FIRST = 0x10F700
CODES = {name: chr(FIRST + place) for place, name in enumerate(THEME)}
ANY = re.compile(f"([{chr(FIRST)}-{chr(FIRST + len(THEME) - 1)}]) ")
FAMILY = "Roux Icons"
UNITS, ADVANCE, ASCENT, DESCENT = 1000, 600, 860, 140
SMOOTH, SHADES = 4, 4
TOKEN = re.compile(r"[MLHVCZmlhvcz]|-?(?:\d+\.?\d*|\.\d+)(?:e-?\d+)?")
REPLY = re.compile(r"\x1b\[\?[\d;]*c|\x1b\[6;\d+;\d+t|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


def font_path():
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "fonts", "roux", "icons.ttf")


def contours(path):
    out, line, x, y, command, values = [], [], 0.0, 0.0, "", []
    tokens = TOKEN.findall(path)
    place = 0
    while place < len(tokens):
        if tokens[place].isalpha():
            command = tokens[place]
            place += 1
        kind, near = command.upper(), command.islower()
        count = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "Z": 0}[kind]
        values = [float(one) for one in tokens[place:place + count]]
        place += count
        if kind == "Z":
            if line:
                out.append(line)
                x, y = line[0]
            line = []
            continue
        if near:
            values = [one + ((y if at % 2 else x) if count > 1 else (x if kind == "H" else y)) for at, one in enumerate(values)]
        if kind == "M":
            if line:
                out.append(line)
            line = []
            command = "l" if near else "L"
        elif not line:
            line = [(x, y)]
        if kind == "C":
            x1, y1, x2, y2, x3, y3 = values
            for step in range(1, 9):
                t = step / 8
                u = 1 - t
                line.append((u ** 3 * x + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t ** 3 * x3,
                             u ** 3 * y + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t ** 3 * y3))
            x, y = x3, y3
            continue
        x = values[0] if kind != "V" else x
        y = values[-1] if kind != "H" else y
        line.append((x, y))
    if line:
        out.append(line)
    return [one for one in out if len(one) > 2]


def inside(point, line):
    x, y = point
    hit = False
    for (x1, y1), (x2, y2) in zip(line, line[1:] + line[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def outlines(folder):
    """Every icon as closed lines in a unit square, solid parts and holes wound in opposite directions."""
    icons = {}
    for name, source in THEME.items():
        with open(os.path.join(folder, source + ".svg"), encoding="utf-8") as handle:
            text = handle.read()
        left, top, width, height = map(float, re.search(r'viewBox="([^"]*)"', text).group(1).split())
        scale = max(width, height)
        across, down = (scale - width) / 2 - left, (scale - height) / 2 - top
        shapes = []
        for path in re.findall(r'<path[^>]*?\sd="([^"]*)"', text):
            lines = contours(path)
            for line in lines:
                hole = sum(inside(line[0], other) for other in lines if other is not line) % 2
                area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(line, line[1:] + line[:1]))
                if (area > 0) == bool(hole):
                    line = line[::-1]
                shapes.append([(round((x + across) / scale, 4), round((y + down) / scale, 4)) for x, y in line])
        icons[name] = shapes
    return icons


def coverage(shapes, side):
    """How much of each pixel an icon covers, from 0 to 1."""
    fine = side * SMOOTH
    grid = [[0] * side for _ in range(side)]
    for row in range(fine):
        level = (row + 0.5) / fine
        crossings = []
        for line in shapes:
            for (x1, y1), (x2, y2) in zip(line, line[1:] + line[:1]):
                if (y1 > level) != (y2 > level):
                    crossings.append(((x2 - x1) * (level - y1) / (y2 - y1) + x1, 1 if y2 > y1 else -1))
        crossings.sort()
        winding = 0
        for (start, turn), (end, _) in zip(crossings, crossings[1:]):
            winding += turn
            if winding:
                for column in range(max(0, round(start * fine)), min(fine, round(end * fine))):
                    grid[row // SMOOTH][column // SMOOTH] += 1
    return [[value / SMOOTH ** 2 for value in row] for row in grid]


def sixel(grid, colour, behind):
    side = len(grid[0])
    out = [f'\x1bP0;1;0q"1;1;{side};{len(grid)}']
    for shade in range(1, SHADES + 1):
        mixed = [round((back + (front - back) * shade / SHADES) * 100 / 255) for front, back in zip(colour, behind)]
        out.append(f"#{shade};2;{mixed[0]};{mixed[1]};{mixed[2]}")
    for band in range(0, len(grid), 6):
        rows = grid[band:band + 6]
        lines = []
        for shade in range(1, SHADES + 1):
            text = "".join(chr(63 + sum(1 << bit for bit, row in enumerate(rows) if round(row[x] * SHADES) == shade)) for x in range(side))
            if text.strip("?"):
                lines.append(f"#{shade}" + re.sub(r"(.)\1{3,}", lambda run: f"!{len(run.group())}{run.group(1)}", text))
        out.append("$".join(lines) + "-")
    return "".join(out).rstrip("-") + "\x1b\\"


def glyph(shapes):
    lines = [[(round(x * UNITS), round(ASCENT - y * UNITS)) for x, y in line] for line in shapes]
    lines = [[point for at, point in enumerate(line) if point != line[at - 1]] for line in lines]
    points = [point for line in lines for point in line]
    if not points:
        return b"", None
    box = (min(x for x, _ in points), min(y for _, y in points), max(x for x, _ in points), max(y for _, y in points))
    ends, total = [], -1
    for line in lines:
        total += len(line)
        ends.append(total)
    data = struct.pack(">h4h", len(lines), *box) + struct.pack(f">{len(ends)}HH", *ends, 0) + b"\x01" * len(points)
    for axis in (0, 1):
        last = 0
        for point in points:
            data += struct.pack(">h", point[axis] - last)
            last = point[axis]
    return data + b"\0" * (-len(data) % 4), (box, len(points), len(lines))


def font(icons):
    drawn = [(b"", None)] + [glyph(icons.get(name, [])) for name in THEME]
    boxes = [detail for _, detail in drawn if detail]
    low = [min(box[0][at] for box in boxes) for at in (0, 1)]
    high = [max(box[0][at] for box in boxes) for at in (2, 3)]
    count, places, body = len(drawn), [0], b""
    for data, _ in drawn:
        body += data
        places.append(len(body))
    names = {1: FAMILY, 2: "Regular", 3: FAMILY, 4: FAMILY, 5: "Version 1.0", 6: "RouxIcons-Regular"}
    records, words = b"", b""
    for key, value in names.items():
        value = value.encode("utf-16-be")
        records += struct.pack(">6H", 3, 1, 0x409, key, len(value), len(words))
        words += value
    last = FIRST + len(THEME) - 1
    cmap = struct.pack(">HHHHI", 0, 1, 3, 10, 12) + struct.pack(">HHIIIIII", 12, 0, 28, 0, 1, FIRST, last, 1)
    tables = {
        "OS/2": struct.pack(">HhHHH", 4, ADVANCE, 400, 5, 0) + struct.pack(">10h", 650, 600, 0, 75, 650, 600, 0, 350, 50, 250) +
                struct.pack(">h", 0) + bytes(10) + struct.pack(">4I", 0, 1 << 28, 0, 0) + b"ROUX" +
                struct.pack(">HHH", 0x40, 0xFFFF, 0xFFFF) + struct.pack(">hhhHH", ASCENT, -DESCENT, 0, ASCENT, DESCENT) +
                struct.pack(">II", 0, 0) + struct.pack(">hhHHH", 500, 700, 0, 32, 1),
        "cmap": cmap,
        "glyf": body,
        "head": struct.pack(">IIIIHHQQ4hHHhhh", 0x10000, 0x10000, 0, 0x5F0F3CF5, 3, UNITS, 0, 0, *low, *high, 0, 8, 2, 1, 0),
        "hhea": struct.pack(">IhhhHhhh", 0x10000, ASCENT, -DESCENT, 0, ADVANCE, low[0], ADVANCE - high[0], high[0]) +
                struct.pack(">hhh", 1, 0, 0) + bytes(8) + struct.pack(">hH", 0, count),
        "hmtx": b"".join(struct.pack(">Hh", ADVANCE, detail[0][0] if detail else 0) for _, detail in drawn),
        "loca": struct.pack(f">{count + 1}I", *places),
        "maxp": struct.pack(">I14H", 0x10000, count, max(box[1] for box in boxes), max(box[2] for box in boxes), 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0),
        "name": struct.pack(">3H", 0, len(names), 6 + len(records)) + records + words,
        "post": struct.pack(">IIhhI", 0x30000, 0, -100, 50, 1) + bytes(16),
    }

    def total(data):
        data += b"\0" * (-len(data) % 4)
        return sum(struct.unpack(f">{len(data) // 4}I", data)) & 0xFFFFFFFF

    power = len(tables).bit_length() - 1
    head = struct.pack(">I4H", 0x10000, len(tables), 16 << power, power, len(tables) * 16 - (16 << power))
    start, directory, contents, head_at = len(head) + 16 * len(tables), b"", b"", 0
    for tag, data in sorted(tables.items()):
        if tag == "head":
            head_at = start + len(contents)
        directory += tag.encode() + struct.pack(">III", total(data), start + len(contents), len(data))
        contents += data + b"\0" * (-len(data) % 4)
    whole = bytearray(head + directory + contents)
    struct.pack_into(">I", whole, head_at + 8, (0xB1B0AFBA - total(bytes(whole))) & 0xFFFFFFFF)
    return bytes(whole)


def through_tmux():
    """tmux can answer for itself, so ask it what the terminal outside can do."""
    if not os.environ.get("TMUX"):
        return True
    try:
        done = subprocess.run(["tmux", "display-message", "-p", "#{client_termfeatures}"], capture_output=True, text=True, timeout=1, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return "sixel" in done.stdout.strip().split(",")


def ask_terminal(fd):
    """The size of a character in pixels and the background colour, when the terminal can draw Sixel. Any keys pressed meanwhile are returned too."""
    os.write(fd, b"\x1b]11;?\x1b\\\x1b[16t\x1b[c")
    text, until = "", time.monotonic() + 0.4
    while time.monotonic() < until and not re.search(r"\x1b\[\?[\d;]*c", text):
        if select.select([fd], [], [], 0.05)[0]:
            text += os.read(fd, 1024).decode("utf-8", "replace")
    kinds = re.search(r"\x1b\[\?([\d;]*)c", text)
    cell = re.search(r"\x1b\[6;(\d+);(\d+)t", text)
    shade = re.search(r"\x1b\]11;rgba?:([\da-f]+)/([\da-f]+)/([\da-f]+)", text, re.I)
    keys = REPLY.sub("", text)
    if not kinds or "4" not in kinds.group(1).split(";")[1:] or not cell:
        return None, keys
    behind = [int(part, 16) * 255 // (16 ** len(part) - 1) for part in shade.groups()] if shade else [0, 0, 0]
    return {"cell": [int(cell.group(1)), int(cell.group(2))], "behind": behind}, keys


class Icons:
    """How this terminal shows the icons: as Sixel, from the font, or not at all."""

    def __init__(self, root):
        self.root, self.kind, self.detail, self.shapes, self.drawn = root, "", None, {}, {}

    def prepare(self, screen):
        wanted = os.environ.get("ROUX_ICONS") or "auto"
        if wanted == "no" or os.environ.get("TERM", "") in ("", "dumb", "linux"):
            return
        if "UTF-8" not in (os.environ.get("LC_ALL") or os.environ.get("LC_CTYPE") or os.environ.get("LANG") or "").upper().replace("UTF8", "UTF-8"):
            return
        if wanted in ("auto", "sixel"):
            try:
                with open(os.path.join(self.root, ".state/icons.json"), encoding="utf-8") as handle:
                    self.shapes = json.load(handle)
            except (OSError, ValueError):
                self.shapes = {}
            if self.shapes:
                self.detail = self.known(screen)
        if self.detail:
            self.kind = "sixel"
        elif wanted == "font" or wanted == "auto" and not os.environ.get("SSH_CONNECTION") and os.path.isfile(font_path()):
            self.kind = "font"

    def known(self, screen):
        path = os.environ.get("UI_STATE", "")
        path = path + ".terminal" if path else ""
        try:
            with open(path, encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError):
            pass
        found = None
        if through_tmux():
            found, keys = ask_terminal(screen.fd)
            screen.pending += keys
        if path:
            try:
                with open(path, "w", encoding="utf-8") as handle:
                    json.dump(found, handle)
            except OSError:
                pass
        return found

    def of(self, name):
        return CODES[name] + "  " if self.kind and name in CODES else ""

    def paint(self, line, accent, mark):
        """Turns the icons in a finished line into pictures, when that is how they are shown."""
        if self.kind != "sixel":
            return line

        def picture(found):
            chosen = line.rfind(mark["code"], 0, found.start()) > line.rfind("\x1b[0m", 0, found.start())
            key = found.group(1), chosen
            if key not in self.drawn:
                high, wide = self.detail["cell"]
                # Whole bands of six that fit the row, so a picture never reaches the row below.
                tall = max(6, high // 6 * 6)
                side = min(tall, wide * 2)
                shapes = self.shapes.get(list(THEME)[ord(found.group(1)) - FIRST], [])
                above = (min(tall, high - 1) - side + 1) // 2
                grid = [[0] * side] * above + coverage(shapes, side)
                grid += [[0] * side] * (tall - len(grid))
                self.drawn[key] = sixel(grid, mark["front"] if chosen else accent, mark["behind"] if chosen else self.detail["behind"])
            return "  \x1b[2D\x1b7" + self.drawn[key] + "\x1b8\x1b[2C"

        return ANY.sub(picture, line)


def refresh():
    if shutil.which("fc-cache"):
        subprocess.run(["fc-cache", os.path.dirname(os.path.dirname(font_path()))], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "wb") as handle:
        handle.write(data)
    os.replace(path + ".new", path)


def main():
    command, root = sys.argv[1:3]
    saved = os.path.join(root, ".state/icons.json")
    if command == "read":
        write(saved, json.dumps(outlines(sys.argv[3]), separators=(",", ":")).encode())
        return 0
    if command == "installed":
        return 0 if os.path.isfile(font_path()) else 1
    if command == "save":
        with open(saved, encoding="utf-8") as handle:
            write(sys.argv[3], font(json.load(handle)))
        return 0
    if command == "remove":
        if os.path.isfile(font_path()):
            os.remove(font_path())
            if not os.listdir(os.path.dirname(font_path())):
                os.rmdir(os.path.dirname(font_path()))
            refresh()
        return 0
    raise SystemExit(f"Unknown command {command}")


if __name__ == "__main__":
    sys.exit(main())

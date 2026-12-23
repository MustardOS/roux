from enum import Enum
import collections
import glob
import json
import os
import re
import sqlite3
import select
import shlex
import signal
import sys
import termios
import textwrap
import time
import tty

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(1, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "extras"))
import kitchen
from facts import Facts
from icons import Icons

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")
PERCENT = re.compile(r"(\d{1,3}(?:\.\d+)?)%")
STAMP = re.compile(r"^(\d\d:\d\d:\d\d)  ")
KEYS = {
    "\x1b[A": "up", "\x1bOA": "up", "\x1b[B": "down", "\x1bOB": "down",
    "\x1b[C": "right", "\x1bOC": "right", "\x1b[D": "left", "\x1bOD": "left",
    "\x1b[H": "home", "\x1bOH": "home", "\x1b[1~": "home", "\x1b[7~": "home",
    "\x1b[F": "end", "\x1bOF": "end", "\x1b[4~": "end", "\x1b[8~": "end",
    "\x1b[5~": "pgup", "\x1b[6~": "pgdn", "\x1b[3~": "delete", "\x1b[Z": "backtab",
    "\r": "enter", "\n": "enter", "\x7f": "backspace", "\x08": "backspace",
    "\t": "tab", " ": "space", "\x1b": "esc",
    "\x1bOQ": "f2", "\x1b[12~": "f2", "\x1b[[B": "f2",
}
TOAST_EXIT = 3
MIN_ROWS = 20
MIN_COLUMNS = 60
SPINNER = "▁▂▃▄▅▆▇█▇▆▅▄▃▂"


def unescape(text):
    return text.replace("\\n", "\n")


def colours():
    deep = os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit")
    if deep:
        return {
            "accent": "\x1b[38;2;239;214;20m", "mark": "\x1b[48;2;203;170;15m\x1b[38;2;16;8;8m",
            "text": "\x1b[38;2;232;232;232m", "dim": "\x1b[38;2;165;178;181m",
            "bad": "\x1b[38;2;240;96;80m", "good": "\x1b[38;2;120;200;120m",
        }
    return {
        "accent": "\x1b[38;5;220m", "mark": "\x1b[48;5;178m\x1b[38;5;232m",
        "text": "\x1b[38;5;253m", "dim": "\x1b[38;5;246m",
        "bad": "\x1b[38;5;203m", "good": "\x1b[38;5;114m",
    }


C = colours()
BOLD = "\x1b[1m"
ICONS = Icons(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
ACCENT = (239, 214, 20)
MARK = {"code": C["mark"], "front": (16, 8, 8), "behind": (203, 170, 15)}
RESET = "\x1b[0m"


def fit(text, width):
    text = text.expandtabs(4)
    if width <= 0:
        return ""
    if len(text) <= width:
        return text
    return text[: max(0, width - 1)] + "…"


def fit_path(path, width):
    if len(path) <= width:
        return path
    if width <= 1:
        return ""
    return "…" + path[len(path) - width + 1:]


def wrap(text, width):
    lines = []
    for paragraph in unescape(text).split("\n"):
        label = re.match(r"\S+(?: \S+){0,2}\s{2,}", paragraph)
        indent = " " * len(label.group(0)) if label and len(label.group(0)) < width // 2 else ""
        kept = re.sub(r"(\d) (B|KiB|MiB|GiB|TiB|min|s)\b", "\\1\u00a0\\2", paragraph)
        lines.extend(line.replace("\u00a0", " ") for line in textwrap.wrap(kept, max(10, width), subsequent_indent=indent) or [""])
    return lines


class Screen:
    def __init__(self):
        self.fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
        self.saved = termios.tcgetattr(self.fd)
        self.pending = ""
        self.last = None
        self.mouse = None
        self.clicked = False

    def __enter__(self):
        tty.setcbreak(self.fd)
        self.held = os.environ.get("UI_HELD") == "1"
        self.write(("\x1b[?25l" if self.held else "\x1b[?1049h\x1b[?25l\x1b[H\x1b[2J") + "\x1b[?1003h\x1b[?1006h")
        return self

    def __exit__(self, *_):
        self.write("\x1b[?2026l\x1b[?1003l\x1b[?1006l")
        if not self.held:
            self.write("\x1b[0m\x1b[H\x1b[2J\x1b[?25h\x1b[?1049l")
        termios.tcsetattr(self.fd, termios.TCSADRAIN, self.saved)
        os.close(self.fd)

    def write(self, text):
        data = text.encode("utf-8", "replace")
        while data:
            data = data[os.write(self.fd, data):]

    def real_size(self):
        try:
            columns, rows = os.get_terminal_size(self.fd)
        except OSError:
            columns, rows = 80, 24
        return rows, columns

    def size(self):
        rows, columns = self.real_size()
        return max(MIN_ROWS, rows), max(MIN_COLUMNS, columns)

    def too_small(self):
        rows, columns = self.real_size()
        return rows < MIN_ROWS or columns < MIN_COLUMNS

    def draw_too_small(self):
        rows, columns = self.real_size()
        message = [f"Roux needs a window of at least {MIN_COLUMNS} × {MIN_ROWS}", f"This one is {columns} × {rows}",
                   "Make the window bigger to carry on"]
        top = max(0, (rows - len(message)) // 2)
        out = ["\x1b[?2026h\x1b[0m\x1b[H\x1b[2J"]
        for index, line in enumerate(message):
            text = fit(line, columns)
            colour = C["accent"] + BOLD if index == 0 else C["text"]
            out.append(f"\x1b[{top + index + 1};{max(1, (columns - len(text)) // 2 + 1)}H{colour}{text}{RESET}")
        out.append("\x1b[?25l\x1b[?2026l")
        state = ("small", rows, columns)
        if state != self.last:
            self.last = state
            self.write("".join(out))

    def key(self, timeout=None):
        if self.too_small():
            self.pending = ""
            self.draw_too_small()
            ready, _, _ = select.select([self.fd], [], [], timeout)
            if ready:
                os.read(self.fd, 256)
            return None
        if not self.pending:
            ready, _, _ = select.select([self.fd], [], [], timeout)
            if not ready:
                return None
            self.pending = os.read(self.fd, 256).decode("utf-8", "replace")
            if self.pending == "\x1b":
                more, _, _ = select.select([self.fd], [], [], 0.03)
                if more:
                    self.pending += os.read(self.fd, 256).decode("utf-8", "replace")
        for length in (5, 4, 3, 2):
            head = self.pending[:length]
            if head in KEYS:
                self.pending = self.pending[length:]
                return KEYS[head]
        mouse = re.match(r"\x1b\[<(\d+);(\d+);(\d+)([Mm])", self.pending)
        if mouse:
            self.pending = self.pending[mouse.end():]
            button = int(mouse.group(1))
            self.mouse = (int(mouse.group(2)) - 1, int(mouse.group(3)) - 1)
            self.clicked = button == 0 and mouse.group(4) == "M"
            if button == 35 and mouse.group(4) == "M":
                return "hover"
            if button == 64:
                return "wheelup"
            if button == 65:
                return "wheeldown"
            return "mouse"
        if self.pending.startswith("\x1b[") or self.pending.startswith("\x1bO"):
            match = re.match(r"\x1b[\[O][?0-9;]*[A-Za-z~]", self.pending)
            end = match.end() if match else len(self.pending)
            self.pending = self.pending[end:]
            return "unknown"
        # A terminal's late answer to a question is not a key press.
        answer = re.match(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?", self.pending)
        if answer:
            self.pending = self.pending[answer.end():]
            return "unknown"
        head, self.pending = self.pending[0], self.pending[1:]
        return KEYS.get(head, head)

    def draw(self, lines, cursor=None):
        if self.too_small():
            self.draw_too_small()
            return
        rows, columns = self.size()
        frame = [(lines[index] if index < len(lines) else "") + RESET + "\x1b[K" for index in range(rows)]
        frame[-2] = divider(columns) + RESET + "\x1b[K"
        frame[-1] = lines[-1] + RESET + "\x1b[K"
        toast = TOAST.line(rows, columns)
        if toast is not None and rows > 2:
            frame[rows - 3] = toast + RESET + "\x1b[K"
        popup = STATUS.overlay(self.mouse, columns)
        state = (frame, popup, (rows, columns), cursor)
        if state == self.last:
            return
        previous = self.last if self.last and self.last[2] == (rows, columns) and not self.last[1] and not popup else None
        out = ["\x1b[?2026h"]
        for index, line in enumerate(frame):
            if previous is None or previous[0][index] != line:
                out.append(f"\x1b[{index + 1};1H{ICONS.paint(line, ACCENT, MARK)}")
        out += popup
        if cursor:
            out.append(f"\x1b[{cursor[0] + 1};{cursor[1] + 1}H\x1b[?25h")
        else:
            out.append("\x1b[?25l")
        out.append("\x1b[?2026l")
        self.last = state
        self.write("".join(out))


def read_counters():
    sample = {"time": time.time()}
    try:
        with open("/proc/stat", encoding="ascii") as handle:
            fields = [int(x) for x in handle.readline().split()[1:]]
        sample["cpu_idle"] = fields[3] + (fields[4] if len(fields) > 4 else 0)
        sample["cpu_total"] = sum(fields[:8])
    except (OSError, ValueError):
        pass
    try:
        with open("/proc/loadavg", encoding="ascii") as handle:
            sample["load"] = handle.read().split()[:4]
    except OSError:
        pass
    try:
        with open("/proc/meminfo", encoding="ascii") as handle:
            info = {line.split(":")[0]: int(line.split()[1]) * 1024 for line in handle if line.split()[1:2]}
        sample["meminfo"] = {key: info.get(key, 0) for key in
                             ("MemTotal", "MemAvailable", "Cached", "Buffers", "SwapTotal", "SwapFree")}
    except (OSError, ValueError):
        pass
    try:
        reads = writes = 0
        with open("/proc/diskstats", encoding="ascii") as handle:
            for line in handle:
                parts = line.split()
                if re.fullmatch(r"(sd[a-z]+|vd[a-z]+|xvd[a-z]+|nvme\d+n\d+|mmcblk\d+)", parts[2]):
                    reads += int(parts[5])
                    writes += int(parts[9])
        sample["disk_read"], sample["disk_write"] = reads * 512, writes * 512
    except (OSError, ValueError, IndexError):
        pass
    try:
        interfaces = {}
        with open("/proc/net/dev", encoding="ascii") as handle:
            for line in handle.readlines()[2:]:
                name, data = line.split(":", 1)
                if name.strip() != "lo":
                    values = data.split()
                    interfaces[name.strip()] = [int(values[0]), int(values[8])]
        sample["net"] = interfaces
    except (OSError, ValueError, IndexError):
        pass
    try:
        pressure = {}
        with open("/proc/pressure/io", encoding="ascii") as handle:
            for line in handle:
                kind, *values = line.split()
                pressure[kind] = {k: float(v) for k, v in (item.split("=") for item in values) if k != "total"}
        sample["io"] = pressure
    except (OSError, ValueError):
        pass
    try:
        path = os.environ.get("UI_DISK_PATH") or os.getcwd()
        usage = os.statvfs(path)
        sample["disk"] = [path, usage.f_blocks * usage.f_frsize, usage.f_bavail * usage.f_frsize]
    except OSError:
        pass
    return sample


def rate(value):
    for unit in ("B", "K", "M", "G", "T", "P", "E"):
        if value < 1000 or unit == "E":
            text = f"{value:.0f}{unit}" if unit == "B" or value >= 100 else f"{value:.1f}{unit}"
            return text.rjust(5)
        value /= 1024


def size(value):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024


class Status:
    def __init__(self):
        self.path = (os.environ.get("UI_STATE") or "") + ".stats"
        self.previous = None
        if os.environ.get("UI_STATE"):
            try:
                with open(self.path, encoding="utf-8") as handle:
                    self.previous = json.load(handle)
            except (OSError, ValueError):
                self.previous = None
        self.current = None
        self.values = {}
        self.spans = []
        self.when = 0
        self.origin = None

    def sample(self):
        now = time.time()
        if now - self.when < 1 and self.current is not None:
            return
        current, before = read_counters(), self.previous
        values = {}
        span = current["time"] - before["time"] if before else 0
        if span > 0.2:
            if before.get("cpu_total") and current.get("cpu_total", 0) > before["cpu_total"]:
                values["cpu"] = 100 * (1 - (current["cpu_idle"] - before["cpu_idle"]) / (current["cpu_total"] - before["cpu_total"]))
            if "disk_read" in current and "disk_read" in before:
                values["read"] = max(0, current["disk_read"] - before["disk_read"]) / span
                values["write"] = max(0, current["disk_write"] - before["disk_write"]) / span
            if "net" in current and "net" in before:
                rates = {}
                for name, (rx, tx) in current["net"].items():
                    if name in before["net"]:
                        old_rx, old_tx = before["net"][name]
                        rates[name] = (max(0, rx - old_rx) / span, max(0, tx - old_tx) / span)
                values["net"] = rates
        memory = current.get("meminfo")
        if memory and memory["MemTotal"]:
            values["mem"] = 100 * (1 - memory["MemAvailable"] / memory["MemTotal"])
        if "disk" in current and current["disk"][1]:
            values["disk"] = 100 * (1 - current["disk"][2] / current["disk"][1])
        if "io" in current and "some" in current["io"]:
            values["io"] = current["io"]["some"].get("avg10", 0)
        self.current, self.values, self.when = current, values, now
        self.previous = current
        if os.environ.get("UI_STATE"):
            try:
                with open(self.path, "w", encoding="utf-8") as handle:
                    json.dump(current, handle)
            except OSError:
                pass

    def bar(self, columns, budget):
        self.sample()
        cells = []
        self.spans = []
        width = 0
        for name, label in (("cpu", "CPU"), ("mem", "MEM"), ("disk", "DISK"), ("io", "I/O"), ("net", "NET")):
            value = self.values.get(name)
            if name == "net":
                down = rate(sum(rx for rx, _ in value.values())) if value is not None else "    —"
                up = rate(sum(tx for _, tx in value.values())) if value is not None else "    —"
                reading = f"↓{down} ↑{up}"
            else:
                reading = f"{max(0, min(100, value)):3.0f}%" if value is not None else "   —"
            start = width + (3 if cells else 0)
            end = start + len(label) + 1 + len(reading)
            if end > budget:
                break
            self.spans.append((name, start, end))
            cells.append(f"{C['dim']}{label} {C['text']}{reading}{RESET}")
            width = end
        self.origin = columns - 1 - width if cells else None
        divider = f" {C['dim']}│{RESET} "
        return divider.join(cells), width

    def details(self, name):
        current, values = self.current or {}, self.values
        if name not in values:
            return [{"cpu": "Processor", "mem": "Memory", "disk": "Disk where Roux builds",
                     "io": "Disk activity", "net": "Network"}[name], "Reading unavailable"]
        if name == "cpu":
            load = current.get("load", ["?", "?", "?", "?/?"])
            return ["Processor",
                    f"Busy       {values.get('cpu', 0):.0f}% across {os.cpu_count()} cores",
                    f"Load       {load[0]}  {load[1]}  {load[2]}   (1, 5, 15 min)",
                    f"Tasks      {load[3].split('/')[0]} running of {load[3].split('/')[-1]}"]
        if name == "mem":
            m = current.get("meminfo", {})
            used = m.get("MemTotal", 0) - m.get("MemAvailable", 0)
            swap = m.get("SwapTotal", 0) - m.get("SwapFree", 0)
            return ["Memory",
                    f"Used       {size(used)} of {size(m.get('MemTotal', 0))}",
                    f"Available  {size(m.get('MemAvailable', 0))}",
                    f"Cache      {size(m.get('Cached', 0) + m.get('Buffers', 0))}",
                    f"Swap       {size(swap)} of {size(m.get('SwapTotal', 0))}"]
        if name == "disk":
            path, total, free = current.get("disk", ["?", 0, 0])
            return ["Disk where Roux builds",
                    f"Used       {size(total - free)} of {size(total)}",
                    f"Free       {size(free)}",
                    f"Path       {fit(path, 40)}"]
        if name == "io":
            some = current.get("io", {}).get("some", {})
            full = current.get("io", {}).get("full", {})
            return ["Disk activity",
                    f"Waiting    {some.get('avg10', 0):.0f}% of the last 10 s on disk",
                    f"Average    {some.get('avg60', 0):.0f}% over 1 min, {some.get('avg300', 0):.0f}% over 5 min",
                    f"Stalled    {full.get('avg10', 0):.0f}% of the last 10 s, every task waiting",
                    f"Reading    {rate(values.get('read', 0)).strip()}/s",
                    f"Writing    {rate(values.get('write', 0)).strip()}/s"]
        if name == "net":
            rates = sorted(values.get("net", {}).items(), key=lambda item: -(item[1][0] + item[1][1]))
            lines = ["Network"]
            for iface, (down, up) in rates[:5]:
                lines.append(f"{iface:<10} ↓{rate(down).strip():>6}/s  ↑{rate(up).strip():>6}/s")
            return lines if len(lines) > 1 else ["Network", "No interfaces"]
        return []

    def overlay(self, mouse, columns):
        if self.origin is None or not mouse or mouse[1] != 0:
            return []
        column = mouse[0]
        for name, start, end in self.spans:
            if self.origin + start <= column < self.origin + end:
                lines = self.details(name)
                if not lines:
                    return []
                width = min(columns - 2, {"cpu": 46, "mem": 42, "disk": 55, "io": 62, "net": 42}[name])
                left = max(0, min(self.origin + start, columns - width - 1))
                out = [f"\x1b[2;{left + 1}H{C['accent']}┌{'─' * (width - 2)}┐{RESET}"]
                for index, line in enumerate(lines):
                    colour = C["accent"] + BOLD if index == 0 else C["text"]
                    out.append(f"\x1b[{3 + index};{left + 1}H{C['accent']}│{RESET} {colour}{fit(line, width - 4):<{width - 4}}{RESET} {C['accent']}│{RESET}")
                out.append(f"\x1b[{3 + len(lines)};{left + 1}H{C['accent']}└{'─' * (width - 2)}┘{RESET}")
                return out
        return []


STATUS = Status()


class Toast:
    def __init__(self):
        self.enabled = False
        self.lines = []
        self.box = None
        path = os.environ.get("UI_TOAST_FILE", "")
        if path and not os.environ.get("UI_TOAST_BUSY") and os.environ.get("UI_TOAST_ACTION"):
            try:
                with open(path, encoding="utf-8") as handle:
                    self.lines = [line.rstrip("\n") for line in handle if line.strip()][:3]
            except OSError:
                pass

    def active(self):
        return self.enabled and bool(self.lines)

    def line(self, rows, columns):
        self.box = None
        if not self.active():
            return None
        details = "  ".join(self.lines[1:2])
        text = fit(f"{self.lines[0]}: {details}" if details else self.lines[0], columns - 18)
        self.box = (0, rows - 3, columns, rows - 2)
        return f" {C['accent']}●{RESET} {C['text']}{text}{RESET}   {C['accent']}F2{RESET} {C['dim']}review{RESET}"

    def opened(self, key, screen):
        if not self.active():
            return False
        if key == "f2":
            return True
        if key == "mouse" and screen.clicked and self.box and screen.mouse:
            column, row = screen.mouse
            left, top, right, bottom = self.box
            return left <= column < right and top <= row < bottom
        return False


TOAST = Toast()


class Activity:
    """Packages another Roux is building now, from the stamp locks it holds (read from /proc/locks)."""

    def __init__(self):
        self.root = os.environ.get("UI_DISK_PATH", "")
        self.when = 0
        self.names = []

    def building(self):
        if not self.root or time.time() - self.when < 2:
            return self.names
        self.when = time.time()
        held = set()
        try:
            with open("/proc/locks", encoding="utf-8") as handle:
                for line in handle:
                    field = line.split()
                    if len(field) > 5 and field[1] == "FLOCK" and field[3] == "WRITE":
                        held.add(int(field[5].rsplit(":", 1)[-1]))
        except (OSError, ValueError):
            held = set()
        if not held:
            self.names = []
            return self.names
        names = []
        for pattern in ("*/stamp/*.lock", "*/platform/*/stamp/*.lock"):
            for path in glob.glob(os.path.join(self.root, pattern)):
                try:
                    if os.stat(path).st_ino in held:
                        names.append(os.path.basename(path)[:-5])
                except OSError:
                    pass
        self.names = sorted(set(names))
        return self.names

    def line(self, columns):
        names = self.building()
        if not names:
            return None
        shown = ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")
        return f" {C['accent']}●{RESET} {C['text']}{fit('Another Roux is building ' + shown, columns - 4)}{RESET}"


ACTIVITY = Activity()


class ToastOpened(Exception):
    pass


def header(title, columns):
    brand = f" {C['accent']}{BOLD}MustardOS{RESET} {C['dim']}│{RESET} "
    available = columns - len(ANSI.sub("", brand)) - 1
    # Reserve title space even on short menus so metrics stay put between screens.
    stats, width = STATUS.bar(columns, available - min(20, available // 2) - 2)
    name = fit(title, available - width - (2 if width else 0))
    gap = available - len(name) - width
    return f"{brand}{C['text']}{BOLD}{name}{RESET}{' ' * gap}{stats}"


def divider(columns):
    return f" {C['dim']}{'─' * (columns - 2)}{RESET}"


def footer(hints, columns):
    clock = time.strftime("%H:%M")
    hint = fit(hints, columns - len(clock) - 4)
    gap = columns - len(hint) - len(clock) - 2
    return f" {keys_text(hint)}{' ' * gap}{C['dim']}{clock}{RESET}"


def frame(screen, title, text, hints, list_view=False):
    rows, columns = screen.size()
    top = [
        header(title, columns),
        divider(columns),
    ]
    busy = ACTIVITY.line(columns)
    if busy:
        top.append(busy)
    for line in wrap(text, columns - 4) if text else []:
        top.append(f"  {C['text']}{fit(line, columns - 4)}")
    if text:
        top.append("")
    body_end = rows - 3 - int(TOAST.active())
    if list_view and len(top) >= body_end:
        top = top[:body_end - 2] + [f"  {C['dim']}…{RESET}"]
    bottom = footer(hints, columns)
    return top, bottom, body_end - len(top), columns


def keys_text(hints):
    parts = []
    for part in hints.split("   "):
        key, _, words = part.partition(" ")
        if not words or " of " in part or key.endswith(":") or key in ("rows", "following") or key.isdigit():
            parts.append(f"{C['dim']}{part}{RESET}")
        else:
            parts.append(f"{C['accent']}{key}{RESET} {C['dim']}{words}{RESET}")
    return "   ".join(parts)


KEY_HELP = {
    "menu": [("↑ ↓, wheel, hover", "move"), ("1 to 9", "choose that item in a short menu"), ("Enter, →, click", "choose"),
             ("Esc, q, ←", "back"), ("/", "filter a long list"), ("F2", "open the update notice"), ("?", "this list")],
    "checklist": [("↑ ↓, wheel, hover", "move"), ("Space, click", "tick or untick"), ("p", "tick the highlighted item's whole group"),
                  ("a", "tick or untick everything shown"), ("v", "switch between ticked items and all items"), ("/", "filter a long list"), ("Enter", "accept"),
                  ("Esc, q", "back"), ("?", "this list")],
    "view": [("↑ ↓, wheel", "scroll"), ("PgUp PgDn, Space", "page"), ("Home End", "start or end"),
             ("n, p", "next or previous error, wrapping at either end"), ("q, Esc, Enter", "close"), ("?", "this list")],
    "follow": [("↑ ↓, wheel", "scroll back"), ("PgUp PgDn", "page"), ("Home", "start of the log"),
               ("Tab / Shift+Tab", "select an active package"), ("Enter", "follow its compiler output"),
               ("Esc", "return from package output"), ("End", "follow the log again"), ("Ctrl+C", "cancel the work"), ("?", "this list")],
    "watch": [("↑ ↓, wheel", "scroll back"), ("PgUp PgDn", "page"), ("Home", "start of the log"),
              ("Tab / Shift+Tab", "select an active package"), ("Enter", "follow its compiler output"),
              ("Esc, q", "leave; the other Roux carries on"), ("End", "follow the log again"), ("?", "this list")],
    "form": [("↑ ↓", "move"), ("Enter", "edit a value or pick Save or Cancel"), ("← →, click ‹ ›", "change a choice"),
             ("Click − or +", "adjust a whole number"), ("Click a value", "place the text cursor"),
             ("s", "save"), ("Esc", "cancel, or undo an edit"), ("?", "this list")],
}


def run_keys(screen, title, kind):
    entries = KEY_HELP[kind]
    width = max(len(key) for key, _ in entries)
    while True:
        top, bottom, height, columns = frame(screen, f"{title}: keys", "", "any key   close")
        lines = list(top) + [""]
        for key, what in entries:
            indent = width + 5
            description = textwrap.wrap(what, max(1, columns - indent - 1))
            lines.append(f"   {C['accent']}{key:<{width}}{RESET}  {C['text']}{description[0]}")
            lines.extend(f"{' ' * indent}{C['text']}{line}" for line in description[1:])
        lines += [""] * (screen.size()[0] - len(lines) - 1) + [bottom]
        screen.draw(lines)
        key = screen.key(0.5)
        if key and key not in ("mouse", "hover", "unknown"):
            return


def scroll(index, offset, height, count):
    if index < offset:
        offset = index
    if index >= offset + height:
        offset = index - height + 1
    return max(0, min(offset, max(0, count - height)))


def spaced_rows(index, offset, height, count, first_button):
    """Separate each action from the preceding row without giving the gap focus."""
    focus = index + max(0, index - first_button + 1)
    total = count + (count - first_button)
    offset = scroll(focus, offset, height, total)
    visible = []
    for row in range(offset, min(offset + height, total)):
        if row < first_button:
            visible.append(row)
        else:
            button, after_gap = divmod(row - first_button, 2)
            visible.append(first_button + button if after_gap else None)
    return offset, visible


def pointed_item(screen, key, top, columns, offset, visible):
    if key == "hover" or (key == "mouse" and screen.clicked):
        column, row = screen.mouse
        if 2 <= column < columns - 2 and top <= row < top + visible:
            return offset + row - top
    return None


def move(key, index, count, page):
    if key == "wheelup":
        return max(0, index - 1)
    if key == "wheeldown":
        return min(count - 1, index + 1)
    if key in ("up", "k"):
        return (index - 1) % count
    if key in ("down", "j", "tab"):
        return (index + 1) % count
    if key == "backtab":
        return (index - 1) % count
    if key == "home":
        return 0
    if key == "end":
        return count - 1
    if key == "pgup":
        return max(0, index - page)
    if key == "pgdn":
        return min(count - 1, index + page)
    return index


def pairs(args, width):
    return [args[i:i + width] for i in range(0, len(args) - width + 1, width)]


def label_width(items):
    tags = [tag for tag, desc, *_ in items if tag != desc]
    return min(32, max((len(tag) for tag in tags), default=0))


def item_text(tag, desc, width, number=0, colour=False, icons=False):
    lead = f"{number} " if number else ""
    icon = ICONS.of(tag) if icons else ""
    tag = "" if tag.startswith(":") else tag
    if tag == desc or not width:
        return lead + icon + desc
    if not colour:
        return f"{lead}{icon}{tag:<{width}}  {desc}"
    if icon:
        lead += f"{C['accent']}{icon}{C['dim']}"
    return f"{C['dim']}{lead}{tag:<{width}}{RESET}  {C['text']}{desc}"


def remembered(title, items):
    path = os.environ.get("UI_STATE", "")
    key = title + "\x1f" + "\x1f".join(tag for tag, _ in items)
    try:
        with open(path, encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError):
        state = {}
    tags = [tag for tag, _ in items]
    start = tags.index(state[key]) if state.get(key) in tags else 0
    query = state.get(key + "\x1equery", "")

    def keep(tag, filtered=""):
        if not path:
            return
        state[key] = tag
        state[key + "\x1equery"] = filtered
        try:
            with open(path + ".new", "w", encoding="utf-8") as handle:
                json.dump(state, handle)
            os.replace(path + ".new", path)
        except OSError:
            pass

    return start, query, keep


def run_menu(screen, title, text, items, root=False):
    index, query, keep = remembered(title, items)
    offset, width = 0, label_width(items)
    return menu_loop(screen, title, text, items, index, offset, width, keep, query, root)


class MenuAction(Enum):
    BACK = "Back"
    QUIT = "Quit"
    APPLY = "Apply"


def action_row(action, selected, columns):
    label = button_caption(action.value)
    if selected:
        return f" {C['accent']}›{RESET}{C['mark']} {label:<{columns - 6}} {RESET}"
    return f"   {C['accent']}{label}{RESET}"


# Each command lists the arguments accepted by the corresponding Roux action.
MENU_DETAILS = {
    "root": {
        "setup": ("Check this machine, set up the VM Roux builds in, build Roux's own tools and fetch the MustardOS repositories. Do this once, first.", "setup"),
        "image": ("Choose devices and a cookbook, then review the build estimate.", "image --cookbook COOKBOOK DEVICE"),
        "updates": ("Review available versions and choose which recipes to update.", ""),
        "packages": ("Browse recipes, choose what goes into an image or assemble a package set.", ""),
        "system": ("Build the toolchain, work with boot files or prepare a release.", ""),
        "info": ("Inspect device support, host health, storage and previous builds.", ""),
        "settings": ("Choose a build target, edit builder preferences or update repositories.", ""),
        "quit": ("Close the Roux menu and return to the terminal.", ""),
    },
    "Packages": {
        "new": ("Answer a few questions and Roux writes the recipe, or the device folder.", "new"),
        "surprise": ("Picks a libretro core you have not built yet, and says what it plays.", "surprise"),
        "recipes": ("Browse package versions and open a recipe to inspect or build it.", "list"),
        "cookbooks": ("Browse the selections of applications and cores available for images.", "cookbook list"),
        "set": ("Choose a package set to assemble into a runtime tree.", "rootfs SET"),
        "overlay": ("Choose a package set to pack as an overlay tarball.", "overlay SET"),
    },
    "System": {
        "release": ("Choose devices and a cookbook to build, verify and shrink release images.", "release --cookbook COOKBOOK DEVICE"),
        "queue": ("Line up builds to start while you are away from this computer.", "queue"),
        "toolchain": ("Build the compiler and tools for the selected target.", "toolchain"),
        "base": ("Inspect stock image partitions or import a base kit from a card.", "base list"),
        "boot": ("Inspect boot sources and build or unpack a device’s boot files.", "boot list"),
        "vm": ("See which Debian version builds run in, and update it.", "vm"),
    },
    "queue": {
        "run": ("Waits until this computer has been left alone, and pauses whenever you come back.", "queue run"),
        "now": ("Builds start straight away, one after another, and do not pause when you use this computer.", "queue run --now"),
        "add": ("Choose something to build later.", "queue add COMMAND"),
        "remove": ("Tick the builds you no longer want.", "queue remove NUMBER"),
    },
    "vm": {
        "check": ("Ask Debian whether a newer version is out.", "vm check"),
        "update": ("Downloads the newest packages and tests them before they replace the ones in use.", "vm update"),
        "undo": ("Returns to the packages used before the last update.", "vm undo"),
        "reset": ("Removes it. The next build sets it up again from the packages already downloaded.", "vm reset"),
    },
    "plan": {
        "now": ("Start building straight away.", ""),
        "later": ("Keep this for when you are away. System > Build queue starts it.", ""),
    },
    "Information": {
        "devices": ("Browse device layouts, boot sources, base kits and image details.", "devices"),
        "health": ("Check the workstation, toolchain, repositories and device sources.", "health"),
        "disk": ("Measure storage use and review files eligible for cleanup.", "disk"),
        "runs": ("Read the full log of anything the menu has run, newest first.", "history"),
        "history": ("Inspect recent, failed or slow package builds.", "history"),
        "changes": ("Read release notes for a device: cores, packages and size compared with the image before.", "changes DEVICE"),
        "trophies": ("See what your builds have earned, and what is left to earn.", "trophies"),
        "year": ("See this year’s builds in numbers, with a chart of each day or month.", "year"),
    },
    "Settings": {
        "setup": ("Check this machine again, rebuild any of Roux's own tools that are missing and update the repositories.", "setup"),
        "settings": ("Change anything about how Roux builds, in sections.", ""),
        "target": ("Choose the architecture and platform for subsequent builds.", ""),
        "repos": ("Update the local MustardOS repositories.", "repos"),
    },
}


def menu_detail(context, title, tag, desc):
    if tag is MenuAction.QUIT:
        return "Close this and return to the terminal. The other Roux carries on.", ""
    if tag is MenuAction.BACK:
        return "Return to the previous menu.", ""
    detail, command = MENU_DETAILS.get(context, {}).get(tag, (desc, ""))
    args = command.split()
    example = any(arg.isupper() for arg in args)
    if context == "recipe" and tag in ("build", "update", "check"):
        args = [{"build": "build", "update": "bump", "check": "updates"}[tag], title]
    elif context == "device" and tag in ("image", "boot", "unpack"):
        args = ["image", title] if tag == "image" else ["boot", "build" if tag == "boot" else "unpack", title.lower()]
    elif context == "cookbook":
        name = title[len("Cookbook "):]
        if tag in ("show", "remove"):
            args = ["cookbook", tag, name]
        elif tag == "platform":
            args, example = ["cookbook", "platform", name, "PLATFORM", "PACKAGE"], True
        elif tag == "image":
            args, example = ["image", "--cookbook", name, "DEVICE"], True
    elif context == "updates" and tag in ("check", "retry"):
        args = ["updates", "--failed"] if tag == "retry" else ["updates"]
    elif context == "base":
        if tag == "list":
            args = ["base", "list"]
        elif tag == "rip":
            args, example = ["base", "rip", "DEVICE", "SOURCE"], True
    elif context == "history" and tag in ("recent", "failed", "slow"):
        args = ["history", tag]
    if not args:
        return detail, ""
    prefix = ["./roux"]
    if arch := os.environ.get("ROUX_ARCH"):
        prefix.extend(["-a", arch])
    if platform := os.environ.get("ROUX_PLATFORM"):
        if context != "updates" and (context != "recipe" or tag == "build"):
            prefix.extend(["-p", platform])
    return detail, ("Example  " if example else "CLI  ") + shlex.join(prefix + args)


class ListFilter:
    def __init__(self, items, query=""):
        self.items = items
        self.query = query
        self.cursor = len(query)
        self.typing = False
        self.previous = None
        self.shown = items

    def matches(self):
        if self.query != self.previous:
            words = self.query.casefold().split()
            if words:
                # Extending the query can only narrow the previous matches.
                candidates = self.shown if self.previous and self.query.startswith(self.previous) else self.items
                self.shown = []
                for item in candidates:
                    text = (item[0] + " " + item[1]).casefold()
                    if all(word in text for word in words):
                        self.shown.append(item)
            else:
                self.shown = self.items
            self.previous = self.query
        return self.shown

    def hint(self, columns):
        value, pos = field(self.query, self.cursor, max(6, columns - 32))
        return f"Filter: {value[:pos]}▏{value[pos:]}   Enter keep   Esc clear"

    def labels(self):
        if self.query:
            return ["Filter", "Clear"]
        return ["Filter"] if len(self.items) > 12 or self.typing else []

    def handle(self, key, clicked):
        if clicked == 1 or (key == "esc" and (self.typing or self.query)):
            self.query, self.cursor, self.typing = "", 0, False
        elif clicked == 0 or (key == "/" and not self.typing):
            self.typing = True
        elif self.typing:
            if key in ("up", "down", "wheelup", "wheeldown", "pgup", "pgdn"):
                self.typing = False
                return False
            if key == "enter":
                self.typing = False
            else:
                self.query, self.cursor = edit_key(key, self.query, self.cursor)
        else:
            return False
        return True


def menu_loop(screen, title, text, items, index, offset, width, keep, query="", root=False):
    quits = os.environ.get("UI_MENU_QUITS") == "1"
    actions = [] if root else [(MenuAction.QUIT if quits else MenuAction.BACK, "")]
    context = os.environ.get("UI_MENU_CONTEXT", "")
    icons = context in ("root", "running")
    search = ListFilter(items, query)
    chosen = items[index][0] if items else None
    while True:
        query = search.query
        shown = search.matches()
        matches = len(shown)
        shown = shown + actions
        tags = [tag for tag, _ in shown]
        index = tags.index(chosen) if chosen in tags else min(index, max(0, matches - 1))
        if search.typing:
            hint = search.hint(screen.size()[1])
        elif query:
            hint = f"Filter: {query}   Enter choose   Esc clear   / filter   ? keys"
        else:
            leave = "Esc quit" if root or quits else "Esc back"
            hint = ("1-9 or " if len(items) <= 9 else "") + f"Enter choose   {leave}" + ("   / filter" if len(items) > 12 else "") + "   ? keys"
        top, bottom, height, columns = frame(screen, title, text, hint, list_view=True)
        # Reserve a steady detail area so hovering never moves the list under the mouse.
        panel_height = 5 if columns < 70 else 3
        if height < panel_height + 5:
            trim = min(len(top) - 2, panel_height + 5 - height)
            if trim:
                del top[-trim:]
                height += trim
        height -= panel_height
        if not matches and height > 1:
            top.append(f"   {C['dim']}{fit('Nothing matches ' + query, columns - 4)}")
            height -= 1
        offset, visible = spaced_rows(index, offset, height, len(shown), matches)
        lines = list(top)
        numbered = len(items) <= 9 and not query
        for row in visible:
            if row is None:
                lines.append("")
                continue
            tag, desc = shown[row]
            if isinstance(tag, MenuAction):
                lines.append(action_row(tag, row == index, columns))
                continue
            number = row + 1 if numbered else 0
            if row == index:
                body = fit(item_text(tag, desc, width, number, icons=icons), columns - 6)
                lines.append(f" {C['accent']}›{RESET}{C['mark']} {body:<{columns - 6}} {RESET}")
            else:
                plain = fit(item_text(tag, desc, width, number, icons=icons), columns - 6)
                lines.append(f"   {C['text']}{plain}" if plain.endswith("…") else f"   {item_text(tag, desc, width, number, True, icons)}")
        position = f"{matches} matches" if query else ""
        if len(items) > 12 and index < matches:
            position = f"{index + 1} of {matches}"
        lines += [""] * (len(top) + height - len(lines))
        filter_row = len(lines)
        labels = search.labels()
        lines.append(list_actions(columns, position, labels, button_at(screen, len(lines), labels)))
        if shown:
            detail, command = menu_detail(context, title, *shown[index])
            tag, desc = shown[index]
            if (detail == desc and not isinstance(tag, MenuAction) and
                    len(item_text(tag, desc, width, index + 1 if numbered else 0, icons=icons)) <= columns - 6):
                detail = ""
            command_lines = textwrap.wrap(command, columns - 4)
            room = max(1, panel_height - len(command_lines))
            detail_lines = textwrap.wrap(detail, columns - 4)
            if len(detail_lines) > room:
                detail_lines[room - 1] = fit(" ".join(detail_lines[room - 1:]), columns - 4)
            lines.extend("  " + C["text"] + line for line in detail_lines[:room])
            lines.extend("  " + C["accent"] + line for line in command_lines[:panel_height - room])
        lines += [""] * (screen.size()[0] - len(lines) - 1) + [bottom]
        screen.draw(lines)
        key = screen.key(0.5)
        if not key:
            continue
        if key == "?" and not search.typing:
            run_keys(screen, title, "menu")
            continue
        if TOAST.opened(key, screen):
            if index < matches:
                keep(shown[index][0], query if len(items) > 40 else "")
            raise ToastOpened()
        pointed = pointed_item(screen, key, len(top), columns, 0, len(visible))
        if pointed is not None:
            pointed = visible[pointed]
        if pointed is not None:
            index, chosen = pointed, shown[pointed][0]
            if key == "hover":
                continue
            search.typing, key = False, "enter"
        if search.handle(key, button_click(screen, key, filter_row, labels)):
            if search.query != query:
                index, chosen = 0, None
            continue
        if not shown:
            if key in ("esc", "q", "left", "h", "backspace"):
                return None
            continue
        if key in ("enter", "right", "l"):
            if index >= matches:
                return None
            keep(shown[index][0], query if len(items) > 40 else "")
            return shown[index][0]
        if key in ("esc", "q", "left", "h", "backspace"):
            if index < matches:
                keep(shown[index][0])
            return None
        if key.isdigit() and key != "0" and int(key) <= matches and len(items) <= 9 and not query:
            keep(shown[int(key) - 1][0])
            return shown[int(key) - 1][0]
        else:
            index = move(key, index, len(shown), height)
        chosen = shown[index][0]


def run_checklist(screen, title, text, items):
    actions = [(MenuAction.BACK, "", ""), (MenuAction.APPLY, "", "")]
    marks = {tag: state == "on" for tag, _, state in items}
    index, offset, width = 0, 0, label_width(items)
    search = ListFilter(items)
    grouped = any("," in desc for _, desc, _ in items)
    ticked_only = False
    chosen = items[0][0] if items else None
    while True:
        query = search.query
        shown = search.matches()
        if ticked_only:
            shown = [item for item in shown if marks[item[0]]]
        matches = len(shown)
        shown = shown + actions
        tags = [tag for tag, _, _ in shown]
        index = tags.index(chosen) if chosen in tags else min(index, max(0, matches - 1))
        ticked = sum(marks.values())
        if search.typing:
            hint = search.hint(screen.size()[1])
        elif query:
            hint = f"Filter: {query}   Space tick   a all shown   / edit filter   Esc clear   Enter accept"
        else:
            hint = ("Space tick   Enter accept   Esc back" + ("   p group" if grouped else "") + "   a all"
                    + ("   / filter" if len(items) > 12 else "") + "   ? keys")
        if not search.typing:
            hint = ("v show all   " if ticked_only else "v show ticked   ") + hint
        top, bottom, height, columns = frame(screen, title, text, hint, list_view=True)
        if not matches and height > 1:
            message = "No ticked items match" if ticked_only else "No matching items"
            top.append(f"   {C['dim']}{fit(message, columns - 4)}")
            height -= 1
        offset, visible = spaced_rows(index, offset, height, len(shown), matches)
        lines = list(top)
        for row in visible:
            if row is None:
                lines.append("")
                continue
            tag, desc, _ = shown[row]
            if isinstance(tag, MenuAction):
                lines.append(action_row(tag, row == index, columns))
                continue
            box = "✓" if marks[tag] else " "
            body = fit(item_text(tag, desc, width), columns - 10)
            if row == index:
                lines.append(f" {C['accent']}›{RESET}{C['mark']}[{box}]  {body:<{columns - 10}} {RESET}")
            else:
                lines.append(f"  {C['accent'] if marks[tag] else C['dim']}[{box}]{RESET}  {C['text']}{body}")
        lines += [""] * (len(top) + height - len(lines))
        filter_row = len(lines)
        labels = search.labels()
        hidden = ticked - sum(marks[tag] for tag in tags[:matches]) if query else 0
        review_label = "Show all" if ticked_only else "Show ticked"
        if columns >= 64:
            labels.append(review_label)
        if hidden and columns < 64:
            status = f"{ticked}✓ {hidden} hidden"
        else:
            status = f"{ticked} ticked" + (f" · {hidden} hidden" if hidden else "")
        if query and columns >= 80:
            status += f" · {matches} shown"
        lines.append(list_actions(columns, status, labels, button_at(screen, len(lines), labels)))
        lines += [""] * (screen.size()[0] - len(lines) - 1) + [bottom]
        screen.draw(lines)
        key = screen.key(0.5)
        if not key:
            continue
        if key == "?" and not search.typing:
            run_keys(screen, title, "checklist")
            continue
        pointed = pointed_item(screen, key, len(top), columns, 0, len(visible))
        if pointed is not None:
            pointed = visible[pointed]
        if pointed is not None:
            index, chosen = pointed, shown[pointed][0]
            if key == "hover":
                continue
            search.typing, key = False, "space"
        clicked = button_click(screen, key, filter_row, labels)
        if clicked is not None and labels[clicked] == review_label:
            key, search.typing, clicked = "v", False, None
        if search.handle(key, clicked):
            if search.query != query:
                index, chosen = 0, None
            continue
        if index >= matches and key in ("space", "enter") and shown[index][0] is MenuAction.BACK:
            return None
        elif key == "enter" or (key == "space" and index >= matches):
            return [tag for tag, _, _ in items if marks[tag]]
        elif key in ("esc", "q"):
            return None
        elif not shown:
            continue
        elif key == "space":
            marks[shown[index][0]] = not marks[shown[index][0]]
        elif key == "v":
            ticked_only = not ticked_only
            index, chosen = 0, None
            continue
        elif key == "a":
            state = not all(marks[tag] for tag in tags[:matches])
            for tag in tags[:matches]:
                marks[tag] = state
        elif key == "p" and "," in shown[index][1]:
            group = shown[index][1].split(",", 1)[0]
            members = [tag for tag, desc, _ in items if desc.split(",", 1)[0] == group]
            state = not all(marks[tag] for tag in members)
            for tag in members:
                marks[tag] = state
        else:
            index = move(key, index, len(shown), height)
        if shown:
            chosen = shown[min(index, len(shown) - 1)][0]


def edit_key(key, value, cursor):
    if key == "left":
        return value, max(0, cursor - 1)
    if key == "right":
        return value, min(len(value), cursor + 1)
    if key == "home":
        return value, 0
    if key == "end":
        return value, len(value)
    if key == "backspace" and cursor:
        return value[: cursor - 1] + value[cursor:], cursor - 1
    if key == "delete":
        return value[:cursor] + value[cursor + 1:], cursor
    if key == "space":
        key = " "
    if key and len(key) == 1 and key.isprintable():
        return value[:cursor] + key + value[cursor:], cursor + 1
    if key == "\x15":
        return "", 0
    return value, cursor


def field(value, cursor, width):
    start = max(0, cursor - width + 1)
    return value[start:start + width], cursor - start


SCROLL = {"up": -1, "k": -1, "down": 1, "j": 1, "wheelup": -3, "wheeldown": 3, "pgup": -10, "pgdn": 10}


def dialog(screen, title, text, hint, labels, chosen, offset, extra=()):
    """Text that scrolls when it is too tall, with any extra lines and the buttons always on screen."""
    top, bottom, height, columns = frame(screen, title, "", hint)
    body = [f"  {C['text']}{fit(line, columns - 4)}" for line in wrap(text, columns - 4)] if text else []
    reserve = 2 + (len(extra) + 1 if extra else 0)
    room = max(1, height - reserve)
    overflow = len(body) > room
    offset = max(0, min(offset, len(body) - room)) if overflow else 0
    lines = top + body[offset:offset + room]
    extra_row = None
    if extra:
        lines.append("")
        extra_row = len(lines)
        lines += list(extra)
    lines.append("")
    button_row = len(lines)
    hot = button_at(screen, button_row, labels)
    status = f"↑↓ scroll   lines {offset + 1}-{offset + room} of {len(body)}" if overflow else ""
    lines.append(list_actions(columns, status, labels, hot if chosen is None else chosen))
    lines += [""] * (screen.size()[0] - len(lines) - 1) + [bottom]
    return lines, button_row, offset, overflow, extra_row, hot


def run_input(screen, title, text, value):
    cursor, offset = len(value), 0
    labels = ["OK", "Cancel"]
    while True:
        columns = screen.size()[1]
        shown, at = field(value, cursor, columns - 8)
        lines, row, offset, overflow, field_row, _ = dialog(
            screen, title, text, "Enter accept   Esc cancel   Ctrl+U clear", labels, None, offset,
            [f"  {C['accent']}›{RESET} {C['text']}{shown}"])
        screen.draw(lines, (field_row, 4 + at))
        key = screen.key(0.5)
        clicked = button_click(screen, key, row, labels)
        if key == "enter" or clicked == 0:
            return value
        if key == "esc" or clicked == 1:
            return None
        if overflow and key in SCROLL and key not in ("k", "j"):
            offset += SCROLL[key]
        elif key and key not in ("mouse", "hover", "unknown"):
            value, cursor = edit_key(key, value, cursor)


def button_caption(label):
    return f"[ {label} ]"


def buttons(labels, chosen):
    out = []
    for index, label in enumerate(labels):
        colour = C["mark"] if index == chosen else C["accent"]
        out.append(f"{colour}{button_caption(label)}{RESET}")
    return "  " + "   ".join(out)


def list_actions(columns, status, labels, chosen=None):
    action = buttons(labels, chosen) if labels else ""
    if not status:
        return action
    available = columns - 2 - len(ANSI.sub("", action))
    status = fit(status, available - 1)
    gap = available - len(status)
    return f"{action}{' ' * max(1, gap)}{C['dim']}{status}{RESET}"


def button_at(screen, row, labels):
    if not screen.mouse or screen.mouse[1] != row:
        return None
    left = 2
    for index, label in enumerate(labels):
        right = left + len(button_caption(label))
        if left - 1 <= screen.mouse[0] <= right:
            return index
        left = right + 3
    return None


def button_click(screen, key, row, labels):
    if key == "mouse" and screen.clicked:
        return button_at(screen, row, labels)
    return None


def run_confirm(screen, title, text):
    chosen, offset = 1, 0
    labels = ["Yes", "No"]
    while True:
        lines, row, offset, overflow, _, _ = dialog(
            screen, title, text, "← → choose   y yes   n no   Enter accept   Esc no", labels, chosen, offset)
        screen.draw(lines)
        key = screen.key(0.5)
        clicked = button_click(screen, key, row, labels)
        if clicked is not None:
            return clicked == 0
        if key == "hover" and button_at(screen, row, labels) is not None:
            chosen = button_at(screen, row, labels)
        elif overflow and key in SCROLL:
            offset += SCROLL[key]
        elif key in ("up", "down", "left", "right", "tab", "backtab", "h", "l"):
            chosen = 1 - chosen
        elif key in ("y", "Y"):
            return True
        elif key in ("n", "N", "esc", "q"):
            return False
        elif key == "enter":
            return chosen == 0


def run_message(screen, title, text):
    offset = 0
    while True:
        lines, row, offset, overflow, _, _ = dialog(screen, title, text, "Enter continue", ["OK"], 0, offset)
        screen.draw(lines)
        key = screen.key(0.5)
        if key in ("enter", "esc", "q", "space") or button_click(screen, key, row, ["OK"]) == 0:
            return
        if overflow and key in SCROLL:
            offset += SCROLL[key]


def wrap_log(line, width):
    plain = ANSI.sub("", line).expandtabs(4)
    stamp = STAMP.match(plain)
    head = indent = ""
    if stamp:
        head = f"{C['dim']}{stamp.group(1)}{RESET}  "
        indent = " " * 10
        plain = plain[stamp.end():]
    room = max(10, width - len(indent))
    colour, mark = C["text"], ""
    lower = plain.lower()
    body = plain.lstrip(" ")
    lead = plain[:len(plain) - len(body)]
    if body.startswith("✓ "):
        mark = lead + C["good"] + "✓" + RESET + C["text"]
    elif body.startswith("! "):
        mark = lead + C["accent"] + "!" + RESET + C["text"]
    elif body.startswith("✗ "):
        mark = lead + C["bad"] + BOLD + "✗" + RESET + C["text"]
    elif body.startswith("Fix: "):
        mark = lead + C["accent"] + "Fix:" + RESET + C["text"]
    elif lower.startswith("error:"):
        colour = C["bad"]
    elif plain.startswith(">>>"):
        mark = C["accent"] + ">>>" + RESET + C["text"]
    elif lower.startswith("warning:"):
        mark = C["accent"] + plain[:8] + RESET + C["text"]
    elif "error" in lower or "failed" in lower or "fatal" in lower:
        colour = C["bad"]
    elif lower.startswith(("built ", "verified ", "complete")):
        colour = C["good"]
    if len(plain) <= room and plain.isascii():
        pieces = [plain.rstrip(" \t\n\r\v\f")]
    else:
        columns = list(re.finditer(r"\s{2,}", plain[: room // 2]))
        hang = " " * columns[-1].end() if columns and len(plain) > room else ""
        pieces = textwrap.wrap(plain, room, break_long_words=True, break_on_hyphens=False, replace_whitespace=False,
                               subsequent_indent=hang) or [""]
    if mark:
        pieces[0] = mark + pieces[0][len(ANSI.sub("", mark)):]
    return [(head if index == 0 else indent) + colour + piece for index, piece in enumerate(pieces)]


def positive_setting(name, default):
    try:
        value = int(os.environ.get(name, default))
        if value > 0:
            return value
    except ValueError:
        pass
    raise SystemExit(f"{name} must be a positive integer")


LOG_CHUNK = positive_setting("ROUX_LOG_READ_KIB", 128) * 1024
LOG_HISTORY_BYTES = positive_setting("ROUX_LOG_HISTORY_MIB", 4) * 1024 * 1024
LOG_HISTORY = positive_setting("ROUX_LOG_HISTORY_LINES", 5000)


def read_lines(path):
    with open(path, encoding="utf-8", errors="replace") as handle:
        while piece := handle.readline(LOG_CHUNK):
            yield piece.rstrip("\n").replace("\r", "")


def wrap_page(line, width):
    """Rows of a report Roux wrote itself, which keep their own colours and are not searched for errors."""
    plain = ANSI.sub("", line)
    if len(plain) <= width:
        return [C["text"] + line.replace(RESET, RESET + C["text"])]
    return [C["text"] + piece for piece in wrap(plain, width)]


def run_view(screen, title, path, start="end"):
    # SQLite deletes its private temporary database when the connection closes.
    db = sqlite3.connect("")
    try:
        saved_view(screen, title, path, start, db)
    finally:
        db.close()


def saved_view(screen, title, path, start, db):
    db.executescript("""
        CREATE TABLE rows (n INTEGER PRIMARY KEY, text TEXT);
        CREATE TABLE errors (id INTEGER PRIMARY KEY, row INTEGER UNIQUE);
        CREATE TABLE phases (row INTEGER PRIMARY KEY, name TEXT);
    """)
    page = start == "page"
    offset = 0 if start == "top" or page else None
    selected_error = wrapped_width = None
    while True:
        rows, columns = screen.size()
        if wrapped_width != columns:
            db.executescript("DELETE FROM rows; DELETE FROM errors; DELETE FROM phases;")
            total = errors = 0
            for line in read_lines(path):
                plain = ANSI.sub("", line)
                phase = None if page else BUILD_PHASE.match(plain)
                if phase:
                    db.execute("INSERT INTO phases VALUES (?,?)", (total, f"{phase[1]} · {phase[2]}"))
                elif not page and FIRST_ERROR.search(plain):
                    db.execute("INSERT INTO errors VALUES (?,?)", (errors, total))
                    errors += 1
                pieces = wrap_page(line, columns - 2) if page else wrap_log(line, columns - 2)
                db.executemany("INSERT INTO rows VALUES (?,?)", enumerate(pieces, total))
                total += len(pieces)
            db.commit()
            actions = ["Back", "Prev error", "Next error"] if errors else ["Back"]
            if selected_error is not None and selected_error >= errors:
                selected_error = None
            if offset is None and start == "error" and errors:
                selected_error = 0
            if selected_error is not None:
                selected_row, = db.execute("SELECT row FROM errors WHERE id=?", (selected_error,)).fetchone()
                offset = max(0, selected_row - 3)
            wrapped_width = columns
        height = rows - 6
        if offset is None:
            offset = max(0, total - height)
        offset = max(0, min(offset, max(0, total - height)))
        out = [header(title, columns), f" {C['dim']}{'─' * (columns - 2)}{RESET}"]
        here = selected_row if selected_error is not None else offset + height - 1
        phase = db.execute("SELECT name FROM phases WHERE row<=? ORDER BY row DESC LIMIT 1", (here,)).fetchone()
        if phase:
            caption = fit("Latest phase: " + phase[0], columns - 2)
            out[1] = f" {C['accent']}{caption}{RESET}"
        out += [" " + text for text, in db.execute("SELECT text FROM rows WHERE n>=? ORDER BY n LIMIT ?", (offset, height))]
        place = f"rows {offset + 1}-{min(total, offset + height)} of {total}"
        if selected_error is not None:
            row = selected_row - offset + 2
            out[row] = C["accent"] + "›" + RESET + out[row][1:]
            place = f"error {selected_error + 1}/{errors}   {place}"
        out.append("")
        button_row = len(out)
        out.append(list_actions(columns, place if total else "Empty log", actions, button_at(screen, button_row, actions)))
        out += [""] * (rows - len(out) - 1)
        out.append(footer("↑↓ scroll   " + ("n/p errors   " if errors else "") + "q close   ? keys", columns))
        screen.draw(out)
        key = screen.key(0.5)
        clicked = button_click(screen, key, button_row, actions)
        if key in ("q", "esc", "enter") or clicked == 0:
            return
        if clicked in (1, 2):
            key = "p" if clicked == 1 else "n"
        if key == "?":
            run_keys(screen, title, "view")
            continue
        step = {"up": -1, "k": -1, "down": 1, "j": 1, "wheelup": -3, "wheeldown": 3, "pgup": -height, "pgdn": height,
                "space": height}
        if key in ("n", "p") and errors:
            if selected_error is not None:
                selected_error = (selected_error + (1 if key == "n" else -1)) % errors
            else:
                next_error = db.execute("SELECT id FROM errors WHERE row>=? ORDER BY row LIMIT 1", (offset,)).fetchone()
                index = next_error[0] if next_error else errors
                selected_error = (index if key == "n" else index - 1) % errors
            selected_row, = db.execute("SELECT row FROM errors WHERE id=?", (selected_error,)).fetchone()
            offset = max(0, selected_row - 3)
        elif key in step:
            selected_error = None
            offset = max(0, min(offset + step[key], max(0, total - height)))
        elif key == "home":
            selected_error = None
            offset = 0
        elif key == "end":
            selected_error = None
            offset = total


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii") as handle:
            return handle.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


FIRST_ERROR = re.compile(r"(?i)(\berror\b[:\]]|\*\*\* |\bfatal\b|\bundefined reference\b|\bFAILED\b|Hunk #\d+ FAILED|can't find file to patch)")
BAR = re.compile(r"\[[=> ]+\]")


def progress_line(text):
    percent = PERCENT.search(text)
    return (percent and any(text.find(mark, percent.end()) >= 0 for mark in ("ETA", "]", "|"))) or BAR.search(text)


PROGRESS = re.compile(r"^(?:\d\d:\d\d:\d\d  )?>>> Progress: (\d+) of (\d+) packages, (.+)$")
BUILD_PHASE = re.compile(r"^(?:\d\d:\d\d:\d\d  )?>>> Phase: (\S+) \| (.+)$")
BUILDING = re.compile(r"^(\d\d:\d\d:\d\d  )?>>> Building (?!the )([a-z0-9][a-z0-9.+_-]*)( .*\))$")
BUILT = re.compile(r"^(\d\d:\d\d:\d\d  )?>>> Built (\S+) in (\S+)$")
FAILED = re.compile(r"^(\d\d:\d\d:\d\d  )?Error: (\S+) failed, the full log is (.*)$")


class Tail:
    """Reads a growing log. With merge, a package's Building line turns into its result."""

    def __init__(self, path, merge=False):
        self.path = path
        self.merge = merge
        self.position = 0
        self.partial = b""
        self.file_id = None
        self.last_cr = False
        self.lines = collections.deque(maxlen=LOG_HISTORY)
        self.building = {}
        self.phases = {}
        self.logs = {}
        self.built = self.failed = 0
        self.percent = None
        self.overall = None
        self.since = {}

    def add(self, segment):
        if self.merge:
            overall = PROGRESS.match(segment)
            if overall:
                self.overall = int(overall[1]), int(overall[2]), overall[3]
                return
            log = re.fullmatch(r"(?:\d\d:\d\d:\d\d  )?>>> Package log: (\S+) \| (.+)", segment)
            if log and log[1] in self.building:
                self.logs[log[1]] = log[2]
                return
            phase = BUILD_PHASE.match(segment)
            if phase and phase[1] in self.building:
                self.phases[phase[1]] = phase[2]
            success = BUILT.match(segment)
            done = success or FAILED.match(segment)
            if done:
                self.logs.pop(done[2], None)
                if success:
                    self.built += 1
                else:
                    self.failed += 1
            record = self.building.pop(done.group(2), None) if done else None
            if done and self.phases.pop(done.group(2), None):
                # Keep completion after the package's phase announcements.
                self.lines.append([segment])
                return
            if record is not None:
                start = BUILDING.match(record[0])
                what = (start.group(2) + (start.group(3) or "")).split(" (")[0]
                if success:
                    record[0] = f"{start.group(1) or ''}✓ Built {what} in {done.group(3)}"
                else:
                    record[0] = f"{start.group(1) or ''}✗ {what} failed, log {done.group(3)}"
                return
            if self.lines and progress_line(segment) and progress_line(self.lines[-1][0]):
                self.lines[-1][0] = segment
                return
            if self.lines and segment.strip() and progress_line(self.lines[-1][0]):
                last = ANSI.sub("", self.lines[-1][0])
                if any(float(found[1]) >= 100 for found in PERCENT.finditer(last)):
                    self.lines.pop()
            start = BUILDING.match(segment)
            if start:
                record = [segment]
                self.building[start.group(2)] = record
                self.since[start.group(2)] = time.time()
                self.lines.append(record)
                return
        self.lines.append([segment])

    def poll(self, finished=False):
        try:
            with open(self.path, "rb") as handle:
                info = os.fstat(handle.fileno())
                identity = (info.st_dev, info.st_ino)
                if (self.file_id is not None and identity != self.file_id) or info.st_size < self.position:
                    self.position = 0
                    self.partial = b""
                    self.last_cr = False
                self.file_id = identity
                handle.seek(self.position)
                data = handle.read(LOG_CHUNK)
                self.position = handle.tell()
        except OSError:
            return False
        if not data and not (finished and self.partial):
            return False
        if self.last_cr and data.startswith(b"\n"):
            data = data[1:]
        self.last_cr = data.endswith(b"\r")
        parts = re.split(rb"\r\n|[\r\n]", self.partial + data)
        self.partial = parts.pop()
        if len(self.partial) >= LOG_CHUNK or (finished and self.position >= info.st_size and self.partial):
            parts.append(self.partial[:LOG_CHUNK])
            self.partial = self.partial[LOG_CHUNK:]
        for part in parts:
            segment = part.decode("utf-8", "replace")
            self.add(segment)
            plain = ANSI.sub("", segment)
            if plain.strip():
                self.percent = None
            for found in PERCENT.finditer(plain):
                value = float(found[1])
                self.percent = value if 0 <= value <= 100 else None
        used = sum(sys.getsizeof(record[0]) for record in self.lines)
        while used > LOG_HISTORY_BYTES and len(self.lines) > 1:
            used -= sys.getsizeof(self.lines.popleft()[0])
        return True


def elapsed(start, end=None):
    seconds = int((time.time() if end is None else end) - start)
    return f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}" if seconds >= 3600 else f"{seconds // 60}:{seconds % 60:02d}"


def usual_times():
    found = {}
    try:
        with open(os.path.join(os.environ.get("UI_DISK_PATH", ""), "history.tsv"), encoding="utf-8") as handle:
            for line in handle:
                part = line.rstrip("\n").split("\t")
                if len(part) > 7 and part[1] == "built" and part[7].isdigit():
                    found[part[2]] = int(part[7])
    except OSError:
        pass
    return found


def paused():
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../.state/paused"), encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def package_times(log):
    """When the package writing this log started, and when it finished if it has."""
    stamp = os.path.join(os.path.dirname(os.path.dirname(log)), "stamp", os.path.splitext(os.path.basename(log))[0])
    try:
        start = os.stat(stamp + ".lock").st_mtime
    except OSError:
        return None, None
    try:
        end = os.stat(stamp).st_mtime
    except OSError:
        return start, None
    return start, end if end > start else None


def run_follow(screen, title, path, pid, package=False):
    watching = os.environ.get("UI_FOLLOW_WATCH", "")
    since = float(watching) if watching else time.time()
    if package:
        since = package_times(path)[0] or time.time()
    tail, start, back, cancelling = Tail(path, merge=not package), since, 0, [False]
    if package:
        # An active compiler log can already be many megabytes when it is opened.
        try:
            with open(path, "rb") as handle:
                handle.seek(max(0, os.fstat(handle.fileno()).st_size - LOG_CHUNK))
                if handle.tell():
                    handle.readline(LOG_CHUNK)
                tail.position = handle.tell()
        except FileNotFoundError:
            pass
    elif not watching:
        signal.signal(signal.SIGINT, lambda *_: cancelling.__setitem__(0, True))
    hold = not package and os.environ.get("UI_FOLLOW_HOLD") == "1"
    ended = None
    selected = None
    usual = {} if package else usual_times()
    last_view = None
    facts, spin_count = Facts(), 0
    while True:
        running = alive(pid)
        changed = tail.poll(finished=not running)
        if not running and ended is None:
            ended = time.time()
        built = package_times(path)[1] if package else None
        rows, columns = screen.size()
        spin_count += 1
        spin = spin_count % len(SPINNER)
        if cancelling[0]:
            state = f"{C['bad']}Cancelling, waiting for cleanup"
        elif built:
            state = f"{C['good']}{kitchen.word('Built')}"
        elif running and paused():
            state = f"{C['bad']}{kitchen.word('Paused')}, {paused()}"
        elif running:
            state = f"{C['accent']}{SPINNER[spin]} {kitchen.word('Running')}"
        else:
            state = f"{C['dim']}{kitchen.word('Finished')}"
        head = header(title, columns)
        clock = f"{state}{RESET}  {C['dim']}{elapsed(start, built or ended)}{RESET}"
        if tail.building or tail.built or tail.failed:
            counts = f"  {tail.built} {kitchen.word('built')}"
            if tail.failed:
                counts += f"  {tail.failed} {kitchen.word('failed')}"
            if tail.building:
                counts += f"  {len(tail.building)} {kitchen.word('active')}"
            clock += fit(counts, columns - 2 - len(ANSI.sub("", clock)))
        out = [head, f" {clock}"]
        if tail.percent is not None and running and not built:
            bar = columns - 12
            filled = int(bar * tail.percent / 100)
            out.append(f" {C['accent']}{'█' * filled}{C['dim']}{'░' * (bar - filled)}{RESET} {tail.percent:5.1f}%")
        elif tail.overall and running and tail.building:
            done, total, left = tail.overall
            words = f"{done} of {total} packages, {left}"
            bar = max(10, columns - len(words) - 5)
            filled = int(bar * done / total)
            out.append(f" {C['accent']}{'█' * filled}{C['dim']}{'░' * (bar - filled)}{RESET}  {fit(words, columns - bar - 4)}")
        else:
            out.append(f" {C['dim']}{'─' * (columns - 2)}{RESET}")
        beside = not package and kitchen.room(rows, columns)
        listed, names_width = len(out), columns - (kitchen.WIDTH + 2 if beside else 0)
        if running and tail.building:
            limit = min(5, max(2, rows // 8))
            names = list(tail.building)
            if selected not in tail.logs:
                selected = next(iter(tail.logs), None)
            first = max(0, names.index(selected) - limit + 1) if selected else 0
            visible_names = names[first:first + limit]
            for name in visible_names:
                phase = tail.phases.get(name, "Starting")
                began = name in tail.logs and package_times(tail.logs[name])[0] or not watching and tail.since.get(name)
                since = f" · {elapsed(began)}" if began else ""
                if name in usual:
                    since += f", usually {elapsed(0, usual[name])}" if usual[name] else ""
                prefix = "›" if name == selected else " "
                out.append(prefix + fit(f"{name} · {phase}{since}", names_width - 2))
            if len(names) > limit:
                out.append(f" {C['dim']}+{len(names) - limit} more active{RESET}")
        if beside:
            mood = "paused" if running and paused() else "burnt" if tail.failed else "cooking" if running else "served"
            out += [""] * (listed + kitchen.HEIGHT - len(out))
            for number, art in enumerate(kitchen.pot(mood, spin_count, C), listed):
                out[number] += " " * (names_width - len(ANSI.sub("", out[number]))) + art
        fact = "" if package or not running else facts.line(list(tail.building), time.time())
        if fact:
            out.append(f" {C['dim']}{fit(fact, columns - 2)}{RESET}")
        height = rows - len(out) - 2
        confirm = hold and not running
        if confirm:
            height -= 2
        if changed or last_view != (columns, height, back):
            view = collections.deque()
            for record in reversed(tail.lines):
                view.extendleft(reversed(wrap_log(record[0], columns - 2)))
                if len(view) >= height + back:
                    break
            back = min(back, max(0, len(view) - height))
            end = len(view) - back
            visible = list(view)[max(0, end - height):end]
            last_view = (columns, height, back)
        out += [" " + row for row in visible]
        ok_row = None
        if confirm:
            out.append("")
            ok_row = len(out)
            out.append(buttons(["OK"], 0))
        out += [""] * (rows - len(out) - 1)
        where = f"{back} rows back, End follows" if back else ("following" if running else "")
        controls = "Esc overview" if package else ("Tab package   Enter log" if tail.logs else "" if watching else "Ctrl+C cancel")
        if watching and not package:
            controls += "   Esc leave" if controls else "Esc leave"
        if hold and not running:
            controls = "Enter continue"
        hints = f"{controls}   ↑↓ scroll   ? keys   {where + '   ' if where else ''}Log: "
        out.append(footer(hints + fit_path(path, columns - len(hints) - 10), columns))
        screen.draw(out)
        if not running:
            if changed:
                continue
            if not hold:
                return
        key = screen.key(0.1)
        if confirm and (key in ("enter", "esc", "q", "space") or button_click(screen, key, ok_row, ["OK"]) == 0):
            return
        if (package or watching) and key in ("esc", "q", "left"):
            return
        if tail.logs and key in ("tab", "backtab"):
            choices = list(tail.logs)
            selected = choices[(choices.index(selected) + (1 if key == "tab" else -1)) % len(choices)]
        if key == "enter" and selected in tail.logs:
            log_path = os.path.realpath(tail.logs[selected])
            output = os.environ.get("UI_DISK_PATH")
            if (os.path.isfile(log_path) and
                    (not output or os.path.commonpath((os.path.realpath(output), log_path)) == os.path.realpath(output))):
                run_follow(screen, selected, log_path, pid, package=True)
            else:
                run_message(screen, selected, "Package log is unavailable")
        if key == "?":
            run_keys(screen, title, "watch" if watching else "follow")
            continue
        step = {"up": 1, "k": 1, "down": -1, "j": -1, "wheelup": 3, "wheeldown": -3, "pgup": height, "pgdn": -height}
        if key in step:
            back = max(0, back + step[key])
        elif key == "home":
            back = sys.maxsize
        elif key == "end":
            back = 0


def form_fields(args):
    fields = []
    for key, label, value, kind in pairs(args, 4):
        choices = []
        if kind and kind != "#":
            for option in kind.split("|"):
                stored, _, shown = option.partition(":")
                choices.append((stored, shown or stored))
        fields.append({"key": key, "label": label, "value": value, "kind": kind, "choices": choices})
    return fields


def shown_value(entry):
    for stored, shown in entry["choices"]:
        if stored == entry["value"]:
            return shown
    if entry["choices"]:
        return entry["value"]
    return entry["value"] or "(empty)"


def cycle(entry, step):
    stored = [option for option, _ in entry["choices"]]
    index = stored.index(entry["value"]) if entry["value"] in stored else -1
    entry["value"] = stored[(index + step) % len(stored)]


def run_form(screen, title, text, fields):
    rows_total = len(fields) + 2
    offset = 0
    index, editing, cursor, problem, original = 0, False, 0, "", ""
    width = min(max(28, screen.size()[1] // 3), max(len(entry["label"]) for entry in fields))
    while True:
        hint = "Enter accept   Esc undo" if editing else "↑↓ move   Enter edit   ←→ change   s save   Esc cancel   ? keys"
        top, bottom, height, columns = frame(screen, title, text, hint, list_view=True)
        offset, visible = spaced_rows(index, offset, max(1, height - 1), rows_total, len(fields))
        value_col = width + 5
        room = columns - value_col - 2
        lines = list(top)
        cursor_at = None
        for row in visible:
            if row is None:
                lines.append("")
                continue
            selected = row == index
            if row < len(fields):
                entry = fields[row]
                label = f"{fit(entry['label'], width):<{width}}"
                if selected and editing:
                    shown, at = field(entry["value"], cursor, room)
                    lines.append(f"   {C['accent']}{label}{RESET}  {C['text']}{shown}")
                    cursor_at = (len(lines) - 1, value_col + at)
                else:
                    if entry["kind"] == "#":
                        value = f"− {fit(entry['value'], room - 4)} +"
                    elif entry["choices"]:
                        value = "‹ " + fit(shown_value(entry), room - 4) + " ›"
                    else:
                        value = fit(shown_value(entry), room)
                    colour = C["mark"] if selected else C["dim"]
                    lines.append(f"  {colour} {label} {RESET} {C['text']}{value}")
            else:
                word = "Save" if row == len(fields) else "Cancel"
                lines.append(buttons([word], 0 if selected or button_at(screen, len(lines), [word]) == 0 else None))
        if problem:
            lines += ["", f"  {C['bad']}{fit(problem, columns - 4)}"]
        lines += [""] * (screen.size()[0] - len(lines) - 1) + [bottom]
        screen.draw(lines, cursor_at)
        key = screen.key(0.5)
        if not key:
            continue
        pointed = pointed_item(screen, key, len(top), columns, 0, len(visible))
        target = visible[pointed] if pointed is not None else None
        if target is not None:
            if key == "hover":
                if not editing:
                    index = target
                continue
            if target >= len(fields):
                label = "Save" if target == len(fields) else "Cancel"
                if button_click(screen, key, len(top) + pointed, [label]) is None:
                    continue
                if label == "Cancel":
                    return None
                editing, key = False, "s"
            else:
                if editing and target != index and fields[index]["kind"] == "#" and not fields[index]["value"].isdigit():
                    problem = f"{fields[index]['label']} must be a whole number"
                    continue
                same_edit = editing and target == index
                index = target
                entry = fields[index]
                column = screen.mouse[0] - value_col
                problem = ""
                if entry["choices"]:
                    editing = False
                    cycle(entry, -1 if column == 0 else 1)
                elif not same_edit and entry["kind"] == "#" and entry["value"].isdigit() and column in (
                    0, 3 + len(fit(entry["value"], room - 4))
                ):
                    editing = False
                    entry["value"] = str(max(0, int(entry["value"]) + (-1 if column == 0 else 1)))
                else:
                    if not same_edit:
                        original = entry["value"]
                    start = max(0, cursor - room + 1) if same_edit else 0
                    if not same_edit and entry["kind"] == "#":
                        column -= 2
                    cursor = len(entry["value"]) if column < 0 else min(len(entry["value"]), start + column)
                    editing = True
                continue
        if key == "?" and not editing:
            run_keys(screen, title, "form")
            continue
        problem = ""
        if editing:
            entry = fields[index]
            if key == "esc":
                entry["value"], editing = original, False
            elif key == "enter":
                if entry["kind"] == "#" and not entry["value"].isdigit():
                    problem = f"{entry['label']} must be a whole number"
                    continue
                editing = False
            else:
                entry["value"], cursor = edit_key(key, entry["value"], cursor)
            continue
        if key == "esc" or (key == "enter" and index == len(fields) + 1):
            return None
        if key == "s" or (key == "enter" and index == len(fields)):
            bad = [entry["label"] for entry in fields if entry["kind"] == "#" and not entry["value"].isdigit()]
            if bad:
                problem = f"{bad[0]} must be a whole number"
                continue
            return fields
        if index < len(fields):
            entry = fields[index]
            if entry["choices"] and key in ("enter", "right", "space", "l"):
                cycle(entry, 1)
                continue
            if entry["choices"] and key in ("left", "h"):
                cycle(entry, -1)
                continue
            if entry["kind"] == "#" and entry["value"].isdigit() and key in ("left", "right", "h", "l", "-", "+"):
                entry["value"] = str(max(0, int(entry["value"]) + (-1 if key in ("left", "h", "-") else 1)))
                problem = ""
                continue
            if key == "enter":
                editing, cursor, original = True, len(entry["value"]), entry["value"]
                continue
        index = move(key, index, rows_total, height)


def ask(prompt):
    sys.stderr.write(prompt)
    sys.stderr.flush()
    line = sys.stdin.readline()
    if not line:
        raise EOFError
    return line.rstrip("\n")


def plain_heading(title, text):
    sys.stderr.write(f"\n{title}\n")
    if text:
        sys.stderr.write(unescape(text) + "\n")


def plain_pick(items, many, back=True):
    width = label_width(items)
    for number, item in enumerate(items, 1):
        box = ("[x] " if item[2] == "on" else "[ ] ") if many else ""
        sys.stderr.write(f"  {number:2d}) {box}{item_text(item[0], item[1], width)}\n")
    if back:
        sys.stderr.write("\n   0) Back\n")
    answer = ask("Choose numbers, all, or none [keep selection]: " if many else f"Choose 1-{len(items)}: ")
    if many:
        if not answer.strip():
            return [tag for tag, _, state in items if state == "on"]
        if answer.strip().lower() == "all":
            return [item[0] for item in items]
        if answer.strip().lower() == "none":
            return []
    picks = []
    for word in answer.split():
        if not word.isdigit() or not 1 <= int(word) <= len(items):
            return None
        picks.append(items[int(word) - 1][0])
    if not many and len(picks) != 1:
        return None
    return picks


def plain_follow(path, pid):
    with open(path, encoding="utf-8", errors="replace") as handle:
        while True:
            part = handle.readline(LOG_CHUNK)
            if part:
                sys.stderr.write(ANSI.sub("", part))
                continue
            sys.stderr.flush()
            if not alive(pid):
                for part in iter(lambda: handle.read(LOG_CHUNK), ""):
                    sys.stderr.write(ANSI.sub("", part))
                return
            time.sleep(0.2)


def plain(command, args):
    if command in ("menu", "root-menu"):
        plain_heading(args[0], args[1])
        pick = plain_pick(pairs(args[2:], 2), False, back=command == "menu")
        return (0, pick[0]) if pick else (1, None)
    if command == "checklist":
        plain_heading(args[0], args[1])
        picks = plain_pick(pairs(args[2:], 3), True)
        return (0, "\n".join(picks)) if picks is not None else (1, None)
    if command == "input":
        plain_heading(args[0], "")
        answer = ask(f"{unescape(args[1])} [{args[2]}]: ")
        return 0, answer or args[2]
    if command == "confirm":
        plain_heading(args[0], "")
        return (0 if ask(f"{unescape(args[1])} [y/N]: ").strip().lower() in ("y", "yes") else 1), None
    if command == "message":
        plain_heading(args[0], args[1])
        return 0, None
    if command == "view":
        sys.stderr.write(f"\n{args[0]}\n")
        for line in read_lines(args[1]):
            sys.stderr.write(ANSI.sub("", line) + "\n")
        return 0, None
    if command == "follow":
        plain_follow(args[1], int(args[2]))
        return 0, None
    if command == "form":
        plain_heading(args[0], args[1])
        out = []
        for entry in form_fields(args[2:]):
            hint = "/".join(stored for stored, _ in entry["choices"])
            answer = ask(f"{entry['label']}{' (' + hint + ')' if hint else ''} [{entry['value']}]: ") or entry["value"]
            if entry["kind"] == "#" and not answer.isdigit():
                return 1, None
            if entry["choices"] and answer not in [stored for stored, _ in entry["choices"]]:
                return 1, None
            out.append(f"{entry['key']}={answer}")
        return 0, "\n".join(out)
    raise SystemExit(f"Unknown tui command {command}")


def stamp():
    """Stamps each output line with the time. Progress bars that redraw with a carriage return, such as pv's,
    are passed on as they happen, at most twice a second, instead of waiting for the end of the line."""
    blank, progress, pending, last = False, False, b"", 0.0
    fd = sys.stdin.fileno()
    while True:
        chunk = os.read(fd, 65536)
        if not chunk:
            break
        pending += chunk
        start = 0
        for match in re.finditer(rb"\r\n|[\r\n]", pending):
            end = match.start()
            line = ANSI.sub("", pending[start:end].decode("utf-8", "replace"))
            redraw = match.group() == b"\r"
            start = match.end()
            if not line.strip():
                if not redraw and not blank and not progress:
                    sys.stdout.write("\n")
                blank, progress = not redraw, False
                continue
            if redraw and time.time() - last < 0.5:
                continue
            last = time.time() if redraw else last
            blank, progress = False, bool(PERCENT.search(line))
            sys.stdout.write(time.strftime("%H:%M:%S") + "  " + line + "\n")
        pending = pending[start:]
        if len(pending) >= LOG_CHUNK:
            line = ANSI.sub("", pending.decode("utf-8", "replace"))
            sys.stdout.write(time.strftime("%H:%M:%S") + "  " + line + "\n")
            pending = b""
        sys.stdout.flush()
    if pending.strip():
        sys.stdout.write(time.strftime("%H:%M:%S") + "  " + ANSI.sub("", pending.decode("utf-8", "replace")) + "\n")
        sys.stdout.flush()


def interactive(command):
    if os.environ.get("ROUX_TUI", "auto") == "plain":
        return False
    if command == "follow":
        return sys.stderr.isatty()
    return sys.stdin.isatty() and sys.stderr.isatty()


def tui(command, args):
    with Screen() as screen:
        if command in ("menu", "root-menu", "message"):
            ICONS.prepare(screen)
        if command in ("menu", "root-menu"):
            TOAST.enabled = True
            try:
                pick = run_menu(screen, args[0], args[1], pairs(args[2:], 2), root=command == "root-menu")
            except ToastOpened:
                return TOAST_EXIT, None
            return (0, pick) if pick is not None else (1, None)
        if command == "checklist":
            picks = run_checklist(screen, args[0], args[1], pairs(args[2:], 3))
            return (0, "\n".join(picks)) if picks is not None else (1, None)
        if command == "input":
            value = run_input(screen, args[0], args[1], args[2])
            return (0, value) if value is not None else (1, None)
        if command == "confirm":
            return (0 if run_confirm(screen, args[0], args[1]) else 1), None
        if command == "message":
            run_message(screen, args[0], args[1])
            return 0, None
        if command == "view":
            run_view(screen, args[0], args[1], args[2] if len(args) > 2 else "end")
            return 0, None
        if command == "follow":
            run_follow(screen, args[0], args[1], int(args[2]))
            return 0, None
        if command == "form":
            fields = run_form(screen, args[0], args[1], form_fields(args[2:]))
            if fields is None:
                return 1, None
            return 0, "\n".join(f"{entry['key']}={entry['value']}" for entry in fields)
    raise SystemExit(f"Unknown tui command {command}")


USAGE = """Usage: tui.py COMMAND ARGUMENT...
  menu TITLE TEXT TAG DESC...                 prints the chosen TAG
  checklist TITLE TEXT TAG DESC on|off...     prints the ticked TAGs, one per line
  input TITLE TEXT DEFAULT                    prints the value
  confirm TITLE TEXT                          exits 0 for yes
  message TITLE TEXT
  view TITLE FILE [top]                       opens at the end, or the top
  follow TITLE LOG PID                        shows LOG until PID ends
  form TITLE TEXT KEY LABEL VALUE KIND...     prints KEY=VALUE lines; KIND is empty, # or a|b:Shown|c
  stamp                                       timestamps stdin for a log
Exits 1 when backed out of. ROUX_TUI=plain uses numbered prompts instead.
Menus show UI_TOAST_FILE's lines in the corner when UI_TOAST_ACTION is set, and exit 3 on F2 or a click on it."""


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(USAGE)
        return 0
    command, args = sys.argv[1], sys.argv[2:]
    if command == "stamp":
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        stamp()
        return 0
    try:
        if interactive(command):
            try:
                code, result = tui(command, args)
            except OSError:
                code, result = plain(command, args)
        else:
            code, result = plain(command, args)
    except (EOFError, KeyboardInterrupt):
        return 130
    if result is not None:
        sys.stdout.write(result + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())

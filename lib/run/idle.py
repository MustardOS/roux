"""How long ago someone last used this computer."""
import glob
import os
import re
import subprocess
import time


def ask(*command):
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout if done.returncode == 0 else ""


def desktop():
    """GNOME says exactly how long it has been."""
    found = re.search(r"uint64 (\d+)", ask("gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor", "--object-path",
                                          "/org/gnome/Mutter/IdleMonitor/Core", "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime"))
    return int(found[1]) / 1000 if found else None


def session():
    """Other desktops tell logind once they count as idle."""
    best = None
    for line in ask("loginctl", "list-sessions", "--no-legend").splitlines():
        words = line.split()
        if len(words) < 2 or words[1] != str(os.getuid()):
            continue
        values = dict(one.split("=", 1) for one in ask("loginctl", "show-session", words[0], "-p", "Type", "-p", "State", "-p", "IdleHint", "-p", "IdleSinceHint").splitlines())
        if values.get("Type") not in ("wayland", "x11") or values.get("State") == "closing":
            continue
        since = int(values.get("IdleSinceHint") or 0) / 1e6
        away = max(0, time.time() - since) if values.get("IdleHint") == "yes" and since else 0
        best = away if best is None else min(best, away)
    return best


def terminals():
    """Without a desktop, the last key pressed in any terminal."""
    used = []
    for path in glob.glob("/dev/pts/[0-9]*") + glob.glob("/dev/tty[0-9]*"):
        try:
            info = os.stat(path)
        except OSError:
            continue
        if info.st_uid == os.getuid():
            used.append(info.st_atime)
    return time.time() - max(used) if used else None


def idle_seconds():
    for look in (desktop, session, terminals):
        found = look()
        if found is not None:
            return found
    return None


if __name__ == "__main__":
    print(idle_seconds())

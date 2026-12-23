"""Something to read while a build runs."""
import glob
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EVERY = 25


def load():
    found = {}
    with open(os.path.join(ROOT, "lib/extras/facts.list"), encoding="utf-8") as handle:
        for line in handle:
            if line.strip() and not line.startswith("#"):
                key, _, text = line.partition("|")
                found.setdefault(key.strip(), []).append(text.strip())
    return found


def systems(package):
    path = os.path.join(ROOT, "packages/files/libretro", glob.escape(package.removeprefix("libretro-")), "manifest.json")
    try:
        with open(path, encoding="utf-8") as handle:
            return [name for members in json.load(handle)["systems"].values() for name in members]
    except (OSError, ValueError, KeyError):
        return []


class Facts:
    def __init__(self):
        self.on = os.environ.get("ROUX_FACTS", "no") == "yes"
        self.all, self.text, self.at, self.seen = None, "", None, []

    def line(self, packages, now):
        if not self.on:
            return ""
        turn = int(now) // EVERY
        if turn == self.at:
            return self.text
        self.at = turn
        try:
            self.all = self.all or load()
        except OSError:
            self.on = False
            return ""
        near = [fact for name in packages for key in (name, *(systems(name) if name.startswith("libretro-") else ())) for fact in self.all.get(key, [])]
        rest = self.all.get("*", []) + [fact for key, facts in self.all.items() if key != "*" for fact in facts]
        for pool in (near, rest):
            fresh = [fact for fact in pool if fact not in self.seen]
            if fresh:
                self.text = fresh[turn % len(fresh)]
                self.seen.append(self.text)
                return self.text
        self.seen = []
        return self.text

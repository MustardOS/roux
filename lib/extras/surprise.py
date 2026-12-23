"""Pick a core at random, preferring ones this computer has not built, and say what it is."""
import json
import os
import random
import sys
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [os.path.join(ROOT, "lib/core"), os.path.dirname(os.path.abspath(__file__))]
from facts import load, systems
from info import history_rows


def main():
    out_root, repos, *only = sys.argv[1:]
    folder = os.path.join(ROOT, "packages/files/libretro")
    cores = [name for name in sorted(os.listdir(folder)) if os.path.isfile(os.path.join(folder, name, "manifest.json"))]
    last = {row["name"].removeprefix("libretro-"): row["when"][:10] for row in history_rows(out_root) if row["result"] == "built" and row["name"].startswith("libretro-")}
    fresh = [name for name in cores if name not in last]
    core = only[1] if only[:1] == ["--core"] else random.SystemRandom().choice(fresh or cores)
    if only == ["--name"]:
        print(core)
        return
    with open(os.path.join(folder, core, "manifest.json"), encoding="utf-8") as handle:
        manifest = json.load(handle)
    entries = [entry for members in manifest["systems"].values() for block in members.values() for entry in block.get("libretro", {}).values()]
    name = entries[0]["name"] if entries else core
    about = {}
    for output in manifest["outputs"]:
        try:
            with open(os.path.join(repos, "internal/share/emulator/retroarch/info", output.removesuffix(".so") + ".info"), encoding="utf-8") as handle:
                about = {key.strip(): value.strip().strip('"') for key, _, value in (line.partition("=") for line in handle)}
            break
        except OSError:
            pass
    plays = systems(core)
    print(f"{name}\n")
    print(textwrap.fill(f"Plays {', '.join(plays[:6])}{f' and {len(plays) - 6} more' if len(plays) > 6 else ''}.", 88))
    if about.get("description"):
        text = about["description"]
        print("\n" + textwrap.fill(text if len(text) < 420 else text[:420].rsplit(". ", 1)[0].rstrip(".") + ".", 88))
    facts = [fact for system in plays for fact in load().get(system, [])]
    if facts:
        print("\n" + textwrap.fill("Did you know? " + random.SystemRandom().choice(facts), 88))
    print(f"\nLast built {last[core]}." if core in last else "\nYou have not built this one yet.")
    print(f"Source  {manifest['source']}\nBuild   ./roux build libretro-{core}")


if __name__ == "__main__":
    main()

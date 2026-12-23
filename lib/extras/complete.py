"""Tab completion: prints a script for a shell, or the words that can come next."""
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = {
    "bash": '''_roux() {
	local IFS=$'\\n'
	COMPREPLY=($("${COMP_WORDS[0]}" complete "${COMP_WORDS[@]:1:COMP_CWORD}" 2>/dev/null))
}
complete -o default -F _roux roux ./roux
''',
    "zsh": '''#compdef roux ./roux
_roux() {
	local -a found
	found=("${(@f)$("${words[1]}" complete "${(@)words[2,CURRENT]}" 2>/dev/null)}")
	[[ -n "${found[1]}" ]] && compadd -- "${found[@]}" || _files
}
compdef _roux roux ./roux
''',
    "fish": '''function __roux_words
	set -l words (commandline -opc) (commandline -ct)
	eval (string escape -- $words[1]) complete (string escape -- $words[2..]) 2>/dev/null
end
complete -c roux -a '(__roux_words)'
''',
}
PACKAGES = {"build", "rebuild", "fetch", "package", "clean", "bump", "updates", "check-deps", "update", "push", "bisect", "explain", "why"}
DEVICES = {"image", "verify", "shrink", "flash", "release", "device", "changes", "all"}
SETS = {"rootfs", "overlay", "board-rootfs"}
WORDS = {"frontend": ["build", "push", "database", "format"], "history": ["recent", "failed", "slow"], "tidy": ["sources", "builds", "orphans", "base"],
         "cookbook": ["list", "show", "make", "platform", "remove"], "settings": ["set", "reset"], "completion": list(SCRIPTS), "icons": ["add", "remove"],
         "emulate": ["build", "run"], "vm": ["shell", "check", "update", "undo", "reset"], "boot": ["list", "build"], "base": ["list", "rip", "probe", "trial"], "new": ["core", "package", "device"],
         "queue": ["add", "run", "remove"], "device": ["settings", "add"], "bisect": ["good", "bad", "skip", "stop"], "push": ["--to", "--undo"],
         "help": ["all"]}


def names(pattern, up=0):
    found = []
    for path in glob.glob(os.path.join(ROOT, pattern)):
        for _ in range(up):
            path = os.path.dirname(path)
        found.append(os.path.splitext(os.path.basename(path))[0])
    return found


def commands():
    with open(os.path.join(ROOT, "roux"), encoding="utf-8") as handle:
        usage = handle.read().split("cat <<USAGE_TEXT", 1)[1].split("\nUSAGE_TEXT", 1)[0]
    return re.findall(r"^  ([a-z][a-z0-9-]*)(?= |$)", usage, re.M)


def following(words):
    before = words[:-1]
    if before and before[-1] in ("-p", "--platform"):
        return names("device/platform/*/platform.conf", 1)
    if before and before[-1] in ("-a", "--arch"):
        return names("config/arch/*.conf")
    devices = [name for name in names("device/*/device.conf", 1)]
    if before and before[-1] in ("-b", "--board"):
        return devices
    if before and before[-1] in ("-c", "--cookbook"):
        return names("packages/cookbooks/*.list")
    while before and before[0] in ("-p", "--platform", "-a", "--arch", "-b", "--board"):
        before = before[2:]
    if not before:
        return commands() + ["-p", "-a", "-b"]
    command, given = before[0], before[1:]
    if command == "queue" and given[:1] == ["add"]:
        return following(given[1:] + words[-1:])
    found = [] if given else list(WORDS.get(command, []))
    if command == "help":
        found += commands()
    if command == "settings" and given and given[0] in ("set", "reset"):
        with open(os.path.join(ROOT, "config/settings.conf"), encoding="utf-8") as handle:
            found += re.findall(r"^([A-Z][A-Z0-9_]*)=", handle.read(), re.M) if len(given) == 1 else []
    if command == "cookbook" and given and given[0] in ("show", "remove", "platform"):
        found += names("packages/cookbooks/*.list")
    if command == "check-cores" or command == "sync":
        found += [name.removeprefix("libretro-") for name in names("packages/recipes/libretro/*/libretro-*.roux")]
    if command in PACKAGES:
        found += names("packages/recipes/*/*.roux") + names("packages/recipes/libretro/*/libretro-*.roux")
    if command in DEVICES:
        found += [name.upper() for name in devices]
    if command in SETS:
        found += names("packages/sets/*.list") + names("packages/cookbooks/*.list")
    return found


def main():
    command, *words = sys.argv[1:]
    if command == "script":
        if words[:1] and words[0] in SCRIPTS:
            print(SCRIPTS[words[0]], end="")
            return 0
        print("Usage: ./roux completion bash | zsh | fish", file=sys.stderr)
        return 1
    words = words or [""]
    typed = words[-1]
    seen = [name for name in dict.fromkeys(following(words)) if name.lower().startswith(typed.lower())]
    print("\n".join(sorted(seen)))
    return 0


if __name__ == "__main__":
    sys.exit(main())

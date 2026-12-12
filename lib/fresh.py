import hashlib
import os
import shlex
import sys

FIELDS = ("RECIPE", "NAME", "KIND", "STYLE", "DEPENDS", "HOST_DEPENDS", "EXTRA", "PLATFORM_OPTIONS", "BOARD_OPTIONS", "REPO", "BUILD_ONLY")


class Roux:
    """Answers the same questions as ROUX_IS_VARIANT, ROUX_IS_BOARD_VARIANT, ROUX_RECIPE_HASH and ROUX_STAMP_CURRENT
    in lib/common.sh and lib/build.sh, for many packages in one process."""

    def __init__(self, env):
        self.root = env["ROUX_ROOT"]
        self.cache = env["ROUX_RECIPE_CACHE"]
        self.arch = env["ROUX_ARCH"]
        self.platform = env.get("ROUX_PLATFORM", "")
        self.arch_conf = env["ROUX_ARCH_CONF"]
        self.platform_conf = env.get("ROUX_PLATFORM_CONF", "")
        self.out = env["ROUX_OUT"]
        self.host_out = env["ROUX_HOST_OUT"]
        self.platform_out = env.get("ROUX_PLATFORM_OUT", "")
        self.board = env.get("ROUX_BOARD", "")
        self.board_out = env.get("ROUX_BOARD_OUT", "")
        self.boards = set(env.get("ROUX_BOARD_NAMES", "").split())
        self.flags = "".join(env[key] + "\n" for key in
                             ("ROUX_OPT_FLAGS", "ROUX_SPEED_FLAGS", "ROUX_LTO_FLAGS", "ROUX_LINK_FLAGS")).encode()
        self.platforms = {name[:-5] for name in os.listdir(os.path.join(self.root, "config", "platform"))
                          if name.endswith(".conf")}
        self.recipes, self.variants, self.hashes, self.fresh = {}, {}, {}, {}
        self.board_variants = {}
        self.texts = {}

    def text(self, path):
        if path not in self.texts:
            with open(path, "rb") as handle:
                self.texts[path] = handle.read()
        return self.texts[path]

    def recipe(self, name):
        if name not in self.recipes:
            path = os.path.join(self.cache, name + ".sh")
            if not os.path.exists(path):
                sys.exit(f"No recipe named {name}")
            body = self.text(path)
            fields = {}
            for line in body.decode().splitlines():
                if line.startswith("do_"):
                    break
                key, sep, value = line.partition("=")
                if sep and key in FIELDS:
                    fields[key] = " ".join(shlex.split(value)) if key != "RECIPE" else value
            fields["path"] = path
            fields["body"] = body.split(b"\n", 1)[1] if b"\n" in body else b""
            libretro = "/recipes/libretro/" in fields["RECIPE"] and name.startswith("libretro-")
            base = os.path.join(self.root, "patches", "libretro", name[9:]) if libretro else \
                os.path.join(self.root, "patches", name)
            fields["patches"] = base
            fields["files"] = os.path.join(self.root, "files", "libretro", name[9:]) if libretro else \
                os.path.join(self.root, "files", name)
            self.recipes[name] = fields
        return self.recipes[name]

    def kind(self, name):
        return self.recipe(name).get("KIND") or "target"

    def variant(self, name):
        if not self.platform:
            return False
        if name not in self.variants:
            recipe = self.recipe(name)
            found = recipe.get("PLATFORM_OPTIONS") == "1" or os.path.isdir(os.path.join(recipe["patches"], self.platform))
            if not found and self.kind(name) != "host":
                found = any(self.variant(dep) for dep in recipe.get("DEPENDS", "").split())
            self.variants[name] = found
        return self.variants[name]

    def board_variant(self, name):
        if not self.board:
            return False
        if name not in self.board_variants:
            recipe = self.recipe(name)
            found = recipe.get("BOARD_OPTIONS") == "1" or os.path.isdir(os.path.join(recipe["patches"], self.board)) \
                or os.path.isdir(os.path.join(recipe["files"], self.board))
            if not found and self.kind(name) != "host":
                found = any(self.board_variant(dep) for dep in recipe.get("DEPENDS", "").split())
            self.board_variants[name] = found
        return self.board_variants[name]

    def stamp(self, name):
        if self.kind(name) == "host":
            out = self.host_out
        elif self.board_variant(name):
            out = self.board_out
        elif self.variant(name):
            out = self.platform_out
        else:
            out = self.out
        return os.path.join(out, "stamp", name)

    def patch_files(self, recipe):
        dirs = [recipe["patches"], os.path.join(recipe["patches"], self.arch)]
        if self.platform:
            dirs.append(os.path.join(recipe["patches"], self.platform))
        if self.board:
            dirs.append(os.path.join(recipe["patches"], self.board))
        for folder in dirs:
            if not os.path.isdir(folder):
                continue
            with os.scandir(folder) as entries:
                yield from sorted((entry.path for entry in entries
                                   if entry.name.endswith(".patch") and entry.is_file(follow_symlinks=False)),
                                  key=os.fsencode)

    def support_files(self, recipe):
        top = recipe["files"]
        if not os.path.isdir(top) or os.path.islink(top):
            return
        found = []
        for folder, dirs, files in os.walk(top):
            for name in files:
                path = os.path.join(folder, name)
                if os.path.isfile(path) and not os.path.islink(path):
                    found.append(path)
        for path in sorted(found, key=os.fsencode):
            relative = path[len(top) + 1:]
            first = relative.split("/", 1)[0]
            if first != relative and first != self.platform and first in self.platforms:
                continue
            if first != relative and first != self.board and first in self.boards:
                continue
            yield relative, path

    def hash(self, name):
        if name not in self.hashes:
            recipe = self.recipe(name)
            host = self.kind(name) == "host"
            digest = hashlib.sha256()
            if not host:
                digest.update(self.text(self.arch_conf))
            if recipe.get("STYLE") == "libretro":
                digest.update(self.text(os.path.join(self.root, "config", "arch", self.arch + ".libretro")))
            board = self.board_variant(name)
            if self.variant(name) or board:
                digest.update(self.text(self.platform_conf))
            if board:
                digest.update(f"board {self.board}\n".encode())
            if not host:
                digest.update(self.flags)
            digest.update(recipe["body"])
            for path in self.patch_files(recipe):
                digest.update(self.text(path))
            for relative, path in self.support_files(recipe):
                digest.update(relative.encode() + b"\n")
                digest.update(self.text(path))
            self.hashes[name] = digest.hexdigest()
        return self.hashes[name]

    def stale_reason(self, name):
        recipe = self.recipe(name)
        if recipe.get("REPO"):
            return f"builds from the {recipe['REPO']} repository every time"
        stamp = self.stamp(name)
        try:
            with open(stamp, encoding="utf-8") as handle:
                if handle.read().rstrip("\n") != self.hash(name):
                    return "recipe, patches, files or settings changed"
            mine = os.stat(stamp).st_mtime_ns
        except OSError:
            return "never built"
        for dep in (recipe.get("DEPENDS", "") + " " + recipe.get("HOST_DEPENDS", "") + " " + recipe.get("EXTRA", "")).split():
            try:
                if os.stat(self.stamp(dep.split("@", 1)[0])).st_mtime_ns > mine:
                    return f"{dep.split('@', 1)[0]} was built after it"
            except OSError:
                pass
        return ""

    def stamp_current(self, name):
        return not self.stale_reason(name)

    def current(self, name, chain=()):
        if name in self.fresh:
            return self.fresh[name]
        if name in chain:
            return False
        recipe = self.recipe(name)
        ok = True
        for dep in (recipe.get("HOST_DEPENDS", "") + " " + recipe.get("DEPENDS", "")).split():
            ok = self.current(dep, chain + (name,)) and ok
        ok = ok and self.stamp_current(name)
        self.fresh[name] = ok
        return ok

    def plan(self, names):
        order, seen = [], set()

        def visit(name, chain):
            if name in seen or name in chain:
                return
            for dep in (self.recipe(name).get("HOST_DEPENDS", "") + " " + self.recipe(name).get("DEPENDS", "")).split():
                visit(dep, chain + (name,))
            seen.add(name)
            if not self.current(name):
                deps = (self.recipe(name).get("HOST_DEPENDS", "") + " " + self.recipe(name).get("DEPENDS", "")).split()
                waiting = next((dep for dep in deps if not self.current(dep)), "")
                reason = self.stale_reason(name) or f"needs {waiting}, which will be built"
                order.append((name, reason))

        for name in names:
            visit(name, ())
        return order

    def durations(self):
        """The last successful build time of each package, keyed as ROUX_HISTORY records it."""
        found = {}
        path = os.path.join(os.path.dirname(self.out), "history.tsv")
        try:
            with open(path, encoding="utf-8") as handle:
                for line in handle:
                    field = line.rstrip("\n").split("\t")
                    if len(field) >= 8 and field[1] == "built" and field[7].isdigit():
                        found[(field[2], field[5], field[6])] = int(field[7])
        except OSError:
            pass
        return found

    def estimate(self, order, slots):
        """Seconds the scheduler would take for the planned packages, and how many were never built."""
        known = self.durations()
        cost, unknown = {}, 0
        for name, _ in order:
            where = "host" if self.kind(name) == "host" else self.arch
            key = (name, where, self.platform if self.variant(name) else "")
            if key in known:
                cost[name] = known[key]
            elif self.kind(name) in ("meta", "source"):
                cost[name] = 0
            else:
                cost[name], unknown = 60, unknown + 1
        planned = [name for name, _ in order]
        finish, free = {}, [0] * max(1, slots)
        for name in planned:
            deps = (self.recipe(name).get("HOST_DEPENDS", "") + " " + self.recipe(name).get("DEPENDS", "")).split()
            ready = max([finish.get(dep, 0) for dep in deps] + [0])
            free.sort()
            start = max(ready, free[0])
            free[0] = finish[name] = start + cost[name]
        return max(finish.values(), default=0), unknown

    def runtime(self, names):
        """Every package these need at run time, dependencies first, leaving out build-only ones."""
        order, seen = [], set()

        def visit(name):
            if name in seen:
                return
            seen.add(name)
            recipe = self.recipe(name)
            if self.kind(name) in ("toolchain", "meta", "host", "source") or recipe.get("BUILD_ONLY", "0") != "0":
                return
            for dep in recipe.get("DEPENDS", "").split():
                visit(dep)
            order.append(name)

        for name in names:
            visit(name)
        return order

    def optional(self, name):
        try:
            path = " ".join(shlex.split(self.recipe(name)["RECIPE"])).replace("$ROUX_ROOT", self.root)
            with open(path, encoding="utf-8") as handle:
                for line in handle:
                    key, sep, value = line.partition("=")
                    if sep and key.strip() == "optional":
                        return set(value.split())
                    if line.startswith("["):
                        break
        except OSError:
            pass
        return set()

    def missing(self, names):
        wanted = set(names)
        found = set()
        for name in names:
            if "/recipes/toolchain/" in self.recipe(name)["RECIPE"]:
                continue
            optional = self.optional(name)
            for dep in self.recipe(name).get("DEPENDS", "").split():
                if dep in optional:
                    continue
                if self.kind(dep) in ("toolchain", "meta", "host") or self.recipe(dep).get("BUILD_ONLY", "0") != "0":
                    continue
                if dep not in wanted:
                    found.add(f"{dep} (for {name})")
        return sorted(found)


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("mark", "check-set", "plan", "runtime", "board", "hash", "stamp"):
        sys.exit("Usage: fresh.py mark|check-set|plan|runtime|board|hash|stamp NAME...")
    roux = Roux(os.environ)
    command, names = sys.argv[1], sys.argv[2:]
    if command == "mark":
        session = os.environ["ROUX_SESSION"]
        for name in names:
            roux.current(name)
        ready = 0
        for name, ok in roux.fresh.items():
            if ok:
                open(os.path.join(session, name), "w").close()
            if ok or os.path.exists(os.path.join(session, name)):
                ready += 1
        total = len(roux.fresh)
        print(f">>> Build check: {total} packages checked, {ready} already ready, {total - ready} pending")
    elif command == "check-set":
        for line in roux.missing(names):
            print(line)
    elif command == "plan":
        summary = names[:1] == ["--summary"]
        order = roux.plan(names[1:] if summary else names)
        if not summary:
            width = max((len(name) for name, _ in order), default=0)
            for name, reason in order:
                print(f"{name:<{width}}  {reason}")
        if not order:
            print("Everything is current")
        else:
            seconds, unknown = roux.estimate(order, int(os.environ.get("ROUX_PARALLEL") or 4))
            minutes = max(1, round(seconds / 60))
            note = f", {unknown} never built before" if unknown else ""
            print(f"{len(order)} to build, about {minutes} min{note}")
    elif command == "runtime":
        print("\n".join(roux.runtime(names)))
    elif command == "board":
        print("\n".join(name for name in roux.runtime(names) if roux.board_variant(name)))
    elif command == "hash":
        for name in names:
            print(name, roux.hash(name))
    else:
        for name in names:
            print(name, roux.stamp(name))


main()

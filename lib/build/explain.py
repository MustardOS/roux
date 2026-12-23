"""Say in plain words why a build failed, and what to try."""
import os
import re
import sys
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "lib/core"))
from info import history_rows, log_path

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
STAMP = re.compile(r"^\d\d:\d\d:\d\d  ")
PACKAGE_LOG = re.compile(r"Error: (\S+) failed, the full log is (.+)$")

# The first rule that matches anywhere in the log wins, so causes come before the errors they lead to.
RULES = [
    (r"No space left on device|Disk quota exceeded", "The disk filled up.",
     ["Run ./roux disk to see where the space went, and ./roux tidy to free some.", "Or move the workspace to a bigger disk in Settings > Storage folders."]),
    (r"needed more memory than this computer can spare|virtual memory exhausted|cc1(?:plus)?: out of memory|Killed signal terminated program|[Cc]annot allocate memory",
     "The computer ran out of memory.",
     ["Close other programs and try again.", "Or lower how much is built at once: ./roux settings set ROUX_PARALLEL 2"]),
    (r"Too many open files", "This computer's limit on open files is too low.", ["Run ulimit -n 8192 in this terminal, then try again."]),
    (r"Permission denied", "A file could not be read or written.",
     ["Check that you own the workspace. A build run with sudo leaves files that belong to root.", "The line above names the file."]),
    (r"Hunk #\d+ FAILED|can't find file to patch|(?:hunks?|patch) (?:FAILED|does not apply)|malformed patch", "A patch no longer fits the source.",
     ["The recipe's version probably moved on. Compare the patch in packages/patches/{short} with the new source.", "Remove the patch if upstream has made the same change."]),
    (r"SHA256|sha256.*(?:mismatch|differs|does not match)", "A downloaded file is not the one the recipe expects.",
     ["Run ./roux check-sources to check what is cached.", "If the recipe was just edited, its sha256 must be for the exact file it downloads."]),
    (r"Could not resolve host|Connection (?:timed out|refused)|Could not fetch \S+ for|Network is unreachable|curl: \(\d+\)|SSL certificate problem",
     "A download did not work.", ["Check the internet connection, then try again. Finished downloads are kept.", "./roux check-sources shows which sites are answering."]),
    (r"error: downloading '|FetchContent|ExternalProject_Add.*download", "The build tried to download something by itself, which Roux does not allow.",
     ["Add what it wants as a source recipe, and unpack it with extra = in the core's recipe.", "packages/recipes/libretro/README.md shows how."]),
    (r"undefined reference to `__atomic_\w+_8'", "This processor needs a helper library for 64-bit atomic operations.",
     ["Link it by adding -latomic to the recipe's link flags."]),
    (r"undefined reference to `?([^'\s]+)", "The program uses something that no linked library provides.",
     ["If it belongs to a library, add that library to depends and to the link flags.", "If it belongs to the program itself, a source file for this processor is probably missing from the build."]),
    (r"cannot find -l(?:GL|GLX|X11)\b", "It wants desktop OpenGL or X11, which MustardOS does not have.",
     ["Build it for OpenGL ES instead. Look for a GLES, EGL or KMS switch in its build options."]),
    (r"cannot find -l([\w.+-]+)", "The library {1} is not there to link against.",
     ["Add the package that provides it to depends in the recipe.", "./roux list shows every package name."]),
    (r"fatal error: (\S*(?:mmintrin|immintrin|x86intrin|cpuid)\S*): No such file", "The source has code for Intel and AMD processors only.",
     ["Turn that code off in the recipe's [options]. Look for a SIMD, SSE or x86 switch in its makefile."]),
    (r"fatal error: (\S*(?:arm_neon)\S*): No such file", "The source has code for ARM processors only.", ["Turn NEON off in the recipe's [options] for this architecture."]),
    (r"fatal error: (GL/glx?\.h|X11/\S+): No such file", "It wants desktop OpenGL or X11, which MustardOS does not have.",
     ["Build it for OpenGL ES instead. Look for a GLES, EGL or KMS switch in its build options."]),
    (r"fatal error: ([^\s:]+): No such file", "The header {1} is missing.",
     ["Add the library it comes from to depends in the recipe.", "If it belongs to the source itself, a submodule may be missing: ./roux sync adds the pinned ones."]),
    (r"unrecognized command[- ]line option '?([^\s']+)", "The compiler does not know the option {1} for this processor.",
     ["Remove it, or set the right platform in the recipe's [options]. Many cores guess from the computer they build on."]),
    (r"(?:No package '([^']+)' found|Package (\S+) was not found in the pkg-config)", "The library {1} was not found.", ["Add it to depends in the recipe."]),
    (r"Could not find toolchain file", "CMake was started without Roux's settings.",
     ["In [configure], use -DCMAKE_TOOLCHAIN_FILE=\"$ROUX_CMAKE_CROSS\", as the other CMake recipes do."]),
    (r"(?:configuration file provided by \"([\w.+-]+)\"|Could (?:NOT|not) find (?!a\b)(\w+))", "CMake could not find {1}.", ["Add the package that provides it to depends, or turn that feature off in [options]."]),
    (r"Compatibility with CMake < 3\.5 has been removed", "The source was written for an older CMake.", ["Add -DCMAKE_POLICY_VERSION_MINIMUM=3.5 to the recipe's [options]."]),
    (r"(?:CMAKE_MAKE_PROGRAM is not set|CMAKE_C_COMPILER not set)", "CMake was started without Roux's settings.",
     ["In [configure], use -G Ninja and -DCMAKE_TOOLCHAIN_FILE=\"$ROUX_CMAKE_CROSS\", as the other CMake recipes do."]),
    (r"needs rust-std for (\S+)", "Roux's Rust has no library for {1}.", ["Leave this package out on that platform, with a -PACKAGE line in its set."]),
    (r"(\S+): (?:command )?not found", "The program {1} is not installed.", ["If Roux has a host- recipe for it, add that to host_depends in the package's recipe.",
     "Otherwise add its Debian package to [wanted] in lib/vm/packages.list and run ./roux vm update."]),
    (r"multiple definition of `?([^'\s]+)", "{1} is defined twice.", ["Older C code often needs -fcommon in its compiler flags."]),
    (r"\[-Werror(?:=([\w-]+))?\]", "The compiler treated a warning as an error.", ["Add -Wno-error to the recipe's compiler flags, or -Wno-error={1} for this one alone."]),
    (r"error: implicit declaration of function '?([^'\s]+)|incompatible-pointer-types|implicit-int", "The source uses old C that this compiler no longer accepts.",
     ["Look for a newer version with ./roux updates {name}.", "Or patch it to include the header that declares the function."]),
    (r"No rule to make target '?([^'\s]+)", "The makefile wants {1}, which does not exist.",
     ["Check makefile and target in the recipe.", "If it is a source file, a submodule may be missing."]),
    (r"installed systemd", "The package installed systemd files, which MustardOS never uses.", ["Turn systemd support off in the recipe's [options]."]),
    (r"internal compiler error", "The compiler itself crashed.", ["Try again with less running at once, as this is often memory.", "If it fails at the same place each time, use a lower -O level for this package."]),
    (r"recompile with -fPIC|non-dynamic relocations refer to dynamic symbol", "Code for a shared library was compiled without -fPIC.",
     ["Add -fPIC to the recipe's compiler flags."]),
    (r"Unsupported architecture|[Uu]nsupported (?:CPU|platform|target)", "The source says it does not support this processor or system.",
     ["Look for a platform setting in its build options, and set it in the recipe's [options].", "Or leave it out on this platform, with a -PACKAGE line in its set."]),
    (r"#error (.+)", "The source says it does not support this processor or system.",
     ["Look for a platform setting in its makefile, and set it in the recipe's [options].", "Or leave it out on this platform, with a -PACKAGE line in its set."]),
    (r"^Error: (?!\S+ failed)(.+)", "The recipe stopped by itself, and says why.", ["Follow what the message says. The recipe is in packages/recipes."]),
    (r"(?<!collect2: )(?:error|Error|ERROR|fatal): (?!ld returned)(.+)|: (?:\*\*\* )?(?:multiple target|missing separator)|syntax error|Traceback \(most recent", "The source did not compile.", ["Look for a newer version with ./roux updates {name}.", "Read the lines above the error in the log."]),
]
IGNORE = re.compile(r"^fatal: not a git repository|-Werror(?:\s|$)|error\.(?:c|o|h|cpp)\b|^checking |-- (?:Looking|Performing|Could)|\bno error|0 errors|strerror|ignored\)?$|^cc1(?:plus)?: note|^\s*(?:\S*/)?(?:ccache|libtool)\b|/ccache /|^\s*(?:\S*/)?\S*(?:gcc|g\+\+|cc|clang) ")


def read(path):
    with open(path, encoding="utf-8", errors="replace") as handle:
        return [STAMP.sub("", ANSI.sub("", line.rstrip("\n"))) for line in handle]


def diagnose(lines, name):
    quiet = [(number, line) for number, line in enumerate(lines, 1) if not IGNORE.search(line) or "error:" in line and "[-Werror" in line]
    for pattern, cause, tries in RULES:
        rule = re.compile(pattern)
        for number, line in quiet:
            found = rule.search(line)
            if found:
                words = next((one for one in found.groups() if one), "") if found.groups() else ""
                fill = lambda text: text.replace("{name}", name).replace("{short}", ("libretro/" if name.startswith("libretro-") else "")
                                                                         + name.removeprefix("libretro-")).replace("{1}", words)
                if "={1}" in " ".join(tries) and not words:
                    tries = [tries[0].split(", or ")[0].rstrip(".") + "."]
                return {"line": line.strip(), "number": number, "cause": fill(cause), "tries": [fill(one) for one in tries]}
    return None


def follow_action(path):
    """A menu log names the package log that holds the real error."""
    lines = read(path)
    for line in lines:
        found = PACKAGE_LOG.search(line)
        if found and os.path.isfile(found[2]):
            return found[1], found[2], read(found[2])
    return "this build", path, lines


def latest_failure(out_root, wanted):
    last = {}
    for row in history_rows(out_root):
        last[(row["name"], row["arch"], row["platform"])] = row
    names = {wanted, f"libretro-{wanted}"} if wanted else None
    failed = [row for row in last.values() if row["result"] == "failed" and (not names or row["name"] in names)]
    known = not names or any(row["name"] in names for row in last.values())
    return max(failed, key=lambda row: row["when"], default=None), known


def show(name, where, log, lines, short=False):
    found = diagnose(lines, name)
    if short:
        if found:
            print(f"{found['cause']}\n\n{found['line'][:200]}\n\nWhat to try:\n" + "\n".join(f"- {one}" for one in found["tries"]))
        return 0 if found else 1
    bold, dim, bad, plain = ("\x1b[1m", "\x1b[2m", "\x1b[31m", "\x1b[0m") if sys.stdout.isatty() or os.environ.get("ROUX_COLOUR") else ("",) * 4
    print(f"{bold}{name} did not build{plain}{f' {dim}{where}{plain}' if where else ''}\n")
    if not found:
        print("The log has no error that Roux recognises. Its last lines are:\n")
        print("\n".join(f"  {line[:160]}" for line in lines[-12:]))
    else:
        print(f"{bold}What went wrong{plain}\n  {found['cause']}\n\n{bold}The error{plain}{dim}, on line {found['number']} of the log{plain}")
        print("\n".join(textwrap.wrap(found["line"], 92, initial_indent=f"  {bad}", subsequent_indent="  ", max_lines=3, placeholder="…")) + plain)
        print(f"\n{bold}What to try{plain}")
        for number, one in enumerate(found["tries"], 1):
            print("\n".join(textwrap.wrap(one, 90, initial_indent=f"  {number}. ", subsequent_indent="     ")))
    print(f"\n{dim}Log: {log}{plain}")
    return 0


def main():
    out_root, *args = sys.argv[1:]
    short = args[:1] == ["--short"]
    wanted = (args[1:] if short else args)[:1]
    wanted = wanted[0] if wanted else ""
    if wanted and os.path.isfile(wanted):
        name, log, lines = follow_action(wanted)
        if name == "this build" and os.path.dirname(wanted).endswith("/log"):
            name = os.path.splitext(os.path.basename(wanted))[0]
        return show(name, "", log, lines, short)
    row, known = latest_failure(out_root, wanted)
    if not row:
        print(f"{wanted} last built without a problem." if wanted and known else f"No build of {wanted} is recorded." if wanted
              else "Nothing is failing. Every package's last build worked." if os.path.isfile(os.path.join(out_root, "history.tsv"))
              else "Nothing has been built yet.")
        return 0
    log = log_path(out_root, row)
    if not os.path.isfile(log):
        print(f"{row['name']} failed on {row['when']}, but its log is gone. Build it again to see why.")
        return 1
    return show(row["name"], f"for {row['platform'] or row['arch']}, {row['when'][:16]}", log, read(log), short)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except OSError as error:
        sys.exit(str(error))

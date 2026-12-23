#!/usr/bin/env python3
import ctypes
import os
import re
import shutil
import signal
import stat
import sys
import tempfile

NEWUSER, NEWNS, NEWPID, NEWIPC, NEWUTS = 0x10000000, 0x20000, 0x20000000, 0x08000000, 0x04000000
NAME = b"localhost"
READ_ONLY, REMOUNT, BIND, RECURSIVE, UNBINDABLE, SLAVE = 1, 32, 4096, 16384, 1 << 17, 1 << 19
KEPT_FLAGS = {2: 2, 4: 4, 8: 8, 1024: 1024, 2048: 2048, 4096: 1 << 21}
DETACH, PIVOT_ROOT, DEATH_SIGNAL = 2, 155, 1
PROC_FLAGS = 2 | 4 | 8
PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
CERTIFICATES = "/etc/ssl/certs/ca-certificates.crt"
KEPT = re.compile(r"(ROUX|UI|MUOS|ROOTFS|COMPRESS|RELEASE|BUILDER|FRONTEND)_\w+|TERM|COLORTERM|COLUMNS|LINES|NO_COLOR|TMPDIR"
                  r"|SKIP_CHECKS|SOURCE_DATE_EPOCH|(?i:https?|ftp|all|no)_(?i:proxy)")
SYSTEM = ("/dev", "/proc", "/sys", "/etc", "/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/run/user", "/var/lib")
DEVICES = ("null", "zero", "full", "random", "urandom", "tty", "fuse")
DROPPED = ("ROUX_HOST_CHECKED", "ROUX_BUILD_TRIPLET")
LIBC = ctypes.CDLL(None, use_errno=True)


def call(name, *arguments):
    if getattr(LIBC, name)(*arguments) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), name)


def mount(source, target, flags, kind=None, options=None):
    call("mount", source and os.fsencode(source), os.fsencode(target), kind, ctypes.c_ulong(flags), options)


def become(user, group, outside_user, outside_group):
    call("unshare", NEWUSER)
    for name, text in (("setgroups", "deny"), ("uid_map", f"{user} {outside_user} 1"), ("gid_map", f"{group} {outside_group} 1")):
        with open("/proc/self/" + name, "w", encoding="ascii") as handle:
            handle.write(text)


def inside(path, folder):
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def point(root, source, target):
    path = root + target
    if os.path.isdir(source):
        os.makedirs(path, exist_ok=True)
    elif not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8"):
            pass
    return path


def folders(wanted):
    kept = []
    for path in sorted({os.path.realpath(one) for one in wanted if one and os.path.exists(one)}, key=len):
        if path != "/" and not any(inside(path, one) for one in kept):
            kept.append(path)
    return kept


def named(command, shared):
    changed, extra = [command[0]], []
    for word in command[1:]:
        if not word.startswith("-") and (("/" in word and os.path.isdir(os.path.dirname(word))) or ("." in word and os.path.isfile(word))):
            word = os.path.realpath(word)
            if not any(inside(word, one) for one in [*shared, *SYSTEM]):
                extra.append(word if os.path.exists(word) else os.path.dirname(word))
        changed.append(word)
    return changed, extra


def cards(command):
    """Disks and cards named in the command, the only ones a build can open."""
    found = [os.path.realpath(word) for word in command[1:] if word.startswith("/dev/") and os.path.exists(word)]
    return [path for path in found if stat.S_ISBLK(os.stat(path).st_mode)]


def devices(scratch, extra):
    """A device folder with only what programs expect, in place of every device this computer has."""
    folder = os.path.join(scratch, "dev")
    for name in ("pts", "shm"):
        os.makedirs(os.path.join(folder, name), exist_ok=True)
    for name, target in (("ptmx", "pts/ptmx"), ("fd", "/proc/self/fd"), ("stdin", "fd/0"), ("stdout", "fd/1"), ("stderr", "fd/2")):
        os.symlink(target, os.path.join(folder, name))
    return [(folder, "/dev")] + [(path, path) for path in ["/dev/" + name for name in DEVICES] + extra if os.path.exists(path)]


def desktop(scratch):
    """What a window needs: this session's screen and sound, and the processor's own virtual machine support."""
    links, kept, run = [("/dev/kvm", "/dev/kvm")], {}, "/tmp/.run"
    os.makedirs(os.path.join(scratch, "tmp", ".run"), 0o700)
    here = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    screen = os.environ.get("DISPLAY", "")
    if screen:
        kept["DISPLAY"] = screen
        socket = "/tmp/.X11-unix/X" + screen.rpartition(":")[2].split(".")[0]
        links.append((socket, socket))
        links.append((os.environ.get("XAUTHORITY") or os.path.expanduser("~/.Xauthority"), run + "/xauthority"))
        kept["XAUTHORITY"] = run + "/xauthority"
    wayland = os.environ.get("WAYLAND_DISPLAY", "")
    if wayland:
        kept["WAYLAND_DISPLAY"] = os.path.basename(wayland)
        links.append((os.path.join(here, wayland), f"{run}/{os.path.basename(wayland)}"))
    links.append((os.path.join(here, "pulse"), run + "/pulse"))
    kept.update({name: value for name, value in os.environ.items() if name.startswith("SDL_")}, XDG_RUNTIME_DIR=run)
    return [(source, target) for source, target in links if os.path.exists(source)], kept


def enter(home, scratch, shared, writable, extra):
    root = os.path.join(home, "root")
    call("unshare", NEWNS)
    mount(None, "/", RECURSIVE | SLAVE)
    mount(root, root, BIND)
    mount(None, root, UNBINDABLE)
    temporary = os.path.join(scratch, "tmp")
    links = [("/sys", "/sys")] + [(one, one) for one in shared]
    links += [(temporary, "/tmp"), (temporary, "/var/tmp"), *extra, (os.path.join(scratch, "shm"), "/dev/shm")]
    links += [(os.path.realpath(one), one) for one in ("/etc/resolv.conf", "/etc/hosts", "/etc/localtime") if os.path.isfile(one)]
    for source, target in links:
        mount(source, point(root, source, target), BIND | RECURSIVE)
    mount("proc", root + "/proc", PROC_FLAGS, b"proc")
    mount("devpts", root + "/dev/pts", PROC_FLAGS & ~4, b"devpts", b"newinstance,ptmxmode=0666,mode=0620")
    if not writable:
        now = os.statvfs(root).f_flag
        mount(None, root, REMOUNT | BIND | READ_ONLY | sum(flag for bit, flag in KEPT_FLAGS.items() if now & bit))
    os.chdir(root)
    call("syscall", ctypes.c_long(PIVOT_ROOT), b".", b".")
    call("umount2", b".", DETACH)
    os.chdir("/")


def start(command, kept, user, group):
    become(user, group, 0, 0)
    for one in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGPIPE, signal.SIGXFSZ):
        signal.signal(one, signal.SIG_DFL)
    problem = "not found"
    for folder in [""] if "/" in command[0] else PATH.split(":"):
        try:
            os.execve(os.path.join(folder, command[0]), command, kept)
        except FileNotFoundError:
            continue
        except OSError as error:
            problem = error.strerror
    print(f"{command[0]}: {problem}", file=sys.stderr)
    return 127


def finished(status):
    return 128 + os.WTERMSIG(status) if os.WIFSIGNALED(status) else os.WEXITSTATUS(status)


def first(home, scratch, shared, writable, here, command, user, group, window):
    """The first process inside. Linux ends everything else in there when it exits, so no build leaves a program running."""
    call("prctl", DEATH_SIGNAL, signal.SIGKILL, 0, 0, 0)
    kept, extra = environment(home), devices(scratch, cards(command))
    if window:
        links, wanted = desktop(scratch)
        extra += links
        kept.update(wanted)
    enter(home, scratch, shared, writable, extra)
    os.chdir(here if any(inside(here, one) for one in shared) else shared[0])
    child = os.fork()
    if child == 0:
        os._exit(start(command, kept, user, group))
    for one in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(one, lambda number, _: os.kill(-1, number))
    while True:
        ended, status = os.wait()
        if ended == child:
            return finished(status)


def scratch_folder(home):
    base = os.path.join(home, "tmp")
    os.makedirs(base, exist_ok=True)
    for name in os.listdir(base):
        owner = name.split("-")[0]
        if not owner.isdigit() or not os.path.exists("/proc/" + owner):
            path = os.path.join(base, name)
            shutil.rmtree(path, ignore_errors=True) if os.path.isdir(path) else os.remove(path)
    scratch = tempfile.mkdtemp(prefix=f"{os.getpid()}-", dir=base)
    for name in ("tmp", "shm"):
        os.mkdir(os.path.join(scratch, name))
        os.chmod(os.path.join(scratch, name), 0o1777)
    return scratch


def environment(home):
    kept = {name: value for name, value in os.environ.items() if KEPT.fullmatch(name) and name not in DROPPED}
    kept.update(PATH=PATH, HOME=os.path.join(home, "home"), LANG="C.UTF-8", SHELL="/bin/bash", SSL_CERT_FILE=CERTIFICATES,
                ROUX_VM_INSIDE="1", FAKEROOTDONTTRYCHOWN="1")
    return kept


def separate(window=False):
    user, group = os.getuid(), os.getgid()
    become(0, 0, user, group)
    call("unshare", NEWPID | NEWIPC)
    if not window:
        call("unshare", NEWUTS)
        call("sethostname", NAME, len(NAME))
    return user, group


def refused(error):
    print(f"{error.filename or 'namespaces'}: {error.strerror}", file=sys.stderr)
    return 125


def probe():
    try:
        separate()
        call("unshare", NEWNS)
        mount(None, "/", RECURSIVE | SLAVE)
    except OSError as error:
        return refused(error)
    return 0


def main():
    if sys.argv[1:] == ["--probe"]:
        return probe()
    writable, window = sys.argv[1:2] == ["--writable"], sys.argv[1:2] == ["--desktop"]
    home, *rest = sys.argv[1 + (writable or window):]
    split = rest.index("--")
    home, command = os.path.realpath(home), rest[split + 1:]
    shared = folders(rest[:split] + [home])
    command, extra = named(command, shared)
    shared, here = folders(shared + extra), os.path.realpath(".")
    scratch = scratch_folder(home)
    try:
        user, group = separate(window)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        child = os.fork()
        if child == 0:
            try:
                code = first(home, scratch, shared, writable, here, command, user, group, window)
            except OSError as error:
                code = refused(error)
            sys.stderr.flush()
            os._exit(code)
        for one in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(one, lambda number, _: os.kill(child, number))
        return finished(os.waitpid(child, 0)[1])
    except OSError as error:
        return refused(error)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

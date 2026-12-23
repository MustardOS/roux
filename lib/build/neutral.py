import os
import sys

NEUTRAL = b"/roux"
NAMING = b"_-."


def private(place):
    return place.count(b"/") >= 3 and len(place) > len(NEUTRAL)


def ends(data, end):
    after = data[end:end + 1]
    return not (after.isalnum() or after in NAMING and after)


def spans(data, place):
    tail = b"/" + b"/".join(place.split(b"/")[-2:])
    lead = place[:-len(tail)]
    at = data.find(tail)
    while at != -1:
        end, kept = at + len(tail), 0
        while kept < min(at, len(lead)) and data[at - kept - 1] == lead[-kept - 1]:
            kept += 1
        start = at - kept
        if ends(data, end) and (kept == len(lead) or kept and data[start - 1:start] == b"\0"):
            yield start, end
        at = data.find(tail, end)


def found_in(data, places):
    found = {}
    for place in places:
        for start, end in spans(data, place):
            found.setdefault(start, end)
    return found


def rewrite(path, places):
    before = os.stat(path)
    with open(path, "rb") as handle:
        found = found_in(handle.read(), places)
    if not found:
        return
    os.chmod(path, before.st_mode | 0o200)
    with open(path, "r+b") as handle:
        for start, end in found.items():
            handle.seek(start)
            handle.write(NEUTRAL.ljust(end - start, b"/"))
    os.chmod(path, before.st_mode)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


def main():
    places = sorted({os.fsencode(place) for place in sys.argv[2:]}, key=len, reverse=True)
    places = [place for place in places if private(place)]
    if not places:
        return
    for folder, _, files in os.walk(sys.argv[1]):
        for name in files:
            path = os.path.join(folder, name)
            if os.path.isfile(path) and not os.path.islink(path):
                rewrite(path, places)


main()

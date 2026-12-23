"""Work out a new recipe's values from the address of its source."""
import glob
import hashlib
import os
import re
import sys
import tarfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import recipes

BUILD_FILES = (("CMakeLists.txt", "cmake"), ("meson.build", "meson"), ("configure", "autotools"), ("Makefile", "make"), ("makefile", "make"), ("GNUmakefile", "make"))
ARCHIVE = re.compile(r"\.(?:tar\.(?:gz|xz|bz2|zst)|tgz|txz|tbz2|zip)$")


def github(repo):
    """The newest release tag of a repository, or its newest commit when it has none."""
    project = repo.removeprefix("https://github.com/").strip("/")
    name, refs = project.split("/")[1], recipes.git_refs(repo)
    newest = recipes.newest_tag(refs, "0.0")
    link = f"https://codeload.github.com/{project}/tar.gz/"
    if newest:
        tag = "refs/tags/" + newest[2]
        commit = refs.get(tag + "^{}") or refs[tag]
        return {"name": name, "version": newest[1], "commit": commit, "url": link + "{commit}", "file": name + "-{version}.tar.gz"}, link + commit
    commit = refs.get("HEAD")
    if not commit:
        raise ValueError(f"{repo} did not say what its newest commit is")
    return {"name": name, "version": commit, "commit": "", "url": link + "{version}", "file": f"{name}-{commit[:12]}.tar.gz"}, link + commit


def archive(url):
    file = url.rsplit("/", 1)[1]
    stem = ARCHIVE.sub("", file)
    found = re.match(r"(.+?)[-_]v?(\d[\w.]*)$", stem)
    name, version = found.groups() if found else (stem, "")
    fill = lambda text: text.replace(version, "{version}") if version else text
    return {"name": name, "version": version, "commit": "", "url": fill(url), "file": fill(file)}, url


def listing(path):
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as handle:
            return handle.namelist()
    try:
        with tarfile.open(path) as handle:
            return handle.getnames()
    except tarfile.TarError:
        return []


def style(path):
    inside = {name.removeprefix("./").partition("/")[2] for name in listing(path)}
    return next((kind for file, kind in BUILD_FILES if file in inside), "")


def main():
    store, url = sys.argv[1], sys.argv[2].strip()
    if not url.startswith("https://"):
        raise ValueError("Give an address that starts with https://")
    repo = None if ARCHIVE.search(url) else recipes.git_repo(url)
    if repo and not repo.startswith("https://github.com/"):
        raise ValueError("For sites other than GitHub, give the address of the source archive itself")
    if not repo and not ARCHIVE.search(url):
        raise ValueError("That is neither a GitHub repository nor a source archive")
    values, link = github(repo) if repo else archive(url)
    taken = glob.glob(os.path.join(recipes.ROOT, "packages/recipes/**", glob.escape(values["name"].lower()) + ".roux"), recursive=True)
    if taken:
        raise ValueError(f"There is already a recipe at {os.path.relpath(taken[0], recipes.ROOT)}, so nothing was downloaded")
    file = values["file"].replace("{version}", values["version"])
    path = os.path.join(store, file)
    if os.path.exists(path):
        with open(path, "rb") as handle:
            values["sha256"] = hashlib.file_digest(handle, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(handle.read()).hexdigest()
    else:
        print(f"Downloading {link}", file=sys.stderr, flush=True)
        stdout, sys.stdout = sys.stdout, sys.stderr
        try:
            values["sha256"] = recipes.save(link, path)
        finally:
            sys.stdout = stdout
    values["name"] = re.sub(r"[^a-z0-9.+_-]", "-", values["name"].lower())
    values["style"] = style(path)
    print("\n".join(f"{key}={value}" for key, value in values.items()))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        sys.exit(str(error))

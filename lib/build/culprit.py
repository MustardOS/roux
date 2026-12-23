"""Find the upstream commit that broke a package, by building commits halfway between a good and a bad one."""
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import recipes

STATE = os.path.join(recipes.ROOT, ".state/bisect")
PLAN = os.path.join(STATE, "bisect.json")
AGAIN = 10


def load():
    if not os.path.isfile(PLAN):
        raise ValueError("No search is running. Start one with ./roux bisect PACKAGE GOOD_COMMIT")
    with open(PLAN, encoding="utf-8") as handle:
        return json.load(handle)


def save(state):
    os.makedirs(STATE, exist_ok=True)
    with open(PLAN + ".new", "w", encoding="utf-8") as handle:
        json.dump(state, handle, indent=1)
    os.replace(PLAN + ".new", PLAN)


def packages(cache):
    return recipes.fresh({recipe["NAME"]: recipe for recipe in recipes.recipes(cache)})


def full(repo, commit):
    return json.loads(recipes.fetch(f"https://api.github.com/repos/{project(repo)}/commits/{commit}"))["sha"]


def project(repo):
    return repo.removeprefix("https://github.com/").strip("/")


def commits(repo, good, bad):
    """The main line of commits after good, oldest first and ending with bad."""
    found, page = {}, 1
    while True:
        data = json.loads(recipes.fetch(f"https://api.github.com/repos/{project(repo)}/compare/{good}...{bad}?per_page=100&page={page}"))
        if data["status"] in ("behind", "identical", "diverged") and page == 1:
            raise ValueError(f"{good[:12]} does not come before {bad[:12]} upstream")
        for one in data["commits"]:
            found[one["sha"]] = ([parent["sha"] for parent in one["parents"]], one["commit"]["message"].split("\n")[0][:90], one["commit"]["committer"]["date"][:10])
        if len(data["commits"]) < 100:
            break
        page += 1
    line, at = [], bad
    while at in found:
        parents, message, when = found[at]
        line.append([at, message, when])
        at = next(iter(parents), "")
    return line[::-1]


def restore(state):
    """Put the recipes back as they were, unless someone has edited them since."""
    edited = []
    for number, (path, written) in enumerate(state["files"]):
        with open(path, encoding="utf-8") as handle:
            now = handle.read()
        kept = os.path.join(STATE, str(number))
        with open(kept, encoding="utf-8") as handle:
            before = handle.read()
        if now != written and now != before:
            edited.append(os.path.relpath(path, recipes.ROOT))
            continue
        shutil.copy2(kept, path + ".new")
        os.replace(path + ".new", path)
    if edited:
        raise ValueError(f"These were edited during the search, so they were left alone: {' '.join(edited)}\nTheir originals are in {STATE}")
    state["files"] = []
    save(state)


def move(state, cache, sources, commit):
    restore(state)
    known = packages(cache)
    recipe = known[state["name"]]
    if commit == recipe["VERSION"]:
        return
    plan = [(sub, sub["VERSION"], pin) for sub, pin in (recipes.submodule_changes(recipe, commit, known) if recipe["CORE"] and recipe.get("EXTRA") else [])]
    prepared = [recipes.prepare_update(item, old, new, sources) for item, old, new in [*plan, (recipe, recipe["VERSION"], commit)]]
    paths = [path for item in prepared for path in (item["path"], item["manifest"]) if path]
    for number, path in enumerate(paths):
        shutil.copy2(path, os.path.join(STATE, str(number)))
    state["files"] = [[path, open(path, encoding="utf-8").read()] for path in paths]
    save(state)
    for item in prepared:
        recipes.write_update(item)
    state["files"] = [[path, open(path, encoding="utf-8").read()] for path in paths]
    save(state)


def finish(state):
    restore(state)
    shutil.rmtree(STATE)


def step(state, cache, sources):
    line, low, high = state["commits"], state["low"], state["high"]
    left = [at for at in range(low + 1, high) if at not in state["skipped"]]
    if not left:
        between = [line[at] for at in range(low + 1, high)]
        commit, message, when = line[high]
        print(f"\n{'The first bad commit is one of these' if between else 'The first bad commit is'}:")
        for commit, message, when in [*between, line[high]]:
            print(f"  {commit[:12]}  {when}  {message}\n  {state['repo']}/commit/{commit}")
        finish(state)
        print(f"\nThe recipe of {state['name']} is back as it was.")
        return AGAIN
    middle = min(left, key=lambda at: abs(at - (low + high) / 2))
    state["at"] = middle
    save(state)
    commit, message, when = line[middle]
    steps = max(1, len(left).bit_length())
    print(f"\nTrying {commit[:12]} from {when}: {message}\n{len(left)} commit{'s' if len(left) != 1 else ''} left to search, about {steps} more build{'s' if steps != 1 else ''}", flush=True)
    move(state, cache, sources, commit)
    return 0


def begin(cache, sources, name, good, bad=""):
    if os.path.isdir(STATE):
        raise ValueError(f"A search of {load()['name']} is already running. ./roux bisect stop ends it")
    known = packages(cache)
    recipe = known.get(name) or known.get("libretro-" + name)
    if not recipe:
        raise ValueError(f"No recipe named {name}")
    repo = recipes.git_repo(recipe["SOURCE"])
    if not repo or not repo.startswith("https://github.com/") or not recipes.COMMIT.fullmatch(recipe["VERSION"]):
        raise ValueError(f"{recipe['NAME']} is not pinned to a GitHub commit, so there are no commits to search")
    good, bad = full(repo, good), full(repo, bad) if bad else recipe["VERSION"]
    line = commits(repo, good, bad)
    if not line:
        raise ValueError(f"There is nothing between {good[:12]} and {bad[:12]}")
    state = {"name": recipe["NAME"], "repo": repo, "commits": [[good, "", ""], *line], "low": 0, "high": len(line), "skipped": [], "at": None, "files": []}
    save(state)
    print(f"{len(line)} commits between {good[:12]} and {bad[:12]}")
    try:
        return step(state, cache, sources)
    except (ValueError, OSError, KeyError):
        finish(state)
        raise


def main():
    cache, sources, action, *rest = sys.argv[1:]
    if action == "name":
        print(load()["name"])
        return 0
    if action == "stop":
        state = load()
        finish(state)
        print(f"Stopped. The recipe of {state['name']} is back as it was.")
        return 0
    if action in ("good", "bad", "skip"):
        state = load()
        if action == "skip":
            state["skipped"].append(state["at"])
        else:
            state["low" if action == "good" else "high"] = state["at"]
        save(state)
        return step(state, cache, sources)
    return begin(cache, sources, *([action] + rest)[:3])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError) as error:
        sys.exit(str(error))

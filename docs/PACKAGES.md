# Packages, cores and sources

How to add, change and update what Roux builds.

## Adding something new

```sh
# asks what to add, then writes the files
./roux new

# or go straight to one of them
./roux new core
./roux new package
./roux new device
```

- A package needs only the address of its GitHub repository or source archive.
  Roux fills in the version, commit, checksum and build system.
- A core needs its GitHub address and the system it plays.
- Packages > Add a core, package or device does the same in the menu.

## Recipes and builds

```sh
# which built package installs this file
./roux -p h700 owns /usr/lib/libz.so.1

# why a target needs a package (or @low-fat-mustard)
./roux why zlib toolchain
```

- Packages > Recipes browses the recipes.
- `[options@<board>]`, `packages/patches/<pkg>/<board>` or
  `packages/files/<pkg>/<board>` tune a package for one device.

## Libretro cores

- Core recipes go in `packages/recipes/libretro/<core>/`, manifests in
  `packages/files/libretro/<core>/` and patches in
  `packages/patches/libretro/<core>/`.
- Releases build the versions in the recipes. Set `ROUX_CORE_REFRESH=yes`
  to move every core to its newest version first.
- `./roux add-core URL SYSTEM` adds one from its GitHub address, and
  `packages/recipes/libretro/README.md` explains what it writes.

## Finding what broke a package

When an update breaks a core and the last good commit is known, Roux can find
the commit that did it:

```sh
# builds the commit halfway between that one and the recipe's
./roux bisect libretro-gambatte GOOD_COMMIT

# try it on a device, then answer
./roux push libretro-gambatte
./roux bisect good
./roux bisect bad
```

- Each answer halves what is left, so 100 commits take about 7 builds.
- `skip` passes over a commit that cannot be tested, and `stop` gives up.
- The recipe is put back as it was at the end.
- Works for packages pinned to a GitHub commit.

## Sources

```sh
# check source hosts, cached sources and downloads
./roux check-sources

# download every source and compare it with its recipe
./roux check-sources -u

# record content hashes after changing a recipe's source
./roux sources-index

# files for a mirror, and every source for an offline build
./roux mirror
./roux fetch-all
```

- Recipes pin a version and a SHA256 of the downloaded archive.
- Sources come from `workspace/sources/`, the `ROUX_MIRROR` mirror,
  then upstream.
- Source URLs and mirrors must use https.
- `{version}` in a URL or file name expands to the release, and
  `{version_underscore}` and `{version_compact}` turn `1.92.0` into `1_92_0`
  and `1920`.
- Prefer a release file the project uploads, or pin the tag's commit with
  `commit = HASH` and `{commit}` in the URL, since tags can move.
- Downloads with different bytes still pass if their files match the hashes
  in `packages/sources.tree`.
- Add the old `SOURCE=`, `FILE=` and `SHA256=` lines to
  `packages/moves.list` after a source only moves, so nothing rebuilds.
- `./roux bump` changes a recipe's version, commit and sha256 together.

## Finding a commit and SHA256

`./roux bump` finds both when updating a recipe, and `./roux add-core` when
adding a core. For any other new recipe, or one you edit by hand:

```sh
# newest commit of a GitHub repository
curl -fsSL -H 'Accept: application/vnd.github.sha' \
	https://api.github.com/repos/OWNER/REPO/commits/HEAD

# SHA256 of that commit's archive
curl -fsSL https://codeload.github.com/OWNER/REPO/tar.gz/COMMIT | sha256sum

# SHA256 of any other download
curl -fsSL https://example.com/package-1.0.tar.xz | sha256sum
```

- Replace `HEAD` with a tag or branch name to get the commit it points to.
- Use the recipe's `url` with `{version}` and `{commit}` filled in, as the hash
  must be for the exact file Roux downloads.
- A hash starting `e3b0c442` means nothing was downloaded, so check the address.
- For sites other than GitHub, `git ls-remote URL HEAD` prints the commit.
- Run `./roux sources-index` once the recipe has its new source.

## Licences in the image

- Every rootfs gets the licence files of its packages, taken from their source
  archives, in `/usr/share/licenses/<package>/`.
- `/usr/share/licenses/sources.tsv` lists each package's version and source URL.
- The build names any package it found no licence for. Add where that package
  states its terms to `packages/licences.list`.

## A package on its own

```sh
# workspace/output/aarch64/platform/h700/packages/my-tool-h700.tar.gz
./roux -p h700 package my-tool

# on the device, as root
tar -xzf my-tool-h700.tar.gz -C /
```

- Recipes in `packages/recipes/custom/` add a package, or replace the built-in
  recipe with the same name.
- Archives carry the runtime libraries the package needs.

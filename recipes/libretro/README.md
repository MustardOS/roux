# Libretro cores

Every libretro core in a MustardOS image is built from a recipe in here. Adding
one is a handful of pieces:

```sh
./roux check-cores mycore          # check the layout below
./roux build libretro-mycore       # and build it
```

- The check also runs before every rootfs build, so a core that is out of place
  stops the build with a list of what to fix.

## Where everything goes

- The core's recipe: `recipes/libretro/<core>/libretro-<core>.roux`.
- Sources it unpacks inside its own (submodules and
  bundles): `recipes/libretro/<core>/<core>-<repository>.roux`.
- Its manifest: `files/libretro/<core>/manifest.json`.
- Its patches: `patches/libretro/<core>/*.patch`, with `<arch>/` or
  `<platform>/` folders below that when needed.
- Its place in the image: a `libretro-<core>` line in `sets/libretro.list`.
- `<core>` is the core's short name, such as `2048` or `snes9x2010`.
- Each core owns all of its sources, even when another core uses the same
  repository at the same commit.
  - The archive is still only downloaded once.
- Nothing else goes in `recipes/libretro`.

## The recipe

```
version = <full 40-character commit>
url = https://codeload.github.com/<owner>/<repository>/tar.gz/{version}
file = <repository>-<first 12 characters of the commit>.tar.gz
sha256 = <sha256 of that archive>
style = libretro
depends = toolchain
sysroot = no
makefile = Makefile.libretro
outputs = <core>_libretro.so

[options]
platform=unix
```

- Pin an exact commit, never a branch, and record the archive's sha256.
- `makefile` is the file make runs (`-f`).
  - Use `makefile = none` when `[configure]` builds the core itself, as CMake
    cores do.
  - `target` adds a make target, and each `[options]` line is one make argument.
- `outputs` lists what the build leaves behind, relative to where the
  build ends.
  - The `.so` files are installed into `/opt/muos/share/core`.
- `[configure]` runs before make and `[install]` after it, in the same shell, so
  a `cd` carries on.
  - Start `[configure]` with `set +u` and `cd "$SRC"`, and end `[install]`
    with `libretro_install`.
- `extra = <recipe>@<path>` unpacks a source recipe at a path inside the core,
  for submodules.
  - Updating the core moves them to the new commit's pins too.
- `hold = REASON` keeps the core at its pin through updates, say while
  upstream's build needs porting.
- `upstream = URL branch:NAME` checks a branch other than the default one
  for updates.
- `strip = no` keeps debug symbols.
- A source recipe only needs `version`, `url`, `file`, `sha256` and
  `kind = source`.

## The manifest

The manifest says which systems the core runs, and it is the only place that
lives. When a rootfs is built, Roux merges every installed core's manifest, plus
those of standalone programs (`share/emulator/<name>/`), into the system files
the frontend reads.

```json
{
  "source": "https://github.com/<owner>/<repository>",
  "commit": "<the recipe's version>",
  "outputs": ["<core>_libretro.so"],
  "systems": {
    "<Namespace>": {
      "<System>": {
        "libretro": {
          "<entry key in lower case>": {
            "name": "Name shown in the frontend",
            "core": "<core>_libretro.so",
            "config": "RetroArch configuration folder name",
            "bios_required": 0
          }
        }
      }
    }
  }
}
```

Each system is defined once, in the manifest of its default core, and that block
carries the system itself too:

```json
    "<Namespace>": {
      "<System>": {
        "catalogue": "<System>",
        "lookup": 0,
        "default": "<entry key of the default core>",
        "friendly": ["folder names that map to this system"],
        "bios": [{"file": "<path under BIOS>", "hash": "<md5>"}],
        "runtime": "libretro",
        "libretro": { ... }
      }
    }
```

- The namespace (`Nintendo`, `Sega`, `Arcade` and so on) groups systems the same
  way the frontend's folders do.
- A core joining a system another core already defines only adds its
  `libretro` entries.
- A new system goes in the manifest of the core that should be its default.
- `./roux check-cores` makes sure every system is defined exactly once, and that
  its default is an entry some core or program adds.

# Cookbooks

Cookbooks pick the emulators, applications and cores an image carries.

```sh
# packages/cookbooks/gb-only.list with one core, or everything but the cores
./roux cookbook make gb-only libretro-gambatte
./roux cookbook make no-cores -e 'libretro-*'

# an image from it
./roux image -c gb-only RG35XX-H

# another Game Boy core on one platform, then back again
./roux cookbook platform gb-only jz4770 -libretro-gambatte libretro-tgbdual
./roux cookbook platform gb-only jz4770 --reset

# what each cookbook holds
./roux cookbook list
./roux cookbook show gb-only
```

- Cookbooks pick the emulators, applications and cores an image carries.
- `mustardos` carries everything, like an everything bagel.
- Dependencies come along too, such as zulu for the libretro-freej2me core.
- Images take the cookbook's name, such as
  `Low-Fat-Mustard_RG35XX-H_<version>_<codename>.img`, and `verify`, `shrink`
  and `flash` take the same `-c` to find them.
- Cookbooks menu ticks packages for every platform or one, and image builds
  ask which cookbook to use.
- `./roux cookbook remove NAME` deletes a cookbook and its folder.

## The cookbook file

`packages/cookbooks/<name>.list` lists packages first, then optional sections:

- `-name` lines leave a package out of what a `@set` brings in.
- `[packages@jz4770]` changes the packages for one platform, where a name adds a
  package and `-name` leaves it out.
- `[image]` can set `lib32 = no`, `libpack = no`, `rootfs_size = MiB` and
  `rootfs_min_free = MiB`, with a suffix such as `rootfs_size_h700` for one
  platform only.
- `[capability]` turns features off, as listed below.
- `[prune]` lists paths to take out of the image.
- `[link]` points a link somewhere else, as `PATH = TARGET` with a target
  relative to the link.
- `[init]` lists paths in `init/` to leave out of the first user data, such as
  unused BIOS folders.
- Folders named after a cookbook, such as `packages/cookbooks/low-fat-mustard/`,
  hold files copied over the image root after `[prune]` and `[link]`.
- `init@jz4770/` inside that folder adds first user files for one platform,
  such as `init@jz4770/MUOS/pickles/settings/core/gpsp.ini`.

## Capabilities

Set any of these to `no` under `[capability]`, such as `network = no`, to turn
a feature off and hide its options:

- `network`, `bluetooth`, `hdmi`, `portmaster`, `theme`, `application`,
  `external`, `retroarch` and `pipewire` turn off those features.
- `device` hides the Device Capabilities screen in Device Details.
- `catalogue` hides Catalogue Sets.
- `wallpaper` turns off video wallpapers and background scaling.
- `background_play` stops Wasabi playing after it closes.
- `extra_cores` shows every core and hides Additional Cores.
- `hook` turns user hook scripts off.
- `chime` stops the startup chime.
- `colour_filter`, `shader` and `overlay` turn those effects off in Pickles,
  Wasabi and Chutney, and `colour_filter` covers brightness, contrast,
  saturation, hue and gamma too.
- `extra_processing` turns off effects that cost time on every frame, such as
  run-ahead, the visualiser and page transitions.
- `udev` runs no udev daemon, so devices plugged in later that need a driver or
  a udev rule won't work.
- `onscreen` hides the clock, battery, FPS, playtime, page number, read time,
  speed and pause indicators and the seek timeline.
- `notification` hides pop-up messages, achievement unlocks included.
- `level_bar` hides the volume and brightness bars, and the levels still
  change as normal.
- `loading` hides loading and start-up messages.
- `power_effect` turns off the CRT power on, power off and degauss animations.
- `layout` hides the main menu and content layout options and the Layout and
  Grid Mode settings, and ignores saved layouts, so the theme's layout is
  always used.
- `colour` hides the custom colour options and ignores saved colours and folder
  colour schemes.

Roux writes the cookbook name to `config/system/cookbook` in the image, and
the Cookbook section of Device Details shows it next to how many features in
each group are off.

## Low Fat Mustard

Read `packages/cookbooks/low-fat-mustard.list` for a complete example:

- Pickles as the only emulator, with the plain No Frills theme.
- JZ4770 devices use Snes9x 2005, gpSP and PCSX ReARMed with settings tuned for
  a single core.
- muSudoku, 2048 Plus and vTree Gold, plus the built-in Archive Manager,
  Terminal and Task Toolkit.
- No networking, Bluetooth, HDMI, PortMaster, themes, PipeWire, udev, 32-bit
  libraries or on-screen effects.
- Fixed menu and content layouts, with custom colours still available.
- 1024 MiB rootfs, or 1152 MiB on A523 devices, keeping 256 MiB free.
- Build it with `./roux image -c low-fat-mustard RG35XX-H`.

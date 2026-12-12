<p align="center"><img src="assets/logo.png" alt="Roux" width="640"></p>

This is the one and only MustardOS source (_sauce?_) for building the rootfs from source. 
It is a small, self contained build system that is generally POSIX safe! 
Trying to keep this as minimal as possible to keep it easy to maintain so we have:
- One recipe per package and easy updatable
- A fancy cookbook to keep your own personal builds
- A cross toolchain that builds itself
- Source cache so it can be built without being online

## Userspace Only!

- The kernel, the modules and boot files stay with each device's original BSP kernel.
- Of which of course we modify and customise to our liking, and come from the device packages in the internal repository.
- Systemd is never part of MustardOS, and Roux refuses any recipe or build that would bring it in.
  - _Keep that far away from this project!_

## Quick start

From inside a clone of Roux:

```sh
./roux setup                 # check the host, fetch the other MustardOS repositories
./roux release RG35XX-H      # build, verify and shrink one device image
./roux release all           # every device
./roux devices               # list devices
```

- The first build takes a while, later builds reuse what is built.
- Each image release checks the libretro core recipes once before building any devices.
- Images go to `workspace/device`, shrunk downloads to `workspace/compress`.

## Flashing a card

```sh
./roux flash --cookbook low-fat-mustard RK-XU-MINI-M /dev/sdd   # a device's image from workspace/device
./roux flash workspace/compress/IMAGE.img.xz /dev/sdd            # any .img or .img.xz
```

- Before writing, it shows the image, the target's model and size, and its partitions, then asks you to type the target's name.
  - If you add `--yes` it skips the question, but that's on you.
- It accepts only whole removable, USB or SD disks big enough for the image.
  - It refuses read only cards and any disk with a partition mounted outside `/run/media` or `/media`.
  - Will do its best to not give you options of the host system.
- In the menu, **Flash an image to a card** picks the device (_only those with a built image_), the image when there is more than one, and the card.
- It then unmounts the partitions and opens the disk exclusively, so nothing else can write to it at the same time!
- After writing, it reads the card back past the page cache and compares the SHA256 with the image. 
  - You can use `--no-verify` to skip this part.
- When the disk is not writable, for whatever reason, it will grant access with `setfacl` through `ROUX_SUDO` and removes that access afterwards.
  - It uses `sudo` by default.  Set `ROUX_SUDO=pkexec` in `config/local.conf` for a graphical prompt or `doas` if you have that. 

## Requirements

Roux runs on any Linux host with the programs below.
It never looks at the distribution to decide how to build, so hosts that aren't listed work too.
You don't need a cross toolchain, an SDK or the tools Roux builds for itself.

- **Needed to start:**
  - `cc`, `gcc` and `g++` (GCC 11 or newer), which must be able to build a test program that runs.
  - GNU Make 4.0 or newer, CMake 3.24 or newer and Python 3.9 or newer.
  - `awk`, `patch` and `git`, plus `curl` with HTTPS support.
  - `perl`, including the core modules OpenSSL needs (`IPC::Cmd`, `FindBin`, `File::Compare`, `File::Copy`).
  - `tar` that unpacks `.tar.gz`, `.tar.bz2` and `.tar.xz` archives, with `gzip`, `xz` and `bzip2`.
  - `sha256sum`, `dd` and `flock`.
- **Build folders:**
  - The Roux checkout, `output/`, `sources/` and the workspace need paths without spaces or shell characters.
  - They must be on a Linux file system (such as ext4, Btrfs or XFS) that can run programs and has symbolic links and case-sensitive names, so not FAT, exFAT or NTFS.
  - Root isn't needed. Running as root leaves root-owned files behind.
- **Optional:**
  - `ccache` caches compiler output, so packages rebuild far faster after a change, a cleaned build or a new cookbook.
    - Roux uses it when it is installed (`ROUX_CCACHE=auto`), keeps the cache in `output/ccache` and caps it at `ROUX_CCACHE_SIZE` (30G by default).
    - Set `ROUX_CCACHE=0` to turn it off, or `ROUX_CCACHE=1` to stop with an error when it is missing.
  - `pv` and `transmission-create` for `./roux shrink` and `./roux release`.
  - `fuse2fs` lets `./roux verify` run without root.
  - `unsquashfs` and `setfacl` are for `./roux base rip`.
  - `setfacl`, `lsblk` and `udisksctl` are for `./roux flash`.
  - `ssh` or `adb` is for `./roux frontend push`.
- **Built by Roux into `output/host`:** curl, Meson, Ninja, gperf, m4, Automake, Bison, Flex, gawk, pkgconf, mtools, fakeroot, zip, unzip, e2fsprogs, patch, rsync, file and Python, plus the cross toolchain.
- The workstation curl fetches the first SHA-256-checked sources.
  - Roux installs its pinned CA bundle and builds OpenSSL and curl before the remaining host tools.
  - Package downloads and update checks then use the Roux curl.

The commands below install the needed programs and every optional one:

```sh
# Debian, Ubuntu and Linux Mint
sudo apt install build-essential cmake python3 perl gawk patch curl git xz-utils bzip2 \
	ccache pv transmission-cli fuse2fs squashfs-tools acl openssh-client

# Fedora
sudo dnf install @c-development @development-tools cmake python3 perl gawk patch curl git xz bzip2 \
	ccache pv transmission-common e2fsprogs squashfs-tools acl openssh-clients

# Arch Linux and Manjaro
sudo pacman -S --needed base-devel cmake python perl gawk patch curl git xz bzip2 \
	ccache pv transmission-cli e2fsprogs squashfs-tools acl openssh

# openSUSE
sudo zypper install pattern:devel_basis gcc-c++ cmake python3 perl gawk patch curl git xz bzip2 \
	ccache pv transmission-utils fuse2fs squashfs-tools acl openssh-clients
```

`./roux setup` and `./roux health` check each program and folder. `./roux setup --check` only checks: it works offline,
downloads nothing and changes nothing.

- Before Roux loads its settings or looks for updates, a plain shell check makes sure the needed programs exist.
  - On a host without Python, `./roux setup` says so and prints the install command, then exits without doing anything else.

- They check versions, build and run test programs, unpack test archives with `tar`, and try the build folders.
- `./roux health` also runs the tools Roux has already built, and names any to rebuild after a host upgrade breaks them.
- They report whether ccache is in use, turned off or missing.
- They print an install command for whatever is missing on the hosts above, or list the missing programs on any other host.
- `config/host.list` holds the program list and package names. The shell check, `./roux setup` and `./roux health` all read it, and `lib/host.sh` writes every install command.
- Before a build, Roux makes a faster check that the needed programs exist and the folders are usable.
- Only a missing or broken needed program, or an unusable folder, stops a build. Roux works offline and never installs packages or runs `sudo`.

## Usage

Run `./roux` on its own for the menu:

- Arrow keys move, Enter chooses, Esc goes back, and `?` lists every key on the current screen.
- Highlight an option with the arrow keys or mouse to see its description and available CLI command.
- In a saved log, `n` and `p` jump to the next and previous error.
- Press `/` or click **Filter** in a long list.
  - Words can match the name and description in any order.
  - Use the Enter key to keep the filter, or Esc to clear it.
- In a device or cookbook checklist, `v` shows just the ticked items.
  - The count includes selections hidden by a filter.
  - In the device list, `p` toggles the highlighted platform.
- The main menu starts with Build device images and recipe updates
  - Everything else is grouped under Packages, System, Information and Settings.
- When the last upstream check found newer releases, a line above the keys says so.
  - F2 or a click on it opens Package updates, and Esc returns to where you were.
- Before images build, Roux shows how many packages each platform needs and about how long they will take.
- When another Roux is building, every screen names what it is building.
- Settings > Builder settings edits `config/local.conf`.
- `ROUX_TUI=plain ./roux` uses numbered prompts instead.

Or run commands directly:

```sh
./roux toolchain               # cross toolchain for aarch64
./roux build pipewire          # a package and everything it needs
./roux -p h700 plan @base      # what a build would rebuild, and why
./roux rootfs audio            # sets/audio.list as a runtime tree
./roux overlay audio           # the same as a tarball
./roux -a x86_64 toolchain     # another architecture
./roux -p h700 overlay audio   # one platform, with its own patches and options
./roux check-cores             # check the libretro core recipes
./roux check-deps              # check every built package declares the packages it links
./roux list                    # every recipe, with any update the last check found
./roux updates                 # check upstream for newer releases and commits
./roux updates --failed        # retry only the upstream checks that failed
./roux bump portmaster         # move a recipe to the newer version found
```

- `ROUX_CCACHE_SIZE` caps the compiler cache in `output/ccache` (30G by default).
- `ROUX_IMAGE_PARALLEL` sets how many device images build at once (three by default).
- `ccache` is used when installed (`ROUX_CCACHE`).
- Set any of these in `config/local.conf`.
- Output goes to `output/<arch>/`, platform builds to `output/<arch>/platform/<platform>/`, host tools to `output/host/`.

### Memory considerations

It's always good to ensure you have sufficient memory on your host workstation, 16 GiB should be enough
for most but more memory will have the benefit of parallel building where possible.
- `ROUX_PARALLEL` sets how many packages build at once (four by default).
  - Roux divides the compile budget among active packages.
  - The `ROUX_JOBS` variable sets the CPU ceiling (_one per core by default_).
  - It then reserves 1 GiB of available RAM and budgets 1.5 GiB per compile job
    - This also takes any Linux cgroup v2 limits into account.
  - It allows a single job on smaller systems and stops when less than 1 GiB is available.
    - Large individual link steps can still need more memory.

## From scratch

```sh
./roux setup && ./roux toolchain
./roux boot build rg-vita-pro
./roux image --kernel roux RG-VITA-PRO
```

- [SCRATCH.md](SCRATCH.md) walks through it, kernel and userland included.

## Boot and kernels

```sh
./roux boot list                       # devices with kernel and boot sources in boot/
./roux boot build rg-vita-pro          # kernel, device tree and bootloader into workspace/boot/
./roux boot build all
```

- Allwinner: device tree, boot package and boot image around the vendor kernel.
- Rockchip: the kernel built from source (`recipes/kernel/`), its modules, and the vendor bootloader.

## Upkeep

```sh
./roux health                          # host, toolchains, repositories, cores, kits and boot sources
./roux devices                         # every device listed - ./roux device RG35XX-H for one
./roux disk                            # where the space goes
./roux tidy builds                     # list finished build trees - add --yes to remove them
./roux history failed                  # packages failing now (also: recent, slow)
```

## Base images

```sh
./roux base list                       # devices and their parts
./roux base unpack RG35XX-H            # parts into workspace/base-edit/rg35xx-h/
./roux base pack RG35XX-H              # pack back only what changed
./roux base rip NEW-DEVICE /dev/sdX    # start a new device from its stock card or image
./roux base new NEW-DEVICE disk.img    # the same without the stock rootfs report
./roux base bootfs TUI-SMPRO-S 1 32 partitions   # a 32 MiB BOOT FAT in place of the stock one
./roux base name RK-G350-V 2 rootfs              # rename a GPT partition
```

- Each device has `images/base/<device>/` with `layout.json`, `loader.img.xz` and one `.img.xz` per partition, so BOOT can change on its own.
- `rip` keeps the stock modules, firmware, vendor libraries, boot files and a report in `workspace/rip/<device>/`.
- MBR cards become GPT where the start of the card allows it.
- `bootfs` keeps the FAT's files and volume serial (some initramfs find it by serial), drops the paths named after the size and moves the partitions after it down. The GPT names stay, since bootloaders look partitions up by them.
- MustardOS's own partitions are named `rootfs` and `roms` on every GPT device. Names the bootloader looks up (`boot`, `env`, `boot-resource`, `uboot`, `resource`) are left as the vendor set them, and a `root=PARTLABEL=` in a device's boot files must match.
- `images/user/userdata.img.xz` is the shared userdata image (`base unpack userdata`, `base pack userdata`).

## 32-bit libraries

- PortMaster and other 32-bit ARM programs need a 32-bit userland.
- Roux builds one with its armhf toolchain and packs it as a squashfs per platform
- The device, where needed, mounts this read only at `/usr/lib32` during boot.

```sh
./roux -a armhf toolchain          # the 32-bit ARM toolchain, beside the aarch64 one
./roux -a armhf -p h700 lib32      # sets/lib32.list for h700, into output/armhf/platform/h700/lib32.sqfs
```

- `config/release/lib32.list` names the platforms that get the pack.
  - The images carry it unless the cookbook turns it off with `lib32 = no` under `[image]`.
- The pack holds the sets libraries and the platforms 32-bit SDL2 video driver.
  - It also brings along any vendor 32-bit GPU libraries and whatever else is required.
- `/lib/ld-linux-armhf.so.3` in the image points into the pack.

## Testing frontend changes

- Roux builds the frontend from `../frontend`.
- You can try a change on a device without (re)building an image:

```sh
./roux -p h700 frontend                        # build only, into ../frontend/bin
./roux -p h700 frontend push root@192.168.0.10 # build, copy onto the device and restart the frontend
./roux -p h700 frontend push --reboot          # the same, rebooting so the daemons restart too
./roux -p a523 frontend push adb               # the same over ADB (adb:SERIAL picks one device)
```

- Pick the device's platform with `-p` or use `./roux devices` to list them.
- Set `ROUX_PUSH_HOST=root@192.168.0.10` (or `adb`) in `config/local.conf` to leave the address out.
- The push lays the build over `/opt/muos/frontend`, keeps the same UID and GID where set.
- The _first_ push backs up the frontend to primary storage just in case something stuffs up.
- Use `--reboot` to restart the frontend and other running daemons.
- The `./roux frontend database` command writes `compile_commands.json` for an editor
- And `./roux frontend format --check` checks formatting where needed.

## Optional packages

Put a recipe in `recipes/custom/`. It replaces the built-in recipe of the same name, or adds a new one.

```sh
./roux -p h700 package my-tool                   # output/aarch64/platform/h700/packages/my-tool-h700.tar.gz
tar -xzf my-tool-h700.tar.gz -C /                # on the device, as root
```

- The archive will also carry whatever else the runtime dependencies need for what was built.

## Cookbooks

A cookbook picks which emulators, applications, cores an image carries.

```sh
./roux cookbook make gb-only libretro-gambatte   # cookbooks/gb-only.list
./roux cookbook make no-cores --except 'libretro-*'
./roux image --cookbook gb-only RG35XX-H
```

- What the picked packages need is added, such as zulu for libretro-freej2me.
- A cookbook is one file, `cookbooks/<name>.list`. Packages come first:
  - `-name` lines leave a package out of what a `@set` brings in.
  - An optional `[image]` section sets `lib32 = no` to leave out the 32-bit library pack.
  - `libpack = no` leaves out the compressed library preload pack, which the device copies a second time at boot.
  - It can also set `rootfs_size = MiB`, or `rootfs_size_h700 = MiB` for one platform, instead of `config/settings.conf`.
  - `rootfs_min_free = MiB` (or `rootfs_min_free_h700`) sets the free space the build insists on, instead of `ROOTFS_MIN_FREE`.
  - The `[capability]` section switches features off (`network = no`), hiding their menu options too:
    - `network`, `bluetooth`, `hdmi`, `portmaster`, `theme`, `application`, `external`, `retroarch`, `pipewire` and `device`.
    - `catalogue` hides Catalogue Sets, and `wallpaper` hides and turns off video wallpapers and background scaling.
    - `background_play` stops Wasabi playing on after it closes and hides the Track Change Notice, and `stage_overlay`
      turns the stage overlay off.
    - `extra_cores = no` shows every core and hides the Additional Cores option, and `hook = no` turns user hook scripts off.
  - `[prune]` lists paths to take out of the image.
  - `[link]` points a link in the image somewhere else, as `PATH = TARGET` with a target relative to the link.
  - And `[init]` lists paths inside `init/` to leave out of the initial user data, such as unused BIOS folders.
- A folder beside the cookbook with the same name, such as `cookbooks/low-fat-mustard/`, holds files for the image.
  - Its paths mirror the image root, and its files are copied in after `[prune]` and `[link]`, replacing what is there.
  - `./roux cookbook remove NAME` removes the folder with the cookbook.
- `cookbooks/low-fat-mustard.list` is a complete example
  - Pickles as the only emulator, the plain No Frills theme in place of the standard one (from `cookbooks/low-fat-mustard/`).
  - Three applications (muSudoku, 2048 Plus and vTree Gold), plus the built-in Archive Manager, Terminal and Task Toolkit.
  - No networking, Bluetooth, HDMI, PortMaster, 32-bit libraries.
  - Plain ALSA instead of PipeWire, with `pipewire = no` under `[capability]`.
  - No hidden Device Capabilities screen in Device Details, with `device = no`.
  - A 1024 MiB rootfs that keeps at least 256 MiB free, with `rootfs_size = 1024` and `rootfs_min_free = 256` under `[image]`.
  - No themes or third party applications support, catalogue sets, video wallpapers, Wasabi background play, stage
    overlay, additional core filtering or user hook scripts.
  - Build it with `./roux image --cookbook low-fat-mustard RG35XX-H`.
  - Images are named after their cookbook, such as `Low-Fat-Mustard_RG35XX-H_<version>_<codename>.img`.
  - `verify` and `shrink` take the same `--cookbook` to find them.
- `./roux cookbook list` and `show NAME` say what each holds. `mustardos` is the everything bagel.
- The Cookbook entry ticks packages from a list, and image builds ask which cookbook to use.
- The core catalogue lists only the installed cores and emulators.

## Libretro cores

- One folder per core in `recipes/libretro/<core>/`.
- Its manifest in `files/libretro/<core>/` and patches in `patches/libretro/<core>/`.
- See `recipes/libretro/README.md` to add one.

## Staying up to date

- Roux checks for a newer version of itself every time you start it, as long as there is a network connection.
- When there is one, it pulls it down, says what changed and starts again on the new version.
- It leaves things alone when your checkout has its own commits, or local changes that clash with the update.
  - It also skips the check while another Roux is running from the same checkout.
- Set `ROUX_SELF_UPDATE=no` in `config/local.conf` (or Settings > Builder settings) to turn it off.

## Moving the builder

```sh
./roux relocate                  # after moving the checkout
./roux relocate /old/path/roux   # from an older checkout
```

- Host and toolchain trees move aside to `before-relocate-*` and rebuild when needed.

## Layout

- `roux` is the only entry point.
- `lib/` holds the build logic of almost everything.  The glue of the entire operation.
- `recipes/<group>/` holds one `.roux` recipe per package: settings, then `[options]`, `[configure]`, `[build]` and `[install]`.
- `patches/<package>/` holds patches, with `<arch>/` and `<platform>/` folders for one architecture or platform.
- `files/<package>/` holds a recipe's support files, such as `files/busybox/busybox.config`.
- `sets/<name>.list` lists the packages in a rootfs or overlay.
- `cookbooks/<name>.list` are sets made by `./roux cookbook`.
- `config/` holds shared, architecture, platform and release settings, with `config/local.conf` overriding any of them.
- `release/` is the release builder. Good for what ails you!
- `tools/` holds the base image, rip, catalogue and inventory tools.

## Sources

- Every recipe pins a version and uses SHA256 for verification.
  - Use `{version}` in the source URL and cache filename.
  - For a release such as `1.92.0`, `{version_underscore}` expands to `1_92_0` and `{version_compact}` expands to `1920`.
- Roux looks in `sources/`, then the mirror in `ROUX_MIRROR`, then upstream (`ROUX_UPSTREAM`, on by default).
- SHA256 covers the downloaded archive, including its top level directory and compression.
  - For commit pins, use the exact expanded recipe URL.
  - An archive fetched by branch or tag can have different bytes for the same commit.
- If a cached archive fails verification, Roux tries the configured download locations and replaces the cache file only after the replacement passes.
- `./roux mirror` lists files to publish on a mirror, `./roux fetch-all` fills `sources/` for an offline build.

## Licence

- Roux is licensed under the GNU General Public License v3.0, in `LICENSE`.
- The packages Roux builds keep their own licences, and the patches in `patches/` keep their authors' licences.
- `files/vendor/`, `boot/` and `images/base/` hold vendor parts taken from each device's stock firmware, such as GPU drivers, bootloaders and kernels. They belong to their makers.


### Recipe and build workflows

In **Packages → Recipes**, choose **Category** to browse one recipe directory, or **Create recipe** to add an archive-based CMake, Meson, Autotools or Make package. Enter its version, source URL, SHA256 and dependencies. Roux validates the recipe and adds it to the browser. Recipe-specific options and install steps can be edited in the resulting `.roux` file.

During a menu build, **Tab** selects an active package, **Enter** follows its compiler log, and **Esc** returns to the overview. After a failed package build, choose **Packages → Retry last failed package build** or run `./roux retry`. Retry repeats the recorded `build` or `rebuild` command, including architecture, platform and targets. Parallel builds report the longest completed dependency chain using observed worker durations. Slot contention and unrelated workers can also affect elapsed time.

- `./roux -p h700 owns /usr/lib/libz.so.1` searches the target package installation trees available locally.
- `./roux why zlib toolchain` shows a shortest build-dependency path. Use a set or cookbook such as `@low-fat-mustard` as the first argument to check its included packages.
- `./roux compare OLD.manifest.json NEW.manifest.json` compares package versions and staged rootfs file additions, removals, size changes and symlink targets. Each completed device image writes a timestamped manifest beside the image. File deltas use logical bytes before filesystem compression and exclude boot and userdata partitions.


### Build and log resource limits

Set these in `config/local.conf` or the environment. The defaults are in `config/roux.conf`.

| Setting | Controls |
| --- | --- |
| `ROUX_MEMORY_RESERVE_MIB` | RAM reserved when sizing compile jobs. Roux checks host availability and enclosing cgroup v2 high and maximum limits. |
| `ROUX_MEMORY_PER_JOB_MIB` | Estimated RAM per compiler job. Increase this for recipes with large compiler or linker processes. |
| `ROUX_LOG_READ_KIB` | Read size for live output and maximum piece size for unusually long log lines. |
| `ROUX_LOG_HISTORY_MIB`, `ROUX_LOG_HISTORY_LINES` | Live scrollback text and row budgets. The saved log remains available after the build. |
| `ROUX_MANIFEST_KEEP` | Number of generated comparison manifests retained per image filename. Copy a manifest under a different name to archive it. |

The saved-log viewer and image comparison use temporary SQLite storage. Roux defaults `SQLITE_TMPDIR` to its workspace; set it to another disk-backed directory if needed. Keep temporary disk space available for the log or manifest being inspected. RAM estimates guide scheduling; individual programs can exceed their estimates.

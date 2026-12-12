# A complete image from scratch

Everything here builds from source, apart from the vendor bits (GPU drivers,
bootloaders and the Allwinner kernels). The RG VITA Pro gets the whole lot:
toolchain, kernel, modules, userland, frontend, emulators and cores.

- The kernel is optional, `./roux image DEVICE` keeps the stock one.
- `--kernel roux` only recompiles it when its recipe, config or patches change.

## What you need

- A Linux host with about 120 GiB free, more if you want to keep a few
  images around.
- `gcc`, `g++`, `make`, `python3`, `perl`, `awk`, `patch`, `curl`, `git`, `tar`,
  `gzip`, `xz`, `bzip2` and `cmake`.
- No root access, nothing gets mounted.

## RG VITA Pro: kernel and userland

```sh
git clone https://github.com/MustardOS/roux.git
cd roux
# check the host, build Roux's tools, clone frontend, internal, language
./roux setup
# aarch64 cross toolchain: binutils, GCC 14, glibc
./roux toolchain
# Linux 6.1 from source, its modules and the bootloader pieces
./roux boot build rg-vita-pro
# userland, frontend, emulators, cores and that kernel
./roux image --kernel roux RG-VITA-PRO
./roux verify RG-VITA-PRO                    # check every checksum in the image
```

- The image lands
  in `workspace/device/MustardOS_RG-VITA-PRO_<version>_<codename>.img`.
- `./roux boot build` puts the kernel parts in `workspace/boot/rg-vita-pro/`:
  - `boot/Image`, the device tree, `bootloader/` and `lib/modules/6.1.141/`.
- `--kernel roux` swaps in that `Image` and its modules.
  - Device trees, U-Boot's panel tree and `extlinux.conf` stay as
    `internal/device/rg-vita-pro/package` has them.

Write it to a card, here `/dev/sdX`. _Check with `lsblk` first, this wipes
the card!_

```sh
sudo dd if=workspace/device/MustardOS_RG-VITA-PRO_*.img \
  of=/dev/sdX bs=4M conv=fsync status=progress
```

## Other devices

```sh
# Pixel2: Linux 5.10 and rocknix-joypad from source
./roux image --kernel roux RK-PIXEL-2
# H700: vendor kernel, everything else from source
./roux image RG35XX-H
# its device tree, boot package and boot image, to poke at
./roux boot build rg35xx-h
# image, verify and shrink, ready to publish
./roux release RG-VITA-PRO
```

- Allwinner (H700, A133) kernels are vendor binaries, so `--kernel roux` leaves
  them alone.
- `./roux devices` lists every device, and `./roux boot list` shows which have
  kernel sources.
- Set `ROUX_IMAGE_KERNEL=roux` in `config/local.conf` to make `--kernel roux`
  the default.

## Where the time goes

- The toolchain and the first full userland take the longest, later runs only
  rebuild what changed.
- `./roux history slow` shows the slowest packages once something has
  been built.
- `./roux health` checks the setup at any point, and `./roux disk` shows where
  the space went.
- Roux builds a lot of small files, so `output/` on an SSD makes a big
  difference over a spinning disk.
  - Point `ROUX_OUT_ROOT` at it in `config/local.conf`.

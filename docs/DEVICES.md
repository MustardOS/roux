# Devices

How to add a device, and the parts that every image starts from.

## Adding a device

```sh
# read its stock card into a base kit
./roux base rip MY-HANDHELD /dev/sdX

# name its platform, and see what is left to do
./roux device add MY-HANDHELD a133

# build it, then write it to a card
./roux image MY-HANDHELD
./roux flash MY-HANDHELD /dev/sdX
```

- Run `./roux devices` to find a device with the same chip, and use
  its platform.
- `device add` copies the hardware settings of a device with the same chip
  into `device/<device>/settings.json`, ready for you to correct.
- `./roux device settings DEVICE` prints every setting it ends up with.
- Emulator button maps go in `internal/device/<device>/control`.
- `device/README.md` explains the files.
- A new chip also needs `device/platform/<platform>/platform.conf` and its
  vendor GPU files in `packages/files/vendor/<platform>`.

## Base images

```sh
# devices and their parts
./roux base list

# unpack the parts into workspace/base-edit/rg35xx-h/, then pack the changes
./roux base unpack RG35XX-H
./roux base pack RG35XX-H

# a new device from its stock card or image
./roux base rip NEW-DEVICE /dev/sdX

# the same without the stock rootfs report
./roux base new NEW-DEVICE disk.img

# a 32 MiB BOOT FAT in place of the stock one
./roux base bootfs TUI-SMPRO-S 1 32 partitions

# rename a GPT partition
./roux base name RK-G350-V 2 rootfs
```

- `device/<device>/base/` holds `layout.json`, `loader.img.xz` and one
  `.img.xz` per partition.
- `rip` keeps the stock modules, firmware, vendor libraries, boot files and a
  report in `workspace/rip/<device>/`.
- MBR cards become GPT where the start of the card allows it, and stay MBR when
  the boot files name an MBR partition UUID.
- `bootfs` keeps the FAT's files and volume serial, drops the paths named after
  the size and moves the later partitions down.
- MustardOS names its partitions `rootfs` and `roms`, and leaves the names the
  bootloader looks up as the vendor set them.
- `device/common/userdata.img.xz` holds the userdata shared by every device,
  edited with `base unpack userdata` and `base pack userdata`.

## Trying a rootfs on a new device

```sh
./roux base probe stock.img
./roux base trial stock.img path/to/roux-rootfs trial.img
```

- System > Base images > Create a first-boot image with your rootfs does the
  same in the menu.
- Give the rootfs as a folder or an ext4 image built for the device's CPU, and
  add a partition number or name at the end to pick another partition.
- Works only on stock cards that boot straight from an ext4 partition, and
  other cards need `base rip`.
- Everything else on the card stays stock, userdata included.
- Rootfs has to fit the stock partition, with modules and firmware that suit
  the stock kernel.

## Boot and kernels

```sh
# devices with kernel and boot sources in boot/
./roux boot list

# kernel, device tree and bootloader into workspace/boot/
./roux boot build rg-vita-pro
./roux boot build all

# an image with the Roux kernel in place of the stock one
./roux image -k roux RG-VITA-PRO
```

- Allwinner devices get the device tree, boot package and boot image around
  the vendor kernel.
- Rockchip devices get the kernel from `packages/recipes/kernel/`, its modules
  and the vendor bootloader.
- Ingenic devices get the kernel with the device tree attached, and its
  `rootcheck` repairs the root partition before startup.
- [SCRATCH.md](SCRATCH.md) walks through a build from nothing, kernel and
  userland included.

## 32-bit libraries

```sh
# the 32-bit ARM toolchain, beside the aarch64 one
./roux -a armhf toolchain

# packages/sets/lib32.list for h700, into
# workspace/output/armhf/platform/h700/lib32.sqfs
./roux -a armhf -p h700 lib32
```

- PortMaster and other 32-bit ARM programs need these libraries, which the
  device mounts read only at `/usr/lib32`.
- `PLATFORM_LIB32` in `device/platform/` picks the platforms that get the pack.
- Packs hold the libraries in the set, the 32-bit SDL2 video driver and any
  vendor 32-bit GPU libraries.

# Boot sources

Each device's kernel and bootloader parts live here, one folder per device.

```sh
./roux boot list                 # devices and what each one builds
./roux boot build rg35xx-h       # into workspace/boot/rg35xx-h
./roux boot build all
# the base kit's boot partition, to compare against
./roux boot unpack rg35xx-h
```

## Allwinner (H700, A133)

- `device.dts` is the device tree, compiled to `dtb.bin`.
- `boot_package.cfg` says what `dragonsecboot` packs into `boot_package.fex`
  (U-Boot, monitor, SCP or dtbo, dtb).
- `bootimg.json` is the Android boot image header, kernel command line included.
- `kernel.xz` and `ramdisk.gz` are the vendor kernel and ramdisk.
- `boot0.img.xz`, `env.img.xz`, `u-boot.bin.xz`, `monitor.bin.xz`, `scp.bin.xz`
  and `dtbo.bin.xz` are vendor pieces.
- Out comes `boot0.img`, `boot_package.fex`, `env.img`, `boot.img`, `dtb.bin`
  and `SHA256SUMS`.

## Rockchip (RK3326, RK3576)

- `boot.json` names the kernel recipe (`recipes/kernel/`) and the device tree.
- Kernel configs and extra device trees sit in `files/linux-rk3326`
  and `files/linux-rk3576`.
- `idbloader.img.xz`, `uboot.img.xz` or `u-boot.img.xz` and `resource.img.xz`
  are the vendor bootloaders.
- `boot.ini` or `extlinux.conf`, logos, and vendor modules in `modules/`.
- Out comes `boot/` (Image, device tree, boot files), `bootloader/`
  and `lib/modules/<version>/`.

## Devices still to come

- `mgx-zero40`, `pwk-v20`, `pwk-v90s` and `xu20-v32` have boot sources but no
  base kit or `internal/device` folder yet.

# Testing on a device or this computer

## Trying one package on a device

```sh
# build a package and copy it onto a running device
./roux push libretro-gambatte --to root@192.168.0.10

# put back every file those pushes replaced
./roux push --undo --to root@192.168.0.10
```

- Roux asks the device what it is, and builds for its platform.
- `--to adb` uses a USB cable, and `--to adb:SERIAL` picks one device.
- Set `ROUX_PUSH_HOST` to leave `--to` out.
- The first original of each file is kept on the device, so `--undo` works
  after any number of pushes.
- A core the device has never had needs a new image, or `./roux update`,
  before it shows in the core list.

## Testing frontend changes

```sh
# build only, into ../frontend/bin
./roux -p h700 frontend

# build, copy onto the device and restart the frontend
./roux -p h700 frontend push root@192.168.0.10

# the same, rebooting so the daemons restart too
./roux -p h700 frontend push -r

# the same over ADB, where adb:SERIAL picks one device
./roux -p a523 frontend push adb

# compile_commands.json for an editor, and a formatting check
./roux frontend database
./roux frontend format --check
```

- Builds the frontend from `../frontend`.
- `./roux devices` lists each device's platform for `-p`.
- Set `ROUX_PUSH_HOST=root@192.168.0.10`, or `adb`, in `config/local.conf` to
  leave the address out.
- First push backs up the device's frontend to primary storage in case
  something stuffs up.

## Emulation

```sh
# x86_64 kernel, rootfs and QEMU disks into workspace/emulation/mustardos
./roux emulate build

# start it in a QEMU window, or pick another cookbook
./roux emulate run
./roux emulate run low-fat-mustard

# a blank ROMS disk, as on a freshly flashed card
./roux emulate reset
```

- Runs MustardOS as the `qemu-x86_64` device on this PC, for testing
  without a handheld.
- QEMU comes with Roux's VM, so there is nothing to install.
- Uses KVM when `/dev/kvm` is usable, and slower CPU emulation otherwise.
- Rebuilding keeps the ROMS disk, and `reset` replaces it.
- SSH, the web dashboard and SFTP listen on 127.0.0.1, at ports 2222,
  8080 and 2022.
- The `ROUX_QEMU_*` settings in `config/local.conf`, or Emulation settings in
  the menu, change the ports, processors, memory and disk size.
- The guest console goes to `workspace/emulation/COOKBOOK/console.log`.

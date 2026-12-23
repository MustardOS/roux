<p align="center">
  <img src="docs/logo.png" alt="Roux" width="640">
</p>

Roux builds MustardOS from source: every package, and a complete image for
each supported device.

<p align="center">
  <img src="docs/menu.png" alt="The main menu of Roux" width="800">
</p>

## Before you start

You need:

- a 64-bit Linux computer with 80 GB of free disk space
- a card for your device, of 8 GB or more

Install the few programs Roux starts with:

```sh
# Debian, Ubuntu and Linux Mint
sudo apt install python3 git acl

# Fedora
sudo dnf install python3 git acl

# Arch Linux and Manjaro
sudo pacman -S --needed python git acl

# openSUSE
sudo zypper install python3 git acl
```

Everything else builds inside Roux's VM, a small Debian system it downloads
into its own workspace. It is the same for everyone, and changes nothing on
your computer.

Then download Roux:

```sh
git clone https://github.com/MustardOS/roux
cd roux
```

Keep it on a Linux file system such as ext4, Btrfs or XFS, in a folder without
spaces in its name. Never run it as root.

## Build an image

1. Run `./roux setup` to check this computer, set up the VM and fetch the other
   MustardOS repositories. On Ubuntu it first shows two commands that allow
   this, to run once.
2. Run `./roux devices` to find your device's name.
3. Run `./roux image RG35XX-H`, with your device's name, to build its image.
4. Put a card in, and find its name with `lsblk`.
5. Run `./roux flash RG35XX-H /dev/sdX`, with your card's name. This replaces
   everything on the card, and asks before it writes.

Or run `./roux` on its own, which does the same steps from a menu.

The first build compiles everything and takes hours. Later ones reuse it.
Images go in `workspace/device`.

## If a build fails

```sh
# what went wrong, and what to try
./roux explain

# carry on from where it stopped
./roux retry
```

## Guides

| To do this                       | Read                           |
| -------------------------------- | ------------------------------ |
| Fix setup, or look inside the VM | [SETUP](docs/SETUP.md)         |
| Build, flash and compare images  | [IMAGES](docs/IMAGES.md)       |
| Find your way around the menu    | [MENU](docs/MENU.md)           |
| Make builds faster, or move them | [SETTINGS](docs/SETTINGS.md)   |
| Choose what goes in an image     | [COOKBOOKS](docs/COOKBOOKS.md) |
| Add or update a package or core  | [PACKAGES](docs/PACKAGES.md)   |
| Add a device                     | [DEVICES](docs/DEVICES.md)     |
| Test on a device, or in QEMU     | [TESTING](docs/TESTING.md)     |
| Use the command line             | [COMMANDS](docs/COMMANDS.md)   |
| See how Roux fits together       | [OVERVIEW](docs/OVERVIEW.md)   |
| Work on kernels and boot files   | [BOOT](docs/BOOT.md)           |
| Follow a build from nothing      | [SCRATCH](docs/SCRATCH.md)     |
| Change Roux itself               | [lib/README](lib/README.md)    |

## Licence

- Licensed under the GNU General Public License v3.0, in `LICENSE`.
- Packages Roux builds keep their own licences, and patches in
  `packages/patches/` keep their authors' licences.
- `packages/files/vendor/`, `device/<device>/boot/` and `device/<device>/base/`
  hold vendor parts from each device's stock firmware, such as GPU drivers,
  bootloaders and kernels, which belong to their makers.

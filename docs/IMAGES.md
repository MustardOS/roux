# Building and flashing images

## Building

```sh
# one device, checked and compressed for sharing
./roux release RG35XX-H

# only the image, for several devices at once
./roux image RG35XX-H TUI-BRICK

# every supported device
./roux release all
```

- `image` builds. `release` builds, checks and compresses.
- Images go in `workspace/device`, with compressed copies in
  `workspace/compress`.
- A device that fails does not stop the others.
- Cookbooks choose what goes in an image, see [COOKBOOKS.md](COOKBOOKS.md).

## Flashing a card

```sh
# a device's image from workspace/device
./roux flash RG35XX-H /dev/sdX

# the image of one cookbook, with the short option
./roux flash -c low-fat-mustard rg300x /dev/sdX

# any .img or .img.xz file
./roux flash workspace/compress/IMAGE.img.xz /dev/sdX
```

- Shows the image, the card's model, size and partitions, then asks you to
  type the card's name before writing.
- `-y` or `--yes` skips that question, but that's on you.
- Offers only whole removable, USB or SD disks big enough for the image.
- Refuses read only cards and any disk with a partition mounted outside
  `/run/media` or `/media`, and tries hard never to offer the host's disks.
- Reads the card back after writing and checks it against the image, unless
  you add `-n` or `--no-verify`.
- Grants write access to a locked card with `sudo`, then removes it again.
- Set `ROUX_SUDO=pkexec` or `ROUX_SUDO=doas` in `config/local.conf` to use
  one of those instead.
- Flash an image to a card, in the menu, picks the device, image and card.

## What changed between images

```sh
# a device's last two images, as release notes
./roux changes RG35XX-H

# two manifests, saved to a file
./roux changes OLD.manifest.json NEW.manifest.json --out notes.md
```

- Lists cores and packages added, updated and removed, with a link to
  each core's changes, and how much the size moved.
- Every image leaves a manifest in `workspace/manifest`. Older ones go
  after `ROUX_MANIFEST_DAYS`, or past `ROUX_MANIFEST_KEEP` per image.
- `./roux compare OLD NEW` lists every file that differs.

## When something fails

```sh
# what went wrong last, and what to try
./roux explain

# one package, or any saved log
./roux explain libretro-gambatte

# run the last failed build again
./roux retry
```

- Finished packages are kept, so trying again carries on from there.
- The menu shows the same advice when a build fails, and can save a report
  to attach when you ask for help.
- `./roux health` checks the host, toolchain, repositories and devices.

## Building while you are away

```sh
# add a build to the queue, as many as you like
./roux queue add release all

# start them once nobody is using this computer
./roux queue run
```

- `queue run` waits until the keyboard and mouse have been left alone
  for `ROUX_IDLE_MINUTES`, which is 10.
- Coming back pauses the build, and leaving again carries on with it.
- `--now` starts at once. `./roux queue` lists what is waiting,
  and `./roux queue remove 2` takes one off.
- Ctrl+C stops, and keeps whatever had not finished in the queue.
- A build that fails stays queued, and the next one starts.
- In the menu, choose **Add to the queue** before images build, then start them
  from **System > Build queue**.

## Upkeep

```sh
# host, toolchains, repositories, cores, kits and boot sources
./roux health

# one device in detail
./roux device RG35XX-H

# where the space goes
./roux disk

# list finished build trees, then remove them
./roux tidy builds
./roux tidy builds --yes

# packages failing now (also recent and slow)
./roux history failed
```

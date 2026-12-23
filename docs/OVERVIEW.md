# How Roux works

## From recipe to image

1. A recipe in `packages/recipes/` says how to build one package.
2. A list in `packages/sets/` or `packages/cookbooks/` picks the packages for
   an image.
3. A platform in `device/platform/` covers every device with the same chip.
4. A device in `device/` names its platform and anything it does differently.
5. `./roux image DEVICE` builds the packages and puts them on the device's base
   kit from `device/<device>/base/`.

| To change                      | Edit                                       |
| ------------------------------ | ------------------------------------------ |
| How a package builds           | `packages/recipes/<group>/<package>.roux`  |
| A package's code               | `packages/patches/<package>/`              |
| What goes in an image          | `packages/cookbooks/<name>.list`           |
| One device's hardware          | `device/<device>/settings.json`            |
| Default hardware settings      | `device/common/settings.json`              |
| How one device's image is made | `device/<device>/device.conf`              |
| Its kernel, boot and modules   | `device/<device>/files/`                   |
| Every device with one chip     | `device/platform/<platform>/platform.conf` |
| Your own machine's build       | `config/local.conf`                        |

## Folders

| Folder       | What it holds                                      |
| ------------ | -------------------------------------------------- |
| `device/`    | One folder per device, with everything about it    |
| `packages/`  | Recipes, patches, and the lists that pick packages |
| `config/`    | Settings, the release name and processor types     |
| `lib/`       | The code behind `./roux`, see `lib/README.md`      |
| `docs/`      | Longer guides and pictures                         |
| `workspace/` | Everything Roux downloads, builds and writes       |

In `packages/`:

- `recipes/<group>/` holds one `.roux` recipe per package, with settings and
  then `[options]`, `[configure]`, `[build]` and `[install]` sections.
- `patches/<package>/` holds patches, with `<arch>/` and `<platform>/` folders
  for one architecture or platform.
- `files/<package>/` holds a recipe's support files.
- `sets/<name>.list` lists the packages in a rootfs or overlay.
- `cookbooks/<name>.list` lists what goes in an image.

`config/backgrounds.list` names the backgrounds shrunk to each device's
screen, and the zoom each needs, so they load fast.

## What Roux does by itself

- Builds inside its own VM, so every computer uses the same compilers. See
  [SETUP](SETUP.md).
- Builds its own cross toolchain, and keeps every source for offline builds.
- Uses each device's stock kernel, modules and boot files, or its own kernel
  on devices without a stock one, such as the RG300X.
- Rejects any package that installs systemd.

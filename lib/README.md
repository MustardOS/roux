# The code behind `./roux`

`roux` in the folder above reads the settings and runs a command. The work is
done by the files here, one folder for each job:

| Folder     | What it does                                          |
| ---------- | ----------------------------------------------------- |
| `core/`    | Settings, shared functions, reports and updating Roux |
| `vm/`      | The VM that builds run in, and its Debian packages    |
| `host/`    | Checks this computer, its programs and its disks      |
| `run/`     | One Roux at a time: watching, pausing and the queue   |
| `menu/`    | Menus, the live build view and icons                  |
| `build/`   | Recipes, sources, package builds, sets and cookbooks  |
| `device/`  | Device settings, pushing files and emulation          |
| `image/`   | Base kits, boot parts, images and flashing            |
| `release/` | Fills, stamps, verifies and compresses each image     |
| `extras/`  | Tab completion, facts, trophies and the cooking theme |
| `tools/`   | Extras to run by hand                                 |

## Finding your way

- Start from the command at the end of `roux`. It names the function to look
  for, such as `ROUX_FLASH` in `image/flash.sh`.
- `.sh` files are loaded by `roux` and hold functions starting with `ROUX_`, or
  `UI_` for the menus. Loading one runs nothing.
- `.py` files are programs those functions run, for work that is awkward
  in shell.
- `run/light.sh` holds the commands that only read, such as `./roux explain`.
  They skip most of the start-up, and work while another Roux is running.
- `ROUX_VM_NEEDED` in `vm/vm.sh` picks the commands that run inside the VM. The
  menu, flashing and anything reaching a device stay outside.
- `release/` scripts run on their own, one for each step of an image.

## Making a change

- Put new code in the folder for its job. A new `.sh` file also needs a line at
  the top of `roux`.
- `host/host.list` names the programs Roux needs from the computer, and
  `vm/packages.list` those a build needs.
- Write to `$TMPDIR`, never `/tmp`, and give every new setting a line
  in `config/settings.conf`.
- A new command needs its text in `USAGE_TEXT` in `roux`, and a line in the
  `case` below it. Help and tab completion read that text. If it builds, add
  it to `ROUX_VM_NEEDED` too.
- A new menu entry needs its explanation in `MENU_DETAILS` in `menu/tui.py`.
- A build error Roux should explain is one more rule in `build/explain.py`.
- Never name a `.py` file after one of Python's own modules, such as `queue`.
- Run `./roux check` afterwards. It checks the settings, devices, cores, scripts
  and links between guides in a few seconds.

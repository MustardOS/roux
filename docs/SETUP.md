# Setting up

What Roux needs from your computer, and how it stays up to date.

## Requirements

Runs on any 64-bit Intel or AMD Linux computer with Python 3.9 or newer, Git
and `awk`.

Install these as well for the commands that use them:

- `./roux flash` needs `setfacl` and `lsblk`.
- `./roux base rip` needs `setfacl` to read a card.
- `./roux push` and `./roux frontend push` need `ssh` or `adb`.

`./roux setup --check` names the package for anything missing.

## The VM

Roux builds inside its own VM, a small Debian system, so every computer uses
the same compilers and programs.

- It shares your computer's kernel instead of emulating one, so builds run at
  full speed. It needs no virtual machine software and no administrator access.
- Only the building happens there. What goes on a device still comes from
  Roux's recipes, at the versions they name.
- It lives in `workspace/vm` and takes about 900 MB. Delete the folder and
  nothing else is left behind.
- A build sees Roux, its workspace, the MustardOS repositories and any file you
  name in the command, and none of your other files. The system itself is
  read-only.
- Nothing is left running when a build ends. Each one has its own process
  list, shared memory and temporary folder, and all three go with it.
- It has its own short list of devices. A card is only visible when you name it
  in the command.
- QEMU runs there too. Only `./roux emulate run` is lent your screen and sound,
  and only while its window is open.
- `lib/vm/packages.list` names every package with its version and checksum.

```sh
# which Debian it runs, and where it is
./roux vm

# look around inside, with Roux's tools and toolchain
./roux vm shell

# set it up afresh
./roux vm reset
```

While a shell is open it counts as the one running Roux, so start builds
from inside it.

### Updating it

```sh
# is a newer Debian out?
./roux vm check

# the newest packages of the same Debian
./roux vm update

# another version, by number or name
./roux vm update 14

# go back to the one before
./roux vm undo
```

- An update checks Debian's signature, then sets the new system up and tests it
  before it replaces the old one. If anything fails, nothing changes.
- Add a date, such as `20261215`, to get the packages as they were that day.
- To add a program, put its Debian package under `[wanted]` in
  `lib/vm/packages.list`, then update.
- Everyone gets the version in `packages.list`, so build an image before
  sharing a change to it. Their next build sets it up by itself.
- The menu has the same choices, under System.

### When it cannot start

It needs a Linux feature called user namespaces.

- Ubuntu 23.10 and newer allow it only for programs named in a profile.
  `./roux setup` shows the two commands that add Roux. To take it out again, run
  `sudo apparmor_parser -R /etc/apparmor.d/roux`, then delete that file.
- Some containers and locked-down systems turn it off altogether, and Roux
  cannot build there.

## What Roux does to your computer

Roux installs nothing and changes no settings. Everything it makes is in its
own folder, in `workspace` unless you move it, and the MustardOS repositories
sit beside it. They are ordinary folders you can open and edit:

| Folder       | What is in it                          |
| ------------ | -------------------------------------- |
| `workspace/` | Images, releases, sources and builds   |
| `config/`    | Settings, with yours in `local.conf`   |
| `device/`    | Settings and boot files of each device |
| `packages/`  | Recipes, patches and cookbooks         |

Outside its folder, Roux only:

- Limits its own memory and priority while it runs, so your computer stays
  usable. The limit goes away when it ends.
- Shows a desktop notification when a menu task ends.
- Writes to a card when you run `./roux flash`. This and reading a card ask for
  your password to open that one card, and the permission is taken back after.
- Uses your `ssh` or `adb` to reach a device you name. Devices it meets are
  remembered in the workspace, not in your home folder.

Ubuntu is the one exception. It needs the two commands under
[When it cannot start](#when-it-cannot-start), which you run yourself.

## Good to know

- Keep the Roux folder and its workspace on a Linux file system such as ext4,
  Btrfs or XFS, in paths without spaces.
- Run Roux as yourself. It refuses `sudo`, which would leave files behind that
  later builds cannot change.
- `./roux setup --check` checks the host offline and changes nothing.
- When the host check fails, it writes the commands it ran and their output
  to `workspace/output/diagnostics/host-check.txt`. Attach that file to a
  bug report.
- `./roux health` checks this computer and the tools Roux has built.
- After an update to the VM, Roux checks its own tools and rebuilds any that no
  longer run.
- Other tools, such as Meson, Ninja and curl, build into
  `workspace/output/host`.
- Nothing gets installed on the host, and `sudo` never runs for you.
- `lib/host/host.list` holds the program list and package names.

## Staying up to date

- Checks for a newer Roux at most once an hour, set by
  `ROUX_SELF_UPDATE_MINUTES`, then updates, says what changed and starts again.
- Skips the update when your checkout has local commits or clashing changes,
  or another Roux is running.
- Set `ROUX_SELF_UPDATE=no` in `config/local.conf` to turn this off.
- Brings the repositories in `config/repos.list` up to date on the same
  schedule, but leaves any with uncommitted changes or local commits alone.
- Set `ROUX_REPO_UPDATE=no` to leave them alone.
- `./roux check-sources` checks that every source still downloads.
- Opening the menu runs a startup check, logged in `workspace/log/roux`, that
  lists missing host programs, offline source hosts, sources to download and
  package updates.
- Set `ROUX_STARTUP_CHECK=no` to go straight to the menu.

## Moving Roux

```sh
# after moving the checkout
./roux relocate

# from an older checkout
./roux relocate /old/path/roux
```

- Host and toolchain trees move to `before-relocate-*` and rebuild as needed.

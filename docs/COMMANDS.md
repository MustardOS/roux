# The command line

`./roux help all` lists every command, and `./roux COMMAND -h` shows one.

## Building

```sh
# cross toolchain for aarch64
./roux toolchain

# a package and everything it needs
./roux build pipewire

# what a build would rebuild and why
./roux -p h700 plan @base

# packages/sets/audio.list as a runtime tree, then as a tarball
./roux rootfs audio
./roux overlay audio

# another architecture, platform or device
./roux -a x86_64 toolchain
./roux -p h700 overlay audio
./roux -b tui-smpro-s overlay audio

# check the settings, devices, cores and Roux's own scripts
./roux check
# check that built packages declare the libraries they use
./roux check-deps

# add a libretro core to a system the frontend already has
./roux add-core https://github.com/OWNER/REPOSITORY 'Atari 2600'

# look inside the VM builds run in
./roux vm shell

# every recipe, any newer upstream version, and moving to it
./roux list
./roux updates
./roux updates --failed
./roux bump portmaster
```

- Commands build for `aarch64` unless given `-a`, `-p` or `-b`.
- Output goes to `workspace/output/<arch>/`, platform builds to
  `workspace/output/<arch>/platform/<platform>/` and host tools
  to `workspace/output/host/`.

## Short options

| Short | Long          | Commands                              |
| ----- | ------------- | ------------------------------------- |
| `-c`  | `--cookbook`  | image, release, verify, shrink, flash |
| `-k`  | `--kernel`    | image, release                        |
| `-y`  | `--yes`       | flash, tidy, stop                     |
| `-n`  | `--no-verify` | flash                                 |
| `-r`  | `--reboot`    | frontend push                         |
| `-u`  | `--upstream`  | check-sources                         |
| `-f`  | `--failed`    | updates                               |
| `-e`  | `--except`    | cookbook make                         |
| `-o`  | `--only`      | cookbook platform                     |

## Tab completion

```sh
# bash, in ~/.bashrc
eval "$(/path/to/roux/roux completion bash)"

# zsh, in ~/.zshrc after compinit
eval "$(/path/to/roux/roux completion zsh)"

# fish, in ~/.config/fish/config.fish
/path/to/roux/roux completion fish | source
```

Tab then completes commands, devices, packages, cookbooks and settings.

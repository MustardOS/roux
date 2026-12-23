# Architecture settings

One `<arch>.conf` per CPU architecture. Only a new architecture needs a file.

- `ROUX_` lines set the compiler, C library and kernel headers. Changing one
  rebuilds every package for that architecture.
- `LIBRETRO_` lines set how the cores build, and changing one rebuilds them.
- `ARCH_` lines rebuild nothing.

| Setting               | What it sets                                        |
| --------------------- | --------------------------------------------------- |
| `ARCH_FRONTEND_CPU`   | CPU flag the frontend builds with                   |
| `ARCH_DYNAMIC_LOADER` | Program loader every image must contain             |
| `ARCH_BESIDE`         | 64-bit architecture this one is built beside        |

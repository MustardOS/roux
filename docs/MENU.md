# The menu

Everything in the menu is also a command, shown at the bottom of the screen.

## Finding your way

- Run `./roux` to open the menu.
- Arrow keys move, Enter chooses, Esc goes back and `?` lists every key on the
  current screen.
- Press `/` or click Filter to search a long list, Enter to keep the filter and
  Esc to clear it.
- `v` shows only ticked items in a checklist, and `p` ticks a whole platform
  in the device list.
- `n` and `p` jump to the next and previous error in a saved log.
- Newer package releases show above the keys, and F2 opens Package updates.
- Before images build, Roux shows how many packages each platform needs and
  about how long they will take.
- Settings > Architecture and platform picks the build target, and the menu
  remembers it.
- Settings > All settings changes anything about how Roux builds.
- `ROUX_TUI=plain ./roux` uses numbered prompts instead.

The main menu shows icons in terminals that can draw Sixel pictures. Other
terminals need a small font that holds only the icons:

```sh
# writes workspace/icons/roux-icons.ttf
./roux icons
```

- Roux never installs it. Install it yourself, then open a new terminal window.
- Over SSH, install it on the computer you are sitting at, then set
  `ROUX_ICONS` to `font` where Roux runs.
- Set `ROUX_ICONS` to `no` to hide them.
- The icons come from the MustardOS theme, and are drawn by
  [Lineicons](https://lineicons.com).

## While Roux is running

Only one Roux can run at a time. Starting another shows what the first one is
doing, and offers to watch it or stop it.

```sh
# follow the running build without affecting it
./roux watch

# stop it and remove what it left unfinished
./roux stop
```

- Watching is read-only. Tab and Enter open a package's own log, and Esc leaves.
- Stopping keeps every finished package and image, so the next build carries
  on from there.

## Fun

Extras under **Settings > All settings > Fun**. They are all off to begin with,
and never change what Roux builds:

| Setting         | What it adds                                            |
| --------------- | ------------------------------------------------------- |
| `ROUX_KITCHEN`  | Cooking words, and a pot that boils over when one fails |
| `ROUX_FACTS`    | A fact about the system being built, while you wait     |
| `ROUX_TROPHIES` | Trophies and a year in review, in Information           |
| `ROUX_SURPRISE` | Surprise me, in Packages, which picks a core at random  |

- The pot needs a terminal of at least 84 columns and 26 rows.
- Logs and errors keep their plain wording.
- `./roux trophies`, `./roux year` and `./roux surprise` work at any time.
- Facts live in `lib/extras/facts.list`, one on each line.

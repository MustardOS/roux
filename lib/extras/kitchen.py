"""The cooking theme: what builds are called, and the pot that sits beside them."""
import os

ON = os.environ.get("ROUX_KITCHEN", "no") == "yes"
WORDS = {"Running": "Cooking", "Built": "Served", "Finished": "Served", "Paused": "Off the heat", "built": "served", "failed": "burnt", "active": "on the stove"}
WIDTH, HEIGHT = 17, 7
STEAM = (("   ( (  )  )     ", "    ) ) (  (     "), ("    ) )  ( (     ", "   ( (  )  )     "), ("   (  ) ) (      ", "    )  ( (  )    "))
FIRE = ("  ▴ ▲ ▴ ▲ ▴ ▲ ▴  ", "  ▲ ▴ ▲ ▴ ▲ ▴ ▲  ")
FACES = {"cooking": ("•   •", "  ‿  "), "blink": ("-   -", "  ‿  "), "burnt": ("x   x", "  ⌒  "), "served": ("^   ^", "  ‿  "), "paused": ("-   -", "  ▫  ")}


def word(text):
    return WORDS.get(text, text) if ON else text


def room(rows, columns):
    return ON and columns >= 84 and rows >= 26


def pot(state, tick, colours, reset="\x1b[0m"):
    """HEIGHT rows, WIDTH columns each. The state is cooking, burnt, served or paused."""
    slow = tick // 4
    steam = STEAM[slow % len(STEAM)]
    eyes, mouth = FACES["blink" if state == "cooking" and slow % 14 == 13 else state]
    flame = "\x1b[38;5;208m"
    if state == "burnt":
        top = (f"{colours['bad']}  ~ ~ ~ ~ ~ ~ ~  ", f"{colours['bad']} ~ ~ ~ ~ ~ ~ ~ ~ ")
    elif state == "served":
        top = (" " * WIDTH, f"{colours['good']}     ✦  ·  ✦     ")
    elif state == "paused":
        top = (f"{colours['dim']}           z     ", f"{colours['dim']}         z       ")
    else:
        top = tuple(colours["dim"] + row for row in steam)
    body = colours["accent"]
    bottom = f"{flame}{FIRE[slow % 2]}" if state in ("cooking", "burnt") else " " * WIDTH
    left, right = (f"{colours['bad']}~{body}", f"{colours['bad']}~{body}") if state == "burnt" else (" ", " ")
    return [top[0] + reset, top[1] + reset, f"{body} {left}╭───────────╮{right} {reset}", f"{body}══┤   {eyes}   ├══{reset}",
            f"{body} {left}│   {mouth}   │{right} {reset}", f"{body}  ╰───────────╯  {reset}", bottom + reset]

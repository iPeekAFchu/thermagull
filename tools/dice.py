#!/usr/bin/python3
"""
dice.py - print a dice roll or a random loot drop for game night.

    dice.py roll 2d6         # roll two six-sided dice
    dice.py roll 1d20+3      # a d20 with a +3 modifier
    dice.py loot             # a random loot drop with a rarity
    dice.py loot --count 3   # three drops
    dice.py roll 4d6 --dry-run

The loot table is plain data at the bottom - add your own items.
"""

import argparse
import random
import re
import sys

import escpos

DICE_RE = re.compile(r"^\s*(\d+)d(\d+)\s*([+-]\s*\d+)?\s*$", re.IGNORECASE)


def roll_dice(notation):
    """Parse 'NdM+K' and roll it. Returns (rolls, modifier, total)."""
    match = DICE_RE.match(notation)
    if not match:
        raise ValueError(f"not dice notation: {notation!r} (try 2d6 or 1d20+3)")
    count, sides = int(match.group(1)), int(match.group(2))
    modifier = int(match.group(3).replace(" ", "")) if match.group(3) else 0
    if not (1 <= count <= 100 and 2 <= sides <= 1000):
        raise ValueError("dice out of range (1-100 dice, 2-1000 sides)")
    rolls = [random.randint(1, sides) for _ in range(count)]
    return rolls, modifier, sum(rolls) + modifier


def build_roll(notation, rolls, modifier, total):
    r = escpos.Receipt().center()
    r.size(2, 2).line("DICE").size(1, 1).rule("-")
    r.line(notation.upper())
    r.feed(1)
    # the individual dice, a few per line
    line = "  ".join(str(v) for v in rolls)
    for row in _wrap(line, 28):
        r.size(2, 2).line(row).size(1, 1)
    if modifier:
        r.line(f"modifier {modifier:+d}")
    r.rule("-")
    r.size(2, 2).line(f"= {total}").size(1, 1)
    r.rule("-").cut()
    return r


def build_loot(drops):
    r = escpos.Receipt().center()
    r.size(2, 2).line("LOOT!").size(1, 1).rule("*")
    for rarity, item in drops:
        r.feed(1)
        r.bold(True).line(f"[{rarity}]").bold(False)
        for row in _wrap(item, 30):
            r.line(row)
    r.feed(1).rule("*").cut()
    return r


def _wrap(text, width):
    words, lines, current = text.split(), [], ""
    for word in words:
        if len(current) + len(word) + 1 > width:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        lines.append(current)
    return lines or [""]


# Rarity -> how likely it is, and a list of items. All original and harbour /
# game themed; add or change freely.
LOOT = {
    "COMMON": (60, [
        "A slightly damp rope",
        "Three unremarkable pebbles",
        "A seagull feather",
        "Half a pomfrit (cold)",
        "A rusty fish hook",
        "A handful of sand",
        "An empty bottle (no message)",
        "A tangled fishing line",
    ]),
    "RARE": (28, [
        "A brass compass that always points to lunch",
        "A lucky bottle cap",
        "A map to the second-best fishing spot",
        "A whistle only gulls can hear",
        "A jar of genuine harbour fog",
        "A coin from a country that no longer floats",
    ]),
    "EPIC": (10, [
        "The Captain's lost monocle (still judging)",
        "A lantern that burns without oil",
        "A net that catches exactly one wish",
        "Boots that are always dry inside",
    ]),
    "LEGENDARY": (2, [
        "The Keyblade of the Quiet Harbour",
        "A pearl the size of a gull's dream",
        "The deed to a lighthouse at the edge of the map",
    ]),
}


def roll_loot():
    """Pick a rarity by its weight, then an item from it."""
    rarities = list(LOOT)
    weights = [LOOT[r][0] for r in rarities]
    rarity = random.choices(rarities, weights=weights, k=1)[0]
    return rarity, random.choice(LOOT[rarity][1])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print a dice roll or a loot drop.")
    parser.add_argument("--ip", help="printer IP (otherwise read from the queue)")
    parser.add_argument("--queue", default=escpos.DEFAULT_QUEUE)
    parser.add_argument("--dry-run", action="store_true")
    sub = parser.add_subparsers(dest="kind", required=True)
    p_roll = sub.add_parser("roll", help="roll dice, e.g. 2d6 or 1d20+3")
    p_roll.add_argument("notation")
    p_loot = sub.add_parser("loot", help="a random loot drop")
    p_loot.add_argument("--count", type=int, default=1)

    args = parser.parse_args(argv)
    try:
        if args.kind == "roll":
            rolls, modifier, total = roll_dice(args.notation)
            receipt = build_roll(args.notation, rolls, modifier, total)
            summary = f"{args.notation} -> {rolls} {modifier:+d} = {total}" if modifier \
                else f"{args.notation} -> {rolls} = {total}"
        else:
            drops = [roll_loot() for _ in range(max(1, min(10, args.count)))]
            receipt = build_loot(drops)
            summary = "; ".join(f"[{r}] {i}" for r, i in drops)
    except ValueError as err:
        print(escpos.msg(f"Error: {err}", f"Fejl: {err}"), file=sys.stderr)
        return 1

    if args.dry_run:
        print(summary)
        return 0

    ip = escpos.resolve_ip(args.ip, args.queue)
    if not ip:
        print(escpos.msg("No printer IP (use --ip).", "Ingen printer-IP (brug --ip)."),
              file=sys.stderr)
        return 1
    try:
        escpos.print_receipt(ip, receipt)
    except OSError as err:
        print(escpos.msg(f"Could not reach the printer: {err}",
                         f"Kunne ikke nå printeren: {err}"), file=sys.stderr)
        return 1
    print(escpos.msg("Rolled!", "Kastet!"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

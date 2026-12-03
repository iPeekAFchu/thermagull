#!/usr/bin/python3
"""
oracle.py - the Seagull Oracle: print a random fortune with an ASCII seagull.

Run it (optionally bind it to a key) and tear off the little slip.

    oracle.py                 # print a fortune
    oracle.py --ip 192.168.1.106
    oracle.py --dry-run       # show one in the terminal, do not print

The fortunes are plain data at the top of this file - add your own, they are
easy to edit. (They are original harbour- and Kingdom-Hearts-flavoured lines,
not quotes from the games.)
"""

import argparse
import random
import sys

import escpos

# A few small ASCII seagulls - one is picked at random
SEAGULLS = [
    r"""
     ^v^        ^v^
          ^v^
    """,
    r"""
      __
   __(o )>   kra!
   \__   )
      `-'
    """,
    r"""
   \__/\  ^v^  /\__/
    ~~~  ocean  ~~~
    """,
    r"""
       _
      ( >   drip...
     <( )
      /_\
    """,
]

# Original fortunes in a mystical harbour / Kingdom-Hearts-ish voice (Danish).
FORTUNES = [
    "Tidevandet vender altid. Også for dig.",
    "Den måge, der tør dykke, får fisken.",
    "Selv det mindste lys kan lede et skib hjem.",
    "Du bygger ikke havnen på én dag, men bølge for bølge.",
    "Hold roret stødt - stormen kender ikke din kurs.",
    "En lukket dør er bare en, du endnu ikke har banket på.",
    "Det, du leder efter, ligger ofte i den næste bølge.",
    "Giv slip på det, der synker. Red det, der flyder.",
    "Mørket er blot et sted, hvor dit lys ikke har været endnu.",
    "En ven er et fyrtårn: du ser det først, når det er mørkt.",
    "Rolige vande gør ingen dygtig sømand.",
    "Følg hjertet, men tjek kompasset.",
    "Dagen i dag er en tom bon - skriv noget godt på den.",
    "Selv en gammel knude kan bindes op med tålmodighed.",
    "Den, der fodrer måger, får altid følgeskab.",
    "Nogle skatte er kort, ikke guld.",
    "Vinden skylder dig intet - sæt sejl alligevel.",
    "Hvad du deler på kajen, kommer tilbage med tidevandet.",
    "En lille måge kan stjæle en stor pomfrit. Tænk stort.",
    "Fyret blinker ikke for sig selv. Vær nogens lys i dag.",
    "Din næste gode idé venter ved den tredje kop kaffe.",
    "Det roligste hav gemmer de dybeste strømme.",
    "Kast ikke anker, hvor du kun ville hvile et øjeblik.",
    "Selv en storm løber tør for vind til sidst.",
]


def pick():
    return random.choice(SEAGULLS).strip("\n"), random.choice(FORTUNES)


def build(gull, fortune):
    r = escpos.Receipt()
    r.center()
    r.size(2, 2).line("MAAGE-").line("ORAKLET").size(1, 1)
    r.rule("~")
    for row in gull.splitlines():
        r.line(row)
    r.feed(1)
    # Wrap the fortune to the paper width so it does not run off the edge
    for row in wrap(fortune, 30):
        r.line(row)
    r.feed(1).rule("~")
    r.cut()
    return r


def wrap(text, width):
    """Simple word wrap to `width` characters per line."""
    words, lines, current = text.split(), [], ""
    for word in words:
        if len(current) + len(word) + 1 > width:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        lines.append(current)
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print a random seagull fortune.")
    parser.add_argument("--ip", help="printer IP (otherwise read from the queue)")
    parser.add_argument("--queue", default=escpos.DEFAULT_QUEUE)
    parser.add_argument("--dry-run", action="store_true", help="show one, do not print")
    args = parser.parse_args(argv)

    gull, fortune = pick()
    if args.dry_run:
        print(gull + "\n\n  " + fortune)
        return 0

    ip = escpos.resolve_ip(args.ip, args.queue)
    if not ip:
        print(escpos.msg("No printer IP (use --ip).", "Ingen printer-IP (brug --ip)."),
              file=sys.stderr)
        return 1
    try:
        escpos.print_receipt(ip, build(gull, fortune))
    except OSError as err:
        print(escpos.msg(f"Could not reach the printer: {err}",
                         f"Kunne ikke nå printeren: {err}"), file=sys.stderr)
        return 1
    print(escpos.msg("The oracle has spoken.", "Oraklet har talt."))
    return 0


if __name__ == "__main__":
    sys.exit(main())

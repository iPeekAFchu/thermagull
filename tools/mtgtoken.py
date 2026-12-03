#!/usr/bin/python3
"""
mtgtoken.py - draw and print Magic: The Gathering tokens on the receipt printer.

A token is drawn as a small card image (same 63x88 mm proportion as a real
Magic card, so it fits in a sleeve), then sent to the printer as an ESC/POS
raster. Mana symbols in the rules text are drawn as little icons.

This file is BOTH a command-line tool and a library:

  * As a tool (from the Thermagull folder):
        python3 tools/mtgtoken.py soldier
        python3 tools/mtgtoken.py treasure -a 3
        python3 tools/mtgtoken.py --name "Goblin" --type "Creature - Goblin" --pt 1/1 --color Red
        python3 tools/mtgtoken.py angel --save angel.png   # save a picture instead of printing
        python3 tools/mtgtoken.py --list                   # show every preset
        python3 tools/mtgtoken.py --symbols                # show every {symbol}

  * As a library (used by the GUI's MTG tab):
        import mtgtoken
        card = mtgtoken.render("Goblin", "Token Creature - Goblin", "1/1", "Red", "")
        data = mtgtoken.escpos_bytes([card], cut=True)

Mana symbols are written as {T}, {W}, {U}, {B}, {R}, {G}, {C}, {X} or numbers
like {2}. Printer address: --ip, or read from the CUPS queue (--queue), or the
BONPRINTER / THERMAGULL_PRINTER environment variable.

Needs Pillow (python3-pillow). In the AppImage it is bundled, so nothing to
install there.
"""

import argparse
import math
import os
import re
import socket
import subprocess
import sys

try:
    from PIL import Image, ImageDraw, ImageFont, ImageOps
except ImportError:
    # Only the command-line path should die here; importing as a library lets
    # the caller show a friendlier message instead of crashing.
    if __name__ == "__main__":
        sys.exit("Needs Pillow:  sudo dnf install python3-pillow")
    raise

PORT = 9100
W = 512                      # print width in dots (full 80 mm head)
H = round(W * 88 / 63)       # same proportion as a Magic card

# ---------------------------------------------------------------------------
# Ready-made tokens: key -> (name, type line, power/toughness, color, rules text)
# ---------------------------------------------------------------------------
PRESETS = {
    "soldier":  ("Soldier",   "Token Creature - Soldier",   "1/1", "White", ""),
    "spirit":   ("Spirit",    "Token Creature - Spirit",    "1/1", "White", "Flying"),
    "angel":    ("Angel",     "Token Creature - Angel",     "4/4", "White", "Flying"),
    "cat":      ("Cat",       "Token Creature - Cat",       "2/2", "White", ""),
    "zombie":   ("Zombie",    "Token Creature - Zombie",    "2/2", "Black", ""),
    "rat":      ("Rat",       "Token Creature - Rat",       "1/1", "Black", ""),
    "goblin":   ("Goblin",    "Token Creature - Goblin",    "1/1", "Red",   ""),
    "dragon":   ("Dragon",    "Token Creature - Dragon",    "4/4", "Red",   "Flying"),
    "saproling": ("Saproling", "Token Creature - Saproling", "1/1", "Green", ""),
    "elf":      ("Elf Warrior", "Token Creature - Elf Warrior", "1/1", "Green", ""),
    "beast":    ("Beast",     "Token Creature - Beast",     "3/3", "Green", ""),
    "wolf":     ("Wolf",      "Token Creature - Wolf",      "2/2", "Green", ""),
    "insect":   ("Insect",    "Token Creature - Insect",    "1/1", "Green", ""),
    "bird":     ("Bird",      "Token Creature - Bird",      "1/1", "Blue",  "Flying"),
    "thopter":  ("Thopter",   "Token Artifact Creature - Thopter", "1/1", "Colorless", "Flying"),
    "servo":    ("Servo",     "Token Artifact Creature - Servo",   "1/1", "Colorless", ""),
    "construct": ("Construct", "Token Artifact Creature - Construct", "0/0", "Colorless",
                  "This creature gets +1/+1 for each artifact you control."),
    "treasure": ("Treasure",  "Token Artifact - Treasure", "", "Colorless",
                 "{T}, Sacrifice this artifact: Add one mana of any color."),
    "food":     ("Food",      "Token Artifact - Food",     "", "Colorless",
                 "{2}, {T}, Sacrifice this artifact: You gain 3 life."),
    "clue":     ("Clue",      "Token Artifact - Clue",     "", "Colorless",
                 "{2}, Sacrifice this artifact: Draw a card."),
    "blood":    ("Blood",     "Token Artifact - Blood",    "", "Colorless",
                 "{1}, {T}, Discard a card, Sacrifice this artifact: Draw a card."),
    "map":      ("Map",       "Token Artifact - Map",      "", "Colorless",
                 "{1}, {T}, Sacrifice this artifact: Target creature you control explores. "
                 "Activate only as a sorcery."),
}

# The colors offered on the card (printed as text in the bottom-left corner)
COLORS = ["White", "Blue", "Black", "Red", "Green", "Colorless"]

# ---------------------------------------------------------------------------
# Fonts: look for a few common families, fall back to Pillow's built-in
# ---------------------------------------------------------------------------
FONT_DIRS = ["/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.local/share/fonts")]
SERIF_BOLD = ["DejaVuSerif-Bold.ttf", "LiberationSerif-Bold.ttf", "NotoSerif-Bold.ttf"]
SERIF = ["DejaVuSerif.ttf", "LiberationSerif-Regular.ttf", "NotoSerif-Regular.ttf"]
SANS_BOLD = ["DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "NotoSans-Bold.ttf"]
_font_cache = {}


def find_font(names):
    """Walk the font folders once per name set and remember what we found."""
    key = tuple(names)
    if key in _font_cache:
        return _font_cache[key]
    for directory in FONT_DIRS:
        for root, _, files in os.walk(directory):
            for name in names:
                if name in files:
                    _font_cache[key] = os.path.join(root, name)
                    return _font_cache[key]
    _font_cache[key] = None
    return None


def font(names, size):
    path = find_font(names)
    return ImageFont.truetype(path, size) if path else ImageFont.load_default(size)


def fit_font(draw, text, names, size, max_w):
    """Shrink the font until the text fits in max_w (down to a floor of 10 px)."""
    while size > 10:
        chosen = font(names, size)
        if draw.textlength(text, font=chosen) <= max_w:
            return chosen
        size -= 1
    return font(names, size)


# ---------------------------------------------------------------------------
# Rules text with inline mana symbols
# ---------------------------------------------------------------------------
def tokenize(text):
    """Split text into words, whitespace, and {symbols}."""
    out = []
    for part in re.split(r"(\{[^}]+\})", text):
        if not part:
            continue
        if part.startswith("{"):
            out.append(("sym", part[1:-1]))          # drop the braces
        else:
            for word in re.split(r"(\s+)", part):
                if word:
                    out.append(("space" if word.isspace() else "word", word))
    return out


SYM_FONT_RATIO = 0.62


def _fit(draw, text, max_w, size):
    """Shrink the sans-bold symbol font until the label fits (floor 6 px)."""
    while size > 6:
        chosen = font(SANS_BOLD, size)
        if draw.textlength(text, font=chosen) <= max_w:
            return chosen
        size -= 1
    return font(SANS_BOLD, size)


def _plain(label):
    """True for symbols that are just text in a circle/pill (not hybrid, tap, etc.)."""
    upper = label.upper()
    return not ("/" in upper or upper in ("T", "Q", "H") or
                (len(upper) == 2 and upper[0] == "H" and upper[1] in "WUBRGC"))


def sym_width(draw, label, size):
    """How wide a symbol is drawn, so text can be laid out around it."""
    if _plain(label) and len(label) > 2:
        pill_font = font(SANS_BOLD, int(size * 0.55))
        return max(size, int(draw.textlength(label, font=pill_font) + size * 0.6)) + 2
    if len(label) == 2 and label[0].upper() == "H" and label[1].upper() in "WUBRGC":
        return size // 2 + 3
    return size + 2


def piece_width(draw, kind, val, text_font, sym_size):
    if kind == "sym":
        return sym_width(draw, val, sym_size)
    return draw.textlength(val, font=text_font)


def layout(draw, text, text_font, max_w):
    """Break the rules text into lines that fit max_w, keeping symbols inline."""
    sym_size = int(text_font.size * 1.05)
    lines, line, x = [], [], 0
    for para in text.split("\n"):
        for kind, val in tokenize(para):
            width = piece_width(draw, kind, val, text_font, sym_size)
            if kind == "space":
                if line:                              # no leading spaces on a line
                    line.append((kind, val, width))
                    x += width
                continue
            if x + width > max_w and line:            # wrap
                while line and line[-1][0] == "space":
                    x -= line.pop()[2]                # trim trailing space
                lines.append(line)
                line, x = [], 0
            line.append((kind, val, width))
            x += width
        lines.append(line)                            # paragraph break
        line, x = [], 0
    return lines, sym_size


def _tap_icon(size, untap=False):
    """White turn-arrow on a black circle. {Q} (untap) is mirrored."""
    image = Image.new("L", (size, size), 255)
    draw = ImageDraw.Draw(image)
    draw.ellipse((0, 0, size - 1, size - 1), fill=0)
    cx, cy, r = size / 2, size / 2, size * 0.28
    draw.arc((cx - r, cy - r, cx + r, cy + r), 40, 330, fill=255, width=max(2, size // 9))
    angle = math.radians(40)
    tx, ty = cx + r * math.cos(angle), cy + r * math.sin(angle)
    a = size * 0.18
    draw.polygon([(tx - a, ty - a * 0.2), (tx + a * 0.7, ty - a * 0.3), (tx, ty + a)], fill=255)
    if untap:
        image = ImageOps.mirror(image)
    return image


def draw_symbol(draw, x, y, size, label, text_font):
    """Draw one {symbol} at (x, y): mana circle, hybrid, Phyrexian, tap, pill, ..."""
    upper = label.upper()
    parts = upper.split("/")
    x, y = int(x), int(y)

    if upper in ("T", "Q"):                           # tap / untap
        draw._image.paste(_tap_icon(size, untap=(upper == "Q")), (x, y))
        return

    if len(parts) >= 2:                               # hybrid / Phyrexian
        phyrexian = parts[-1] == "P"
        colors = [p for p in parts if p != "P"]
        if phyrexian and len(colors) == 1:            # {G/P}: Phi with a small color letter
            draw.ellipse((x, y, x + size, y + size), fill=0)
            draw.text((x + size * 0.40, y + size / 2 + 1), "Φ",
                      font=font(SANS_BOLD, int(size * 0.52)), fill=255, anchor="mm")
            draw.text((x + size * 0.74, y + size * 0.64), colors[0],
                      font=font(SANS_BOLD, int(size * 0.30)), fill=255, anchor="mm")
            return
        # split circle: top-left black, bottom-right white
        draw.ellipse((x, y, x + size, y + size), fill=255, outline=0, width=max(1, size // 14))
        draw.pieslice((x, y, x + size, y + size), 135, 315, fill=0)
        half_font = font(SANS_BOLD, int(size * 0.40))
        first, second = colors[0], colors[1] if len(colors) > 1 else ""
        draw.text((x + size * 0.32, y + size * 0.34), first, font=half_font, fill=255, anchor="mm")
        draw.text((x + size * 0.68, y + size * 0.68), second, font=half_font, fill=0, anchor="mm")
        if phyrexian:                                 # {B/G/P}: small Phi in the middle
            r = size * 0.17
            draw.ellipse((x + size / 2 - r, y + size / 2 - r, x + size / 2 + r, y + size / 2 + r),
                         fill=255, outline=0, width=1)
            draw.text((x + size / 2, y + size / 2 + 1), "Φ",
                      font=font(SANS_BOLD, int(size * 0.26)), fill=0, anchor="mm")
        return

    if upper == "H":                                  # single Phyrexian mana
        draw.ellipse((x, y, x + size, y + size), fill=0)
        draw.text((x + size / 2, y + size / 2 + 1), "Φ",
                  font=font(SANS_BOLD, int(size * 0.62)), fill=255, anchor="mm")
        return

    if len(upper) == 2 and upper[0] == "H" and upper[1] in "WUBRGC":   # half mana
        draw.pieslice((x - size // 2, y, x + size // 2, y + size), 270, 90, fill=0)
        draw.text((x + size * 0.19, y + size / 2 + 1), upper[1],
                  font=font(SANS_BOLD, int(size * 0.32)), fill=255, anchor="mm")
        return

    if len(label) > 2:                                # pill for long symbols (CHAOS, etc.)
        width = sym_width(draw, label, size) - 2
        draw.rounded_rectangle((x, y, x + width, y + size), radius=size // 2, fill=0)
        pill_font = _fit(draw, label, width - size * 0.4, int(size * 0.55))
        draw.text((x + width / 2, y + size / 2 + 1), label, font=pill_font, fill=255, anchor="mm")
        return

    draw.ellipse((x, y, x + size, y + size), fill=0)  # plain mana circle
    circle_font = _fit(draw, label, size * 0.78, int(size * SYM_FONT_RATIO))
    draw.text((x + size / 2, y + size / 2 + 1), label, font=circle_font, fill=255, anchor="mm")


def draw_rich(draw, box, text, size):
    """Draw wrapped rules text with inline symbols, centred in `box`."""
    x0, y0, x1, y1 = box
    max_w, max_h = x1 - x0, y1 - y0
    while True:
        text_font = font(SERIF, size)
        lines, sym_size = layout(draw, text, text_font, max_w)
        line_h = int(size * 1.3)
        if len(lines) * line_h <= max_h or size <= 12:    # fits, or as small as we go
            break
        size -= 1
    total = len(lines) * line_h
    y = y0 + max(0, (max_h - total) // 2)
    for line in lines:
        x = x0
        for kind, val, width in line:
            if kind == "sym":
                draw_symbol(draw, x + 1, y + (line_h - sym_size) // 2, sym_size, val, text_font)
            elif kind == "word":
                draw.text((x, y + line_h // 2), val, font=text_font, fill=0, anchor="lm")
            x += width
        y += line_h


def render_symbol(label, size=26, pad=3, ui=False):
    """Draw a single mana/action symbol. `label` is the code without braces.

    Default: black-on-white, as it looks on a card (grayscale image).
    ui=True: a transparent RGBA version for a dark interface - the symbol's
    disc becomes an opaque light shape and the background (and the letter
    inside it) are transparent, so there is no white box around it.
    """
    image = Image.new("L", (size + 2 * pad, size + 2 * pad), 255)
    draw = ImageDraw.Draw(image)
    draw_symbol(draw, pad, pad, size, label, font(SANS_BOLD, size))
    if not ui:
        return image
    # Invert so the black disc becomes white, then use that as the alpha:
    # white disc -> opaque, white background and white letters -> transparent.
    alpha = ImageOps.invert(image)
    light = Image.new("L", image.size, 230)          # near-white disc colour
    return Image.merge("RGBA", (light, light, light, alpha))


# ---------------------------------------------------------------------------
# Card art: either a picture file, or a generated monogram with sun-rays
# ---------------------------------------------------------------------------
def art_from_file(path, w, h):
    """Open a picture, fix EXIF rotation, flatten to grey, crop to fit, dither."""
    image = Image.open(path)
    image = ImageOps.exif_transpose(image)            # honour the phone's rotation flag
    if image.mode in ("RGBA", "LA", "P"):             # put transparency on white
        image = image.convert("RGBA")
        bg = Image.new("RGBA", image.size, "white")
        image = Image.alpha_composite(bg, image)
    image = ImageOps.fit(image.convert("L"), (w, h), Image.LANCZOS)
    image = ImageOps.autocontrast(image, cutoff=1)
    return image.convert("1").convert("L")            # 1-bit dithering, back to grey


def art_generated(name, w, h):
    """A simple original illustration: sun-rays behind a large monogram."""
    image = Image.new("L", (w, h), 255)
    draw = ImageDraw.Draw(image)
    cx, cy = w / 2, h / 2
    rays = 36
    for i in range(rays):
        if i % 2:                                     # every other wedge
            continue
        a0 = 2 * math.pi * i / rays
        a1 = 2 * math.pi * (i + 1) / rays
        reach = max(w, h)
        draw.polygon([(cx, cy), (cx + reach * math.cos(a0), cy + reach * math.sin(a0)),
                      (cx + reach * math.cos(a1), cy + reach * math.sin(a1))], fill=200)
    r = min(w, h) * 0.38
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255, outline=0, width=5)
    draw.ellipse((cx - r + 10, cy - r + 10, cx + r - 10, cy + r - 10), outline=0, width=2)
    initials = "".join(p[0] for p in name.split()[:2]).upper() or "?"
    initials_font = font(SERIF_BOLD, int(r * (1.1 if len(initials) == 1 else 0.8)))
    draw.text((cx, cy + 2), initials, font=initials_font, fill=0, anchor="mm")
    return image.convert("1").convert("L")


# ---------------------------------------------------------------------------
# The card itself
# ---------------------------------------------------------------------------
def render(name, type_line, pt, color, text, art=None):
    """Draw one token card and return a 1-bit PIL image, W x H dots."""
    image = Image.new("L", (W, H), 255)
    draw = ImageDraw.Draw(image)
    margin = 6                                         # outer border
    draw.rounded_rectangle((margin, margin, W - margin, H - margin), radius=26, outline=0, width=6)
    draw.rounded_rectangle((margin + 10, margin + 10, W - margin - 10, H - margin - 10),
                           radius=18, outline=0, width=2)

    pad = margin + 20
    # --- name bar
    top = pad
    bar_h = 54
    draw.rounded_rectangle((pad, top, W - pad, top + bar_h), radius=12, outline=0, width=3)
    draw.text((W - pad - 14, top + bar_h / 2), "TOKEN", font=font(SANS_BOLD, 15), fill=0, anchor="rm")
    name_font = fit_font(draw, name, SERIF_BOLD, 34, W - 2 * pad - 110)
    draw.text((pad + 14, top + bar_h / 2 + 1), name, font=name_font, fill=0, anchor="lm")

    # --- art box (taller when there is no rules text)
    art_top = top + bar_h + 10
    has_text = bool(text.strip())
    art_h = int(H * (0.44 if has_text else 0.58))
    art_w = W - 2 * pad
    picture = art_from_file(art, art_w, art_h) if art else art_generated(name, art_w, art_h)
    image.paste(picture, (pad, art_top))
    draw.rectangle((pad, art_top, W - pad, art_top + art_h), outline=0, width=3)

    # --- type line
    tl_top = art_top + art_h + 10
    tl_h = 46
    draw.rounded_rectangle((pad, tl_top, W - pad, tl_top + tl_h), radius=10, outline=0, width=3)
    type_font = fit_font(draw, type_line, SERIF_BOLD, 24, W - 2 * pad - 28)
    draw.text((pad + 14, tl_top + tl_h / 2 + 1), type_line, font=type_font, fill=0, anchor="lm")

    # --- rules text box
    bottom = H - pad
    tb_top = tl_top + tl_h + 10
    pt_h = 52
    tb_bot = bottom - (pt_h // 2 if pt else 26)
    draw.rectangle((pad, tb_top, W - pad, tb_bot), outline=0, width=2)
    if has_text:
        draw_rich(draw, (pad + 16, tb_top + 12, W - pad - 16, tb_bot - (pt_h // 2 + 6 if pt else 12)),
                  text, 26)

    # --- color name, bottom-left
    if color:
        draw.text((pad + 6, bottom - 4), color, font=font(SANS_BOLD, 16), fill=0, anchor="lb")

    # --- power/toughness box, bottom-right
    if pt:
        pt_w = 120
        box = (W - pad - pt_w, bottom - pt_h, W - pad, bottom)
        draw.rounded_rectangle(box, radius=12, fill=255, outline=0, width=4)
        pt_font = fit_font(draw, pt, SERIF_BOLD, 38, pt_w - 16)
        draw.text(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2 + 1), pt,
                  font=pt_font, fill=0, anchor="mm")

    # Hard threshold to pure black/white so the printer gets crisp dots
    return image.point(lambda v: 0 if v < 128 else 255).convert("1")


# ---------------------------------------------------------------------------
# Art library: a folder of pictures named after the token
# ---------------------------------------------------------------------------
ART_DIR = os.environ.get("THERMAGULL_MTG_ART",
                         os.path.expanduser("~/.local/share/thermagull/mtg-art"))
ART_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")


def find_art(*names):
    """Find a picture in the art folder whose name matches the token."""
    if not os.path.isdir(ART_DIR):
        return None
    files = {os.path.splitext(f)[0].lower(): f for f in os.listdir(ART_DIR)
             if f.lower().endswith(ART_EXT)}
    for name in names:
        if not name:
            continue
        for key in (name.lower(), name.lower().replace(" ", "-"),
                    name.lower().replace(" ", "_"), name.lower().replace(" ", "")):
            if key in files:
                return os.path.join(ART_DIR, files[key])
    return None


SYMBOL_HELP = """Symbols for --text (upper/lower case does not matter):

  Actions        {T} tap   {Q} untap
  Colors         {W} white  {U} blue  {B} black  {R} red  {G} green  {C} colorless
  Generic        {0} {1} ... {20} {100} {1000000} {X} {Y} {Z}
  Special        {S} snow  {L} legendary  {D} land drop
  Hybrid         {W/U} {W/B} {U/B} {U/R} {B/R} {B/G} {R/G} {R/W} {G/W} {G/U}
  Colorless/color {C/W} {C/U} {C/B} {C/R} {C/G}
  Two or color   {2/W} {2/U} {2/B} {2/R} {2/G}
  Phyrexian      {W/P} {U/P} {B/P} {R/P} {G/P} {C/P} {H}
  Phyr. hybrid   {W/U/P} {B/G/P} {R/W/P} etc.
  Halves         {HW} {HU} {HB} {HR} {HG}
  Counters etc.  {E} energy  {PW} planeswalker  {CHAOS}  {A} acorn  {TK} ticket

Anything else in {...} is also drawn as a symbol with the text inside it.

Example:
  python3 tools/mtgtoken.py --name Gold --type "Token Artifact - Gold" --pt "" \\
          --text "Sacrifice this artifact: Add {W/U}{2/G}."
"""


# ---------------------------------------------------------------------------
# ESC/POS: turn the card image into raster bytes for the printer
# ---------------------------------------------------------------------------
def escpos_bytes(cards, cut=True):
    """Build the ESC/POS data for a list of card images (centred, one per sheet)."""
    ESC, GS = b"\x1b", b"\x1d"
    out = bytearray(ESC + b"@" + ESC + b"a\x01")          # init + centre
    for card in cards:
        inverted = ImageOps.invert(card.convert("L")).convert("1")   # 1 = black dot
        width_bytes = (inverted.width + 7) // 8
        for top in range(0, inverted.height, 256):        # GS v 0 bands, max 256 rows
            band = inverted.crop((0, top, width_bytes * 8, min(top + 256, inverted.height)))
            out += GS + b"v0\x00" + bytes([width_bytes & 255, width_bytes >> 8,
                                           band.height & 255, band.height >> 8])
            out += band.tobytes()
        out += b"\n\n\n"
        if cut:
            out += GS + b"V\x42\x00"                       # partial cut
    return bytes(out)


# ---------------------------------------------------------------------------
# Finding the printer and sending. Reuse escpos.py when it is next to us
# (inside Thermagull); fall back to a tiny built-in version when run alone.
# ---------------------------------------------------------------------------
try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import escpos as _escpos                               # type: ignore

    def queue_ip(queue):
        return _escpos.queue_ip(queue)

    def send(ip, data):
        _escpos.print_receipt(ip, data)
except Exception:                                          # standalone fallback
    def queue_ip(queue):
        """Read the printer IP from a CUPS queue's socket:// address."""
        try:
            out = subprocess.run(["lpstat", "-v", queue], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, timeout=5).stdout.decode()
        except (OSError, subprocess.TimeoutExpired):
            return None
        match = re.search(r"socket://([^:/\s]+)", out)
        return match.group(1) if match else None

    def send(ip, data):
        with socket.create_connection((ip, PORT), timeout=10) as sock:
            sock.sendall(data)


def resolve_ip(ip=None, queue="Thermagull"):
    """--ip wins, then the CUPS queue, then the environment variable."""
    return (ip or queue_ip(queue)
            or os.environ.get("THERMAGULL_PRINTER") or os.environ.get("BONPRINTER"))


# ---------------------------------------------------------------------------
# Turn a set of options into one card (used by both the CLI and the GUI)
# ---------------------------------------------------------------------------
def card_from_options(preset=None, name=None, type_line=None, pt=None,
                      color=None, text=None, art=None):
    """Resolve a preset + overrides into (name, type, pt, color, text) and render."""
    r_name, r_type, r_pt, r_color, r_text = "Token", "Token Creature", "1/1", "", ""
    if preset:
        key = preset.lower()
        if key not in PRESETS:
            raise ValueError(f"Unknown token '{preset}'. Try --list.")
        r_name, r_type, r_pt, r_color, r_text = PRESETS[key]
    elif not name:
        raise ValueError("Give a preset or at least --name.")

    r_name = name or r_name
    if type_line:
        r_type = type_line
    elif name and not preset:
        r_type = f"Token Creature - {name}"
    if pt is not None:
        r_pt = pt
    if color is not None:
        r_color = color
    if text is not None:
        r_text = text

    chosen_art = art or find_art(preset, r_name)
    return render(r_name, r_type, r_pt, r_color, r_text, chosen_art)


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Print Magic: The Gathering tokens on the receipt printer.",
        epilog="Run  --list  for presets and  --symbols  for the {symbols} you can use in --text.")
    parser.add_argument("preset", nargs="?",
                        help="a ready-made token, e.g. soldier, treasure, zombie (see --list)")
    parser.add_argument("--name")
    parser.add_argument("--type", dest="type_line")
    parser.add_argument("--pt", help="power/toughness, e.g. 2/2; use --pt '' for none")
    parser.add_argument("--color", help="e.g. White, Blue, Black, Red, Green, Colorless")
    parser.add_argument("--text", help="rules text; use {T}, {G}, {2}, ... for symbols")
    parser.add_argument("--art", help="your own picture for this card")
    parser.add_argument("-a", "--copies", type=int, default=1, help="how many copies")
    parser.add_argument("--no-cut", action="store_true", help="do not cut between cards")
    parser.add_argument("--ip", help="printer IP (otherwise read from the CUPS queue)")
    parser.add_argument("--queue", default="Thermagull", help="CUPS queue to read the IP from")
    parser.add_argument("--save", metavar="FILE.png",
                        help="save the card as a picture instead of printing")
    parser.add_argument("--dry-run", action="store_true",
                        help="build everything but do not send to the printer")
    parser.add_argument("--list", action="store_true", help="show every preset")
    parser.add_argument("--symbols", action="store_true", help="show every {symbol} for --text")
    args = parser.parse_args()

    if args.symbols:
        print(SYMBOL_HELP)
        return

    if args.list:
        for key, (name, type_line, pt, color, text) in PRESETS.items():
            print(f"{key:11} {pt or '   ':4} {color:9} {type_line}" + (f"  - {text}" if text else ""))
        return

    try:
        card = card_from_options(args.preset, args.name, args.type_line,
                                 args.pt, args.color, args.text, args.art)
    except ValueError as err:
        parser.error(str(err))

    if args.save:
        card.save(args.save)
        print(f"Saved {args.save}")
        return

    data = escpos_bytes([card] * max(1, args.copies), cut=not args.no_cut)
    if args.dry_run:
        print(f"[dry run] {len(data)} bytes, {max(1, args.copies)} card(s)")
        return

    ip = resolve_ip(args.ip, args.queue)
    if not ip:
        sys.exit("Could not find the printer. Give --ip, or make sure the CUPS "
                 f"queue '{args.queue}' exists.")
    try:
        send(ip, data)
    except OSError as err:
        sys.exit(f"Could not reach the printer at {ip}:{PORT} - {err}")


if __name__ == "__main__":
    main()

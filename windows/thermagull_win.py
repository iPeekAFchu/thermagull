#!/usr/bin/env python3
"""
thermagull_win.py - Thermagull for Windows.

A direct-print app for the Epson TM-T88V-i receipt printer. It talks ESC/POS
straight to the printer over the network (port 9100), so it needs no driver and
no CUPS - unlike the Linux version, which installs a real system printer.

What it does on Windows:
  * Text      - print a note (center / bold / big, auto-cut)
  * Image     - print a picture at full 80 mm width
  * QR        - print a QR receipt (link / text / Wi-Fi)
  * MTG       - design and print Magic: The Gathering tokens
  * Status    - live printer status (paper, cover, errors) via ePOS

What it does NOT do (Linux-only, because they are CUPS features):
  * install the printer as a normal Windows printer
  * the CUPS-pipeline Preview

Needs Python 3 + Tkinter + Pillow. CustomTkinter is optional (rounded fields).
Build a single .exe with PyInstaller - see windows/README.md.
"""

import json
import os
import socket
import sys
import threading
import queue as queuelib
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

# The shared files (gui/, tools/) are bundled into the .exe as plain data, so
# PyInstaller never reads their imports. Everything THEY need is imported here
# too, purely so PyInstaller packs it. Without this the .exe starts with
# "cannot import name 'ImageDraw' from 'PIL'".
import argparse, base64, datetime, getpass, html.parser, math, re      # noqa: F401,E401
import shutil, subprocess, tempfile                                    # noqa: F401,E401
import urllib.error, urllib.parse, urllib.request                      # noqa: F401,E401
import xml.etree.ElementTree                                           # noqa: F401
import tkinter.font                                                    # noqa: F401
from tkinter import simpledialog                                       # noqa: F401
from PIL import Image, ImageDraw, ImageFont, ImageOps                  # noqa: F401

# --- find the shared code (gui/ and tools/), whether run from source or frozen
if getattr(sys, "frozen", False):
    BASE = Path(sys._MEIPASS)                     # PyInstaller unpacks here
else:
    BASE = Path(__file__).resolve().parent.parent
for sub in ("gui", "tools", "vendor"):
    path = BASE / sub
    if path.is_dir():
        sys.path.insert(0, str(path))

import escpos                                     # noqa: E402  shared ESC/POS helpers
import mtgtoken                                   # noqa: E402  MTG token generator
import thermagull_core as core                    # noqa: E402  reused logic (status, MTG)
import thermagull_gui as tg                       # noqa: E402  reused RoundedButton + palette

from PIL import Image, ImageOps                   # noqa: E402

# Reuse the Linux app's colours and widgets so the two look alike
BG, PANEL, FG, DIM, ACCENT = tg.BG, tg.PANEL, tg.FG, tg.DIM, tg.ACCENT
HEADER_BG, BORDER, GOLD = tg.HEADER_BG, tg.BORDER, tg.GOLD
RoundedButton = tg.RoundedButton

PORT = 9100
OLD_CONFIG = Path.home() / ".thermagull-win.json"     # settings file of the first version

# Two texts are different on Windows; the rest come from the shared table.
tg.STRINGS["en"].update({"title": "Thermagull for Windows",
                         "move_queue": "Also use the new IP in this app"})
tg.STRINGS["da"].update({"title": "Thermagull til Windows",
                         "move_queue": "Brug også den nye IP i denne app"})


def send(ip, data):
    """Send raw ESC/POS bytes to the printer."""
    with socket.create_connection((ip, PORT), timeout=10) as sock:
        sock.sendall(data)


def image_to_escpos(img, cut=True):
    """Scale a picture to the 80 mm head (512 dots), dither it, and raster it."""
    ESC, GS = b"\x1b", b"\x1d"
    out = bytearray(ESC + b"@" + ESC + b"a\x01")       # init + centre
    img = ImageOps.exif_transpose(img)                 # honour phone rotation
    if img.mode in ("RGBA", "LA", "P"):                # transparency onto white
        img = img.convert("RGBA")
        bg = Image.new("RGBA", img.size, "white")
        img = Image.alpha_composite(bg, img)
    width = 512
    height = max(1, round(img.height * width / img.width))
    grey = img.convert("L").resize((width, height), Image.LANCZOS)
    inv = ImageOps.invert(grey).convert("1")           # 1 = black dot, with dithering
    width_bytes = (inv.width + 7) // 8
    for top in range(0, inv.height, 256):
        band = inv.crop((0, top, width_bytes * 8, min(top + 256, inv.height)))
        out += GS + b"v0\x00" + bytes([width_bytes & 255, width_bytes >> 8,
                                       band.height & 255, band.height >> 8])
        out += band.tobytes()
    out += b"\n\n\n"
    if cut:
        out += GS + b"V\x42\x00"
    return bytes(out)


# ---------------------------------------------------------------------------
# Windows replacements for the two CUPS-only helpers the shared GUI calls
# ---------------------------------------------------------------------------
def _thumbnail_with_pillow(src, max_px=150):
    """Make picture thumbnails with Pillow (there is no ImageMagick on Windows)."""
    src = Path(src)
    cache = core.thumbs_dir() / f"{src.stem}-{int(src.stat().st_mtime)}.png"
    if cache.exists():
        return cache
    try:
        img = ImageOps.exif_transpose(Image.open(src))
        img.thumbnail((max_px, max_px))
        img.convert("RGB").save(cache)
        return cache
    except Exception:
        return None


core.make_thumbnail = _thumbnail_with_pillow
# There is no print queue to move on Windows; the app just follows the new IP.
core.set_ip = lambda name, ip: (0, "")


# ---------------------------------------------------------------------------
# The app: the Linux GUI with the CUPS tabs swapped for direct-print ones
# ---------------------------------------------------------------------------
class ThermagullWin(tg.ThermagullApp):
    """Everything from the Linux app that works without CUPS, plus Text and QR.

    Inherited unchanged: the MTG tokens tab, the Images library, the Printer tab
    (status, info, settings), the language button and the look. Replaced: the
    header (printer IP instead of queue name), the tab list (no Control panel or
    Preview), and picture printing, which sends ESC/POS straight to the printer.
    """
    MAX_WIDTH = 1100                # content never gets wider than this (pixels)

    def __init__(self, root):
        self._pad = 12
        super().__init__(root)
        if "geometry" not in self.config:
            root.geometry("1100x900")
        if "device_id" not in self.config:
            self.devid_var.set("local")          # the usual ePOS device id
        if not self.ip_var.get():                # carry the IP over from the first version
            try:
                self.ip_var.set(json.loads(OLD_CONFIG.read_text()).get("ip", ""))
            except (OSError, ValueError):
                pass
        root.bind("<Configure>", self._fit_width)

    # ---------------------------------------------------------------- layout
    def _build_top(self):
        """Header: icon + name + mana dots, printer IP and language on the right."""
        top = ttk.Frame(self.root, style="Header.TFrame", padding=(16, 12))
        top.pack(fill="x")
        left = ttk.Frame(top, style="Header.TFrame")
        left.pack(side="left")
        try:
            self.header_icon = tk.PhotoImage(file=str(core.ICON)).subsample(5, 5)
            ttk.Label(left, image=self.header_icon, style="Header.TLabel").pack(side="left", padx=(0, 10))
        except (tk.TclError, OSError):
            ttk.Label(left, text="~v~", style="Title.TLabel").pack(side="left", padx=(0, 8))
        names = ttk.Frame(left, style="Header.TFrame")
        names.pack(side="left")
        ttk.Label(names, text="Thermagull", style="Title.TLabel").pack(anchor="w")
        ttk.Label(names, text="Windows - direct print", style="Tag.TLabel").pack(anchor="w")
        self._mana_pips(names).pack(anchor="w", pady=(3, 0))

        self.lang_button = RoundedButton(top, command=self.toggle_language, width=8, bg=HEADER_BG)
        self.lang_button.pack(side="right")
        self._entry(top, textvariable=self.ip_var, width=16, bg=HEADER_BG).pack(side="right", padx=(4, 12))
        self.tr(ttk.Label(top, style="Header.TLabel"), "ip").pack(side="right")

        tk.Frame(self.root, background=GOLD, height=1).pack(fill="x")
        self._mana_bar(self.root).pack(fill="x")

    def _build_tabs(self):
        self.action_buttons = []                 # the Linux app makes this in its Control tab
        bar = self._bar = ttk.Frame(self.root)
        bar.pack(fill="x", padx=12, pady=(6, 2))
        container = self._container = ttk.Frame(self.root)
        container.pack(fill="both", expand=True, padx=12)
        container.rowconfigure(0, weight=1)
        container.columnconfigure(0, weight=1)

        self.text_tab = ttk.Frame(container, padding=10)
        self.images_tab = ttk.Frame(container, padding=10)
        self.qr_tab = ttk.Frame(container, padding=10)
        self.mtg_tab = ttk.Frame(container, padding=10)
        self.printer_tab = ttk.Frame(container, padding=10)
        self._tabs = [("tab_text", self.text_tab), ("tab_images", self.images_tab),
                      ("tab_qr", self.qr_tab), ("tab_mtg", self.mtg_tab),
                      ("tab_printer", self.printer_tab)]
        for _, frame in self._tabs:
            frame.grid(row=0, column=0, sticky="nsew")
        self.tab_buttons = []
        for index, (key, _) in enumerate(self._tabs):
            button = self.tr(RoundedButton(bar, style="Tab.TButton",
                                           command=lambda i=index: self.select_tab(i)), key)
            button.pack(side="left", padx=(0, 4))
            self.tab_buttons.append(button)

        self._build_text_tab(self.text_tab)          # inherited, like every tab here
        self._build_images_tab(self.images_tab)
        self._build_qr_tab(self.qr_tab)
        self._build_mtg_tab(self.mtg_tab)            # inherited: the full token designer
        self._build_printer_tab(self.printer_tab)    # inherited: status, info, settings
        self.select_tab(0)

    def _fit_width(self, event=None):
        """Keep the content at most MAX_WIDTH wide, centred in a big window."""
        if event is not None and event.widget is not self.root:
            return
        pad = max(12, (self.root.winfo_width() - self.MAX_WIDTH) // 2)
        if pad != self._pad:
            self._pad = pad
            self._bar.pack_configure(padx=pad)
            self._container.pack_configure(padx=pad)
            self.log_box.master.pack_configure(padx=max(0, pad - 4))

    # ------------------------------------------- queue-based actions, replaced
    def refresh(self):
        """The Linux app reads the CUPS queue here. Nothing to read on Windows."""

    def get_queue(self):
        return core.DEFAULT_QUEUE                # a name is expected; it is not used

    def print_image(self):
        """Images tab: print the selected library picture straight to the printer."""
        if not self.selected_image:
            self.log(self.t("pick_image"), "bad")
            return
        path = self.selected_image
        self._send_job(self.t("print"), lambda: image_to_escpos(Image.open(path)))

    def mtg_print(self):
        if self.get_ip():                        # same check as everywhere else
            super().mtg_print()


def pick_font(root):
    """Use DejaVu Sans Mono like on Linux, or Consolas where it is missing.

    The shared GUI reads these names when it builds its widgets, so they are
    set on that module before the app is created.
    """
    families = set(tkinter.font.families(root))
    for family in ("DejaVu Sans Mono", "Consolas", "Cascadia Mono", "Courier New"):
        if family in families:
            break
    tg.FONT, tg.FONT_SMALL = (family, 10), (family, 9)
    tg.FONT_TITLE, tg.FONT_TAG = (family, 16, "bold"), (family, 9)


def main():
    root = tk.Tk()
    pick_font(root)
    ThermagullWin(root)
    root.mainloop()


if __name__ == "__main__":
    main()

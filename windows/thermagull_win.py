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

# Texts for the parts that only exist here (English + Danish), added to the
# shared table so the language button translates them too.
tg.STRINGS["en"].update({
    "title": "Thermagull for Windows", "tab_text": "Text", "tab_qr": "QR",
    "w_center": "Center", "w_bold": "Bold", "w_big": "Big", "w_cut": "Cut",
    "w_nothing": "Nothing to print", "w_sent": "Sent to the printer",
    "qr_type": "Type:", "qr_size": "Size:", "qr_data": "Data / SSID:",
    "qr_pass": "Wi-Fi password:", "qr_caption": "Caption (optional):",
    "qr_print": "Print QR", "qr_need": "Type the data (or Wi-Fi SSID) first",
    "move_queue": "Also use the new IP in this app",
})
tg.STRINGS["da"].update({
    "title": "Thermagull til Windows", "tab_text": "Tekst", "tab_qr": "QR",
    "w_center": "Centrér", "w_bold": "Fed", "w_big": "Stor", "w_cut": "Klip",
    "w_nothing": "Intet at printe", "w_sent": "Sendt til printeren",
    "qr_type": "Type:", "qr_size": "Størrelse:", "qr_data": "Data / SSID:",
    "qr_pass": "WiFi-adgangskode:", "qr_caption": "Overskrift (valgfri):",
    "qr_print": "Print QR", "qr_need": "Skriv data (eller WiFi-navn) først",
    "move_queue": "Brug også den nye IP i denne app",
})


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
    header (printer IP instead of queue name), the tab list, and every action
    that used the print queue - those send ESC/POS straight to the printer.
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

        self._build_text_tab(self.text_tab)
        self._build_images_tab(self.images_tab)      # inherited: the kept picture library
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

    def _send_job(self, title, make_bytes):
        """Build the ESC/POS bytes in the background and send them to the printer."""
        ip = self.get_ip()                       # logs a message if the IP is missing
        if ip:
            self.run_job(title, lambda: send(ip, make_bytes()),
                         lambda _: self.log(f"{title}: {self.t('w_sent')}", "good"))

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

    # -------------------------------------------------------------- Text tab
    def _build_text_tab(self, tab):
        self.text_center = tk.BooleanVar()
        self.text_bold = tk.BooleanVar()
        self.text_big = tk.BooleanVar()
        self.text_cut = tk.BooleanVar(value=True)
        self.text_box = tk.Text(tab, height=8, bg=PANEL, fg=FG, insertbackground=ACCENT,
                                relief="flat", highlightthickness=1, highlightbackground=BORDER,
                                font=tg.FONT, wrap="word", padx=8, pady=6)
        self.text_box.pack(fill="both", expand=True)
        opts = ttk.Frame(tab)
        opts.pack(fill="x", pady=8)
        for key, var in (("w_center", self.text_center), ("w_bold", self.text_bold),
                         ("w_big", self.text_big), ("w_cut", self.text_cut)):
            self.tr(self._check(opts, variable=var), key).pack(side="left", padx=(0, 12))
        button = self.tr(RoundedButton(opts, style="Accent.TButton", command=self.print_text), "print")
        button.pack(side="right")
        self.action_buttons.append(button)

    def print_text(self):
        content = self.text_box.get("1.0", "end-1c")
        if not content.strip():
            self.log(self.t("w_nothing"), "bad")
            return
        center, bold, big, cut = (self.text_center.get(), self.text_bold.get(),
                                  self.text_big.get(), self.text_cut.get())

        def make():
            receipt = escpos.Receipt()
            if center:
                receipt.center()
            if bold:
                receipt.bold(True)
            if big:
                receipt.size(2, 2)
            for row in content.split("\n"):
                receipt.line(row)
            receipt.bold(False).size(1, 1)
            if cut:
                receipt.cut()
            return receipt.bytes()
        self._send_job(self.t("print"), make)

    # ---------------------------------------------------------------- QR tab
    def _build_qr_tab(self, tab):
        self.qr_kind = tk.StringVar(value="url")
        self.qr_data = tk.StringVar()
        self.qr_title = tk.StringVar()
        self.qr_pass = tk.StringVar()
        self.qr_size = tk.StringVar(value="6")
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(0, 6))
        self.tr(ttk.Label(row), "qr_type").pack(side="left")
        self._menu(row, self.qr_kind, ["url", "text", "wifi"], width=8).pack(side="left", padx=6)
        self.tr(ttk.Label(row), "qr_size").pack(side="left", padx=(12, 4))
        self._menu(row, self.qr_size, [str(n) for n in range(3, 11)], width=4).pack(side="left")
        grid = ttk.Frame(tab)
        grid.pack(fill="x", pady=4)
        grid.columnconfigure(1, weight=1)
        for line, (key, var) in enumerate((("qr_data", self.qr_data), ("qr_pass", self.qr_pass),
                                           ("qr_caption", self.qr_title))):
            self.tr(ttk.Label(grid), key).grid(row=line, column=0, sticky="w", pady=3)
            self._entry(grid, textvariable=var).grid(row=line, column=1, sticky="we", padx=6, pady=3)
        button = self.tr(RoundedButton(tab, style="Accent.TButton", command=self.print_qr), "qr_print")
        button.pack(anchor="e", pady=8)
        self.action_buttons.append(button)

    def print_qr(self):
        kind = self.qr_kind.get()
        data = self.qr_data.get().strip()
        if not data:
            self.log(self.t("qr_need"), "bad")
            return
        payload = _wifi_payload(data, self.qr_pass.get()) if kind == "wifi" else data
        title = self.qr_title.get().strip()
        try:
            size = int(self.qr_size.get())
        except ValueError:
            size = 6

        def make():
            receipt = escpos.Receipt().center()
            if title:
                receipt.bold(True).line(title).bold(False).feed(1)
            receipt.qr(payload, module_size=size)
            if kind == "wifi":
                receipt.feed(1).line(data)         # show the network name under it
            receipt.cut()
            return receipt.bytes()
        self._send_job(self.t("qr_print"), make)


def _wifi_payload(ssid, password, auth="WPA"):
    """Build the Wi-Fi QR string, escaping the special characters."""
    def esc(value):
        for ch in (chr(92), ';', ',', ':', '"'):      # backslash first
            value = value.replace(ch, chr(92) + ch)
        return value
    kind = "nopass" if not password else auth
    pw = "" if not password else f"P:{esc(password)};"
    return f"WIFI:T:{kind};S:{esc(ssid)};{pw};"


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

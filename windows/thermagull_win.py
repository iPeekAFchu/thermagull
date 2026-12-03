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

# Reuse the Linux app's colours and rounded button so the two look alike
BG, PANEL, FG, DIM, ACCENT = tg.BG, tg.PANEL, tg.FG, tg.DIM, tg.ACCENT
HEADER_BG, BORDER, HOVER, GOLD = tg.HEADER_BG, tg.BORDER, tg.HOVER, tg.GOLD
ACCENT_HI = tg.ACCENT_HI
FONT, FONT_SMALL = tg.FONT, tg.FONT_SMALL
RoundedButton = tg.RoundedButton
HAS_CTK, ctk = tg.HAS_CTK, tg.ctk

PORT = 9100
CONFIG_FILE = Path.home() / ".thermagull-win.json"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def load_config():
    try:
        return json.loads(CONFIG_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_config(data):
    try:
        CONFIG_FILE.write_text(json.dumps(data, indent=2))
    except OSError:
        pass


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
# The app
# ---------------------------------------------------------------------------
class ThermagullWin:
    MAX_WIDTH = 1000                # content never gets wider than this (pixels)

    def __init__(self, root):
        self.root = root
        self.config = load_config()
        self.jobs = queuelib.Queue()
        self.busy = False

        root.title("Thermagull for Windows")
        root.configure(bg=BG)
        root.geometry("900x720")
        root.minsize(720, 560)
        if HAS_CTK:
            try:
                ctk.set_appearance_mode("dark")
            except Exception:
                pass
        self._pick_font()
        self._style()

        self.ip_var = tk.StringVar(value=self.config.get("ip", ""))
        self.devid_var = tk.StringVar(value=self.config.get("device_id", "local"))
        self.status_var = tk.StringVar(value="-")

        self._build_header()
        self._build_tabs()
        self._build_log()
        self._pad = 12
        root.bind("<Configure>", self._fit_width)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self._poll_jobs)

    # ---------------------------------------------------------------- look
    def _pick_font(self):
        """Use DejaVu Sans Mono like the Linux app, or Consolas where it is missing.

        Windows does not ship DejaVu, and Tk then falls back to a proportional
        font. The shared RoundedButton reads tg.FONT when a button is made, so
        the choice is written back to that module too.
        """
        global FONT, FONT_SMALL
        import tkinter.font as tkfont
        families = set(tkfont.families(self.root))
        for family in ("DejaVu Sans Mono", "Consolas", "Cascadia Mono", "Courier New"):
            if family in families:
                break
        FONT, FONT_SMALL = (family, 10), (family, 9)
        tg.FONT, tg.FONT_SMALL = FONT, FONT_SMALL

    def _fit_width(self, event=None):
        """Keep the content at most MAX_WIDTH wide, centred in a big window."""
        if event is not None and event.widget is not self.root:
            return
        pad = max(12, (self.root.winfo_width() - self.MAX_WIDTH) // 2)
        if pad != self._pad:
            self._pad = pad
            self.nb.pack_configure(padx=pad)
            self.log_frame.pack_configure(padx=pad - 12)

    def _style(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", background=BG, foreground=FG, fieldbackground=PANEL,
                        bordercolor=BORDER, font=FONT)
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=FG)
        style.configure("Dim.TLabel", background=BG, foreground=DIM)
        style.configure("Title.TLabel", background=HEADER_BG, foreground=ACCENT,
                        font=(FONT[0], 16, "bold"))
        style.configure("Header.TFrame", background=HEADER_BG)
        style.configure("Header.TLabel", background=HEADER_BG, foreground=FG)
        style.configure("Panel.TLabelframe", background=BG, bordercolor=GOLD,
                        relief="solid", borderwidth=1)
        style.configure("Panel.TLabelframe.Label", background=BG, foreground=GOLD,
                        font=(FONT[0], 10, "bold"))
        style.configure("TEntry", foreground=FG, insertcolor=ACCENT, fieldbackground=PANEL,
                        bordercolor=BORDER, padding=4)
        style.configure("TCombobox", foreground=FG, arrowcolor=ACCENT, padding=4)
        style.map("TCombobox", fieldbackground=[("readonly", PANEL)], foreground=[("readonly", FG)])
        style.configure("TCheckbutton", background=BG, foreground=FG)
        style.map("TCheckbutton", background=[("active", BG)])
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=BG, foreground=DIM, padding=(16, 7), borderwidth=0)
        style.map("TNotebook.Tab", background=[("selected", PANEL)],
                  foreground=[("selected", ACCENT), ("active", FG)])

    # Rounded input helpers (CustomTkinter when available, else plain ttk)
    def _entry(self, parent, textvariable=None, width=None, show=None):
        if HAS_CTK:
            try:
                kw = dict(textvariable=textvariable, fg_color=PANEL, border_color=BORDER,
                          text_color=FG, corner_radius=6, height=28, bg_color=BG)
                if show:
                    kw["show"] = show
                if width:
                    kw["width"] = int(width * 7 + 16)
                return ctk.CTkEntry(parent, **kw)
            except Exception:
                pass
        kw = dict(textvariable=textvariable)
        if width:
            kw["width"] = width
        if show:
            kw["show"] = show
        return ttk.Entry(parent, **kw)

    def _menu(self, parent, variable, values, width=None, command=None):
        if HAS_CTK:
            try:
                return ctk.CTkOptionMenu(parent, variable=variable, values=list(values) or ["-"],
                                         command=command, fg_color=PANEL, button_color=ACCENT,
                                         button_hover_color=ACCENT_HI, text_color=FG, corner_radius=6,
                                         height=28, bg_color=BG, dropdown_fg_color=PANEL,
                                         dropdown_text_color=FG, dropdown_hover_color=HOVER,
                                         width=int((width or 16) * 7 + 16))
            except Exception:
                pass
        combo = ttk.Combobox(parent, textvariable=variable, values=list(values), state="readonly")
        if width:
            combo.configure(width=width)
        if command:
            combo.bind("<<ComboboxSelected>>", lambda e: command(variable.get()))
        return combo

    def _check(self, parent, text, variable):
        if HAS_CTK:
            try:
                return ctk.CTkCheckBox(parent, text=text, variable=variable, fg_color=ACCENT,
                                       hover_color=ACCENT_HI, text_color=FG, checkmark_color=HEADER_BG,
                                       corner_radius=5, bg_color=BG)
            except Exception:
                pass
        return ttk.Checkbutton(parent, text=text, variable=variable)

    # -------------------------------------------------------------- header
    def _build_header(self):
        top = ttk.Frame(self.root, style="Header.TFrame", padding=(16, 10))
        top.pack(fill="x")
        ttk.Label(top, text="Thermagull", style="Title.TLabel").pack(side="left")
        ttk.Label(top, text="  Windows - direct print", style="Header.TLabel").pack(side="left")
        ttk.Label(top, text="Device ID:", style="Header.TLabel").pack(side="left", padx=(24, 4))
        self._entry(top, textvariable=self.devid_var, width=10).pack(side="left")
        ttk.Label(top, text="Printer IP:", style="Header.TLabel").pack(side="left", padx=(16, 4))
        self._entry(top, textvariable=self.ip_var, width=16).pack(side="left")
        tk.Frame(self.root, background=GOLD, height=1).pack(fill="x")

    def _build_tabs(self):
        nb = self.nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=12, pady=8)
        self.text_tab = ttk.Frame(nb, padding=10)
        self.image_tab = ttk.Frame(nb, padding=10)
        self.qr_tab = ttk.Frame(nb, padding=10)
        self.mtg_tab = ttk.Frame(nb, padding=10)
        self.status_tab = ttk.Frame(nb, padding=10)
        nb.add(self.text_tab, text="Text")
        nb.add(self.image_tab, text="Image")
        nb.add(self.qr_tab, text="QR")
        nb.add(self.mtg_tab, text="MTG tokens")
        nb.add(self.status_tab, text="Status")
        self._build_text_tab(self.text_tab)
        self._build_image_tab(self.image_tab)
        self._build_qr_tab(self.qr_tab)
        self._build_mtg_tab(self.mtg_tab)
        self._build_status_tab(self.status_tab)

    def _build_log(self):
        frame = self.log_frame = ttk.Frame(self.root, padding=(12, 0, 12, 10))
        frame.pack(fill="x")
        ttk.Label(frame, text="Log", style="Dim.TLabel").pack(anchor="w")
        self.log_box = tk.Text(frame, height=5, bg=PANEL, fg=FG, relief="flat", font=FONT_SMALL,
                               wrap="word", highlightthickness=1, highlightbackground=BORDER,
                               padx=8, pady=6)
        self.log_box.pack(fill="x")
        self.log_box.tag_configure("bad", foreground=tg.BAD)
        self.log_box.tag_configure("good", foreground=tg.GOOD)
        self.log_box.configure(state="disabled")

    def log(self, text, tag=None):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text.rstrip("\n") + "\n", tag)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    # ------------------------------------------------- background job runner
    def get_ip(self):
        ip = self.ip_var.get().strip()
        if not ip:
            self.log("Type the printer IP at the top first", "bad")
        return ip

    def run_job(self, title, work, done=None):
        if self.busy:
            return
        self.busy = True
        self.log(f"> {title}...")

        def worker():
            try:
                result, error = work(), None
            except Exception as exc:
                result, error = None, exc
            self.jobs.put((title, result, error, done))
        threading.Thread(target=worker, daemon=True).start()

    def _poll_jobs(self):
        try:
            while True:
                title, result, error, done = self.jobs.get_nowait()
                self.busy = False
                if error is not None:
                    self.log(f"{title}: failed: {error}", "bad")
                else:
                    if done:
                        done(result)
                    else:
                        self.log(f"{title}: done", "good")
        except queuelib.Empty:
            pass
        self.root.after(100, self._poll_jobs)

    # -------------------------------------------------------------- Text tab
    def _build_text_tab(self, tab):
        self.text_center = tk.BooleanVar()
        self.text_bold = tk.BooleanVar()
        self.text_big = tk.BooleanVar()
        self.text_cut = tk.BooleanVar(value=True)
        self.text_box = tk.Text(tab, height=8, bg=PANEL, fg=FG, insertbackground=ACCENT,
                                relief="flat", highlightthickness=1, highlightbackground=BORDER,
                                font=FONT, wrap="word", padx=8, pady=6)
        self.text_box.pack(fill="both", expand=True)
        opts = ttk.Frame(tab)
        opts.pack(fill="x", pady=8)
        self._check(opts, "Center", self.text_center).pack(side="left", padx=(0, 12))
        self._check(opts, "Bold", self.text_bold).pack(side="left", padx=(0, 12))
        self._check(opts, "Big", self.text_big).pack(side="left", padx=(0, 12))
        self._check(opts, "Cut", self.text_cut).pack(side="left", padx=(0, 12))
        RoundedButton(opts, text="Print", style="Accent.TButton", command=self.print_text).pack(side="right")

    def print_text(self):
        ip = self.get_ip()
        if not ip:
            return
        content = self.text_box.get("1.0", "end-1c")
        if not content.strip():
            self.log("Nothing to print", "bad")
            return

        def work():
            receipt = escpos.Receipt()
            if self.text_center.get():
                receipt.center()
            if self.text_bold.get():
                receipt.bold(True)
            if self.text_big.get():
                receipt.size(2, 2)
            for row in content.split("\n"):
                receipt.line(row)
            receipt.bold(False).size(1, 1)
            if self.text_cut.get():
                receipt.cut()
            send(ip, receipt.bytes())
        self.run_job("Print text", work)

    # ------------------------------------------------------------- Image tab
    def _build_image_tab(self, tab):
        self.image_path = tk.StringVar()
        self.image_cut = tk.BooleanVar(value=True)
        row = ttk.Frame(tab)
        row.pack(fill="x")
        ttk.Label(row, text="File:").pack(side="left")
        self._entry(row, textvariable=self.image_path, width=40).pack(side="left", fill="x", expand=True, padx=6)
        RoundedButton(row, text="Browse...", command=self.choose_image).pack(side="left")
        opts = ttk.Frame(tab)
        opts.pack(fill="x", pady=8)
        self._check(opts, "Cut", self.image_cut).pack(side="left")
        RoundedButton(opts, text="Print", style="Accent.TButton", command=self.print_image).pack(side="right")
        self.image_preview = tk.Label(tab, bg="#0d1016", fg=DIM, text="(no image)")
        self.image_preview.pack(fill="both", expand=True, pady=(8, 0))
        self._image_ref = None

    def choose_image(self):
        path = filedialog.askopenfilename(
            filetypes=[("Images", "*.png *.gif *.jpg *.jpeg *.bmp *.webp *.tif *.tiff"), ("All files", "*")])
        if path:
            self.image_path.set(path)
            try:
                img = ImageOps.exif_transpose(Image.open(path))
                img.thumbnail((360, 360))
                tmp = Path(core.thumbs_dir()) / "win-preview.png"
                img.save(tmp)
                self._image_ref = tk.PhotoImage(file=str(tmp))
                self.image_preview.configure(image=self._image_ref, text="")
            except Exception:
                self.image_preview.configure(image="", text="(cannot preview)")

    def print_image(self):
        ip = self.get_ip()
        if not ip:
            return
        path = self.image_path.get().strip()
        if not path:
            self.log("Choose an image first", "bad")
            return
        cut = self.image_cut.get()

        def work():
            send(ip, image_to_escpos(Image.open(path), cut=cut))
        self.run_job("Print image", work)

    # ---------------------------------------------------------------- QR tab
    def _build_qr_tab(self, tab):
        self.qr_kind = tk.StringVar(value="url")
        self.qr_data = tk.StringVar()
        self.qr_title = tk.StringVar()
        self.qr_pass = tk.StringVar()
        self.qr_size = tk.StringVar(value="6")
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(0, 6))
        ttk.Label(row, text="Type:").pack(side="left")
        self._menu(row, self.qr_kind, ["url", "text", "wifi"], width=8).pack(side="left", padx=6)
        ttk.Label(row, text="Size:").pack(side="left", padx=(12, 4))
        self._menu(row, self.qr_size, [str(n) for n in range(3, 11)], width=4).pack(side="left")
        grid = ttk.Frame(tab)
        grid.pack(fill="x", pady=4)
        grid.columnconfigure(1, weight=1)
        ttk.Label(grid, text="Data / SSID:").grid(row=0, column=0, sticky="w", pady=3)
        self._entry(grid, textvariable=self.qr_data).grid(row=0, column=1, sticky="we", padx=6, pady=3)
        ttk.Label(grid, text="Wi-Fi password:").grid(row=1, column=0, sticky="w", pady=3)
        self._entry(grid, textvariable=self.qr_pass).grid(row=1, column=1, sticky="we", padx=6, pady=3)
        ttk.Label(grid, text="Caption (optional):").grid(row=2, column=0, sticky="w", pady=3)
        self._entry(grid, textvariable=self.qr_title).grid(row=2, column=1, sticky="we", padx=6, pady=3)
        RoundedButton(tab, text="Print QR", style="Accent.TButton", command=self.print_qr).pack(anchor="e", pady=8)

    def print_qr(self):
        ip = self.get_ip()
        if not ip:
            return
        kind = self.qr_kind.get()
        data = self.qr_data.get().strip()
        if not data:
            self.log("Type the data (or Wi-Fi SSID) first", "bad")
            return
        if kind == "wifi":
            payload = _wifi_payload(data, self.qr_pass.get())
        else:
            payload = data
        title = self.qr_title.get().strip()
        try:
            size = int(self.qr_size.get())
        except ValueError:
            size = 6

        def work():
            receipt = escpos.Receipt().center()
            if title:
                receipt.bold(True).line(title).bold(False).feed(1)
            receipt.qr(payload, module_size=size)
            if kind == "wifi":
                receipt.feed(1).line(data)         # show the network name under it
            receipt.cut()
            send(ip, receipt.bytes())
        self.run_job("Print QR", work)

    # ------------------------------------------------------------- MTG tab
    def _build_mtg_tab(self, tab):
        if not core.mtg_available():
            ttk.Label(tab, text="MTG tokens need Pillow (bundled in the .exe).",
                      style="Dim.TLabel").pack(anchor="w", pady=20)
            return
        self.mtg_name = tk.StringVar()
        self.mtg_type = tk.StringVar()
        self.mtg_pt = tk.StringVar()
        self.mtg_color = tk.StringVar(value="White")
        self.mtg_art = tk.StringVar()
        self.mtg_copies = tk.StringVar(value="1")
        self.mtg_cut = tk.BooleanVar(value=True)
        self.mtg_preset = tk.StringVar()

        top = ttk.Frame(tab)
        top.pack(fill="x")
        ttk.Label(top, text="Ready-made token:").pack(side="left")
        self._menu(top, self.mtg_preset, core.mtg_presets(), width=14).pack(side="left", padx=6)
        RoundedButton(top, text="Use", style="Accent.TButton", command=self.mtg_load_preset).pack(side="left")
        RoundedButton(top, text="Symbols...", command=self.mtg_symbols).pack(side="right")

        form = ttk.LabelFrame(tab, text="Token", style="Panel.TLabelframe", padding=10)
        form.pack(fill="x", pady=8)
        form.columnconfigure(1, weight=1)

        def field(row, label, var):
            ttk.Label(form, text=label, width=14, anchor="e").grid(row=row, column=0, sticky="e", pady=3, padx=(0, 8))
            self._entry(form, textvariable=var).grid(row=row, column=1, sticky="we", pady=3)

        field(0, "Name", self.mtg_name)
        field(1, "Type line", self.mtg_type)
        ttk.Label(form, text="Power/Tough.", width=14, anchor="e").grid(row=2, column=0, sticky="e", pady=3, padx=(0, 8))
        ptc = ttk.Frame(form)
        ptc.grid(row=2, column=1, sticky="we", pady=3)
        self._entry(ptc, textvariable=self.mtg_pt, width=8).pack(side="left")
        ttk.Label(ptc, text="Color").pack(side="left", padx=(16, 6))
        self._menu(ptc, self.mtg_color, core.mtg_colors(), width=11).pack(side="left")
        ttk.Label(form, text="Rules text", width=14, anchor="e").grid(row=3, column=0, sticky="ne", pady=3, padx=(0, 8))
        self.mtg_text = tk.Text(form, height=3, bg=PANEL, fg=FG, insertbackground=ACCENT, relief="flat",
                                highlightthickness=1, highlightbackground=BORDER, font=FONT_SMALL,
                                wrap="word", padx=6, pady=6)
        self.mtg_text.grid(row=3, column=1, sticky="we", pady=3)
        # Symbol picker (drawn symbols)
        ttk.Label(form, text="Symbols", width=14, anchor="e").grid(row=4, column=0, sticky="ne", pady=(4, 2), padx=(0, 8))
        palette = ttk.Frame(form)
        palette.grid(row=4, column=1, sticky="we", pady=(4, 2))
        self._sym_refs = []
        for i, code in enumerate(["{T}", "{Q}", "{W}", "{U}", "{B}", "{R}", "{G}", "{C}",
                                  "{X}", "{0}", "{1}", "{2}", "{3}", "{4}", "{5}", "{6}"]):
            self._mtg_symbol_button(palette, code).grid(row=i // 8, column=i % 8, padx=2, pady=2)
        # Art + copies
        artrow = ttk.Frame(form)
        artrow.grid(row=5, column=0, columnspan=2, sticky="we", pady=(8, 0))
        ttk.Label(artrow, text="Picture:").pack(side="left")
        self._entry(artrow, textvariable=self.mtg_art, width=28).pack(side="left", padx=6)
        RoundedButton(artrow, text="Browse...", command=self.mtg_choose_art).pack(side="left")

        actions = ttk.Frame(tab)
        actions.pack(fill="x")
        ttk.Label(actions, text="Copies:").pack(side="left")
        self._entry(actions, textvariable=self.mtg_copies, width=4).pack(side="left", padx=6)
        self._check(actions, "Cut between cards", self.mtg_cut).pack(side="left", padx=12)
        RoundedButton(actions, text="Print", style="Accent.TButton", command=self.mtg_print).pack(side="right", padx=(6, 0))
        RoundedButton(actions, text="Save PNG...", command=self.mtg_save).pack(side="right", padx=(6, 0))
        RoundedButton(actions, text="Preview", command=self.mtg_preview).pack(side="right", padx=(6, 0))
        self.mtg_canvas = tk.Label(tab, bg="#0d1016", fg=DIM, text="Press Preview to see the card")
        self.mtg_canvas.pack(fill="both", expand=True, pady=(8, 0))
        self._mtg_ref = None

    def _mtg_fields(self):
        return {"name": self.mtg_name.get(), "type_line": self.mtg_type.get(), "pt": self.mtg_pt.get(),
                "color": self.mtg_color.get(), "text": self.mtg_text.get("1.0", "end-1c"),
                "art": self.mtg_art.get()}

    def _mtg_copies(self):
        try:
            return max(1, int(self.mtg_copies.get()))
        except ValueError:
            return 1

    def mtg_load_preset(self):
        key = self.mtg_preset.get().strip()
        preset = core.mtg_preset(key) if key else None
        if not preset:
            return
        name, type_line, pt, color, text = preset
        self.mtg_name.set(name)
        self.mtg_type.set(type_line)
        self.mtg_pt.set(pt)
        self.mtg_color.set(color or "Colorless")
        self.mtg_text.delete("1.0", "end")
        self.mtg_text.insert("1.0", text)
        default = core.mtg_default_art(key)
        if default:
            self.mtg_art.set(str(default))
        self.mtg_preview()

    def mtg_choose_art(self):
        path = filedialog.askopenfilename(
            filetypes=[("Images", "*.png *.gif *.jpg *.jpeg *.bmp *.webp *.tif *.tiff"), ("All files", "*")])
        if path:
            self.mtg_art.set(path)

    def _mtg_symbol_button(self, parent, code):
        png = core.mtg_symbol_png(code)
        if png:
            try:
                image = tk.PhotoImage(file=str(png))
                self._sym_refs.append(image)
                chip = tk.Label(parent, image=image, bg=BG, cursor="hand2", bd=0)
                chip.bind("<Button-1>", lambda e, c=code: self._mtg_insert(c))
                return chip
            except tk.TclError:
                pass
        return RoundedButton(parent, text=code, style="Token.TButton",
                             command=lambda c=code: self._mtg_insert(c))

    def _mtg_insert(self, code):
        self.mtg_text.insert("insert", code)
        self.mtg_text.focus_set()

    def mtg_symbols(self):
        messagebox.showinfo("Mana symbols", core.mtg_symbols())

    def _mtg_show(self, png):
        try:
            img = tk.PhotoImage(file=str(png))
        except tk.TclError:
            return
        factor = max(1, (max(img.width(), img.height()) + 359) // 360)
        if factor > 1:
            img = img.subsample(factor, factor)
        self._mtg_ref = img
        self.mtg_canvas.configure(image=img, text="")

    def mtg_preview(self):
        if not self.mtg_name.get().strip():
            self.log("Give the token a name first", "bad")
            return
        out = Path(core.thumbs_dir()) / "win-mtg-preview.png"
        self.run_job("Preview", lambda: core.mtg_render_png(self._mtg_fields(), out),
                     lambda r: self._mtg_show(r))

    def mtg_print(self):
        ip = self.get_ip()
        if not ip:
            return
        if not self.mtg_name.get().strip():
            self.log("Give the token a name first", "bad")
            return
        fields, copies, cut = self._mtg_fields(), self._mtg_copies(), self.mtg_cut.get()
        # core.mtg_print(queue, ip, ...) -> with no CUPS queue it uses the ip we pass
        self.run_job("Print token", lambda: core.mtg_print(None, ip, fields, copies, cut),
                     lambda r: self.log(r[1], "good"))

    def mtg_save(self):
        if not self.mtg_name.get().strip():
            self.log("Give the token a name first", "bad")
            return
        path = filedialog.asksaveasfilename(defaultextension=".png", filetypes=[("PNG image", "*.png")])
        if path:
            self.run_job("Save PNG", lambda: core.mtg_render_png(self._mtg_fields(), path),
                         lambda r: self.log(f"Saved {Path(r).name}", "good"))

    # ------------------------------------------------------------- Status tab
    def _build_status_tab(self, tab):
        row = ttk.Frame(tab)
        row.pack(fill="x")
        RoundedButton(row, text="Check status", style="Accent.TButton", command=self.check_status).pack(side="left")
        ttk.Label(tab, textvariable=self.status_var, style="Dim.TLabel", justify="left").pack(anchor="w", pady=(12, 0))

    def check_status(self):
        ip = self.get_ip()
        if not ip:
            return
        devid = self.devid_var.get().strip() or "local"

        def work():
            return core.epos_status(ip, device_id=devid)

        def done(result):
            if not result.get("reachable"):
                self.status_var.set("No answer from the printer (ePOS). " + result.get("error", ""))
                self.log("Status: no answer", "bad")
                return
            if result.get("success") and not result.get("flags"):
                self.status_var.set("Everything OK")
            else:
                lines = [f"- {name}" for name, level in result.get("flags", [])]
                code = result.get("code", "")
                self.status_var.set(("Code: " + code + "\n" if code else "") + "\n".join(lines) or "OK")
            self.log("Status: checked", "good")
        self.run_job("Status", work, done)

    # -------------------------------------------------------------- close
    def on_close(self):
        save_config({"ip": self.ip_var.get().strip(), "device_id": self.devid_var.get().strip()})
        self.root.destroy()


def _wifi_payload(ssid, password, auth="WPA"):
    """Build the Wi-Fi QR string, escaping the special characters."""
    def esc(value):
        for ch in "\\;,:\"":
            value = value.replace(ch, "\\" + ch)
        return value
    kind = "nopass" if not password else auth
    pw = "" if not password else f"P:{esc(password)};"
    return f"WIFI:T:{kind};S:{esc(ssid)};{pw};"


def main():
    root = tk.Tk()
    ThermagullWin(root)
    root.mainloop()


if __name__ == "__main__":
    main()

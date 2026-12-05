#!/usr/bin/python3
"""
thermagull_gui.py - control panel and preview for the Thermagull receipt driver.

Three tabs:
  * Control panel: status, install / remove / change IP / repair,
    test receipt and the default options of the queue.
  * Preview: pick a file, see exactly how the receipt will look
    (it runs the real CUPS + Thermagull pipeline), then print it.
  * Printer: for TM-i "intelligent" printers (like the TM-T88V-i):
    live status (paper, cover, errors) via ePOS-Print, and the
    information tables from the printer's WebConfig pages.

Only the Python standard library + Tkinter is used. All the real work is in
thermagull_core.py; this file is just windows and buttons.
Slow jobs run in a background thread so the window never freezes.
"""

import base64
import json
import os
import queue
import re
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, ttk

# The AppImage starts Python in isolated mode (-I), which does not add this
# file's folder to the import path. Add it ourselves so thermagull_core is found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Bundled third-party packages (Pillow, CustomTkinter) live here in the AppImage
_vendor = Path(__file__).resolve().parent.parent / "vendor"
if _vendor.is_dir():
    sys.path.insert(0, str(_vendor))
import thermagull_core as core  # noqa: E402  (import after the path fix on purpose)

# CustomTkinter gives rounded dropdowns and text fields. It is optional: if it
# is not installed the app still runs, just with the plain (square) ttk fields.
# (In the AppImage it is bundled, like Pillow.)
try:
    import customtkinter as ctk  # noqa: E402
    ctk.set_appearance_mode("dark")
    HAS_CTK = True
except Exception:                  # not installed, or failed to load
    ctk = None
    HAS_CTK = False

# ---------------------------------------------------------------------------
# Texts in English (default) and Danish
# ---------------------------------------------------------------------------
STRINGS = {
    "en": {
        "title": "Thermagull - receipt printer control",
        "tab_control": "Control panel", "tab_preview": "Preview",
        "queue": "Queue:", "lang": "Dansk",
        "status": "Status", "refresh": "Refresh",
        "st_queue": "Queue", "st_ip": "Printer IP", "st_port": "Port 9100",
        "st_driver": "Driver files",
        "yes": "installed", "no": "not installed",
        "open": "answers", "closed": "no answer", "unknown": "-",
        "actions": "Install and fix", "ip": "Printer IP:",
        "install": "Install", "change_ip": "Change IP", "repair": "Repair",
        "remove": "Remove", "test": "Test receipt",
        "defaults": "Default options (for all jobs)", "save": "Save defaults",
        "file": "File:", "choose": "Choose file...", "no_file": "(no file chosen)",
        "job_opts": "Options for this print",
        "make_preview": "Make preview", "print": "Print",
        "log": "Log", "busy": "Working...", "done": "Done", "failed": "Failed",
        "bad_ip": "Please type a valid IP address", "bad_queue": "Invalid queue name",
        "pick_file": "Choose a file first",
        "info": "{mm} mm of paper, {cuts} cut(s)", "empty": "Nothing to print (page is blank)",
        "confirm_remove": "Remove the queue and the driver?",
        "CutMode": "Cut", "DitherMode": "Dithering", "TrimMode": "Trim blank paper",
        "PageSize": "Paper length",
        "tab_printer": "Printer",
        "live_status": "Live status (ePOS)", "check_now": "Check now",
        "auto_refresh": "Check every 10 s", "raw": "raw status", "device_id": "Device ID:",
        "err_DeviceNotFound": "Device ID not found: check Configuration > Device Admin > Device Registration > Printer in WebConfig",
        "st_ok": "Everything OK", "not_tm_i": "No answer from ePOS (not a TM-i printer, or wrong IP)",
        "info_title": "Printer information (WebConfig)", "wc_user": "User:", "wc_password": "Password:",
        "load_info": "Load info", "info_hint": "Default login is epson / epson. The password is only kept while the app is open.",
        "flag_no_response": "printer part not answering", "flag_print_success": "last job OK",
        "flag_drawer_kick": "cash drawer signal", "flag_offline": "offline",
        "flag_cover_open": "cover open", "flag_paper_feed": "feeding paper",
        "flag_panel_switch": "feed button held", "flag_mechanical_err": "mechanical error",
        "flag_autocutter_err": "cutter error", "flag_unrecover_err": "unrecoverable error",
        "flag_autorecover_err": "auto-recover error", "flag_receipt_near_end": "paper almost empty",
        "flag_receipt_end": "paper empty", "flag_buzzer": "buzzer", "flag_spooler_stopped": "spooler stopped",
        "login": "Log in", "logout": "Log out", "logged_in": "Logged in as {user}",
        "logged_out": "Not logged in", "need_login": "Log in to the printer first",
        "sub_status": "Status", "sub_info": "Info", "sub_settings": "Settings",
        "load_settings": "Load current settings", "save": "Save",
        "grp_admin": "Name and location", "Administrator": "Administrator", "Location": "Location",
        "grp_time": "Time and date", "TimeZone": "Time zone (hours from UTC)",
        "UseTimeServer": "Use time server", "TimeServer": "Time server",
        "sync_time": "Set to this PC's time and save",
        "grp_net": "Network (wired)", "IPAddressSettingMethod": "IP address", "IPAddress": "IP address",
        "SubnetMask": "Subnet mask", "Gateway": "Gateway", "APIPA": "APIPA",
        "DNSServerSettingMethod": "DNS server", "DNSServerIPAddress1": "DNS 1",
        "DNSServerIPAddress2": "DNS 2", "DNSServerIPAddress3": "DNS 3",
        "net_warning": "Careful: wrong network settings can make the printer unreachable (then it must be reset with its button).",
        "move_queue": "Also move the print queue to the new IP",
        "confirm_net": "Change the printer's network settings?\n\n{changes}\n\nIf something is wrong, the printer may become unreachable.",
        "no_changes": "Nothing changed",
        "grp_password": "WebConfig password", "new_password": "New password", "repeat_password": "Repeat",
        "pw_mismatch": "The two passwords are not the same", "change_password": "Change password",
        "confirm_password": "Change the printer's WebConfig password?\nWrite it down, there is no way to see it again.",
        "no_reboot": "Restart: the WebConfig API has no restart command. Turn the printer off and on.",
        "tab_images": "Images", "add_image": "Add image...", "del_image": "Delete",
        "no_images": "No pictures yet - add one with the button above.",
        "img_count": "{n} pictures in the library", "no_preview": "(no preview)",
        "confirm_del_image": "Delete this picture from the library?",
        "pick_image": "Choose a picture first", "added_image": "Added {name}",
        "rename": "Rename", "rename_prompt": "New name for this picture:",
        "renamed": "Renamed to {name}",
        "tab_text": "Text", "tab_qr": "QR",
        "w_cut": "Cut", "ed_bold": "B", "ed_underline": "U", "ed_invert": "Inv",
        "ed_normal": "Normal", "ed_big": "Big", "ed_huge": "Huge",
        "ed_left": "Left", "ed_center": "Center", "ed_right": "Right", "ed_clear": "Clear style",
        "ed_new": "New", "ed_open": "Open...", "ed_save": "Save", "ed_saveas": "Save as...",
        "ed_untitled": "(not saved as a note)", "ed_saved": "Saved {name}",
        "ed_opened": "Opened {name}", "ed_bad_file": "Could not read that note",
        "ed_confirm_new": "Clear the text and start a new note?",
        "w_nothing": "Nothing to print", "w_sent": "Sent to the printer",
        "w_no_tools": "The tools/ folder is missing, so this tab cannot print.",
        "text_hint": "Select text and press a button to style it (Ctrl+B bold, Ctrl+U "
                     "underline). Nothing selected = the whole line. Left/Center/Right "
                     "work on whole lines.",
        "qr_hint": "Pick what the code should do, fill in the fields, and print.",
        "qr_k_link": "Link", "qr_k_text": "Text", "qr_k_wifi": "Wi-Fi",
        "qr_k_email": "E-mail", "qr_k_phone": "Phone",
        "qr_link": "Web address", "qr_text": "Text", "qr_ssid": "Network name",
        "qr_pass": "Password", "qr_auth": "Security", "qr_hidden": "Hidden network",
        "qr_email": "E-mail address", "qr_phone": "Phone number",
        "qr_caption": "Heading (optional)", "qr_size": "Size",
        "qr_small": "Small", "qr_medium": "Medium", "qr_large": "Large",
        "qr_under": "Also print the content as text under the code",
        "qr_print": "Print QR", "qr_need": "Fill in the field first",
        "qr_need_pass": "This security type needs a password (or pick 'none')",
        "qr_encodes": "The code will contain:",
        "tab_mtg": "MTG tokens", "mtg_preset": "Ready-made token:",
        "mtg_use_preset": "Use", "mtg_custom": "(custom)",
        "mtg_name": "Name", "mtg_type": "Type line", "mtg_pt": "Power/Tough.",
        "mtg_color": "Color", "mtg_text": "Rules text",
        "mtg_art": "Picture (optional)", "mtg_file": "File:", "mtg_from_images": "From Images:",
        "mtg_copies": "Copies:", "mtg_cut": "Cut between cards",
        "mtg_preview": "Preview", "mtg_save": "Save PNG...", "mtg_symbols": "Symbols...",
        "mtg_browse": "Browse...", "mtg_copy": "Copy",
        "mtg_menu_label": "Ready-made tokens (click one):", "mtg_insert": "Symbols:",
        "mtg_set_default": "Set as this token's default", "mtg_clear_default": "Clear default",
        "mtg_default_set": "Default picture set for {name}",
        "mtg_default_cleared": "Default picture removed for {name}",
        "mtg_need_preset": "Pick a ready-made token first", "mtg_need_pic": "Choose a picture first",
        "mtg_details": "Token", "mtg_preview_title": "Preview",
        "mtg_hint": "Click a token above, or fill in your own below.",
        "mtg_preview_empty": "Press Preview to see the card",
        "mtg_command": "Command (run it yourself in a terminal):",
        "mtg_need_name": "Give the token a name first",
        "mtg_no_pillow": "MTG tokens need Pillow. It is bundled in the AppImage; "
                         "on a plain Python install run: sudo dnf install python3-pillow",
        "mtg_saved": "Saved {name}", "mtg_symbols_title": "Mana symbols",
    },
    "da": {
        "title": "Thermagull - styring af bonprinter",
        "tab_control": "Kontrolpanel", "tab_preview": "Preview",
        "queue": "Kø:", "lang": "English",
        "status": "Status", "refresh": "Opdatér",
        "st_queue": "Kø", "st_ip": "Printer-IP", "st_port": "Port 9100",
        "st_driver": "Driverfiler",
        "yes": "installeret", "no": "ikke installeret",
        "open": "svarer", "closed": "svarer ikke", "unknown": "-",
        "actions": "Installér og ret", "ip": "Printer-IP:",
        "install": "Installér", "change_ip": "Skift IP", "repair": "Reparér",
        "remove": "Fjern", "test": "Testbon",
        "defaults": "Standardindstillinger (for alle job)", "save": "Gem standarder",
        "file": "Fil:", "choose": "Vælg fil...", "no_file": "(ingen fil valgt)",
        "job_opts": "Indstillinger for dette print",
        "make_preview": "Lav preview", "print": "Print",
        "log": "Log", "busy": "Arbejder...", "done": "Færdig", "failed": "Fejlede",
        "bad_ip": "Skriv en gyldig IP-adresse", "bad_queue": "Ugyldigt kønavn",
        "pick_file": "Vælg en fil først",
        "info": "{mm} mm papir, {cuts} klip", "empty": "Intet at printe (siden er tom)",
        "confirm_remove": "Fjern køen og driveren?",
        "CutMode": "Klip", "DitherMode": "Rastering", "TrimMode": "Fjern tomt papir",
        "PageSize": "Papirlængde",
        "tab_printer": "Printer",
        "live_status": "Live-status (ePOS)", "check_now": "Tjek nu",
        "auto_refresh": "Tjek hver 10. sek.", "raw": "rå status", "device_id": "Enheds-ID:",
        "err_DeviceNotFound": "Enheds-ID findes ikke: se Configuration > Device Admin > Device Registration > Printer i WebConfig",
        "st_ok": "Alt OK", "not_tm_i": "Intet svar fra ePOS (ikke en TM-i-printer, eller forkert IP)",
        "info_title": "Printerinfo (WebConfig)", "wc_user": "Bruger:", "wc_password": "Adgangskode:",
        "load_info": "Hent info", "info_hint": "Standard-login er epson / epson. Adgangskoden huskes kun, mens appen er åben.",
        "flag_no_response": "printerdelen svarer ikke", "flag_print_success": "sidste job OK",
        "flag_drawer_kick": "pengeskuffe-signal", "flag_offline": "offline",
        "flag_cover_open": "låget er åbent", "flag_paper_feed": "fremfører papir",
        "flag_panel_switch": "fremføringsknap holdes nede", "flag_mechanical_err": "mekanisk fejl",
        "flag_autocutter_err": "fejl i kniven", "flag_unrecover_err": "alvorlig fejl",
        "flag_autorecover_err": "fejl (retter sig selv)", "flag_receipt_near_end": "papir næsten tomt",
        "flag_receipt_end": "papir tomt", "flag_buzzer": "buzzer", "flag_spooler_stopped": "køen er stoppet",
        "login": "Log ind", "logout": "Log ud", "logged_in": "Logget ind som {user}",
        "logged_out": "Ikke logget ind", "need_login": "Log ind på printeren først",
        "sub_status": "Status", "sub_info": "Info", "sub_settings": "Indstillinger",
        "load_settings": "Hent nuværende indstillinger", "save": "Gem",
        "grp_admin": "Navn og placering", "Administrator": "Administrator", "Location": "Placering",
        "grp_time": "Tid og dato", "TimeZone": "Tidszone (timer fra UTC)",
        "UseTimeServer": "Brug tidsserver", "TimeServer": "Tidsserver",
        "sync_time": "Sæt til denne PC's tid og gem",
        "grp_net": "Netværk (kabel)", "IPAddressSettingMethod": "IP-adresse", "IPAddress": "IP-adresse",
        "SubnetMask": "Subnetmaske", "Gateway": "Gateway", "APIPA": "APIPA",
        "DNSServerSettingMethod": "DNS-server", "DNSServerIPAddress1": "DNS 1",
        "DNSServerIPAddress2": "DNS 2", "DNSServerIPAddress3": "DNS 3",
        "net_warning": "Pas på: forkerte netværksindstillinger kan gøre printeren uopnåelig (så skal den nulstilles med knappen).",
        "move_queue": "Flyt også printkøen til den nye IP",
        "confirm_net": "Ændre printerens netværksindstillinger?\n\n{changes}\n\nEr noget forkert, kan printeren blive uopnåelig.",
        "no_changes": "Intet ændret",
        "grp_password": "WebConfig-adgangskode", "new_password": "Ny adgangskode", "repeat_password": "Gentag",
        "pw_mismatch": "De to adgangskoder er ikke ens", "change_password": "Skift adgangskode",
        "confirm_password": "Skift printerens WebConfig-adgangskode?\nSkriv den ned, den kan ikke ses igen.",
        "no_reboot": "Genstart: WebConfig API'et har ingen genstart-kommando. Sluk og tænd printeren.",
        "tab_images": "Billeder", "add_image": "Tilføj billede...", "del_image": "Slet",
        "no_images": "Ingen billeder endnu - tilføj et med knappen ovenfor.",
        "img_count": "{n} billeder i biblioteket", "no_preview": "(ingen forhåndsvisning)",
        "confirm_del_image": "Slet dette billede fra biblioteket?",
        "pick_image": "Vælg et billede først", "added_image": "Tilføjede {name}",
        "rename": "Omdøb", "rename_prompt": "Nyt navn til billedet:",
        "renamed": "Omdøbt til {name}",
        "tab_text": "Tekst", "tab_qr": "QR",
        "w_cut": "Klip", "ed_bold": "F", "ed_underline": "U", "ed_invert": "Inv",
        "ed_normal": "Normal", "ed_big": "Stor", "ed_huge": "Kæmpe",
        "ed_left": "Venstre", "ed_center": "Midt", "ed_right": "Højre", "ed_clear": "Ryd stil",
        "ed_new": "Ny", "ed_open": "Åbn...", "ed_save": "Gem", "ed_saveas": "Gem som...",
        "ed_untitled": "(ikke gemt som note)", "ed_saved": "Gemte {name}",
        "ed_opened": "Åbnede {name}", "ed_bad_file": "Kunne ikke læse noten",
        "ed_confirm_new": "Ryd teksten og start en ny note?",
        "w_nothing": "Intet at printe", "w_sent": "Sendt til printeren",
        "w_no_tools": "Mappen tools/ mangler, så denne fane kan ikke printe.",
        "text_hint": "Markér tekst og tryk på en knap for at style den (Ctrl+B fed, Ctrl+U "
                     "understreget). Intet markeret = hele linjen. Venstre/Midt/Højre "
                     "gælder hele linjer.",
        "qr_hint": "Vælg hvad koden skal gøre, udfyld felterne, og print.",
        "qr_k_link": "Link", "qr_k_text": "Tekst", "qr_k_wifi": "WiFi",
        "qr_k_email": "E-mail", "qr_k_phone": "Telefon",
        "qr_link": "Webadresse", "qr_text": "Tekst", "qr_ssid": "Netværksnavn",
        "qr_pass": "Adgangskode", "qr_auth": "Sikkerhed", "qr_hidden": "Skjult netværk",
        "qr_email": "E-mailadresse", "qr_phone": "Telefonnummer",
        "qr_caption": "Overskrift (valgfri)", "qr_size": "Størrelse",
        "qr_small": "Lille", "qr_medium": "Mellem", "qr_large": "Stor",
        "qr_under": "Print også indholdet som tekst under koden",
        "qr_print": "Print QR", "qr_need": "Udfyld feltet først",
        "qr_need_pass": "Denne sikkerhedstype kræver en adgangskode (eller vælg 'none')",
        "qr_encodes": "Koden kommer til at indeholde:",
        "tab_mtg": "MTG-tokens", "mtg_preset": "Færdig token:",
        "mtg_use_preset": "Brug", "mtg_custom": "(egen)",
        "mtg_name": "Navn", "mtg_type": "Typelinje", "mtg_pt": "Styrke/Udh.",
        "mtg_color": "Farve", "mtg_text": "Regeltekst",
        "mtg_art": "Billede (valgfrit)", "mtg_file": "Fil:", "mtg_from_images": "Fra Billeder:",
        "mtg_copies": "Antal:", "mtg_cut": "Klip mellem kort",
        "mtg_preview": "Forhåndsvis", "mtg_save": "Gem PNG...", "mtg_symbols": "Symboler...",
        "mtg_browse": "Gennemse...", "mtg_copy": "Kopiér",
        "mtg_menu_label": "Færdige tokens (klik på én):", "mtg_insert": "Symboler:",
        "mtg_set_default": "Sæt som denne tokens standard", "mtg_clear_default": "Fjern standard",
        "mtg_default_set": "Standardbillede sat for {name}",
        "mtg_default_cleared": "Standardbillede fjernet for {name}",
        "mtg_need_preset": "Vælg en færdig token først", "mtg_need_pic": "Vælg et billede først",
        "mtg_details": "Token", "mtg_preview_title": "Forhåndsvisning",
        "mtg_hint": "Klik på en token ovenfor, eller lav din egen nedenfor.",
        "mtg_preview_empty": "Tryk Forhåndsvis for at se kortet",
        "mtg_command": "Kommando (kør den selv i en terminal):",
        "mtg_need_name": "Giv tokenet et navn først",
        "mtg_no_pillow": "MTG-tokens kræver Pillow. Det er med i AppImage'en; "
                         "på en almindelig Python-installation: sudo dnf install python3-pillow",
        "mtg_saved": "Gemte {name}", "mtg_symbols_title": "Mana-symboler",
    },
}

# Dark "harbor at night" colors.
# BG = night sky, PANEL = a lit cabin window, ACCENT = the lighthouse beam.
BG, PANEL, FG, DIM, ACCENT, GOOD, BAD = (
    "#10151d", "#1b2230", "#e2e8f2", "#8792a6", "#f0a830", "#7fd49a", "#e8695f")
# A few more shades used only for the paint job (header band, borders, hovers).
HEADER_BG = "#0b0f16"       # a darker band for the top of the window
BORDER = "#2b3444"          # thin edges around panels and fields
HOVER = "#273041"           # button background on hover
ACCENT_HI = "#ffc15a"       # brighter amber when a primary button is hovered
ACCENT2 = "#5fb3c4"         # a cool teal second accent (the sea)

# Magic: The Gathering flavour. The amber accent doubles as the gold of a card
# frame; the five mana colors are tuned to read on the dark theme (black mana
# is shown as a muted purple, white as warm parchment).
GOLD = "#c7a24a"            # card-border gold, for panel edges and frame lines
MANA_W = "#e9e1c3"          # white
MANA_U = "#3d8fd1"          # blue
MANA_B = "#9a84c7"          # black (muted purple so it shows on dark)
MANA_R = "#d85a4f"          # red
MANA_G = "#5faa63"          # green
MANA = (MANA_W, MANA_U, MANA_B, MANA_R, MANA_G)

FONT = ("DejaVu Sans Mono", 10)     # keeps the terminal look; Tk substitutes if missing
FONT_SMALL = ("DejaVu Sans Mono", 9)
FONT_TITLE = ("DejaVu Sans Mono", 16, "bold")
FONT_TAG = ("DejaVu Sans Mono", 9)

# ---------------------------------------------------------------------------
# A rounded button. Tkinter's ttk buttons are flat rectangles, so this draws a
# rounded pill on a Canvas instead. It mimics the little bit of the ttk.Button
# API the rest of this file uses - configure(text=/style=/command=), state(),
# pack(), grid() - so it is a drop-in replacement.
# ---------------------------------------------------------------------------
BTN_STYLES = {
    # style name        fill     text        hover       font small?  bold   pad
    "TButton":        (PANEL,  FG,       HOVER,     False, False, (12, 6)),
    "Accent.TButton": (ACCENT, HEADER_BG, ACCENT_HI, False, True,  (14, 7)),
    "Token.TButton":  (PANEL,  FG,       HOVER,     True,  False, (10, 5)),
    "TokenOn.TButton": (ACCENT, HEADER_BG, ACCENT_HI, True,  True,  (10, 5)),
    # Tabs: the unselected pill is BG (so it looks like plain text), the
    # selected one is a PANEL pill with amber text.
    "Tab.TButton":    (BG,     DIM,      HOVER,     False, False, (16, 7)),
    "TabOn.TButton":  (PANEL,  ACCENT,   PANEL,     False, True,  (16, 7)),
}


class RoundedButton(tk.Canvas):
    def __init__(self, parent, text="", command=None, style="TButton",
                 width=None, bg=BG, **kwargs):
        super().__init__(parent, highlightthickness=0, bd=0, bg=bg, takefocus=1)
        self._text = text
        self._command = command
        self._min_chars = width            # ttk width is in characters
        self._disabled = False
        self._hover = False
        self._set_style(style)
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self.bind("<space>", self._on_click)
        self.bind("<Return>", self._on_click)
        self._measure()

    # --- ttk-like API ------------------------------------------------------
    def configure(self, cnf=None, **kw):
        if "text" in kw:
            self._text = kw.pop("text")
        if "command" in kw:
            self._command = kw.pop("command")
        if "style" in kw:
            self._set_style(kw.pop("style"))
        if cnf or kw:
            super().configure(cnf or {}, **kw)
        self._measure()
        return self
    config = configure

    def state(self, spec=None):
        for item in (spec or []):
            if item == "disabled":
                self._disabled = True
            elif item == "!disabled":
                self._disabled = False
        self._draw()
        return ("disabled",) if self._disabled else ()

    # --- internals ---------------------------------------------------------
    def _set_style(self, style):
        fill, fg, hover, small, bold, pad = BTN_STYLES.get(style, BTN_STYLES["TButton"])
        self._fill, self._fg, self._hover_fill, self._pad = fill, fg, hover, pad
        family = (FONT_SMALL if small else FONT)[0]
        size = (FONT_SMALL if small else FONT)[1]
        self._font = tkfont.Font(family=family, size=size, weight="bold" if bold else "normal")

    def _measure(self):
        text_w = self._font.measure(self._text)
        if self._min_chars:
            text_w = max(text_w, self._font.measure("0") * self._min_chars)
        width = text_w + 2 * self._pad[0]
        height = self._font.metrics("linespace") + 2 * self._pad[1]
        super().configure(width=width, height=height)
        self._draw()

    def _round_rect(self, x1, y1, x2, y2, r, **kw):
        r = min(r, (x2 - x1) / 2, (y2 - y1) / 2)
        points = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
                  x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return self.create_polygon(points, smooth=True, **kw)

    def _draw(self):
        self.delete("all")
        w = self.winfo_width() or self.winfo_reqwidth()
        h = self.winfo_height() or self.winfo_reqheight()
        if self._disabled:
            fill, fg = PANEL, DIM
        else:
            fill, fg = (self._hover_fill if self._hover else self._fill), self._fg
        self._round_rect(1, 1, w - 1, h - 1, 9, fill=fill, outline=fill)
        self.create_text(w / 2, h / 2 + 1, text=self._text, fill=fg, font=self._font)

    def _on_enter(self, _):
        if not self._disabled:
            self._hover = True
            self._draw()

    def _on_leave(self, _):
        self._hover = False
        self._draw()

    def _on_click(self, _):
        if not self._disabled and self._command:
            self._command()


# ---------------------------------------------------------------------------
# The Text tab's little word processor: styled lines -> ESC/POS
# ---------------------------------------------------------------------------
PRINT_COLS = 42                         # characters per line at normal size (80 mm, font A)
CHAR_STYLES = ("bold", "underline", "invert", "big", "huge")   # per-character styles
ALIGN_STYLES = ("center", "right")      # per-line styles (left is the default)
SIZE_OF = {"big": 2, "huge": 3}         # how many times wider and taller


def wrap_runs(runs, cols=PRINT_COLS):
    """Word-wrap one line of styled runs so words are not cut in the middle.

    `runs` is a list of (text, styles). Big text takes 2 columns per character
    and huge takes 3, so a line holds fewer of them. Returns a list of lines,
    each again a list of (text, styles).
    """
    lines, current, used = [], [], 0
    for text, styles in runs:
        width = max([SIZE_OF.get(name, 1) for name in styles] or [1])
        for piece in re.findall(r"\s+|\S+", text):          # words and the gaps between
            need = len(piece) * width
            if used + need > cols and used > 0:
                lines.append(current)
                current, used = [], 0
                if piece.isspace():
                    continue                               # no space at the start of a line
            while need > cols:                             # one word longer than the paper
                fit = max(1, (cols - used) // width)
                current.append((piece[:fit], styles))
                lines.append(current)
                current, used = [], 0
                piece = piece[fit:]
                need = len(piece) * width
            current.append((piece, styles))
            used += need
    lines.append(current)
    return lines


def build_rich_receipt(receipt, lines, cut=True):
    """Fill an escpos.Receipt from styled lines and return its bytes.

    `lines` is a list of (align, runs): align is "left", "center" or "right",
    runs is a list of (text, set_of_style_names) from CHAR_STYLES.
    """
    for align, runs in lines:
        getattr(receipt, align)()
        for wrapped in wrap_runs(runs):
            for text, styles in wrapped:
                size = max([SIZE_OF.get(name, 1) for name in styles] or [1])
                receipt.bold("bold" in styles).underline("underline" in styles)
                receipt.invert("invert" in styles).size(size, size)
                receipt.text(text)
            receipt.text("\n")
    receipt.bold(False).underline(False).invert(False).size(1, 1).left()
    if cut:
        receipt.cut()
    return receipt.bytes()


QR_SIZES = {"qr_small": 4, "qr_medium": 6, "qr_large": 9}    # dots per QR module


def qr_content(kind, value, password="", auth="WPA", hidden=False):
    """What goes inside the QR code, and the lines to print under it.

    kind is "link", "text", "wifi", "email" or "phone"; value is the main field.
    Returns (payload, lines). Raises ValueError("qr_need") / ("qr_need_pass")
    when a field is missing - the name is the key of the message to show.
    """
    value = value.strip()
    if not value:
        raise ValueError("qr_need")
    if kind == "link":
        if not re.match(r"^([a-z][a-z0-9+.-]*://|mailto:|tel:)", value, re.I):   # no scheme yet
            value = "https://" + value
        return value, [value]
    if kind == "email":
        return "mailto:" + value, [value]
    if kind == "phone":
        return "tel:" + re.sub(r"[^0-9+]", "", value), [value]
    if kind == "wifi":
        def esc(text):                                           # \ ; , : " need a backslash
            return re.sub(r'([\;,:"])', r"\\\1", text)
        auth = "nopass" if auth.lower().startswith("no") else auth.upper()
        if auth != "nopass" and not password:
            raise ValueError("qr_need_pass")
        secret = "" if auth == "nopass" else f"P:{esc(password)};"
        payload = f"WIFI:T:{auth};S:{esc(value)};{secret}{'H:true;' if hidden else ''};"
        return payload, ["WiFi: " + value] + ([password] if secret else [])
    return value, value.split("\n")                              # plain text


NOTE_EXT = ".tgnote"                    # a saved note: JSON with the text and its styles


def note_to_json(lines):
    """Turn styled lines (see build_rich_receipt) into the text of a note file."""
    return json.dumps({"version": 1, "lines": [
        {"align": align, "runs": [{"text": text, "styles": sorted(styles)} for text, styles in runs]}
        for align, runs in lines]}, ensure_ascii=False, indent=1)


def note_from_json(content):
    """Read a note file back into styled lines. Unknown styles are dropped.

    Raises ValueError when the content is not a note.
    """
    try:
        data = json.loads(content)
        lines = []
        for line in data["lines"]:
            align = line.get("align", "left")
            runs = [(str(run["text"]).replace("\n", " "),
                     frozenset(name for name in run.get("styles", []) if name in CHAR_STYLES))
                    for run in line.get("runs", [])]
            lines.append((align if align in ALIGN_STYLES else "left", runs))
        return lines
    except (KeyError, TypeError, AttributeError) as err:
        raise ValueError(f"not a note file: {err}") from err


CONFIG_FILE = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "thermagull" / "gui.json"


def load_config():
    """Remember language, queue name and last IP between runs."""
    try:
        return json.loads(CONFIG_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_config(data):
    try:
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(data, indent=2))
    except OSError:
        pass                                   # not important enough to complain


class ThermagullApp:
    def __init__(self, root):
        self.root = root
        self.config = load_config()
        self.lang = self.config.get("lang", "en")
        self.texts = []                        # (widget, key) pairs to re-translate
        self.jobs = queue.Queue()              # results from background threads
        self.busy = False
        self.preview_image = None              # keep a reference or Tk drops the picture
        self.file_path = None

        root.configure(bg=BG)
        # Start at a size where the whole MTG tab fits; remember any resize.
        root.geometry(self.config.get("geometry", "1280x1010"))
        root.minsize(820, 560)
        self._style()
        self._set_icon()

        self.queue_var = tk.StringVar(value=self.config.get("queue", core.DEFAULT_QUEUE))
        self.ip_var = tk.StringVar(value=self.config.get("ip", ""))
        self.status_vars = {k: tk.StringVar(value="-") for k in
                            ("st_queue", "st_ip", "st_port", "st_driver")}
        self.default_vars = {k: tk.StringVar(value=core.OPTION_DEFAULTS[k])
                             for k in core.OPTION_CHOICES}
        self.job_vars = {k: tk.StringVar(value=core.OPTION_DEFAULTS[k])
                         for k in core.OPTION_CHOICES}
        self.file_var = tk.StringVar()
        self.wc_user_var = tk.StringVar(value=self.config.get("wc_user", "epson"))
        self.wc_pass_var = tk.StringVar()          # never saved to disk
        self.auto_var = tk.BooleanVar(value=False)
        self.raw_var = tk.StringVar()
        self.devid_var = tk.StringVar(value=self.config.get("device_id", "local_printer"))
        self.status_busy = False                    # a status check is running
        self.webconfig = None                       # core.WebConfig while logged in (password in memory only)
        self.login_var = tk.StringVar()
        self.move_queue_var = tk.BooleanVar(value=True)
        # One StringVar per printer setting, named like the WebConfig keys
        self.setting_vars = {key: tk.StringVar() for key in (
            "Administrator", "Location", "TimeZone", "UseTimeServer", "TimeServer",
            "IPAddressSettingMethod", "IPAddress", "SubnetMask", "Gateway", "APIPA",
            "DNSServerSettingMethod", "DNSServerIPAddress1", "DNSServerIPAddress2", "DNSServerIPAddress3")}
        self.loaded_net = {}                         # network values as last read, to show what changes
        self.pw1_var, self.pw2_var = tk.StringVar(), tk.StringVar()
        self.selected_image = None                  # Path of the picture selected in the Images tab
        self.image_count_var = tk.StringVar()
        self.thumb_refs = []                        # keep PhotoImage references alive
        self.image_cells = {}                       # Path -> its cell frame (to highlight)
        self.info_var = tk.StringVar()
        # --- MTG token tab
        self.mtg_preset_var = tk.StringVar()
        self.mtg_name_var = tk.StringVar()
        self.mtg_type_var = tk.StringVar()
        self.mtg_pt_var = tk.StringVar()
        self.mtg_color_var = tk.StringVar(value="White")
        self.mtg_art_var = tk.StringVar()
        self.mtg_lib_var = tk.StringVar()           # a picture chosen from the Images library
        self.mtg_copies_var = tk.StringVar(value="1")
        self.mtg_cut_var = tk.BooleanVar(value=True)
        self.mtg_cmd_var = tk.StringVar()
        self.mtg_preview_image = None               # keep a reference or Tk drops it

        self._build_top()
        self._build_tabs()
        self._build_log()
        self.apply_language()

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self._poll_jobs)
        self.refresh()

    # ------------------------------------------------------------------ look
    def _style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")                # the most color-friendly built-in theme
        style.configure(".", background=BG, foreground=FG, fieldbackground=PANEL,
                        bordercolor=BORDER, font=FONT)

        # --- frames and the dark header band at the top
        style.configure("TFrame", background=BG)
        style.configure("Header.TFrame", background=HEADER_BG)
        style.configure("Header.TLabel", background=HEADER_BG, foreground=FG)
        style.configure("Title.TLabel", background=HEADER_BG, foreground=ACCENT, font=FONT_TITLE)
        style.configure("Tag.TLabel", background=HEADER_BG, foreground=DIM, font=FONT_TAG)

        # --- panels (the LabelFrame boxes): a thin gold edge like a card frame
        style.configure("Panel.TLabelframe", background=BG, bordercolor=GOLD,
                        relief="solid", borderwidth=1)
        style.configure("Panel.TLabelframe.Label", background=BG, foreground=GOLD,
                        font=(FONT[0], 10, "bold"))

        style.configure("TLabel", background=BG, foreground=FG)
        style.configure("Dim.TLabel", foreground=DIM, background=BG)

        # --- buttons: a filled amber "primary", flat secondary with a hover tint
        style.configure("TButton", background=PANEL, foreground=FG, padding=(10, 6),
                        relief="flat", borderwidth=0)
        style.map("TButton", background=[("active", HOVER), ("disabled", BG)],
                  foreground=[("disabled", DIM)])
        style.configure("Accent.TButton", background=ACCENT, foreground=HEADER_BG,
                        padding=(12, 6), relief="flat", borderwidth=0,
                        font=(FONT[0], 10, "bold"))
        style.map("Accent.TButton", background=[("active", ACCENT_HI), ("disabled", PANEL)],
                  foreground=[("disabled", DIM)])

        # --- the quick token menu: small buttons, with a gold "selected" one
        style.configure("Token.TButton", background=PANEL, foreground=FG,
                        padding=(6, 4), relief="flat", borderwidth=0, font=FONT_SMALL)
        style.map("Token.TButton", background=[("active", HOVER), ("disabled", BG)],
                  foreground=[("disabled", DIM)])
        style.configure("TokenOn.TButton", background=ACCENT, foreground=HEADER_BG,
                        padding=(6, 4), relief="flat", borderwidth=0,
                        font=(FONT_SMALL[0], 9, "bold"))
        style.map("TokenOn.TButton", background=[("active", ACCENT_HI), ("disabled", PANEL)],
                  foreground=[("disabled", DIM)])

        # --- entries and dropdowns: panel-coloured fields with a thin border
        style.configure("TEntry", foreground=FG, insertcolor=ACCENT, fieldbackground=PANEL,
                        bordercolor=BORDER, padding=4)
        style.map("TEntry", bordercolor=[("focus", ACCENT)])
        style.configure("TCombobox", foreground=FG, arrowcolor=ACCENT, padding=4)
        style.map("TCombobox", fieldbackground=[("readonly", PANEL)],
                  foreground=[("readonly", FG)], bordercolor=[("focus", ACCENT)])
        style.configure("TCheckbutton", background=BG, foreground=FG)
        style.map("TCheckbutton", background=[("active", BG)])

        # --- tabs: the active one glows amber, the rest are dim
        style.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(2, 4, 2, 0))
        style.configure("TNotebook.Tab", background=BG, foreground=DIM,
                        padding=(16, 7), borderwidth=0)
        style.map("TNotebook.Tab",
                  background=[("selected", PANEL)],
                  foreground=[("selected", ACCENT), ("active", FG)])

        # --- the information table and scrollbars
        style.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG,
                        borderwidth=0, rowheight=22)
        style.configure("Treeview.Heading", background=HEADER_BG, foreground=ACCENT,
                        relief="flat", font=(FONT[0], 9, "bold"))
        style.map("Treeview.Heading", background=[("active", HOVER)])
        style.map("Treeview", background=[("selected", HOVER)], foreground=[("selected", FG)])
        style.configure("Vertical.TScrollbar", background=PANEL, troughcolor=BG,
                        bordercolor=BG, arrowcolor=DIM)

        # Dropdown lists of comboboxes are plain Tk widgets, styled via the option db
        self.root.option_add("*TCombobox*Listbox.background", PANEL)
        self.root.option_add("*TCombobox*Listbox.foreground", FG)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", HEADER_BG)

    def _set_icon(self):
        try:
            self.icon = tk.PhotoImage(file=str(core.ICON))
            self.root.iconphoto(True, self.icon)
        except (tk.TclError, OSError):
            pass                               # no icon is fine

    def _mana_bar(self, parent, height=3):
        """A thin five-segment W/U/B/R/G bar, like a Magic card's mana identity."""
        bar = tk.Frame(parent, bg=HEADER_BG)
        for index, color in enumerate(MANA):
            tk.Frame(bar, bg=color, height=height).grid(row=0, column=index, sticky="we")
            bar.columnconfigure(index, weight=1, uniform="mana")   # equal widths
        return bar

    def _mana_pips(self, parent, radius=4):
        """Five little mana dots (W/U/B/R/G) for the header."""
        gap = radius * 2 + 5
        canvas = tk.Canvas(parent, width=gap * 5, height=radius * 2 + 2,
                           bg=HEADER_BG, highlightthickness=0)
        for index, color in enumerate(MANA):
            cx = radius + 1 + index * gap
            cy = radius + 1
            canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius,
                               fill=color, outline=HEADER_BG)
        return canvas

    def t(self, key):
        """Translate a text key into the current language."""
        return STRINGS[self.lang].get(key, key)

    def tr(self, widget, key):
        """Remember that `widget` shows text `key`, so language changes update it."""
        self.texts.append((widget, key))
        return widget

    # ---------------------------------------------------- rounded input fields
    # These return a CustomTkinter widget (rounded) when it is available, and
    # fall back to the plain ttk widget otherwise. Only the boxy inputs -
    # text fields, dropdowns and checkboxes - are swapped; everything else is
    # unchanged, so the working features are untouched.
    @staticmethod
    def _char_px(chars):
        return int(chars * 7 + 16) if chars else None

    def _entry(self, parent, textvariable=None, width=None, show=None, bg=BG):
        if HAS_CTK:
            try:
                kw = dict(textvariable=textvariable, fg_color=PANEL, border_color=BORDER,
                          text_color=FG, corner_radius=6, height=28, bg_color=bg)
                if show:
                    kw["show"] = show
                px = self._char_px(width)
                if px:
                    kw["width"] = px
                return ctk.CTkEntry(parent, **kw)
            except Exception:
                pass                               # ctk unhappy here -> plain field
        kw = dict(textvariable=textvariable)
        if width:
            kw["width"] = width
        if show:
            kw["show"] = show
        return ttk.Entry(parent, **kw)

    def _menu(self, parent, variable, values, width=None, command=None, bg=BG):
        """A readonly dropdown. command(value) runs when the choice changes."""
        if HAS_CTK:
            try:
                return ctk.CTkOptionMenu(
                    parent, variable=variable, values=list(values) or ["-"], command=command,
                    fg_color=PANEL, button_color=ACCENT, button_hover_color=ACCENT_HI,
                    text_color=FG, corner_radius=6, height=28, bg_color=bg,
                    dropdown_fg_color=PANEL, dropdown_text_color=FG, dropdown_hover_color=HOVER,
                    width=self._char_px(width) or 120)
            except Exception:
                pass
        combo = ttk.Combobox(parent, textvariable=variable, values=list(values),
                             state="readonly")
        if width:
            combo.configure(width=width)
        if command:
            combo.bind("<<ComboboxSelected>>", lambda e: command(variable.get()))
        return combo

    def _check(self, parent, variable, command=None, bg=BG):
        if HAS_CTK:
            try:
                return ctk.CTkCheckBox(parent, text="", variable=variable, command=command,
                                       fg_color=ACCENT, hover_color=ACCENT_HI, text_color=FG,
                                       checkmark_color=HEADER_BG, corner_radius=5, bg_color=bg)
            except Exception:
                pass
        return ttk.Checkbutton(parent, variable=variable, command=command)

    # ---------------------------------------------------------------- layout
    def _build_top(self):
        """A dark header band: seagull icon + name + tagline, queue box on the right."""
        top = ttk.Frame(self.root, style="Header.TFrame", padding=(16, 12))
        top.pack(fill="x")

        # Left: the seagull icon (shrunk from the 256px app icon) next to the name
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
        ttk.Label(names, text="receipt printer control", style="Tag.TLabel").pack(anchor="w")
        self._mana_pips(names).pack(anchor="w", pady=(3, 0))    # W/U/B/R/G mana dots

        # Right: language toggle and the queue name
        self.lang_button = RoundedButton(top, command=self.toggle_language, width=8, bg=HEADER_BG)
        self.lang_button.pack(side="right")
        entry = self._entry(top, textvariable=self.queue_var, width=14, bg=HEADER_BG)
        entry.pack(side="right", padx=(4, 12))
        entry.bind("<Return>", lambda e: self.refresh())
        self.tr(ttk.Label(top, style="Header.TLabel"), "queue").pack(side="right")

        # Under the header: a gold frame line, then the five-color mana bar
        tk.Frame(self.root, background=GOLD, height=1).pack(fill="x")
        self._mana_bar(self.root).pack(fill="x")

    def _build_tabs(self):
        # A rounded tab bar (buttons) above a container that shows one tab frame
        # at a time. This replaces ttk.Notebook, whose tabs are square and can't
        # be rounded. The selected tab is a PANEL pill with amber text.
        bar = ttk.Frame(self.root)
        bar.pack(fill="x", padx=12, pady=(6, 2))
        container = ttk.Frame(self.root)
        container.pack(fill="both", expand=True, padx=12)
        container.rowconfigure(0, weight=1)
        container.columnconfigure(0, weight=1)

        self.control_tab = ttk.Frame(container, padding=10)
        self.preview_tab = ttk.Frame(container, padding=10)
        self.text_tab = ttk.Frame(container, padding=10)
        self.qr_tab = ttk.Frame(container, padding=10)
        self.printer_tab = ttk.Frame(container, padding=10)
        self.images_tab = ttk.Frame(container, padding=10)
        self.mtg_tab = ttk.Frame(container, padding=10)
        self._tabs = [("tab_control", self.control_tab), ("tab_preview", self.preview_tab),
                      ("tab_text", self.text_tab), ("tab_qr", self.qr_tab),
                      ("tab_printer", self.printer_tab), ("tab_images", self.images_tab),
                      ("tab_mtg", self.mtg_tab)]
        # Stack every frame in the same cell; select_tab raises the chosen one
        for _, frame in self._tabs:
            frame.grid(row=0, column=0, sticky="nsew")

        self.tab_buttons = []
        for index, (key, _) in enumerate(self._tabs):
            button = self.tr(RoundedButton(bar, style="Tab.TButton",
                                           command=lambda i=index: self.select_tab(i)), key)
            button.pack(side="left", padx=(0, 4))
            self.tab_buttons.append(button)

        self._build_control_tab(self.control_tab)
        self._build_preview_tab(self.preview_tab)
        self._build_text_tab(self.text_tab)
        self._build_qr_tab(self.qr_tab)
        self._build_printer_tab(self.printer_tab)
        self._build_images_tab(self.images_tab)
        self._build_mtg_tab(self.mtg_tab)
        self.select_tab(0)

    def select_tab(self, index):
        """Show one tab and light up its button."""
        self.current_tab = index
        for i, button in enumerate(self.tab_buttons):
            button.configure(style="TabOn.TButton" if i == index else "Tab.TButton")
        self._tabs[index][1].tkraise()
        self._mtg_refresh_library()             # keep the MTG dropdown fresh

    def _option_row(self, parent, variables, row):
        """A row of labelled dropdowns, one per Thermagull option."""
        for col, (key, choices) in enumerate(core.OPTION_CHOICES.items()):
            self.tr(ttk.Label(parent, style="Dim.TLabel"), key).grid(
                row=row, column=col, sticky="w", padx=4)
            self._menu(parent, variables[key], choices, width=15).grid(
                row=row + 1, column=col, sticky="w", padx=4, pady=(0, 6))

    def _build_control_tab(self, tab):
        # --- status
        box = self.tr(ttk.LabelFrame(tab, style="Panel.TLabelframe", padding=8), "status")
        box.pack(fill="x")
        self.status_labels = {}
        for row, key in enumerate(self.status_vars):
            self.tr(ttk.Label(box, width=14), key).grid(row=row, column=0, sticky="w")
            label = ttk.Label(box, textvariable=self.status_vars[key])
            label.grid(row=row, column=1, sticky="w")
            self.status_labels[key] = label
        self.tr(RoundedButton(box, command=self.refresh), "refresh").grid(
            row=0, column=2, rowspan=2, sticky="e", padx=8)
        box.columnconfigure(1, weight=1)

        # --- install / fix
        box = self.tr(ttk.LabelFrame(tab, style="Panel.TLabelframe", padding=8), "actions")
        box.pack(fill="x", pady=10)
        self.tr(ttk.Label(box), "ip").grid(row=0, column=0, sticky="w")
        self._entry(box, textvariable=self.ip_var, width=18).grid(row=0, column=1, sticky="w", padx=6)
        buttons = ttk.Frame(box)
        buttons.grid(row=1, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.action_buttons = []
        for key, command, style in (("install", self.do_install, "Accent.TButton"),
                                    ("change_ip", self.do_change_ip, "TButton"),
                                    ("repair", self.do_repair, "TButton"),
                                    ("test", self.do_test, "TButton"),
                                    ("remove", self.do_remove, "TButton")):
            button = self.tr(RoundedButton(buttons, command=command, style=style), key)
            button.pack(side="left", padx=(0, 6))
            self.action_buttons.append(button)

        # --- default options
        box = self.tr(ttk.LabelFrame(tab, style="Panel.TLabelframe", padding=8), "defaults")
        box.pack(fill="x")
        self._option_row(box, self.default_vars, 0)
        button = self.tr(RoundedButton(box, command=self.do_save_defaults, style="Accent.TButton"), "save")
        button.grid(row=2, column=0, sticky="w", padx=4, pady=(4, 0))
        self.action_buttons.append(button)

    def _build_preview_tab(self, tab):
        # --- file + options + buttons (top)
        head = ttk.Frame(tab)
        head.pack(fill="x")
        self.tr(ttk.Label(head), "file").grid(row=0, column=0, sticky="w")
        ttk.Label(head, textvariable=self.file_var, style="Dim.TLabel").grid(
            row=0, column=1, columnspan=2, sticky="w", padx=6)
        self.tr(RoundedButton(head, command=self.choose_file), "choose").grid(row=0, column=3, sticky="e")
        head.columnconfigure(2, weight=1)

        box = self.tr(ttk.LabelFrame(tab, style="Panel.TLabelframe", padding=8), "job_opts")
        box.pack(fill="x", pady=8)
        self._option_row(box, self.job_vars, 0)
        row = ttk.Frame(box)
        row.grid(row=2, column=0, columnspan=4, sticky="w", padx=4)
        for key, command, style in (("make_preview", self.do_preview, "Accent.TButton"),
                                    ("print", self.do_print, "TButton")):
            button = self.tr(RoundedButton(row, command=command, style=style), key)
            button.pack(side="left", padx=(0, 6))
            self.action_buttons.append(button)
        ttk.Label(row, textvariable=self.info_var, style="Dim.TLabel").pack(side="left", padx=10)

        # --- the receipt picture, in a scrollable canvas
        frame = ttk.Frame(tab)
        frame.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(frame, bg="#0d1016", highlightthickness=0)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        # Mouse wheel scrolling (Button-4/5 is how X11 reports the wheel)
        self.canvas.bind("<Button-4>", lambda e: self.canvas.yview_scroll(-3, "units"))
        self.canvas.bind("<Button-5>", lambda e: self.canvas.yview_scroll(3, "units"))
        self.canvas.bind("<MouseWheel>",
                         lambda e: self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        self.canvas.bind("<Configure>", lambda e: self._center_receipt())

    def _build_log(self):
        frame = ttk.Frame(self.root, padding=(16, 4, 16, 14))
        frame.pack(fill="x")
        self.tr(ttk.Label(frame, style="Dim.TLabel"), "log").pack(anchor="w", pady=(0, 2))
        self.log_box = tk.Text(frame, height=5, bg=PANEL, fg=FG, insertbackground=ACCENT,
                               relief="flat", font=FONT_SMALL, wrap="word",
                               highlightthickness=1, highlightbackground=BORDER,
                               highlightcolor=BORDER, padx=8, pady=6)
        self.log_box.pack(fill="x")
        self.log_box.tag_configure("bad", foreground=BAD)
        self.log_box.tag_configure("good", foreground=GOOD)
        self.log_box.configure(state="disabled")


    def _build_printer_tab(self, tab):
        """TM-i printers: log in once, then Status / Info / Settings sub-tabs."""
        # --- login row (shared by Info and Settings)
        row = ttk.Frame(tab)
        row.pack(fill="x")
        self.tr(ttk.Label(row), "wc_user").pack(side="left")
        self._entry(row, textvariable=self.wc_user_var, width=10).pack(side="left", padx=(4, 12))
        self.tr(ttk.Label(row), "wc_password").pack(side="left")
        entry = self._entry(row, textvariable=self.wc_pass_var, width=14, show="*")
        entry.pack(side="left", padx=(4, 12))
        entry.bind("<Return>", lambda e: self.do_login())
        self.login_button = self.tr(RoundedButton(row, command=self.do_login, style="Accent.TButton"), "login")
        self.login_button.pack(side="left")
        self.action_buttons.append(self.login_button)
        self.tr(RoundedButton(row, command=self.do_logout), "logout").pack(side="left", padx=6)
        self.login_label = ttk.Label(row, textvariable=self.login_var, style="Dim.TLabel")
        self.login_label.pack(side="left", padx=10)
        self.tr(ttk.Label(tab, style="Dim.TLabel"), "info_hint").pack(anchor="w", pady=(4, 6))

        self.printer_book = ttk.Notebook(tab)
        self.printer_book.pack(fill="both", expand=True)
        pages = [ttk.Frame(self.printer_book, padding=8) for _ in range(3)]
        for page in pages:
            self.printer_book.add(page)
        self._build_status_page(pages[0])
        self._build_info_page(pages[1])
        self._build_settings_page(pages[2])

    def _build_status_page(self, page):
        row = ttk.Frame(page)
        row.pack(fill="x")
        self.tr(RoundedButton(row, command=self.check_status, style="Accent.TButton"), "check_now").pack(side="left")
        self.tr(self._check(row, variable=self.auto_var, command=self._auto_toggled), "auto_refresh").pack(
            side="left", padx=12)
        self.tr(ttk.Label(row), "device_id").pack(side="left")
        self._entry(row, textvariable=self.devid_var, width=16).pack(side="left", padx=4)
        ttk.Label(page, textvariable=self.raw_var, style="Dim.TLabel").pack(anchor="w", pady=(6, 0))
        # One coloured line per status flag goes into this frame
        self.flags_frame = ttk.Frame(page)
        self.flags_frame.pack(fill="x", pady=(8, 0))

    def _build_info_page(self, page):
        button = self.tr(RoundedButton(page, command=self.load_info, style="Accent.TButton"), "load_info")
        button.pack(anchor="w")
        self.action_buttons.append(button)
        # A table: section | item | value
        self.info_tree = ttk.Treeview(page, columns=("section", "label", "value"), show="headings", height=10)
        for col, width in (("section", 110), ("label", 220), ("value", 300)):
            self.info_tree.heading(col, text=col.capitalize())
            self.info_tree.column(col, width=width, anchor="w")
        self.info_tree.pack(fill="both", expand=True, pady=(6, 0))
        ttk.Style(self.root).configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG)

    def _setting_row(self, parent, row, key, choices=None, width=22):
        """One 'label  [entry or dropdown]' row bound to self.setting_vars[key]."""
        self.tr(ttk.Label(parent, width=24), key).grid(row=row, column=0, sticky="w", pady=1)
        if choices:
            widget = self._menu(parent, self.setting_vars[key], choices, width=width - 3)
        else:
            widget = self._entry(parent, textvariable=self.setting_vars[key], width=width)
        widget.grid(row=row, column=1, sticky="w", pady=1)

    def _vscroll(self, parent):
        """Put a vertically scrollable area in `parent` and return the inner frame.

        The settings are taller than a short window, so this keeps every field
        and Save button reachable with the scrollbar (and the mouse wheel).
        """
        canvas = tk.Canvas(parent, bg=BG, highlightthickness=0)
        if HAS_CTK:
            try:
                bar = ctk.CTkScrollbar(parent, orientation="vertical", command=canvas.yview)
            except Exception:
                bar = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        else:
            bar = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        window = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side="left", fill="both", expand=True)

        def update_bar(*_):
            # Only show the scrollbar when the content is actually taller than
            # the visible area - otherwise an empty page still showed a bar.
            canvas.configure(scrollregion=canvas.bbox("all"))
            needed = inner.winfo_reqheight() > canvas.winfo_height() + 1
            if needed:
                bar.pack(side="right", fill="y")
            else:
                bar.pack_forget()
                canvas.yview_moveto(0)

        inner.bind("<Configure>", update_bar)
        canvas.bind("<Configure>", lambda e: (canvas.itemconfigure(window, width=e.width),
                                              update_bar()))
        # Mouse wheel scrolls while the pointer is over the area (X11 uses Button-4/5)
        def wheel(step):
            return lambda e: canvas.yview_scroll(step, "units")
        for widget in (canvas, inner):
            widget.bind("<Button-4>", wheel(-3))
            widget.bind("<Button-5>", wheel(3))
            widget.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        return inner

    def _build_settings_page(self, page):
        top = ttk.Frame(page)
        top.pack(fill="x")
        button = self.tr(RoundedButton(top, command=self.load_settings, style="Accent.TButton"), "load_settings")
        button.pack(side="left")
        self.action_buttons.append(button)
        self.tr(ttk.Label(top, style="Dim.TLabel"), "no_reboot").pack(side="left", padx=12)

        # Two columns of setting groups, inside a scrollable area
        cols = ttk.Frame(self._vscroll(page))
        cols.pack(fill="both", expand=True, pady=(8, 0))
        left, right = ttk.Frame(cols), ttk.Frame(cols)
        left.pack(side="left", fill="y", anchor="n")
        right.pack(side="left", fill="y", anchor="n", padx=(16, 0))

        # Name and location (harmless)
        box = self.tr(ttk.LabelFrame(left, style="Panel.TLabelframe", padding=6), "grp_admin")
        box.pack(fill="x")
        self._setting_row(box, 0, "Administrator")
        self._setting_row(box, 1, "Location")
        b = self.tr(RoundedButton(box, command=self.save_admin), "save")
        b.grid(row=2, column=1, sticky="w", pady=(4, 0))
        self.action_buttons.append(b)

        # Time
        box = self.tr(ttk.LabelFrame(left, style="Panel.TLabelframe", padding=6), "grp_time")
        box.pack(fill="x", pady=8)
        self._setting_row(box, 0, "TimeZone", [str(h) for h in range(-12, 13)], width=8)
        self._setting_row(box, 1, "UseTimeServer", ["Disable", "Enable"], width=12)
        self._setting_row(box, 2, "TimeServer")
        b = self.tr(RoundedButton(box, command=self.save_time), "sync_time")
        b.grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.action_buttons.append(b)

        # Password
        box = self.tr(ttk.LabelFrame(left, style="Panel.TLabelframe", padding=6), "grp_password")
        box.pack(fill="x")
        self.tr(ttk.Label(box, width=24), "new_password").grid(row=0, column=0, sticky="w")
        self._entry(box, textvariable=self.pw1_var, show="*", width=22).grid(row=0, column=1, sticky="w")
        self.tr(ttk.Label(box, width=24), "repeat_password").grid(row=1, column=0, sticky="w")
        self._entry(box, textvariable=self.pw2_var, show="*", width=22).grid(row=1, column=1, sticky="w")
        b = self.tr(RoundedButton(box, command=self.save_password), "change_password")
        b.grid(row=2, column=1, sticky="w", pady=(4, 0))
        self.action_buttons.append(b)

        # Network (risky, so it gets a warning and a confirmation)
        box = self.tr(ttk.LabelFrame(right, style="Panel.TLabelframe", padding=6), "grp_net")
        box.pack(fill="x")
        rows = [("IPAddressSettingMethod", ["Manual", "Auto"]), ("IPAddress", None), ("SubnetMask", None),
                ("Gateway", None), ("APIPA", ["Disable", "Enable"]),
                ("DNSServerSettingMethod", ["Manual", "Auto"]), ("DNSServerIPAddress1", None),
                ("DNSServerIPAddress2", None), ("DNSServerIPAddress3", None)]
        for i, (key, choices) in enumerate(rows):
            self._setting_row(box, i, key, choices, width=18)
        self.tr(self._check(box, variable=self.move_queue_var), "move_queue").grid(
            row=len(rows), column=0, columnspan=2, sticky="w", pady=(4, 0))
        warn = self.tr(ttk.Label(box, foreground=ACCENT, wraplength=330), "net_warning")
        warn.grid(row=len(rows) + 1, column=0, columnspan=2, sticky="w", pady=4)
        b = self.tr(RoundedButton(box, command=self.save_network), "save")
        b.grid(row=len(rows) + 2, column=1, sticky="w")
        self.action_buttons.append(b)

    # ------------------------------------------------------ live status
    def check_status(self):
        """Ask the printer for its status in a background thread (quiet, no log spam)."""
        ip = self.ip_var.get().strip()
        device_id = self.devid_var.get().strip() or "local_printer"
        if not core.valid_ip(ip) or self.status_busy:
            return
        self.status_busy = True

        def worker():
            result = core.epos_status(ip, device_id=device_id)
            # Hand the result to the GUI thread; done-callback shows it
            self.jobs.put(("status", result, None, self.show_status))
        threading.Thread(target=worker, daemon=True).start()

    def show_status(self, result):
        self.status_busy = False
        for child in self.flags_frame.winfo_children():
            child.destroy()
        if not result["reachable"]:
            self.raw_var.set("")
            ttk.Label(self.flags_frame, text=self.t("not_tm_i"), foreground=BAD).pack(anchor="w")
            return
        self.raw_var.set(f"{self.t('raw')}: {result['status']} (0x{result['status']:08X})"
                         + (f"  {result['code']}" if result["code"] else ""))
        colors = {"good": GOOD, "info": FG, "warn": ACCENT, "bad": BAD}
        # The printer answered but said no (e.g. DeviceNotFound): show that as an
        # error. The status number is meaningless then, so stop here.
        if not result["success"] and result["code"] and result["status"] == 0:
            text = self.t("err_" + result["code"])
            if text == "err_" + result["code"]:          # no translation for this code
                text = result["code"]
            ttk.Label(self.flags_frame, text=f"XX  {text}", foreground=BAD).pack(anchor="w")
            return
        problems = [f for f in result["flags"] if f[1] in ("warn", "bad")]
        if not result["success"] and result["code"]:
            # An error code with real status bits (e.g. EPTR_COVER_OPEN): show the code too
            ttk.Label(self.flags_frame, text=f"XX  {result['code']}", foreground=BAD).pack(anchor="w")
            problems.append(("code", "bad"))
        if not problems:
            ttk.Label(self.flags_frame, text="OK  " + self.t("st_ok"), foreground=GOOD).pack(anchor="w")
        for name, level in result["flags"]:
            mark = {"good": "OK", "info": "--", "warn": "!!", "bad": "XX"}[level]
            ttk.Label(self.flags_frame, text=f"{mark}  {self.t('flag_' + name)}",
                      foreground=colors[level]).pack(anchor="w")

    def _auto_toggled(self):
        if self.auto_var.get():
            self._auto_tick()

    def _auto_tick(self):
        """Check now, then again in 10 seconds, for as long as the box is ticked."""
        if self.auto_var.get():
            self.check_status()
            self.root.after(10000, self._auto_tick)

    # ------------------------------------------------------ login
    def do_login(self):
        ip = self.ip_var.get().strip()
        if not core.valid_ip(ip):
            self.log(self.t("bad_ip"), "bad")
            return
        user, password = self.wc_user_var.get().strip(), self.wc_pass_var.get()
        connection = core.WebConfig(ip, user, password)

        def done(_):
            self.webconfig = connection
            self.wc_pass_var.set("")          # the password now lives only in `connection`
            self.login_var.set(self.t("logged_in").format(user=user))
            self.login_label.configure(foreground=GOOD)
            self.log(self.t("logged_in").format(user=user), "good")
            self.load_settings()
        self.run_job(self.t("login"), connection.login, done)

    def do_logout(self):
        self.webconfig = None                 # drops the password from memory
        self.login_var.set(self.t("logged_out"))
        self.login_label.configure(foreground=DIM)

    def need_login(self):
        if self.webconfig is None:
            self.log(self.t("need_login"), "bad")
            return None
        return self.webconfig

    # ------------------------------------------------------ information
    def load_info(self):
        wc = self.need_login()
        if wc:
            user, password = wc.credentials()
            self.run_job(self.t("load_info"), lambda: core.webconfig_info(wc.ip, user, password),
                         self.show_info)

    def show_info(self, result):
        self.info_tree.delete(*self.info_tree.get_children())
        for section, label, value in result["rows"]:
            self.info_tree.insert("", "end", values=(section, label, value))
        self.log(f"{self.t('load_info')}: {self.t('done')} ({len(result['rows'])})", "good")

    # ------------------------------------------------------ settings
    def load_settings(self):
        """Read name, time and network settings into the form."""
        wc = self.need_login()
        if not wc:
            return

        def work():
            values = {}
            for cgi in ("config_administrator.cgi", "config_tcpip_wired.cgi", "config_time.cgi"):
                try:
                    values.update(wc.read(cgi))
                except core.WebConfigError as err:
                    values.setdefault("_errors", []).append(f"{cgi}: {err}")
            try:
                values["_devices"] = wc.device_ids()
            except core.WebConfigError as err:
                values.setdefault("_errors", []).append(f"config_epos_print.cgi: {err}")
            return values

        def done(values):
            for key, var in self.setting_vars.items():
                if key in values:
                    var.set(values[key])
            self.loaded_net = {k: values.get(k, "") for k in core.SET_PARAMS["set_tcpip_wired.cgi"]}
            for error in values.get("_errors", []):
                self.log(error, "bad")
            # Use the printer's real ePOS device ID for the status check.
            # The built-in printer is the one without an IP address.
            devices = values.get("_devices") or []
            local = [d for d in devices if not d[1]] or devices
            if local:
                self.devid_var.set(local[0][0])
                self.log(f"{self.t('device_id')} {local[0][0]} ({local[0][2]})")
            self.log(f"{self.t('load_settings')}: {self.t('done')}", "good")
        self.run_job(self.t("load_settings"), work, done)

    def _save(self, title, set_cgi, changes, after=None):
        """Send one group of settings, log what was sent, then reload the form."""
        wc = self.need_login()
        if not wc:
            return

        def done(sent):
            self.log(f"{title}: {self.t('done')}  {sent}", "good")
            if after:
                after()
            else:
                self.load_settings()
        self.run_job(title, lambda: wc.change(set_cgi, changes), done)

    def _values(self, keys):
        return {k: self.setting_vars[k].get().strip() for k in keys}

    def save_admin(self):
        self._save(self.t("grp_admin"), "set_administrator.cgi", self._values(["Administrator", "Location"]))

    def save_time(self):
        changes = core.time_now_params()
        changes.update(self._values(["TimeZone", "UseTimeServer", "TimeServer"]))
        changes["TimeServerSettingMethod"] = "Manual"
        self._save(self.t("grp_time"), "set_time.cgi", changes)

    def save_network(self):
        keys = core.SET_PARAMS["set_tcpip_wired.cgi"]
        new = self._values(keys)
        changed = {k: v for k, v in new.items() if v != self.loaded_net.get(k, "")}
        if not changed:
            self.log(self.t("no_changes"))
            return
        # Check the addresses before anything is sent
        manual = new["IPAddressSettingMethod"] == "Manual"
        for key in ("IPAddress", "SubnetMask", "Gateway"):
            if manual and not core.valid_ip(new[key]):
                self.log(f"{self.t(key)}: {self.t('bad_ip')}", "bad")
                return
        lines = "\n".join(f"{self.t(k)}: {self.loaded_net.get(k, '') or '-'}  ->  {v or '-'}"
                          for k, v in changed.items())
        from tkinter import messagebox
        if not messagebox.askyesno("Thermagull", self.t("confirm_net").format(changes=lines), icon="warning"):
            return
        # Only follow the printer when its own IP address really changes
        old_ip, new_ip = self.loaded_net.get("IPAddress", ""), new["IPAddress"]
        move = manual and self.move_queue_var.get() and new_ip != old_ip

        def after():
            if move:
                # The printer now lives at the new address: follow it
                self.ip_var.set(new_ip)
                self.webconfig = core.WebConfig(new_ip, *self.webconfig.credentials())
                name = self.get_queue()
                if name:
                    self.run_job(self.t("change_ip"), lambda: core.set_ip(name, new_ip),
                                 lambda r: self.report(self.t("change_ip"), r))
        self._save(self.t("grp_net"), "set_tcpip_wired.cgi", new, after)

    def save_password(self):
        new, again = self.pw1_var.get(), self.pw2_var.get()
        if new != again:
            self.log(self.t("pw_mismatch"), "bad")
            return
        wc = self.need_login()
        if not wc:
            return
        from tkinter import messagebox
        if not messagebox.askyesno("Thermagull", self.t("confirm_password"), icon="warning"):
            return

        def done(_):
            self.pw1_var.set("")
            self.pw2_var.set("")
            self.log(f"{self.t('change_password')}: {self.t('done')}", "good")
        self.run_job(self.t("change_password"), lambda: wc.set_password(new), done)

    # -------------------------------------------------------------- language
    def apply_language(self):
        self.root.title(self.t("title"))
        for widget, key in self.texts:
            widget.configure(text=self.t(key))
        # The main tab labels are RoundedButtons, already updated by the loop above
        for i, key in enumerate(("sub_status", "sub_info", "sub_settings")):
            self.printer_book.tab(i, text=self.t(key))
        if self.webconfig is None:
            self.login_var.set(self.t("logged_out"))
        else:
            self.login_var.set(self.t("logged_in").format(user=self.webconfig.user))
        self.lang_button.configure(text=self.t("lang"))
        if self.text_file is None:
            self.text_file_var.set(self.t("ed_untitled"))
        if not self.file_path:
            self.file_var.set(self.t("no_file"))

    def toggle_language(self):
        self.lang = "da" if self.lang == "en" else "en"
        self.apply_language()
        self.refresh()                         # status texts are translated too

    # ------------------------------------------------------------------- log
    def log(self, text, tag=None):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text.rstrip("\n") + "\n", tag)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    # ------------------------------------------------- background job runner
    def run_job(self, title, work, done=None):
        """Run work() in a thread. done(result) runs in the GUI thread after.

        Tk may only be touched from the main thread, so the thread puts its
        result in a queue and _poll_jobs picks it up.
        """
        if self.busy:
            return
        self.set_busy(True)
        self.log(f"> {title}: {self.t('busy')}")

        def worker():
            try:
                result = work()
                error = None
            except Exception as exc:           # show any error in the log, never crash
                result, error = None, exc
            self.jobs.put((title, result, error, done))

        threading.Thread(target=worker, daemon=True).start()

    def _poll_jobs(self):
        try:
            while True:
                title, result, error, done = self.jobs.get_nowait()
                # Status checks run quietly beside other jobs, so they must
                # not unlock the buttons while e.g. an install is running.
                if title != "status":
                    self.set_busy(False)
                if error is not None:
                    self.log(f"{title}: {self.t('failed')}: {error}", "bad")
                elif done:
                    done(result)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_jobs)

    def set_busy(self, busy):
        self.busy = busy
        for button in self.action_buttons:
            button.state(["disabled"] if busy else ["!disabled"])
        self.root.configure(cursor="watch" if busy else "")
        # Print/Delete in the Images tab also depend on whether a picture is selected
        if not busy and hasattr(self, "img_print_btn"):
            self._update_image_buttons()

    def report(self, title, result):
        """Show the (exit_code, output) result of a command in the log."""
        code, output = result
        if output.strip():
            self.log(output)
        if code == 0:
            self.log(f"{title}: {self.t('done')}", "good")
        else:
            self.log(f"{title}: {self.t('failed')} (exit {code})", "bad")
        self.refresh()

    # ------------------------------------------------------------ checks
    def get_queue(self):
        name = self.queue_var.get().strip()
        if not core.valid_queue(name):
            self.log(self.t("bad_queue"), "bad")
            return None
        return name

    def get_ip(self):
        ip = self.ip_var.get().strip()
        if not core.valid_ip(ip):
            self.log(self.t("bad_ip"), "bad")
            return None
        return ip

    # ----------------------------------------------------------- actions
    def refresh(self):
        name = self.get_queue()
        if not name or self.busy:
            return

        def work():
            info = core.queue_info(name)
            port = core.port_open(info["ip"]) if info["ip"] else None
            defaults = core.read_defaults(name) if info["exists"] else None
            return info, port, core.driver_installed(), defaults

        def done(result):
            info, port, driver, defaults = result
            self._set_status("st_queue", self.t("yes") if info["exists"] else self.t("no"),
                             info["exists"])
            self._set_status("st_ip", info["ip"] or self.t("unknown"), None)
            self._set_status("st_port", self.t("unknown") if port is None else
                             self.t("open") if port else self.t("closed"), port)
            self._set_status("st_driver", self.t("yes") if driver else self.t("no"), driver)
            if info["ip"] and not self.ip_var.get():
                self.ip_var.set(info["ip"])
            if defaults:
                for key, value in defaults.items():
                    self.default_vars[key].set(value)
                    self.job_vars[key].set(value)

        # Status is quiet: no "working" line in the log for every refresh
        self.set_busy(True)

        def worker():
            try:
                self.jobs.put(("refresh", work(), None, done))
            except Exception as exc:
                self.jobs.put(("refresh", None, exc, None))
        threading.Thread(target=worker, daemon=True).start()

    def _set_status(self, key, text, good):
        self.status_vars[key].set(text)
        color = FG if good is None else GOOD if good else BAD
        self.status_labels[key].configure(foreground=color)

    def do_install(self):
        name, ip = self.get_queue(), self.get_ip()
        if name and ip:
            self.run_job(self.t("install"), lambda: core.install(ip, name),
                         lambda r: self.report(self.t("install"), r))

    def do_change_ip(self):
        name, ip = self.get_queue(), self.get_ip()
        if name and ip:
            self.run_job(self.t("change_ip"), lambda: core.set_ip(name, ip),
                         lambda r: self.report(self.t("change_ip"), r))

    def do_repair(self):
        name = self.get_queue()
        if name:
            self.run_job(self.t("repair"), lambda: core.repair(name),
                         lambda r: self.report(self.t("repair"), r))

    def do_remove(self):
        name = self.get_queue()
        if not name:
            return
        # A small yes/no question, because removing cannot be undone
        from tkinter import messagebox
        if messagebox.askyesno("Thermagull", self.t("confirm_remove")):
            self.run_job(self.t("remove"), lambda: core.uninstall(name),
                         lambda r: self.report(self.t("remove"), r))

    def do_test(self):
        name = self.get_queue()
        if name:
            self.run_job(self.t("test"), lambda: core.print_test(name),
                         lambda r: self.report(self.t("test"), r))

    def do_save_defaults(self):
        name = self.get_queue()
        if name:
            values = {k: v.get() for k, v in self.default_vars.items()}
            self.run_job(self.t("save"), lambda: core.save_defaults(name, values),
                         lambda r: self.report(self.t("save"), r))

    # ----------------------------------------------------------- preview
    def choose_file(self):
        path = filedialog.askopenfilename(
            title=self.t("choose"),
            filetypes=[("Documents", "*.pdf *.txt *.png *.jpg *.jpeg *.gif *.ps"),
                       ("All files", "*")])
        if path:
            self.file_path = path
            self.file_var.set(path)
            self.do_preview()                  # show it right away

    def job_options(self):
        return {k: v.get() for k, v in self.job_vars.items()}

    def do_preview(self):
        if not self.file_path:
            self.log(self.t("pick_file"), "bad")
            return
        path, options = self.file_path, self.job_options()
        self.run_job(self.t("make_preview"), lambda: core.make_preview(path, options),
                     self.show_preview)

    def show_preview(self, result):
        self.canvas.delete("all")
        if not result["pgm"]:
            self.info_var.set(self.t("empty"))
            self.log(self.t("empty"))
            return
        # Tk reads PGM pictures itself, no extra image library needed.
        # base64 is the data format every Tk version accepts.
        self.preview_image = tk.PhotoImage(data=base64.b64encode(result["pgm"]), format="PPM")
        self.receipt = self.canvas.create_image(0, 0, image=self.preview_image, anchor="n")
        width = self.preview_image.width()
        # Dashed red lines where the printer will cut
        for row in result["cuts"]:
            self.canvas.create_line(-width // 2 - 20, row, width // 2 + 20, row,
                                    fill=BAD, dash=(6, 4), tags="cut")
        self.canvas.configure(scrollregion=(-width, -10, width, result["rows"] + 10))
        self._center_receipt()
        self.canvas.yview_moveto(0)
        self.info_var.set(self.t("info").format(mm=result["length_mm"], cuts=len(result["cuts"])))
        self.log(f"{self.t('make_preview')}: {self.t('done')}", "good")

    def _center_receipt(self):
        """Keep the receipt in the middle of the canvas when the window resizes."""
        if self.preview_image is None:
            return
        width = self.preview_image.width()
        half = max(self.canvas.winfo_width() // 2, width // 2 + 20)
        self.canvas.configure(scrollregion=(-half, -10, half,
                                            self.preview_image.height() + 10))
        self.canvas.xview_moveto(0)

    def do_print(self):
        name = self.get_queue()
        if not name:
            return
        if not self.file_path:
            self.log(self.t("pick_file"), "bad")
            return
        path, options = self.file_path, self.job_options()
        self.run_job(self.t("print"), lambda: core.print_file(name, path, options),
                     lambda r: self.report(self.t("print"), r))

    # ------------------------------------------------------ images library
    COLS = 3                         # thumbnails per row in the grid

    def _build_images_tab(self, tab):
        """A kept library of pictures: add, print and delete them."""
        top = ttk.Frame(tab)
        top.pack(fill="x")
        button = self.tr(RoundedButton(top, command=self.add_image, style="Accent.TButton"), "add_image")
        button.pack(side="left")
        self.action_buttons.append(button)
        ttk.Label(top, textvariable=self.image_count_var, style="Dim.TLabel").pack(side="left", padx=12)
        # Print / Rename / Delete act on the selected picture
        self.img_delete_btn = self.tr(RoundedButton(top, command=self.delete_image), "del_image")
        self.img_delete_btn.pack(side="right")
        self.img_rename_btn = self.tr(RoundedButton(top, command=self.rename_image), "rename")
        self.img_rename_btn.pack(side="right", padx=6)
        self.img_print_btn = self.tr(RoundedButton(top, command=self.print_image, style="Accent.TButton"), "print")
        self.img_print_btn.pack(side="right", padx=6)
        self.action_buttons += [self.img_delete_btn, self.img_rename_btn, self.img_print_btn]

        # The scrollable grid of thumbnails
        self.images_grid = self._vscroll(tab)
        self.refresh_images()

    def _load_thumb(self, path):
        """A Tk image for the grid, or None when we can't preview this file."""
        display = core.make_thumbnail(path)        # a PNG/GIF path, or None
        if display is None:
            return None
        try:
            img = tk.PhotoImage(file=str(display))
        except tk.TclError:
            return None
        # A native PNG/GIF can be large, so shrink it to about 150 px
        biggest = max(img.width(), img.height())
        factor = max(1, (biggest + 149) // 150)
        if factor > 1:
            img = img.subsample(factor, factor)
        return img

    def refresh_images(self):
        """Rebuild the thumbnail grid from the library on disk."""
        for child in self.images_grid.winfo_children():
            child.destroy()
        self.thumb_refs.clear()
        self.image_cells.clear()
        pictures = core.list_images()
        self.image_count_var.set(self.t("img_count").format(n=len(pictures)))
        self._mtg_refresh_library()                 # keep the MTG dropdown in step
        if self.selected_image not in pictures:
            self.selected_image = None
        if not pictures:
            ttk.Label(self.images_grid, text=self.t("no_images"), style="Dim.TLabel").grid(
                row=0, column=0, padx=8, pady=20, sticky="w")
            self._update_image_buttons()
            return
        for index, path in enumerate(pictures):
            self._add_cell(path, index)
        self._update_image_buttons()

    def _add_cell(self, path, index):
        """One picture in the grid: thumbnail (or placeholder) + short name."""
        # A 2-px frame that turns amber when the picture is selected
        cell = tk.Frame(self.images_grid, bg=BG, padx=2, pady=2)
        cell.grid(row=index // self.COLS, column=index % self.COLS, padx=6, pady=6, sticky="n")
        inner = tk.Frame(cell, bg=PANEL, padx=6, pady=6)
        inner.pack()
        thumb = self._load_thumb(path)
        if thumb is not None:
            self.thumb_refs.append(thumb)           # or Tk throws the image away
            picture = tk.Label(inner, image=thumb, bg=PANEL)
        else:
            picture = tk.Label(inner, text=self.t("no_preview"), bg=PANEL, fg=DIM,
                               width=16, height=6, font=FONT_SMALL)
        picture.pack()
        name = path.name if len(path.name) <= 22 else path.name[:19] + "..."
        caption = tk.Label(inner, text=name, bg=PANEL, fg=FG, font=FONT_SMALL)
        caption.pack(pady=(4, 0))
        # Clicking anywhere in the cell selects the picture
        for widget in (cell, inner, picture, caption):
            widget.bind("<Button-1>", lambda e, p=path: self.select_image(p))
        self.image_cells[path] = cell
        if path == self.selected_image:
            cell.configure(bg=ACCENT)

    def select_image(self, path):
        self.selected_image = path
        for other, cell in self.image_cells.items():
            cell.configure(bg=ACCENT if other == path else BG)
        self._update_image_buttons()

    def _update_image_buttons(self):
        state = ["!disabled"] if self.selected_image else ["disabled"]
        if not self.busy:
            self.img_print_btn.state(state)
            self.img_rename_btn.state(state)
            self.img_delete_btn.state(state)

    def add_image(self):
        paths = filedialog.askopenfilenames(
            title=self.t("add_image"),
            filetypes=[("Images", "*.png *.gif *.jpg *.jpeg *.bmp *.webp *.tif *.tiff"),
                       ("All files", "*")])
        added = None
        for path in paths:
            try:
                added = core.add_image(path)
            except (ValueError, OSError) as err:
                self.log(str(err), "bad")
        if added is not None:
            self.log(self.t("added_image").format(name=added.name), "good")
            self.selected_image = added
            self.refresh_images()
            self._mtg_refresh_library()             # show the new picture in MTG too

    def print_image(self):
        name = self.get_queue()
        if not name:
            return
        if not self.selected_image:
            self.log(self.t("pick_image"), "bad")
            return
        path = self.selected_image
        self.run_job(self.t("print"), lambda: core.print_image(name, path),
                     lambda r: self.report(self.t("print"), r))

    def rename_image(self):
        """Give the selected picture a name of your own (keeps the file type)."""
        if not self.selected_image:
            self.log(self.t("pick_image"), "bad")
            return
        from tkinter import simpledialog
        current = self.selected_image.stem
        new_name = simpledialog.askstring(self.t("rename"), self.t("rename_prompt"),
                                          initialvalue=current, parent=self.root)
        if not new_name or new_name.strip() == current:
            return
        try:
            renamed = core.rename_image(self.selected_image, new_name)
        except (ValueError, OSError) as err:
            self.log(str(err), "bad")
            return
        self.selected_image = renamed
        self.log(self.t("renamed").format(name=renamed.name), "good")
        self.refresh_images()

    def delete_image(self):
        if not self.selected_image:
            self.log(self.t("pick_image"), "bad")
            return
        from tkinter import messagebox
        if not messagebox.askyesno("Thermagull", self.t("confirm_del_image")):
            return
        try:
            core.delete_image(self.selected_image)
        except (ValueError, OSError) as err:
            self.log(str(err), "bad")
            return
        self.selected_image = None
        self.refresh_images()

    # ------------------------------------------------------------- MTG tokens
    def _build_mtg_tab(self, tab):
        """Design and print Magic: The Gathering tokens.

        The fields are the single source of truth: picking a ready-made token
        and pressing "Use" just fills them in, so the preview and the shown
        command always match exactly what you see.
        """
        # Without Pillow we can't draw anything - say so and stop.
        if not core.mtg_available():
            ttk.Label(tab, text=self.t("mtg_no_pillow"), style="Dim.TLabel",
                      wraplength=640, justify="left").pack(anchor="w", pady=20)
            return

        # Everything lives in a vertical scroll area, so every control stays
        # reachable even in a small window (no more hidden buttons).
        content = self._vscroll(tab)

        # --- top: a quick menu of ready-made tokens (click one), + symbols help
        head = ttk.Frame(content)
        head.pack(fill="x")
        self.tr(ttk.Label(head, style="Dim.TLabel"), "mtg_menu_label").pack(side="left")
        self.tr(RoundedButton(head, command=self.mtg_show_symbols), "mtg_symbols").pack(side="right")
        self.mtg_menu = ttk.Frame(content)
        self.mtg_menu.pack(fill="x", pady=(2, 6))
        self.mtg_menu_buttons = {}
        for key in core.mtg_presets():
            button = RoundedButton(self.mtg_menu, text=key.capitalize(), style="Token.TButton",
                                command=lambda k=key: self.mtg_pick_preset(k))
            self.mtg_menu_buttons[key] = button
            self.action_buttons.append(button)
        self._tok_cols = 0
        self.mtg_menu.bind("<Configure>", self._reflow_tokens)
        self.tr(ttk.Label(content, style="Dim.TLabel"), "mtg_hint").pack(anchor="w", pady=(0, 8))

        # --- body: a "Token" panel on the left, a "Preview" panel on the right
        body = ttk.Frame(content)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)

        details = self.tr(ttk.LabelFrame(body, style="Panel.TLabelframe", padding=10), "mtg_details")
        details.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        details.columnconfigure(1, weight=1)

        def label(row, key, parent=details):
            # Right-aligned labels in a fixed-width first column line the fields up
            lbl = self.tr(ttk.Label(parent, width=13, anchor="e"), key)
            lbl.grid(row=row, column=0, sticky="e", pady=4, padx=(0, 8))
            return lbl

        label(0, "mtg_name")
        self._entry(details, textvariable=self.mtg_name_var).grid(row=0, column=1, sticky="we", pady=4)
        label(1, "mtg_type")
        self._entry(details, textvariable=self.mtg_type_var).grid(row=1, column=1, sticky="we", pady=4)

        # Power/Toughness and Color share one row to keep the form short
        label(2, "mtg_pt")
        pt_color = ttk.Frame(details)
        pt_color.grid(row=2, column=1, sticky="we", pady=4)
        self._entry(pt_color, textvariable=self.mtg_pt_var, width=8).pack(side="left")
        self.tr(ttk.Label(pt_color), "mtg_color").pack(side="left", padx=(16, 6))
        self._menu(pt_color, self.mtg_color_var, core.mtg_colors(), width=11).pack(side="left")

        # Rules text: a small multi-line box (symbols are written as {T}, {G}, ...)
        self.tr(ttk.Label(details, anchor="e", width=13), "mtg_text").grid(
            row=3, column=0, sticky="ne", pady=(8, 2), padx=(0, 8))
        self.mtg_text = tk.Text(details, height=3, width=30, bg=PANEL, fg=FG, insertbackground=ACCENT,
                                relief="flat", highlightthickness=1, highlightbackground=BORDER,
                                highlightcolor=ACCENT, font=FONT_SMALL, wrap="word", padx=6, pady=6)
        self.mtg_text.grid(row=3, column=1, sticky="we", pady=(8, 2))

        # Clickable symbol picker: click one to drop its {code} into the rules
        # text at the cursor. The "Symbols..." button still lists all of them.
        self.tr(ttk.Label(details, anchor="e", width=13), "mtg_insert").grid(
            row=4, column=0, sticky="ne", pady=(4, 2), padx=(0, 8))
        palette = ttk.Frame(details)
        palette.grid(row=4, column=1, sticky="we", pady=(4, 2))
        picker = ["{T}", "{Q}", "{W}", "{U}", "{B}", "{R}", "{G}", "{C}",
                  "{X}", "{0}", "{1}", "{2}", "{3}", "{4}", "{5}", "{6}"]
        self.symbol_imgs = []                   # keep PhotoImage references alive
        for i, code in enumerate(picker):
            self._mtg_symbol_button(palette, code).grid(
                row=i // 8, column=i % 8, padx=2, pady=2)

        # Picture (optional): browse for a file, or pick one from the Images library
        art = self.tr(ttk.LabelFrame(details, style="Panel.TLabelframe", padding=8), "mtg_art")
        art.grid(row=5, column=0, columnspan=2, sticky="we", pady=(12, 0))
        art.columnconfigure(1, weight=1)
        self.tr(ttk.Label(art, width=13, anchor="e"), "mtg_file").grid(row=0, column=0, sticky="e", padx=(0, 8))
        self._entry(art, textvariable=self.mtg_art_var).grid(row=0, column=1, sticky="we")
        self.tr(RoundedButton(art, command=self.mtg_choose_art), "mtg_browse").grid(row=0, column=2, padx=(6, 0))
        self.tr(ttk.Label(art, width=13, anchor="e"), "mtg_from_images").grid(row=1, column=0, sticky="e", padx=(0, 8), pady=(6, 0))
        # The list is refreshed when the MTG tab is shown and after an image is
        # added (see _mtg_refresh_library), so new pictures appear here.
        self.mtg_lib_combo = self._menu(art, self.mtg_lib_var, [], width=None,
                                        command=lambda *_: self._mtg_pick_library())
        self.mtg_lib_combo.grid(row=1, column=1, columnspan=2, sticky="we", pady=(6, 0))
        self._mtg_refresh_library()                 # fill it in once at build
        # Make the current picture the saved default for the chosen ready-made
        # token (so it is used automatically), or clear that default again.
        default_row = ttk.Frame(art)
        default_row.grid(row=2, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.tr(RoundedButton(default_row, command=self.mtg_set_default), "mtg_set_default").pack(side="left")
        self.tr(RoundedButton(default_row, command=self.mtg_clear_default), "mtg_clear_default").pack(
            side="left", padx=(6, 0))

        # --- right: the live preview in a fixed, card-shaped slot
        preview = self.tr(ttk.LabelFrame(body, style="Panel.TLabelframe", padding=10), "mtg_preview_title")
        preview.grid(row=0, column=1, sticky="n")
        # A fixed slot (same 63:88 card shape) keeps the panel tidy whether or
        # not a card is shown, and stops the placeholder text from being clipped.
        slot = tk.Frame(preview, bg="#0d1016", width=270, height=378)
        slot.pack()
        slot.pack_propagate(False)
        self.mtg_canvas = tk.Label(slot, bg="#0d1016", fg=DIM, font=FONT_SMALL,
                                   wraplength=230, justify="center", text=self.t("mtg_preview_empty"))
        self.tr(self.mtg_canvas, "mtg_preview_empty")       # keep placeholder translated
        self.mtg_canvas.pack(expand=True)

        # --- actions: copies + cut on the left, the three buttons on the right
        actions = ttk.Frame(content)
        actions.pack(fill="x", pady=(10, 0))
        self.tr(ttk.Label(actions), "mtg_copies").pack(side="left")
        ttk.Spinbox(actions, from_=1, to=50, width=4, textvariable=self.mtg_copies_var).pack(side="left", padx=6)
        self.tr(self._check(actions, variable=self.mtg_cut_var), "mtg_cut").pack(side="left", padx=12)
        for key, command, style in (("mtg_save", self.mtg_save, "TButton"),
                                    ("print", self.mtg_print, "Accent.TButton"),
                                    ("mtg_preview", self.mtg_preview, "TButton")):
            button = self.tr(RoundedButton(actions, command=command, style=style), key)
            button.pack(side="right", padx=(6, 0))
            self.action_buttons.append(button)

        # --- the equivalent command, with a Copy button
        cmd_box = ttk.Frame(content)
        cmd_box.pack(fill="x", pady=(10, 0))
        self.tr(ttk.Label(cmd_box, style="Dim.TLabel"), "mtg_command").pack(anchor="w")
        cmd_row = ttk.Frame(cmd_box)
        cmd_row.pack(fill="x", pady=(2, 0))
        self._entry(cmd_row, textvariable=self.mtg_cmd_var).pack(
            side="left", fill="x", expand=True)
        self.tr(RoundedButton(cmd_row, command=self.mtg_copy_command), "mtg_copy").pack(side="left", padx=(6, 0))

        # Keep the command line in step with the fields as they change
        for var in (self.mtg_name_var, self.mtg_type_var, self.mtg_pt_var, self.mtg_color_var,
                    self.mtg_art_var, self.mtg_copies_var):
            var.trace_add("write", lambda *_: self._mtg_update_command())
        self.mtg_cut_var.trace_add("write", lambda *_: self._mtg_update_command())
        self.mtg_text.bind("<KeyRelease>", lambda e: self._mtg_update_command())

    def _mtg_fields(self):
        """Collect the five fields (plus art) from the form into a dict."""
        return {
            "name": self.mtg_name_var.get(),
            "type_line": self.mtg_type_var.get(),
            "pt": self.mtg_pt_var.get(),
            "color": self.mtg_color_var.get(),
            "text": self.mtg_text.get("1.0", "end-1c"),
            "art": self.mtg_art_var.get(),
        }

    def _mtg_copies(self):
        try:
            return max(1, int(self.mtg_copies_var.get()))
        except ValueError:
            return 1

    def _mtg_update_command(self):
        """Refresh the read-only command box; empty while there is no name yet."""
        try:
            self.mtg_cmd_var.set(core.mtg_command(self._mtg_fields(),
                                                  self._mtg_copies(), self.mtg_cut_var.get()))
        except RuntimeError:
            self.mtg_cmd_var.set("")

    def _reflow_tokens(self, event=None):
        """Lay the token-menu buttons out in as many columns as the width allows."""
        width = self.mtg_menu.winfo_width()
        cols = max(1, width // 104)                 # ~104 px per button incl. padding
        if cols == self._tok_cols:
            return                                  # nothing changed, skip the churn
        self._tok_cols = cols
        for index, key in enumerate(core.mtg_presets()):
            self.mtg_menu_buttons[key].grid(row=index // cols, column=index % cols,
                                            sticky="we", padx=2, pady=2)
        for col in range(cols):
            self.mtg_menu.columnconfigure(col, weight=1, uniform="tok")

    def _highlight_token(self, key):
        """Show which ready-made token is loaded by tinting its button gold."""
        for other, button in self.mtg_menu_buttons.items():
            button.configure(style="TokenOn.TButton" if other == key else "Token.TButton")

    def mtg_pick_preset(self, key):
        """A token-menu button was clicked: load it straight away."""
        self.mtg_preset_var.set(key)
        self._highlight_token(key)
        self.mtg_load_preset(key)

    def mtg_load_preset(self, key=None):
        """Fill the fields from a ready-made token, then preview it."""
        key = (key or self.mtg_preset_var.get()).strip()
        preset = core.mtg_preset(key) if key else None
        if not preset:
            return
        name, type_line, pt, color, text = preset
        self.mtg_name_var.set(name)
        self.mtg_type_var.set(type_line)
        self.mtg_pt_var.set(pt)
        self.mtg_color_var.set(color or "Colorless")
        self.mtg_text.delete("1.0", "end")
        self.mtg_text.insert("1.0", text)
        # If this token has a saved default picture, use it. Otherwise keep the
        # current one, so you can put the same art on several tokens by hand.
        default = core.mtg_default_art(key)
        if default:
            self.mtg_art_var.set(str(default))
            self.mtg_lib_var.set("")
        self._mtg_update_command()
        self.mtg_preview()

    def mtg_choose_art(self):
        path = filedialog.askopenfilename(
            title=self.t("mtg_art"),
            filetypes=[("Images", "*.png *.gif *.jpg *.jpeg *.bmp *.webp *.tif *.tiff"),
                       ("All files", "*")])
        if path:
            self.mtg_art_var.set(path)
            self.mtg_lib_var.set("")            # a browsed file overrides the library pick

    def _mtg_refresh_library(self):
        """Fill the dropdown with the kept Images-tab pictures (name -> path)."""
        if not hasattr(self, "mtg_lib_combo"):
            return                                  # MTG tab not built (no Pillow)
        self._mtg_art_map = {p.name: p for p in core.list_images()}
        # CTkOptionMenu needs at least one value, so show a dash when empty.
        self.mtg_lib_combo.configure(values=list(self._mtg_art_map) or ["-"])

    def _mtg_pick_library(self):
        """Use the picture chosen in the Images-library dropdown as the card art."""
        name = self.mtg_lib_var.get()
        path = getattr(self, "_mtg_art_map", {}).get(name)
        if path:
            self.mtg_art_var.set(str(path))
            self.mtg_preview()

    def _mtg_show_card(self, png_path):
        """Load a rendered card PNG into the preview label, shrunk to fit."""
        try:
            image = tk.PhotoImage(file=str(png_path))
        except tk.TclError:
            return
        # Aim for ~360 px tall so the card nearly fills the 378 px preview slot
        factor = max(1, (max(image.width(), image.height()) + 359) // 360)
        if factor > 1:
            image = image.subsample(factor, factor)
        self.mtg_preview_image = image                  # keep a reference alive
        self.mtg_canvas.configure(image=image, text="")   # slot has a fixed size

    def mtg_preview(self):
        """Render the current token to a temp PNG and show it."""
        if not self.mtg_name_var.get().strip():
            self.log(self.t("mtg_need_name"), "bad")
            return
        out = Path(core.thumbs_dir().parent) / "mtg-preview.png"
        self.run_job(self.t("mtg_preview"),
                     lambda: core.mtg_render_png(self._mtg_fields(), out),
                     lambda r: self._mtg_show_card(r))

    def mtg_print(self):
        """Send the current token to the printer."""
        name = self.get_queue()
        if not name:
            return
        if not self.mtg_name_var.get().strip():
            self.log(self.t("mtg_need_name"), "bad")
            return
        fields = self._mtg_fields()
        ip = self.ip_var.get().strip()
        copies, cut = self._mtg_copies(), self.mtg_cut_var.get()
        self.run_job(self.t("print"),
                     lambda: core.mtg_print(name, ip, fields, copies, cut),
                     lambda r: self.report(self.t("print"), r))

    def mtg_save(self):
        """Save the current token as a PNG the user picks."""
        if not self.mtg_name_var.get().strip():
            self.log(self.t("mtg_need_name"), "bad")
            return
        path = filedialog.asksaveasfilename(defaultextension=".png",
                                            filetypes=[("PNG image", "*.png")])
        if not path:
            return
        self.run_job(self.t("mtg_save"),
                     lambda: core.mtg_render_png(self._mtg_fields(), path),
                     lambda r: self.log(self.t("mtg_saved").format(name=Path(r).name), "good"))

    def mtg_copy_command(self):
        """Copy the shown command line to the clipboard."""
        command = self.mtg_cmd_var.get()
        if command:
            self.root.clipboard_clear()
            self.root.clipboard_append(command)

    def mtg_set_default(self):
        """Save the current picture as the chosen ready-made token's default."""
        key = self.mtg_preset_var.get().strip()
        if not key:
            self.log(self.t("mtg_need_preset"), "bad")
            return
        art = self.mtg_art_var.get().strip()
        if not art:
            self.log(self.t("mtg_need_pic"), "bad")
            return
        try:
            core.mtg_set_default_art(key, art)
        except (ValueError, OSError) as err:
            self.log(str(err), "bad")
            return
        self.log(self.t("mtg_default_set").format(name=key), "good")

    def mtg_clear_default(self):
        """Remove the chosen ready-made token's default picture."""
        key = self.mtg_preset_var.get().strip()
        if not key:
            self.log(self.t("mtg_need_preset"), "bad")
            return
        core.mtg_clear_default_art(key)
        self.log(self.t("mtg_default_cleared").format(name=key), "good")

    def _mtg_symbol_button(self, parent, code):
        """A little clickable chip showing the drawn symbol (code as a fallback)."""
        png = core.mtg_symbol_png(code)
        if png:
            try:
                image = tk.PhotoImage(file=str(png))
                self.symbol_imgs.append(image)      # or Tk drops the picture
                # Transparent PNG on the dark panel: no white box around it.
                chip = tk.Label(parent, image=image, bg=BG, cursor="hand2", bd=0)
                chip.bind("<Button-1>", lambda e, c=code: self._mtg_insert_symbol(c))
                chip.bind("<Enter>", lambda e, w=chip: w.configure(bg=HOVER))
                chip.bind("<Leave>", lambda e, w=chip: w.configure(bg=BG))
                return chip
            except tk.TclError:
                pass
        # Fallback: a plain text button with the code
        return RoundedButton(parent, text=code, style="Token.TButton",
                             command=lambda c=code: self._mtg_insert_symbol(c))

    def _mtg_insert_symbol(self, code):
        """Drop a {symbol} into the rules text at the cursor, from the picker."""
        self.mtg_text.insert("insert", code)
        self.mtg_text.focus_set()
        self._mtg_update_command()

    def mtg_show_symbols(self):
        """Pop up the list of mana symbols usable in the rules text."""
        from tkinter import messagebox
        messagebox.showinfo(self.t("mtg_symbols_title"), core.mtg_symbols())

    # --------------------------------------------------- Text and QR tabs
    # These two print straight to the printer over the network (ESC/POS on
    # port 9100), the same way the tools/ scripts do. They do not go through
    # the CUPS queue, so they use the printer's own commands: real bold and
    # double-size text, and the printer's built-in QR code.
    @staticmethod
    def _tool(name):
        """Import a module from tools/ (escpos, qrbon), or None if it is missing."""
        if core.TOOLS_DIR.is_dir() and str(core.TOOLS_DIR) not in sys.path:
            sys.path.insert(0, str(core.TOOLS_DIR))
        try:
            return __import__(name)
        except ImportError:
            return None

    def _send_job(self, title, make_bytes):
        """Build ESC/POS bytes in the background and send them to the printer IP."""
        ip = self.get_ip()                       # logs a message if the IP is missing
        escpos = self._tool("escpos")
        if escpos is None:
            self.log(self.t("w_no_tools"), "bad")
        elif ip:
            self.run_job(title, lambda: escpos.print_receipt(ip, make_bytes()),
                         lambda _: self.log(f"{title}: {self.t('w_sent')}", "good"))

    def _build_text_tab(self, tab):
        """A small word processor: style parts of the text, then print it."""
        self.text_cut = tk.BooleanVar(value=True)
        self.text_file = None                    # Path of the open note, None = not saved yet
        self.text_file_var = tk.StringVar()

        # --- note row: new / open / save, and the name of the open note
        files = ttk.Frame(tab)
        files.pack(fill="x", pady=(0, 6))
        for key, command in (("ed_new", self.text_new), ("ed_open", self.text_open),
                             ("ed_save", self.text_save), ("ed_saveas", self.text_save_as)):
            self.tr(RoundedButton(files, style="Token.TButton", command=command),
                    key).pack(side="left", padx=(0, 4))
        ttk.Label(files, textvariable=self.text_file_var, style="Dim.TLabel").pack(side="left", padx=10)
        self.tr(ttk.Label(tab, style="Dim.TLabel", wraplength=900, justify="left"),
                "text_hint").pack(anchor="w", pady=(0, 6))

        # --- toolbar: character styles | sizes | line alignment | clear
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 6))
        groups = (
            (("ed_bold", lambda: self.text_toggle("bold")),
             ("ed_underline", lambda: self.text_toggle("underline")),
             ("ed_invert", lambda: self.text_toggle("invert"))),
            (("ed_normal", lambda: self.text_size(None)),
             ("ed_big", lambda: self.text_size("big")),
             ("ed_huge", lambda: self.text_size("huge"))),
            (("ed_left", lambda: self.text_align(None)),
             ("ed_center", lambda: self.text_align("center")),
             ("ed_right", lambda: self.text_align("right"))),
            (("ed_clear", self.text_clear_style),),
        )
        for group in groups:
            for key, command in group:
                self.tr(RoundedButton(bar, style="Token.TButton", command=command),
                        key).pack(side="left", padx=(0, 4))
            ttk.Frame(bar, width=14).pack(side="left")       # a gap between groups

        self.text_box = tk.Text(tab, height=8, bg=PANEL, fg=FG, insertbackground=ACCENT,
                                relief="flat", highlightthickness=1, highlightbackground=BORDER,
                                highlightcolor=ACCENT, font=FONT, wrap="word", padx=8, pady=6,
                                undo=True)
        self.text_box.pack(fill="both", expand=True)
        # How each style looks in the editor. Bold and the sizes need a font of
        # their own, and fonts do not combine, so those are drawn with helper
        # tags ("f_...") that _text_restyle() rebuilds after every change.
        self.text_box.tag_configure("underline", underline=True)
        self.text_box.tag_configure("invert", background=FG, foreground=BG)
        self.text_box.tag_configure("center", justify="center")
        self.text_box.tag_configure("right", justify="right")
        self.text_box.tag_raise("sel")                         # keep the selection visible
        self.text_box.bind("<Control-b>", lambda e: self.text_toggle("bold") or "break")
        self.text_box.bind("<Control-u>", lambda e: self.text_toggle("underline") or "break")

        opts = ttk.Frame(tab)
        opts.pack(fill="x", pady=8)
        self.tr(self._check(opts, variable=self.text_cut), "w_cut").pack(side="left")
        button = self.tr(RoundedButton(opts, style="Accent.TButton", command=self.print_text), "print")
        button.pack(side="right")
        self.action_buttons.append(button)
        self.text_box.bind("<Control-s>", lambda e: self.text_save() or "break")
        self._text_restore_draft()               # bring back what was there last time

    # --- notes: save the text with its styles, and open it again
    def _text_set_file(self, path):
        self.text_file = path
        self.text_file_var.set(path.name if path else self.t("ed_untitled"))

    def _text_load(self, lines):
        """Replace the editor's content with styled lines."""
        box = self.text_box
        box.delete("1.0", "end")
        for number, (align, runs) in enumerate(lines):
            if number:
                box.insert("end", "\n")
            for text, styles in runs:
                box.insert("end", text, tuple(styles))
        for number, (align, runs) in enumerate(lines, start=1):
            if align in ALIGN_STYLES:
                box.tag_add(align, f"{number}.0", f"{number}.0 lineend +1c")
        self._text_restyle()

    def _draft_file(self):
        return core.notes_dir().parent / ("draft" + NOTE_EXT)

    def _text_restore_draft(self):
        """Load the text that was in the editor when the app was last closed."""
        self._text_set_file(None)
        try:
            draft = json.loads(self._draft_file().read_text(encoding="utf-8"))
            self._text_load(note_from_json(json.dumps(draft)))
            if draft.get("file") and Path(draft["file"]).exists():
                self._text_set_file(Path(draft["file"]))
        except (OSError, ValueError):
            pass                                 # no draft yet, or an unreadable one

    def _text_save_draft(self):
        """Remember the editor's content for next time (called when the app closes)."""
        try:
            draft = json.loads(note_to_json(self._text_lines()))
            draft["file"] = str(self.text_file) if self.text_file else ""
            self._draft_file().write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
        except (OSError, tk.TclError):
            pass

    def text_new(self):
        from tkinter import messagebox
        if self.text_box.get("1.0", "end-1c").strip() and not messagebox.askyesno(
                "Thermagull", self.t("ed_confirm_new")):
            return
        self._text_load([("left", [])])
        self._text_set_file(None)

    def text_open(self):
        path = filedialog.askopenfilename(
            initialdir=str(core.notes_dir()),
            filetypes=[("Thermagull note", "*" + NOTE_EXT), ("All files", "*")])
        if not path:
            return
        try:
            self._text_load(note_from_json(Path(path).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            self.log(self.t("ed_bad_file"), "bad")
            return
        self._text_set_file(Path(path))
        self.log(self.t("ed_opened").format(name=Path(path).name), "good")

    def text_save(self):
        if self.text_file is None:
            return self.text_save_as()
        try:
            self.text_file.write_text(note_to_json(self._text_lines()), encoding="utf-8")
        except OSError as err:
            self.log(str(err), "bad")
            return
        self.log(self.t("ed_saved").format(name=self.text_file.name), "good")

    def text_save_as(self):
        path = filedialog.asksaveasfilename(
            initialdir=str(core.notes_dir()), defaultextension=NOTE_EXT,
            filetypes=[("Thermagull note", "*" + NOTE_EXT)])
        if path:
            self._text_set_file(Path(path))
            self.text_save()

    def _text_range(self, whole_lines=False):
        """The selected text, or the cursor's line when nothing is selected."""
        box = self.text_box
        try:
            first, last = box.index("sel.first"), box.index("sel.last")
        except tk.TclError:                                    # nothing selected
            first, last = box.index("insert linestart"), box.index("insert lineend")
        if whole_lines:
            first = box.index(f"{first} linestart")
            last = box.index(f"{last} lineend +1c")            # +1c takes the line break too
        return first, last

    def text_toggle(self, style):
        """Turn a character style on for the selection, or off if it is already on."""
        first, last = self._text_range()
        box = self.text_box
        if style in box.tag_names(first):
            box.tag_remove(style, first, last)
        else:
            box.tag_add(style, first, last)
        self._text_restyle()

    def text_size(self, style):
        """Set the size of the selection: None (normal), "big" or "huge"."""
        first, last = self._text_range()
        for name in SIZE_OF:
            self.text_box.tag_remove(name, first, last)
        if style:
            self.text_box.tag_add(style, first, last)
        self._text_restyle()

    def text_align(self, style):
        """Align the selected lines: None (left), "center" or "right"."""
        first, last = self._text_range(whole_lines=True)
        for name in ALIGN_STYLES:
            self.text_box.tag_remove(name, first, last)
        if style:
            self.text_box.tag_add(style, first, last)

    def text_clear_style(self):
        first, last = self._text_range()
        for name in CHAR_STYLES:
            self.text_box.tag_remove(name, first, last)
        self._text_restyle()

    def _text_runs(self):
        """The editor's content as a list of (text, set of character styles)."""
        active, runs = set(), []
        for kind, value, _ in self.text_box.dump("1.0", "end-1c", tag=True, text=True):
            if kind == "tagon" and value in CHAR_STYLES:
                active.add(value)
            elif kind == "tagoff":
                active.discard(value)
            elif kind == "text":
                runs.append((value, frozenset(active)))
        return runs

    def _text_restyle(self):
        """Redraw bold and big text in the editor with matching fonts."""
        box = self.text_box
        for name in box.tag_names():
            if name.startswith("f_"):
                box.tag_delete(name)
        position = "1.0"
        for text, styles in self._text_runs():
            end = box.index(f"{position} +{len(text)}c")
            size = {1: FONT[1], 2: 18, 3: 26}[max([SIZE_OF.get(n, 1) for n in styles] or [1])]
            bold = "bold" in styles
            if bold or size != FONT[1]:
                name = f"f_{size}{'b' if bold else ''}"
                box.tag_configure(name, font=(FONT[0], size, "bold" if bold else "normal"))
                box.tag_add(name, position, end)
            position = end

    def _text_lines(self):
        """Split the styled runs into lines with their alignment, ready to print."""
        lines, current, number = [], [], 1

        def close():
            nonlocal current, number
            tags = self.text_box.tag_names(f"{number}.0")
            align = next((name for name in ALIGN_STYLES if name in tags), "left")
            lines.append((align, current))
            current, number = [], number + 1

        for text, styles in self._text_runs():
            parts = text.split("\n")
            for index, part in enumerate(parts):
                if index:                                      # a line break came before this part
                    close()
                if part:
                    current.append((part, styles))
        close()
        return lines

    def print_text(self):
        if not self.text_box.get("1.0", "end-1c").strip():
            self.log(self.t("w_nothing"), "bad")
            return
        lines, cut = self._text_lines(), self.text_cut.get()   # read the editor in the GUI thread
        self._send_job(self.t("print"),
                       lambda: build_rich_receipt(self._tool("escpos").Receipt(), lines, cut))

    def _build_qr_tab(self, tab):
        """Pick a kind of code, fill in only the fields that kind needs, print."""
        self.qr_kind = "link"
        self.qr_size_key = "qr_medium"
        self.qr_values = {name: tk.StringVar() for name in
                          ("link", "text", "wifi", "email", "phone", "pass", "title")}
        self.qr_auth = tk.StringVar(value="WPA")
        self.qr_hidden = tk.BooleanVar()
        self.qr_under = tk.BooleanVar(value=True)
        self.qr_encodes = tk.StringVar()
        self.tr(ttk.Label(tab, style="Dim.TLabel"), "qr_hint").pack(anchor="w", pady=(0, 6))

        # --- what kind of code: one button each, the chosen one is gold
        kinds = ttk.Frame(tab)
        kinds.pack(fill="x", pady=(0, 8))
        self.qr_kind_buttons = {}
        for kind in ("link", "text", "wifi", "email", "phone"):
            button = self.tr(RoundedButton(kinds, style="Token.TButton",
                                           command=lambda k=kind: self.qr_select(k)), "qr_k_" + kind)
            button.pack(side="left", padx=(0, 4))
            self.qr_kind_buttons[kind] = button

        # --- the fields: one small frame per kind, only the chosen one is shown
        box = self.tr(ttk.LabelFrame(tab, style="Panel.TLabelframe", padding=10), "tab_qr")
        box.pack(fill="x")
        box.columnconfigure(0, weight=1)
        self.qr_frames = {}

        def row(parent, line, key, widget):
            self.tr(ttk.Label(parent, width=20, anchor="e"), key).grid(
                row=line, column=0, sticky="e", padx=(0, 8), pady=3)
            widget.grid(row=line, column=1, sticky="we", pady=3)

        for kind in ("link", "text", "email", "phone", "wifi"):
            frame = self.qr_frames[kind] = ttk.Frame(box)
            frame.columnconfigure(1, weight=1)
            label = {"wifi": "qr_ssid"}.get(kind, "qr_" + kind)
            row(frame, 0, label, self._entry(frame, textvariable=self.qr_values[kind]))
            if kind == "wifi":
                row(frame, 1, "qr_pass", self._entry(frame, textvariable=self.qr_values["pass"]))
                row(frame, 2, "qr_auth", self._menu(frame, self.qr_auth, ["WPA", "WEP", "none"], width=8))
                self.tr(self._check(frame, variable=self.qr_hidden), "qr_hidden").grid(
                    row=3, column=1, sticky="w", pady=3)
        common = ttk.Frame(box)
        common.grid(row=1, column=0, sticky="we")
        common.columnconfigure(1, weight=1)
        row(common, 0, "qr_caption", self._entry(common, textvariable=self.qr_values["title"]))
        sizes = ttk.Frame(common)
        self.qr_size_buttons = {}
        for key in QR_SIZES:
            button = self.tr(RoundedButton(sizes, style="Token.TButton",
                                           command=lambda k=key: self.qr_set_size(k)), key)
            button.pack(side="left", padx=(0, 4))
            self.qr_size_buttons[key] = button
        row(common, 1, "qr_size", sizes)
        self.tr(self._check(common, variable=self.qr_under), "qr_under").grid(
            row=2, column=1, sticky="w", pady=3)

        # --- show exactly what the phone will read, so there are no surprises
        self.tr(ttk.Label(tab, style="Dim.TLabel"), "qr_encodes").pack(anchor="w", pady=(10, 0))
        ttk.Label(tab, textvariable=self.qr_encodes, wraplength=900, justify="left").pack(anchor="w")
        for variable in list(self.qr_values.values()) + [self.qr_auth, self.qr_hidden]:
            variable.trace_add("write", lambda *_: self._qr_update())

        button = self.tr(RoundedButton(tab, style="Accent.TButton", command=self.print_qr), "qr_print")
        button.pack(anchor="e", pady=8)
        self.action_buttons.append(button)
        self.qr_select("link")
        self.qr_set_size("qr_medium")

    def qr_select(self, kind):
        """Show the fields for one kind of code and light up its button."""
        self.qr_kind = kind
        for name, frame in self.qr_frames.items():
            if name == kind:
                frame.grid(row=0, column=0, sticky="we")
            else:
                frame.grid_remove()
        for name, button in self.qr_kind_buttons.items():
            button.configure(style="TokenOn.TButton" if name == kind else "Token.TButton")
        self._qr_update()

    def qr_set_size(self, key):
        self.qr_size_key = key
        for name, button in self.qr_size_buttons.items():
            button.configure(style="TokenOn.TButton" if name == key else "Token.TButton")

    def _qr_content(self):
        """(payload, lines under the code) for the fields as they are now."""
        return qr_content(self.qr_kind, self.qr_values[self.qr_kind].get(),
                          self.qr_values["pass"].get(), self.qr_auth.get(), self.qr_hidden.get())

    def _qr_update(self):
        """Keep the 'the code will contain' line in step with the fields."""
        try:
            self.qr_encodes.set(self._qr_content()[0])
        except ValueError:
            self.qr_encodes.set("-")

    def print_qr(self):
        try:
            payload, lines = self._qr_content()
        except ValueError as problem:
            self.log(self.t(str(problem)), "bad")
            return
        title = self.qr_values["title"].get().strip()
        size, under = QR_SIZES[self.qr_size_key], self.qr_under.get()

        def make():
            receipt = self._tool("escpos").Receipt().center()
            if title:
                receipt.bold(True).size(2, 2).line(title).size(1, 1).bold(False).feed(1)
            receipt.qr(payload, module_size=size)
            if under:
                receipt.feed(1)
                for line in lines:
                    receipt.line(line)
            receipt.cut()
            return receipt.bytes()
        self._send_job(self.t("qr_print"), make)

    # -------------------------------------------------------------- close
    def on_close(self):
        save_config({"lang": self.lang, "queue": self.queue_var.get().strip(),
                     "ip": self.ip_var.get().strip(),
                     "wc_user": self.wc_user_var.get().strip(),      # password is never saved
                     "device_id": self.devid_var.get().strip(),
                     # Remember the window size so it opens the same next time
                     "geometry": f"{self.root.winfo_width()}x{self.root.winfo_height()}"})
        self._text_save_draft()                  # keep the Text tab's content for next time
        self.root.destroy()


def main():
    root = tk.Tk(className="Thermagull")        # className = WM_CLASS, matches the .desktop file
    ThermagullApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()

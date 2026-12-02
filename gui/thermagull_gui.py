#!/usr/bin/python3
"""
thermagull_gui.py - control panel and preview for the Thermagull receipt driver.

Two tabs:
  * Control panel: status, install / remove / change IP / repair,
    test receipt and the default options of the queue.
  * Preview: pick a file, see exactly how the receipt will look
    (it runs the real CUPS + Thermagull pipeline), then print it.

Only the Python standard library + Tkinter is used. All the real work is in
thermagull_core.py; this file is just windows and buttons.
Slow jobs run in a background thread so the window never freezes.
"""

import base64
import json
import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

# The AppImage starts Python in isolated mode (-I), which does not add this
# file's folder to the import path. Add it ourselves so thermagull_core is found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import thermagull_core as core  # noqa: E402  (import after the path fix on purpose)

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
    },
}

# Dark "harbor at night" colors
BG, PANEL, FG, DIM, ACCENT, GOOD, BAD = (
    "#14181f", "#1d2330", "#d8dee9", "#7b8496", "#e8a33d", "#8fd18f", "#e06c6c")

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
        root.geometry("900x720")
        root.minsize(760, 560)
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
        self.info_var = tk.StringVar()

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
                        bordercolor=PANEL, font=("monospace", 10))
        style.configure("TFrame", background=BG)
        style.configure("Panel.TLabelframe", background=BG, bordercolor=DIM)
        style.configure("Panel.TLabelframe.Label", background=BG, foreground=ACCENT)
        style.configure("TLabel", background=BG, foreground=FG)
        style.configure("Dim.TLabel", foreground=DIM)
        style.configure("Title.TLabel", foreground=ACCENT, font=("monospace", 14, "bold"))
        style.configure("TButton", background=PANEL, foreground=FG, padding=6)
        style.map("TButton", background=[("active", "#2a3242"), ("disabled", BG)],
                  foreground=[("disabled", DIM)])
        style.configure("Accent.TButton", foreground=ACCENT)
        style.configure("TEntry", foreground=FG, insertcolor=FG)
        style.configure("TCombobox", foreground=FG, arrowcolor=FG)
        style.map("TCombobox", fieldbackground=[("readonly", PANEL)],
                  foreground=[("readonly", FG)])
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=PANEL, foreground=DIM, padding=(14, 6))
        style.map("TNotebook.Tab", background=[("selected", BG)],
                  foreground=[("selected", ACCENT)])
        # Dropdown lists of comboboxes are plain Tk widgets, styled via the option db
        self.root.option_add("*TCombobox*Listbox.background", PANEL)
        self.root.option_add("*TCombobox*Listbox.foreground", FG)

    def _set_icon(self):
        try:
            self.icon = tk.PhotoImage(file=str(core.ICON))
            self.root.iconphoto(True, self.icon)
        except (tk.TclError, OSError):
            pass                               # no icon is fine

    def t(self, key):
        """Translate a text key into the current language."""
        return STRINGS[self.lang].get(key, key)

    def tr(self, widget, key):
        """Remember that `widget` shows text `key`, so language changes update it."""
        self.texts.append((widget, key))
        return widget

    # ---------------------------------------------------------------- layout
    def _build_top(self):
        top = ttk.Frame(self.root, padding=(12, 10))
        top.pack(fill="x")
        ttk.Label(top, text="~v~ Thermagull", style="Title.TLabel").pack(side="left")
        self.lang_button = ttk.Button(top, command=self.toggle_language, width=8)
        self.lang_button.pack(side="right")
        entry = ttk.Entry(top, textvariable=self.queue_var, width=14)
        entry.pack(side="right", padx=(4, 12))
        entry.bind("<Return>", lambda e: self.refresh())
        self.tr(ttk.Label(top), "queue").pack(side="right")

    def _build_tabs(self):
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=12)
        self.control_tab = ttk.Frame(self.notebook, padding=10)
        self.preview_tab = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(self.control_tab)
        self.notebook.add(self.preview_tab)
        self._build_control_tab(self.control_tab)
        self._build_preview_tab(self.preview_tab)

    def _option_row(self, parent, variables, row):
        """A row of labelled dropdowns, one per Thermagull option."""
        for col, (key, choices) in enumerate(core.OPTION_CHOICES.items()):
            self.tr(ttk.Label(parent, style="Dim.TLabel"), key).grid(
                row=row, column=col, sticky="w", padx=4)
            ttk.Combobox(parent, textvariable=variables[key], values=choices,
                         state="readonly", width=15).grid(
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
        self.tr(ttk.Button(box, command=self.refresh), "refresh").grid(
            row=0, column=2, rowspan=2, sticky="e", padx=8)
        box.columnconfigure(1, weight=1)

        # --- install / fix
        box = self.tr(ttk.LabelFrame(tab, style="Panel.TLabelframe", padding=8), "actions")
        box.pack(fill="x", pady=10)
        self.tr(ttk.Label(box), "ip").grid(row=0, column=0, sticky="w")
        ttk.Entry(box, textvariable=self.ip_var, width=18).grid(row=0, column=1, sticky="w", padx=6)
        buttons = ttk.Frame(box)
        buttons.grid(row=1, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.action_buttons = []
        for key, command, style in (("install", self.do_install, "Accent.TButton"),
                                    ("change_ip", self.do_change_ip, "TButton"),
                                    ("repair", self.do_repair, "TButton"),
                                    ("test", self.do_test, "TButton"),
                                    ("remove", self.do_remove, "TButton")):
            button = self.tr(ttk.Button(buttons, command=command, style=style), key)
            button.pack(side="left", padx=(0, 6))
            self.action_buttons.append(button)

        # --- default options
        box = self.tr(ttk.LabelFrame(tab, style="Panel.TLabelframe", padding=8), "defaults")
        box.pack(fill="x")
        self._option_row(box, self.default_vars, 0)
        button = self.tr(ttk.Button(box, command=self.do_save_defaults, style="Accent.TButton"), "save")
        button.grid(row=2, column=0, sticky="w", padx=4, pady=(4, 0))
        self.action_buttons.append(button)

    def _build_preview_tab(self, tab):
        # --- file + options + buttons (top)
        head = ttk.Frame(tab)
        head.pack(fill="x")
        self.tr(ttk.Label(head), "file").grid(row=0, column=0, sticky="w")
        ttk.Label(head, textvariable=self.file_var, style="Dim.TLabel").grid(
            row=0, column=1, columnspan=2, sticky="w", padx=6)
        self.tr(ttk.Button(head, command=self.choose_file), "choose").grid(row=0, column=3, sticky="e")
        head.columnconfigure(2, weight=1)

        box = self.tr(ttk.LabelFrame(tab, style="Panel.TLabelframe", padding=8), "job_opts")
        box.pack(fill="x", pady=8)
        self._option_row(box, self.job_vars, 0)
        row = ttk.Frame(box)
        row.grid(row=2, column=0, columnspan=4, sticky="w", padx=4)
        for key, command, style in (("make_preview", self.do_preview, "Accent.TButton"),
                                    ("print", self.do_print, "TButton")):
            button = self.tr(ttk.Button(row, command=command, style=style), key)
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
        frame = ttk.Frame(self.root, padding=(12, 6, 12, 12))
        frame.pack(fill="x")
        self.tr(ttk.Label(frame, style="Dim.TLabel"), "log").pack(anchor="w")
        self.log_box = tk.Text(frame, height=7, bg=PANEL, fg=FG, insertbackground=FG,
                               relief="flat", font=("monospace", 9), wrap="word")
        self.log_box.pack(fill="x")
        self.log_box.tag_configure("bad", foreground=BAD)
        self.log_box.tag_configure("good", foreground=GOOD)
        self.log_box.configure(state="disabled")

    # -------------------------------------------------------------- language
    def apply_language(self):
        self.root.title(self.t("title"))
        for widget, key in self.texts:
            widget.configure(text=self.t(key))
        self.notebook.tab(0, text=self.t("tab_control"))
        self.notebook.tab(1, text=self.t("tab_preview"))
        self.lang_button.configure(text=self.t("lang"))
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

    # -------------------------------------------------------------- close
    def on_close(self):
        save_config({"lang": self.lang, "queue": self.queue_var.get().strip(),
                     "ip": self.ip_var.get().strip()})
        self.root.destroy()


def main():
    root = tk.Tk(className="Thermagull")        # className = WM_CLASS, matches the .desktop file
    ThermagullApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()

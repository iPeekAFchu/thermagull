# Thermagull on macOS

macOS uses **CUPS**, the same printing system as Linux, so almost everything
works the same: the driver (filter + PPD), the print queue, and the GUI. Only
the install steps differ, and those live in `macos/install-macos.sh`.

So on macOS the printer becomes a **normal system printer** - any app can print
to it - unlike the Windows version, which can only print from its own window.

## What you need

- **python3** - from Xcode Command Line Tools (`xcode-select --install`) or
  Homebrew (`brew install python3`). The driver and tools are Python 3.
- For the **GUI**, Tkinter: the easiest is Python from python.org (it includes
  Tk), or Homebrew's `brew install python-tk`. Pillow for the MTG tab:
  `pip3 install pillow` (and optionally `pip3 install customtkinter` for the
  rounded fields).
- The CUPS tools (`lpadmin`, `iconv`, `cups-config`) ship with macOS.

## Install the driver

From the project folder:

```bash
sudo ./macos/install-macos.sh <printer-ip>          # e.g. 192.168.1.50
```

or, the same as on Linux:

```bash
sudo ./deploy.sh install <printer-ip>               # picks the macOS script itself
```

Then print a test:

```bash
lp -d Thermagull /etc/hostname
```

Remove it again:

```bash
sudo ./macos/install-macos.sh --uninstall
```

## The GUI

The Linux GUI runs on macOS unchanged:

```bash
./deploy.sh gui            # or: python3 gui/thermagull_gui.py
```

All the tabs work: Control panel (install/repair/options), Preview (uses
`cupsfilter`, which macOS has), Printer status/info/settings, Images, and MTG
tokens.

## Notes

- **SIP**: macOS protects some system folders. The CUPS filter and model folders
  are normally writable with `sudo`; if a copy is refused, that is System
  Integrity Protection, and you may need to allow it or use a different CUPS
  filter location.
- Everything else (the `tools/`, QR, MTG tokens, fun receipts) is the same as on
  Linux - see the main `README.md`.

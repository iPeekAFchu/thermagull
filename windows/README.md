# Thermagull for Windows

A direct-print app for the Epson TM-T88V-i, for Windows. It talks ESC/POS
straight to the printer over the network (port 9100), so there is **no driver
to install** - you just type the printer's IP and print.

This is the Windows counterpart to the Linux app. The Linux-only parts (the
CUPS driver that makes the printer a normal system printer, and the CUPS
preview) are not here, because they don't exist on Windows.

## What it does

- **Text** - print a note (center / bold / big, auto-cut)
- **Image** - print a picture at full 80 mm width (scaled and dithered)
- **QR** - print a QR receipt (link, text, or Wi-Fi join code)
- **MTG tokens** - design and print Magic: The Gathering tokens (same generator
  as the Linux app: presets, custom fields, the clickable symbol picker, a live
  preview, and save-as-PNG)
- **Status** - live printer status (paper, cover, errors) over ePOS

Type the **Printer IP** (and, for status, the **Device ID** - usually `local`)
in the bar at the top. Both are remembered between runs.

## Run it from source (quick test)

Needs Python 3 with Tkinter, plus Pillow (and optionally CustomTkinter for the
rounded fields):

```
pip install pillow customtkinter
python thermagull_win.py
```

Run it from the `windows\` folder so it can find the shared `gui\` and `tools\`
code next to it.

## Build a single .exe

```
pip install pyinstaller pillow customtkinter
cd windows
build_exe.bat
```

The result is `dist\Thermagull-win.exe` - one file, no install, double-click to
run. Pillow and CustomTkinter are bundled in, so the .exe needs nothing extra.

## Notes

- The printer must be reachable on the network, and port 9100 open (the same as
  the Linux app uses).
- MTG token art: drop a picture named after a token (e.g. `goblin.png`) in
  `%USERPROFILE%\.local\share\thermagull\mtg-art\`, or set a default from the
  app, and it is used automatically.

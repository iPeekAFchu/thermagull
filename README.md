# Thermagull

*Thermal printer + seagull: gulls ride thermals, this one rides thermal paper.*

A small CUPS driver that makes an
**Epson TM-T88V / TM-T88V-i** receipt printer show up as a normal system
printer on Linux. You can print text, images and PDFs from any app, or with `lp`.

This is its own driver. It is **not** Epson's `tmx-cups`. The filter is one
Python 3 file that only uses the standard library.

```
file -> CUPS -> CUPS raster (8-bit gray, 180 dpi) -> rastertothermagull -> ESC/POS -> socket://IP:9100
```

## Requirements
- Linux with CUPS 2.x - any init system (systemd, SysV, OpenRC, runit): the
  installer detects how to restart CUPS. Tested target: Fedora, CUPS 2.4.
- Python 3.6 or newer
- The printer on the network (raw port 9100), with 80 mm paper

Package names in the scripts' hints are Fedora-style (`dnf`, `python3-tkinter`);
on Debian/Ubuntu install the same things with `apt install cups python3-tk`, on
Arch with `pacman -S cups tk`, etc. The code is the same on every distro.

## Install
The easy way is `deploy.sh`. Run it without arguments to get a menu:
```bash
./deploy.sh                    # menu
./deploy.sh install <ip>       # install + create the queue
./deploy.sh ip <new-ip>        # printer got a new IP
./deploy.sh options            # change default cut/dither/trim/paper
./deploy.sh repair             # reinstall driver files, keep the queue
./deploy.sh status             # queue, IP, port 9100 check, settings
./deploy.sh print              # test receipt
./deploy.sh remove             # uninstall everything
./deploy.sh selftest           # run the tests
./deploy.sh appimage           # build the GUI AppImage in ~/thermagull
```
It asks for sudo by itself when needed. You can also use the scripts directly:
```bash
sudo ./install.sh <printer-ip> [queue-name]
# example
sudo ./install.sh 192.168.1.50 Thermagull
lp -d Thermagull /etc/hostname
```
The script installs the filter and the PPD, fixes the SELinux labels, restarts
CUPS, checks port 9100 and creates the queue. It prints its messages in Danish
when `LANG` starts with `da`.

To uninstall:
```bash
sudo ./uninstall.sh [queue-name]
```

## Options
You can pick these in the print dialog, or use `lp -o`:

| Option       | Values                                   | Default          |
|--------------|------------------------------------------|------------------|
| `CutMode`    | `Page`, `Job`, `None`                    | `Page`           |
| `DitherMode` | `FloydSteinberg`, `Threshold`            | `FloydSteinberg` |
| `TrimMode`   | `Both`, `Bottom`, `None`                 | `Both`           |
| `PageSize`   | `80xAuto`, `80x100mm`, `80x200mm`, `80x297mm`, `80x1000mm` | `80x297mm` |

- **CutMode**: cut after each page, once after the whole job, or never (just feed).
- **DitherMode**: Floyd-Steinberg gives nice gray shades for photos. Threshold is
  sharper and faster for plain text.
- **TrimMode**: removes blank paper, so a short receipt does not waste 297 mm of paper.
- **PageSize `80xAuto`**: the receipt is exactly as long as the content (up to 3 m),
  and long documents are not split into several pieces. The filter always trims
  this size, even when `TrimMode=None`.

Example: `lp -d Thermagull -o CutMode=Job -o DitherMode=Threshold receipt.txt`

## GUI (control panel + preview)
`gui/thermagull_gui.py` is a small Tkinter app with two tabs:
- **Control panel**: status (queue, IP, port 9100, driver files), install, change IP,
  repair, remove, test receipt and the default options. Root actions use `pkexec`,
  so you get a normal password box.
- **Preview**: pick a file and see exactly how the receipt will look, with red lines
  where it will be cut. It runs the real pipeline (`cupsfilter` -> `rastertothermagull`).
  Then press Print.
- **Printer** (only for TM-i "intelligent" models such as the TM-T88V-i): live status
  (paper almost empty, cover open, errors) from the printer's built-in ePOS-Print service,
  and the information tables (firmware, serial number, MAC ...) from its WebConfig pages.
  Log in once with the printer's WebConfig login (default `epson` / `epson`). The password
  is only kept in memory while the app is open, never on disk. When logged in you can also
  **change printer settings**: administrator name and location, the printer's clock (set to
  your PC's time), the wired network settings (with a confirmation, and the print queue can
  follow a new IP) and the WebConfig password. This uses Epson's WebConfig API
  (`/webconfig/set_*.cgi`, or `/PrinterConfigurationPage/` on older firmware).
  The API has no restart command, so restart the printer with its power switch.
- **Text**: a small word processor for notes. Select text and make it bold,
  underlined, inverted (white on black), big or huge; align lines left, center
  or right; long lines are word-wrapped to the paper width. Notes can be saved and
  opened again (`.tgnote` files in `~/.local/share/thermagull/notes/`), and the
  text you were working on is restored the next time the app starts. **QR**: pick a kind
  (link, text, Wi-Fi, e-mail, phone), fill in the fields that kind needs, and
  print; the tab shows exactly what the code will contain. Both send ESC/POS directly to
  the printer IP, like the `tools/` scripts, so they use the printer's own text
  styles and built-in QR code.
- **Images**: a kept library of pictures. Add images (they are copied into a data
  folder and stay between runs), print any of them, or delete them. PNG/GIF get a
  thumbnail on their own; other formats get one too if ImageMagick (`convert`) is
  installed, otherwise a placeholder. Printing works for every format either way.
- **MTG tokens**: design and print Magic: The Gathering tokens (same 63x88 mm
  proportion as a real card). Pick a ready-made token (soldier, zombie, treasure,
  ...) and press *Use* to fill the fields, or type your own name, type line,
  power/toughness, color and rules text. Mana symbols like `{T}`, `{G}`, `{2}` in
  the rules text are drawn as little icons. You get a live preview, can print any
  number of copies, and can save the card as a PNG. The box at the bottom shows the
  exact `tools/mtgtoken.py` command for the current token, so you can make the same
  ones from a terminal. This tab needs Pillow; it is bundled in the AppImage, and on
  a plain Python run it needs `sudo dnf install python3-pillow`.

About the VGA port on the TM-T88V-i: Epson's technical reference for TM-i firmware 4.x lists
the analog RGB (VGA) port as "currently not available". It was only used by Epson's own
kitchen display products, so Thermagull does not use it.

The UI is in English or Danish (button in the top right corner).

Run it straight from this folder - even on an SMB share - with no copy:
```bash
bash deploy.sh gui           # needs: sudo dnf install python3-tkinter python3-pillow
```
Python only reads the `.py` files, so no exec bit or local copy is needed. This
is the way to run from the main folder on a network share. For rounded
dropdowns and text fields, also `pip install --user customtkinter` (optional -
without it the fields are square; it is bundled in the AppImage).

Or build a self-contained AppImage that brings its own Python and Tk:
```bash
bash deploy.sh appimage      # needs internet the first time, do NOT use sudo
~/.local/bin/Thermagull-x86_64.AppImage
```
The source can stay on the share; only the build folder
(`~/.cache/thermagull/build`) and the finished AppImage (`~/.local/bin/`) go on
the local disk, because a share usually cannot run programs. Override the paths
with `BUILD_DIR=... OUT=... bash deploy.sh appimage`. Pillow is bundled into the
AppImage for the MTG tokens tab.

## How it works
1. CUPS turns the document into an 8-bit grayscale raster at 180 dpi. The page
   is 80 mm wide, which is 567 pixels.
2. `rastertothermagull` reads the raster. It supports versions 1, 2 (compressed)
   and 3, both byte orders, W/K/sGray color spaces and 1 or 8 bits per pixel.
3. Every row is centered on the 512-dot print head (72 mm). Blank paper is
   trimmed, and the picture is dithered to black and white.
4. The rows are sent as `GS v 0` image bands of 128 rows each, and then cut
   with `GS V 66 0`.

## Tests
You do not need a printer or CUPS to run the tests:
```bash
tests/run_tests.sh
```
The tests build synthetic raster files, run them through the filter and decode
the ESC/POS output again. Pictures of the results go to `tests/out/*.pgm`.

## QR receipts (tools/qrbon.py)

Print a QR receipt straight from the terminal. It talks ESC/POS to the printer
on port 9100 and uses the printer's built-in QR command, so there is nothing
extra to install.

```bash
# A link (printer IP is read from the Thermagull queue):
tools/qrbon.py url https://github.com/iPeekAFchu/thermagull

# WiFi the guests can scan to join:
tools/qrbon.py wifi "Seagull-WiFi" "hunter2" --title "Guest WiFi"

# Any message:
tools/qrbon.py text "The seagull says hi" --ip 192.168.1.106
```

Options: `--title` (big text above), `--caption` (small text below),
`--size 1-16` (QR dot size), `--ecc L|M|Q|H` (error correction),
`--dry-run` (build the bytes without printing).

## Fun receipts (tools/)

All of these talk ESC/POS to the printer (via `tools/escpos.py`), standard
library only. Run them, or bind them to a key.

```bash
# The Seagull Oracle: a random fortune with an ASCII gull
tools/oracle.py

# Dice and loot for game night
tools/dice.py roll 2d6
tools/dice.py roll 1d20+3
tools/dice.py loot --count 3

# Print a receipt for every GitHub push (watches your account via the API)
tools/gitbon.py watch --user iPeekAFchu            # keep watching
tools/gitbon.py watch --user iPeekAFchu --once     # one check (good for cron)
```

`gitbon.py` uses your existing `gh` login (or `--token` / `$GITHUB_TOKEN`) so
it can see private repos too; without a token it prints public pushes. The
fortunes in `oracle.py` and the loot table in `dice.py` are plain lists you
can edit.

## MTG tokens (tools/mtgtoken.py)

Draw and print Magic: The Gathering tokens. This one needs Pillow
(`sudo dnf install python3-pillow`); it is also the generator behind the GUI's
**MTG tokens** tab, where you get a live preview and a *Use* button for the
presets.

```bash
# A ready-made token (see --list for all of them)
python3 tools/mtgtoken.py treasure
python3 tools/mtgtoken.py soldier -a 6           # six copies, cut individually

# Your own token; {T} {G} {2} ... become mana symbols (see --symbols)
python3 tools/mtgtoken.py --name "Squirrel" --pt 1/1 --color Green \
        --text "When this creature dies, create a Food token."

# Use your own picture, or save the card instead of printing it
python3 tools/mtgtoken.py zombie --art ~/Pictures/zombie.png
python3 tools/mtgtoken.py angel --save angel.png
```

The printer IP is read from the CUPS queue (`--queue`, default `Thermagull`),
or give `--ip`. Drop a picture named after a token into
`~/.local/share/thermagull/mtg-art/` (e.g. `goblin.png`) and it is used
automatically. The presets and colors are plain tables near the top of the
file, so you can add your own.

## Windows (windows/)

`windows/thermagull_win.py` is a Windows version: a direct-print app (Text,
Image, QR, MTG tokens, Status) that talks ESC/POS straight to the printer over
TCP 9100 - no driver, just type the printer's IP. The CUPS driver install and
the CUPS preview are Linux-only and are not part of it. Build a single `.exe`
with `windows\build_exe.bat` (PyInstaller); see `windows/README.md`.

## macOS (macos/)

macOS uses CUPS too, so it runs almost the same as Linux: the driver, the queue
and the GUI all work, and the printer becomes a normal system printer. Only the
install differs - `macos/install-macos.sh` (or just `sudo ./deploy.sh install
<ip>`, which picks the macOS script on a Mac). See `macos/README.md`.

## Known limitations
- PPD drivers are deprecated in CUPS. They still work in CUPS 2.4, but CUPS 3
  will need a Printer Application instead.
- The page width is fixed at 80 mm. Narrower content is centered, and wider
  content is cropped.
- The filter does not rescale. Raster that is not 180 dpi prints at the wrong
  size, and a warning is written to the CUPS log.
- Floyd-Steinberg is done in pure Python. It takes about 1.3 s per meter of receipt.

## Files
```
filter/rastertothermagull     CUPS filter (Python 3)
ppd/thermagull-tm-t88v.ppd    PPD (UTF-8; install.sh converts it to ISO-8859-1)
deploy.sh                   menu / commands for everything
gui/                        Tkinter GUI (thermagull_gui.py) + its logic (thermagull_core.py)
packaging/                  icon and .desktop file for the AppImage
build-appimage.sh           builds Thermagull-x86_64.AppImage
install.sh / uninstall.sh   setup scripts (used by deploy.sh)
tests/                      raster generator, ESC/POS decoder, test runner
tests/samples/              long 80 mm test receipt PDF (+ the script that made it)
tools/escpos.py             shared ESC/POS helpers for the tools below
tools/qrbon.py              print a QR receipt (link, WiFi or text)
tools/oracle.py             the Seagull Oracle (random fortune)
tools/dice.py               dice roller and loot drop
tools/gitbon.py             print a receipt on every GitHub push
tools/mtgtoken.py           draw and print Magic: The Gathering tokens (needs Pillow)
LICENSE                     MIT license
```

## License
MIT - see [LICENSE](LICENSE). Copyright (c) 2026 iPeekAFchu.

This project is not affiliated with Seiko Epson Corporation. "Epson" and
"TM-T88V" are only used to name the printer it works with.

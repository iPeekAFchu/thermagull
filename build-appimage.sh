#!/usr/bin/env bash
# build-appimage.sh - build Thermagull-x86_64.AppImage (the GUI with its own Python + Tk).
#
# Usage: ./build-appimage.sh           (needs internet the first time)
#
# How it works:
#   1. downloads a ready-made Python AppImage (with Tkinter) from
#      github.com/niess/python-appimage and unpacks it -> build/AppDir
#   2. copies Thermagull (gui, filter, ppd, scripts, icon) into AppDir/opt/thermagull
#   3. writes our own AppRun, which starts the GUI with that Python
#   4. packs everything with appimagetool -> Thermagull-x86_64.AppImage
#
# Downloads are kept in the build cache, so later builds work offline.
# Source can live on an SMB share; the build folder and the finished AppImage
# go on the local disk ($HOME/.cache/thermagull/build and
# $HOME/.local/bin/Thermagull-x86_64.AppImage), because a share usually cannot
# run programs. Override with BUILD_DIR=... and OUT=... if you want.
# The finished AppImage does not need Python or Tkinter on the computer.

set -euo pipefail
umask 022                       # new files: rw-r--r--, new folders: rwxr-xr-x

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# The source (HERE) may live on an SMB share that cannot run programs. So the
# build folder and the finished AppImage go on the LOCAL disk by default; only
# reading the source happens over the share. Override with BUILD_DIR / OUT.
BUILD="${BUILD_DIR:-$HOME/.cache/thermagull/build}"
CACHE="$BUILD/cache"
APPDIR="$BUILD/AppDir"
PY_SERIES="python3.12"          # which Python the AppImage bundles
OUT="${OUT:-$HOME/.local/bin/Thermagull-x86_64.AppImage}"
mkdir -p "$(dirname "$OUT")"

msg() { if [[ "${LANG:-}" == da* ]]; then echo "== $2"; else echo "== $1"; fi; }
die() { msg "ERROR: $1" "FEJL: $2" >&2; exit 1; }

[[ $EUID -ne 0 ]] || die "do not run this with sudo" "kør ikke dette med sudo"
[[ "$(uname -m)" == "x86_64" ]] || die "only x86_64 is supported" "kun x86_64 understøttes"
for tool in curl python3; do
    command -v "$tool" >/dev/null || die "'$tool' is missing" "'$tool' mangler"
done
mkdir -p "$CACHE"

# Can we run programs here? SMB/network shares often forbid chmod or exec.
TEST="$BUILD/.exec-test"
if ! { printf '#!/bin/sh\nexit 0\n' > "$TEST" && chmod +x "$TEST" && "$TEST"; } 2>/dev/null; then
    rm -f "$TEST"
    die "this folder cannot run programs (network share?). Use: bash deploy.sh appimage" \
        "denne mappe kan ikke køre programmer (netværksdrev?). Brug: bash deploy.sh appimage"
fi
rm -f "$TEST"

# --- 1. Python AppImage ----------------------------------------------------
PY_IMG="$(ls "$CACHE"/${PY_SERIES}*manylinux*x86_64.AppImage 2>/dev/null | head -n1 || true)"
if [[ -z "$PY_IMG" ]]; then
    msg "Looking up the newest $PY_SERIES AppImage" "Finder den nyeste $PY_SERIES AppImage"
    # The release has one file per Python patch version; ask GitHub's API for the name
    URL="$(curl -fsSL "https://api.github.com/repos/niess/python-appimage/releases/tags/$PY_SERIES" |
        python3 -c '
import json, sys
assets = json.load(sys.stdin)["assets"]
names = [a["browser_download_url"] for a in assets
         if "manylinux2014_x86_64.AppImage" in a["name"]]
print(sorted(names)[-1] if names else "")
')"
    [[ -n "$URL" ]] || die "could not find a Python AppImage to download" \
                           "kunne ikke finde en Python-AppImage at hente"
    msg "Downloading $(basename "$URL")" "Henter $(basename "$URL")"
    curl -fL --progress-bar -o "$CACHE/$(basename "$URL")" "$URL"
    PY_IMG="$CACHE/$(basename "$URL")"
fi
chmod +x "$PY_IMG"

# --- appimagetool ----------------------------------------------------------
TOOL="$CACHE/appimagetool-x86_64.AppImage"
if [[ ! -f "$TOOL" ]]; then
    msg "Downloading appimagetool" "Henter appimagetool"
    curl -fL --progress-bar -o "$TOOL" \
        "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
fi
chmod +x "$TOOL"

# --- 2. Unpack Python into a fresh AppDir ----------------------------------
msg "Unpacking Python" "Pakker Python ud"
rm -rf "$APPDIR" "$BUILD/squashfs-root"
( cd "$BUILD" && "$PY_IMG" --appimage-extract >/dev/null )   # works without FUSE
mv "$BUILD/squashfs-root" "$APPDIR"

# Remove Python's own launcher files; the AppImage must only describe Thermagull
rm -f "$APPDIR"/*.desktop "$APPDIR"/*.png "$APPDIR"/.DirIcon
rm -f "$APPDIR"/usr/share/applications/*.desktop
rm -rf "$APPDIR"/usr/share/metainfo

# Check that this Python really has Tkinter before we go on
PY_BIN="$(ls "$APPDIR"/opt/python3*/bin/python3.* | grep -v -- '-config' | head -n1)"
TCL_DIR="$(ls -d "$APPDIR"/usr/share/tcltk/tcl8* 2>/dev/null | head -n1 || true)"
TK_DIR="$(ls -d "$APPDIR"/usr/share/tcltk/tk8* 2>/dev/null | head -n1 || true)"
# tkinter.Tcl() really starts Tcl, so a missing Tcl library is caught here
[[ -n "$TCL_DIR" && -n "$TK_DIR" ]] || die "Tcl/Tk files not found in the Python AppImage" \
                                           "Tcl/Tk-filer ikke fundet i Python-AppImage"
TCL_LIBRARY="$TCL_DIR" TK_LIBRARY="$TK_DIR" "$PY_BIN" -c "import tkinter; tkinter.Tcl()" \
    || die "the bundled Python has no Tkinter" "den medfølgende Python har ikke Tkinter"

# --- 3. Our files ----------------------------------------------------------
msg "Copying Thermagull" "Kopierer Thermagull"
DEST="$APPDIR/opt/thermagull"
mkdir -p "$DEST"
cp -r "$HERE/gui" "$HERE/filter" "$HERE/ppd" "$HERE/packaging" "$HERE/tools" "$DEST/"
cp "$HERE/install.sh" "$HERE/uninstall.sh" "$HERE/README.md" "$DEST/"
rm -rf "$DEST/gui/__pycache__" "$DEST/tools/__pycache__"
chmod 0755 "$DEST/filter/rastertothermagull" "$DEST/install.sh" "$DEST/uninstall.sh"

# --- Pillow, for the MTG token generator (tools/mtgtoken.py) ----------------
# The bundled Python has no Pillow, so install it into opt/thermagull/vendor.
# thermagull_core adds that folder to sys.path, so the MTG tab can draw cards.
# Needs internet (same first-build requirement as the downloads above).
msg "Adding Pillow + CustomTkinter" "Tilføjer Pillow + CustomTkinter"
VENDOR="$DEST/vendor"
mkdir -p "$VENDOR"
# Pillow -> MTG token drawing; CustomTkinter -> rounded dropdowns and fields.
if "$PY_BIN" -m pip install --no-cache-dir --no-compile --target "$VENDOR" Pillow customtkinter; then
    rm -rf "$VENDOR"/*.dist-info/RECORD "$VENDOR"/bin     # trim a little dead weight
else
    msg "WARNING: Pillow/CustomTkinter did not install - MTG tab off, square fields" \
        "ADVARSEL: Pillow/CustomTkinter blev ikke installeret - MTG-fane fra, firkantede felter"
fi

cp "$HERE/packaging/thermagull.desktop" "$APPDIR/thermagull.desktop"
cp "$HERE/packaging/thermagull.png" "$APPDIR/thermagull.png"
ln -sf thermagull.png "$APPDIR/.DirIcon"

# Paths inside the AppDir, so AppRun does not have to guess them
PY_REL="${PY_BIN#$APPDIR/}"
TCL_REL="${TCL_DIR#$APPDIR/}"
TK_REL="${TK_DIR#$APPDIR/}"

rm -f "$APPDIR/AppRun"
cat > "$APPDIR/AppRun" <<EOF
#!/bin/sh
# AppRun - start the Thermagull GUI with the bundled Python + Tk.
# APPDIR is set by the AppImage runtime; fall back to this file's folder.
HERE="\${APPDIR:-\$(dirname "\$(readlink -f "\$0")")}"
export TCL_LIBRARY="\$HERE/$TCL_REL"
export TK_LIBRARY="\$HERE/$TK_REL"
export TKPATH="\$TK_LIBRARY"
# -I = isolated mode: ignore the user's own Python settings and packages
exec "\$HERE/$PY_REL" -I "\$HERE/opt/thermagull/gui/thermagull_gui.py" "\$@"
EOF
chmod 0755 "$APPDIR/AppRun"

# Make everything readable for all users. The unpacked Python folders can come
# out as 0700 (rwx------), and appimagetool refuses that, because other users
# could not run the AppImage. a+rX = read for all, execute only where it makes sense.
chmod -R a+rX "$APPDIR"

# --- 4. Pack it ------------------------------------------------------------
msg "Building the AppImage" "Bygger AppImage"
# APPIMAGE_EXTRACT_AND_RUN=1 lets appimagetool run even without FUSE
APPIMAGE_EXTRACT_AND_RUN=1 ARCH=x86_64 "$TOOL" --no-appstream "$APPDIR" "$OUT"

chmod +x "$OUT"
msg "Done: $OUT" "Færdig: $OUT"

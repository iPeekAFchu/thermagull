#!/usr/bin/env bash
# install-macos.sh - install the Thermagull CUPS driver on macOS.
#
# macOS uses CUPS, just like Linux, so the same filter + PPD work here; only the
# install steps differ (no systemd, no dnf, BSD tools, the "wheel" group, and a
# portable printer check). After this the printer is a normal macOS printer that
# any app can print to.
#
# Usage:   sudo ./install-macos.sh <printer-ip> [queue-name]
#          sudo ./install-macos.sh --uninstall [queue-name]
# Example: sudo ./install-macos.sh 192.168.1.50 Thermagull
#
# Needs: python3 (Xcode Command Line Tools: `xcode-select --install`, or Homebrew),
# plus the CUPS tools that ship with macOS (lpadmin, iconv, cups-config).
#
# Note on SIP: macOS protects some system folders. The CUPS filter and model
# folders (/usr/libexec/cups/filter, /usr/share/cups/model) are normally
# writable with sudo; if a copy is refused, that is System Integrity Protection.

set -euo pipefail

msg() { if [[ "${LANG:-}" == da* ]]; then echo "$2"; else echo "$1"; fi; }
die() { msg "ERROR: $1" "FEJL: $2" >&2; exit 1; }

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"                       # the project root (filter/, ppd/)
FILTER_SRC="$ROOT/filter/rastertothermagull"
PPD_SRC="$ROOT/ppd/thermagull-tm-t88v.ppd"

[[ "$(uname)" == "Darwin" ]] || die "this script is for macOS; on Linux use ../install.sh" \
                                    "dette script er til macOS; på Linux brug ../install.sh"
[[ $EUID -eq 0 ]] || die "please run as root (sudo)" "kør som root (sudo)"

# Where CUPS keeps filters and models
if command -v cups-config >/dev/null; then
    FILTER_DIR="$(cups-config --serverbin)/filter"
else
    FILTER_DIR="/usr/libexec/cups/filter"
fi
MODEL_DIR="/usr/share/cups/model/thermagull"

reload_cups() {
    # A new filter is picked up per job, so a reload is best-effort only.
    launchctl kickstart -k system/org.cups.cupsd 2>/dev/null \
        || killall -HUP cupsd 2>/dev/null || true
}

# --- Uninstall -------------------------------------------------------------
if [[ "${1:-}" == "--uninstall" ]]; then
    QUEUE="${2:-Thermagull}"
    msg "Removing queue '$QUEUE' and the driver" "Fjerner køen '$QUEUE' og driveren"
    lpadmin -x "$QUEUE" 2>/dev/null || true
    rm -f "$FILTER_DIR/rastertothermagull"
    rm -rf "$MODEL_DIR"
    reload_cups
    msg "Done." "Færdig."
    exit 0
fi

# --- Arguments -------------------------------------------------------------
IP="${1:-}"
QUEUE="${2:-Thermagull}"
[[ -n "$IP" ]] || die "usage: sudo $0 <printer-ip> [queue-name]" \
                      "brug: sudo $0 <printer-ip> [kønavn]"
[[ "$IP" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || die "'$IP' does not look like an IPv4 address" \
                                                     "'$IP' ligner ikke en IPv4-adresse"
[[ "$QUEUE" =~ ^[A-Za-z0-9_.-]+$ ]] || die "queue name may only use letters, digits, _ . -" \
                                           "kønavnet må kun indeholde bogstaver, tal, _ . -"
[[ -f "$FILTER_SRC" && -f "$PPD_SRC" ]] || die "filter/ or ppd/ files are missing" \
                                               "filer i filter/ eller ppd/ mangler"
for tool in python3 lpadmin iconv; do
    command -v "$tool" >/dev/null || die "'$tool' is not installed (see the note at the top)" \
                                         "'$tool' er ikke installeret (se noten i toppen)"
done

# --- 1. Filter (BSD install: no -D, group is 'wheel' on macOS) --------------
msg "Installing filter to $FILTER_DIR" "Installerer filter i $FILTER_DIR"
mkdir -p "$FILTER_DIR"
install -m 0755 -o root -g wheel "$FILTER_SRC" "$FILTER_DIR/rastertothermagull"

# --- 2. PPD (CUPS wants ISO-8859-1 because of *LanguageEncoding) -----------
msg "Installing PPD to $MODEL_DIR" "Installerer PPD i $MODEL_DIR"
mkdir -p "$MODEL_DIR"
iconv -f UTF-8 -t ISO-8859-1 "$PPD_SRC" > "$MODEL_DIR/thermagull-tm-t88v.ppd"
chmod 0644 "$MODEL_DIR/thermagull-tm-t88v.ppd"

reload_cups

# --- 3. Is the printer there? (portable check via python3) -----------------
if python3 -c "import socket,sys; socket.create_connection((sys.argv[1],9100),3).close()" "$IP" 2>/dev/null; then
    msg "Printer answers on $IP:9100" "Printeren svarer på $IP:9100"
else
    msg "WARNING: no answer on $IP:9100 - the queue is created anyway" \
        "ADVARSEL: intet svar på $IP:9100 - køen oprettes alligevel"
fi

# --- 4. Create (or update) the queue ---------------------------------------
lpadmin -p "$QUEUE" -E -v "socket://$IP:9100" -m "thermagull/thermagull-tm-t88v.ppd" \
        -D "Epson TM-T88V (Thermagull)" -o printer-is-shared=false

msg "Done! Test it with:  lp -d $QUEUE /etc/hostname" \
    "Færdig! Test med:  lp -d $QUEUE /etc/hostname"

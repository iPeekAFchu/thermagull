#!/usr/bin/env bash
# install.sh - install the Thermagull CUPS driver and add a print queue.
#
# Usage:   sudo ./install.sh <printer-ip> [queue-name]
# Example: sudo ./install.sh 192.168.1.50 Thermagull
#
# What it does:
#   1. copies the filter to the CUPS filter folder (owned by root, mode 0755)
#   2. converts the PPD to ISO-8859-1 and copies it to the CUPS model folder
#   3. fixes SELinux labels (Fedora) and restarts CUPS
#   4. checks that the printer answers on port 9100
#   5. creates the queue with lpadmin: socket://<ip>:9100

set -euo pipefail

# --- Messages: English by default, Danish when LANG starts with "da" -------
msg() {
    # $1 = English text, $2 = Danish text
    if [[ "${LANG:-}" == da* ]]; then echo "$2"; else echo "$1"; fi
}
die() { msg "ERROR: $1" "FEJL: $2" >&2; exit 1; }

# Restart CUPS whatever the init system is (systemd, SysV, OpenRC, runit), and
# fall back to telling cupsd to reload. Best-effort: a new filter is used per
# job and the PPD is read when the queue is made, so this never aborts install.
restart_cups() {
    msg "Restarting CUPS" "Genstarter CUPS"
    if command -v systemctl >/dev/null && systemctl restart cups 2>/dev/null; then return; fi
    if command -v service >/dev/null; then
        service cups restart 2>/dev/null && return
        service cupsd restart 2>/dev/null && return
    fi
    if command -v rc-service >/dev/null; then
        rc-service cupsd restart 2>/dev/null && return
        rc-service cups restart 2>/dev/null && return
    fi
    command -v sv >/dev/null && sv restart cupsd 2>/dev/null && return
    killall -HUP cupsd 2>/dev/null || true          # last resort: reload config
}

# --- Arguments -------------------------------------------------------------
IP="${1:-}"
QUEUE="${2:-Thermagull}"
[[ -n "$IP" ]] || die "usage: sudo $0 <printer-ip> [queue-name]" \
                      "brug: sudo $0 <printer-ip> [kønavn]"
# Simple check: four numbers separated by dots
[[ "$IP" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || die "'$IP' does not look like an IPv4 address" \
                                                     "'$IP' ligner ikke en IPv4-adresse"
# Queue names may not contain spaces, slashes or '#'
[[ "$QUEUE" =~ ^[A-Za-z0-9_.-]+$ ]] || die "queue name may only use letters, digits, _ . -" \
                                           "kønavnet må kun indeholde bogstaver, tal, _ . -"
[[ $EUID -eq 0 ]] || die "please run as root (sudo)" "kør som root (sudo)"

# --- Where our files are (next to this script) -----------------------------
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FILTER_SRC="$HERE/filter/rastertothermagull"
PPD_SRC="$HERE/ppd/thermagull-tm-t88v.ppd"
[[ -f "$FILTER_SRC" && -f "$PPD_SRC" ]] || die "filter/ or ppd/ files are missing" \
                                               "filer i filter/ eller ppd/ mangler"

# --- Required tools --------------------------------------------------------
for tool in python3 lpadmin iconv; do
    command -v "$tool" >/dev/null || die "'$tool' is not installed" "'$tool' er ikke installeret"
done

# --- Where CUPS keeps filters (ask cups-config, fall back to Fedora's path) -
if command -v cups-config >/dev/null; then
    FILTER_DIR="$(cups-config --serverbin)/filter"
else
    FILTER_DIR="/usr/lib/cups/filter"
fi
MODEL_DIR="/usr/share/cups/model/thermagull"

# --- 0. Clean up the old name ----------------------------------------------
# This driver was called "Printern" before. Remove its files, and remove
# queues that still use the old filter (they would only fail now).
if [[ -f "$FILTER_DIR/rastertoprintern" || -d /usr/share/cups/model/printern ]]; then
    msg "Removing the old Printern driver files" "Fjerner de gamle Printern-driverfiler"
    rm -f "$FILTER_DIR/rastertoprintern"
    rm -rf /usr/share/cups/model/printern
fi
for old_ppd in /etc/cups/ppd/*.ppd; do
    [[ -f "$old_ppd" ]] || continue
    if grep -q "rastertoprintern" "$old_ppd"; then
        old_queue="$(basename "$old_ppd" .ppd)"
        msg "Removing old queue '$old_queue' (it used the Printern driver)" \
            "Fjerner den gamle kø '$old_queue' (den brugte Printern-driveren)"
        lpadmin -x "$old_queue" || true
    fi
done

# --- 1. Filter -------------------------------------------------------------
msg "Installing filter to $FILTER_DIR" "Installerer filter i $FILTER_DIR"
install -D -o root -g root -m 0755 "$FILTER_SRC" "$FILTER_DIR/rastertothermagull"

# --- 2. PPD (CUPS wants ISO-8859-1 because of *LanguageEncoding) -----------
msg "Installing PPD to $MODEL_DIR" "Installerer PPD i $MODEL_DIR"
install -d -m 0755 "$MODEL_DIR"
iconv -f UTF-8 -t ISO-8859-1 "$PPD_SRC" > "$MODEL_DIR/thermagull-tm-t88v.ppd"
chmod 0644 "$MODEL_DIR/thermagull-tm-t88v.ppd"

# --- 3. SELinux labels + restart CUPS --------------------------------------
if command -v restorecon >/dev/null; then
    restorecon -R "$FILTER_DIR/rastertothermagull" "$MODEL_DIR" || true
fi
restart_cups

# --- 4. Is the printer there? (bash /dev/tcp, 3 second timeout) ------------
if timeout 3 bash -c "exec 3<>/dev/tcp/$IP/9100" 2>/dev/null; then
    msg "Printer answers on $IP:9100" "Printeren svarer på $IP:9100"
else
    msg "WARNING: no answer on $IP:9100 - the queue is created anyway" \
        "ADVARSEL: intet svar på $IP:9100 - køen oprettes alligevel"
fi

# --- 5. Create (or update) the queue ---------------------------------------
lpadmin -p "$QUEUE" -E -v "socket://$IP:9100" -m "thermagull/thermagull-tm-t88v.ppd" \
        -D "Epson TM-T88V (Thermagull)" -o printer-is-shared=false

msg "Done! Test it with:  lp -d $QUEUE /etc/hostname" \
    "Færdig! Test med:  lp -d $QUEUE /etc/hostname"

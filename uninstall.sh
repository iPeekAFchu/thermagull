#!/usr/bin/env bash
# uninstall.sh - remove the Thermagull queue(s), filter and PPD.
#
# Usage: sudo ./uninstall.sh [queue-name]     (default queue name: Thermagull)
#
# Also cleans up the old name: this driver was called "Printern" before,
# so its files and queues are removed too if they are still on the system.

set -euo pipefail

msg() { if [[ "${LANG:-}" == da* ]]; then echo "$2"; else echo "$1"; fi; }

# Restart CUPS whatever the init system is (systemd, SysV, OpenRC, runit).
restart_cups() {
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
    killall -HUP cupsd 2>/dev/null || true
}

QUEUE="${1:-Thermagull}"
if [[ $EUID -ne 0 ]]; then
    msg "ERROR: please run as root (sudo)" "FEJL: kør som root (sudo)" >&2
    exit 1
fi

# Same filter folder logic as install.sh
if command -v cups-config >/dev/null; then
    FILTER_DIR="$(cups-config --serverbin)/filter"
else
    FILTER_DIR="/usr/lib/cups/filter"
fi

remove_queue() {
    # $1 = queue name. lpadmin -x deletes the queue and its copy of the PPD.
    msg "Removing queue $1" "Fjerner køen $1"
    lpadmin -x "$1" || true
}

# 1. The queue the user named (default: Thermagull)
if lpstat -p "$QUEUE" >/dev/null 2>&1; then
    remove_queue "$QUEUE"
fi

# 2. Every other queue that uses our filter, old name or new.
#    CUPS keeps a copy of each queue's PPD in /etc/cups/ppd/<queue>.ppd,
#    and the PPD says which filter the queue uses.
for ppd in /etc/cups/ppd/*.ppd; do
    [[ -f "$ppd" ]] || continue
    if grep -qE "rastertoprintern|rastertothermagull" "$ppd"; then
        remove_queue "$(basename "$ppd" .ppd)"
    fi
done

# 3. The driver files, new name and old name
msg "Removing filter and PPD files" "Fjerner filter- og PPD-filer"
rm -f "$FILTER_DIR/rastertothermagull" "$FILTER_DIR/rastertoprintern"
rm -rf /usr/share/cups/model/thermagull /usr/share/cups/model/printern

# 4. Restart CUPS so it forgets the driver
restart_cups
msg "Thermagull is uninstalled (old Printern leftovers too)" \
    "Thermagull er afinstalleret (også gamle Printern-rester)"

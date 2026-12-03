#!/usr/bin/env bash
# deploy.sh - one script to install, remove, change and fix Thermagull.
#
# Run it without arguments for a menu, or use a command:
#
#   ./deploy.sh install <ip>     install the driver and create the queue
#   ./deploy.sh remove           remove the queue and the driver
#   ./deploy.sh ip <new-ip>      move the queue to a new printer IP
#   ./deploy.sh options          change the default cut/dither/trim/paper settings
#   ./deploy.sh repair           reinstall filter + PPD, keep the queue and its IP
#   ./deploy.sh status           show the queue, IP, driver files and settings
#   ./deploy.sh print            print a small test receipt
#   ./deploy.sh gui              run the GUI straight from this folder (no copy; needs python3-tkinter)
#   ./deploy.sh selftest         run tests/run_tests.sh (no printer needed)
#   ./deploy.sh appimage         build a self-contained AppImage (build output goes to the local disk)
#
# The queue name is "Thermagull". Use another one with:  QUEUE=Bar ./deploy.sh ...
# AppImage build dir defaults to ~/.cache/thermagull/build and the AppImage to
# ~/.local/bin/. Change them with:  BUILD_DIR=~/x OUT=~/my.AppImage ./deploy.sh appimage
# Commands that change the system ask for sudo by themselves.
# install.sh and uninstall.sh do the real installing; this script just calls them.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
QUEUE="${QUEUE:-Thermagull}"
MODEL="thermagull/thermagull-tm-t88v.ppd"

# --- Messages: English by default, Danish when LANG starts with "da" -------
msg() { if [[ "${LANG:-}" == da* ]]; then echo "$2"; else echo "$1"; fi; }
die() { msg "ERROR: $1" "FEJL: $2" >&2; exit 1; }

# Restart this script with sudo when a command needs root.
# "bash" is used on purpose, so the script works even without the execute bit.
need_root() {
    if [[ $EUID -ne 0 ]]; then
        exec sudo --preserve-env=LANG,QUEUE bash "$0" "$@"
    fi
}

queue_exists() { lpstat -p "$QUEUE" >/dev/null 2>&1; }

# Current printer IP, read from the queue's URI (socket://1.2.3.4:9100)
current_ip() {
    lpstat -v "$QUEUE" 2>/dev/null | sed -n 's|.*socket://\([^:/]*\).*|\1|p'
}

# Ask for an IP when it was not given on the command line
ask_ip() {
    local ip="${1:-}"
    if [[ -z "$ip" ]]; then
        read -rp "$(msg 'Printer IP: ' 'Printerens IP: ')" ip
    fi
    [[ "$ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || die "'$ip' is not an IPv4 address" \
                                                      "'$ip' er ikke en IPv4-adresse"
    echo "$ip"
}

# --- Commands --------------------------------------------------------------
cmd_install() {
    local ip
    ip="$(ask_ip "${1:-}")"
    need_root install "$ip"
    # macOS uses CUPS too, but needs the macOS install script (BSD tools, no systemd)
    if [[ "$(uname)" == "Darwin" ]]; then
        bash "$HERE/macos/install-macos.sh" "$ip" "$QUEUE"
    else
        bash "$HERE/install.sh" "$ip" "$QUEUE"
    fi
}

cmd_remove() {
    need_root remove
    bash "$HERE/uninstall.sh" "$QUEUE"
}

cmd_ip() {
    queue_exists || die "queue $QUEUE does not exist - run install first" \
                        "køen $QUEUE findes ikke - kør install først"
    local ip
    ip="$(ask_ip "${1:-}")"
    need_root ip "$ip"
    lpadmin -p "$QUEUE" -v "socket://$ip:9100"
    msg "Queue $QUEUE now prints to $ip" "Køen $QUEUE printer nu til $ip"
}

cmd_repair() {
    queue_exists || die "queue $QUEUE does not exist - run install first" \
                        "køen $QUEUE findes ikke - kør install først"
    local ip
    ip="$(current_ip)"
    [[ -n "$ip" ]] || die "could not read the IP from the queue" "kunne ikke læse IP fra køen"
    need_root repair
    # Running install.sh again copies fresh files and updates the existing queue
    bash "$HERE/install.sh" "$ip" "$QUEUE"
    cupsenable "$QUEUE" 2>/dev/null || true     # in case CUPS stopped the queue after an error
    cupsaccept "$QUEUE" 2>/dev/null || true
}

# Let the user pick one value from a list. $1 = option name, rest = values
pick() {
    local name="$1"; shift
    local choice
    echo "$name:" >&2
    select choice in "$@" "$(msg 'keep' 'behold')"; do
        [[ -n "$choice" ]] && break
    done
    # "keep"/"behold" is the last entry -> return nothing
    [[ "$REPLY" -le $# ]] && echo "$choice" || true
}

cmd_options() {
    queue_exists || die "queue $QUEUE does not exist - run install first" \
                        "køen $QUEUE findes ikke - kør install først"
    need_root options
    local args=() v
    v="$(pick CutMode Page Job None)";                   [[ -n "$v" ]] && args+=(-o "CutMode-default=$v")
    v="$(pick DitherMode FloydSteinberg Threshold)";     [[ -n "$v" ]] && args+=(-o "DitherMode-default=$v")
    v="$(pick TrimMode Bottom Both None)";               [[ -n "$v" ]] && args+=(-o "TrimMode-default=$v")
    v="$(pick PageSize 80xAuto 80x100mm 80x200mm 80x297mm 80x1000mm)"; [[ -n "$v" ]] && args+=(-o "PageSize-default=$v")
    if [[ ${#args[@]} -eq 0 ]]; then
        msg "Nothing changed" "Intet ændret"; return
    fi
    lpadmin -p "$QUEUE" "${args[@]}"
    msg "Saved. New defaults:" "Gemt. Nye standarder:"
    show_options
}

show_options() {
    # lpoptions marks the current default with a *
    lpoptions -p "$QUEUE" -l 2>/dev/null | grep -E '^(CutMode|DitherMode|TrimMode|PageSize)' || true
}

cmd_status() {
    local filter_dir
    filter_dir="$( (cups-config --serverbin 2>/dev/null || echo /usr/lib/cups) )/filter"
    echo "== $(msg 'Queue' 'Kø'): $QUEUE"
    if queue_exists; then
        lpstat -p "$QUEUE"
        local ip; ip="$(current_ip)"
        echo "IP: ${ip:-?}"
        if [[ -n "$ip" ]] && timeout 3 bash -c "exec 3<>/dev/tcp/$ip/9100" 2>/dev/null; then
            msg "Printer answers on port 9100" "Printeren svarer på port 9100"
        else
            msg "Printer does NOT answer on port 9100" "Printeren svarer IKKE på port 9100"
        fi
        show_options
    else
        msg "not installed" "ikke installeret"
    fi
    echo "== $(msg 'Driver files' 'Driverfiler')"
    ls -l "$filter_dir/rastertothermagull" "/usr/share/cups/model/$MODEL" 2>&1 || true
}

cmd_print() {
    queue_exists || die "queue $QUEUE does not exist - run install first" \
                        "køen $QUEUE findes ikke - kør install først"
    # A small text receipt. No root needed.
    printf '%s\n' \
        "      THERMAGULL TEST" \
        "  riding the thermals" \
        "------------------------" \
        "Host:  $(hostname)" \
        "Date:  $(date '+%Y-%m-%d %H:%M')" \
        "Queue: $QUEUE" \
        "------------------------" \
        "  ÆØÅ æøå  0123456789" \
        "" | lp -d "$QUEUE" -t "Thermagull test"
}

cmd_gui() {
    # Run the GUI straight from this folder - even on an SMB share, because
    # Python only READS the .py files (no exec bit or copy needed). This is the
    # way to run without copying anything to the local disk.
    command -v python3 >/dev/null || die "python3 is missing" "python3 mangler"
    if ! python3 -c "import tkinter" >/dev/null 2>&1; then
        die "Tkinter is missing. Install it with: sudo dnf install python3-tkinter" \
            "Tkinter mangler. Installer med: sudo dnf install python3-tkinter"
    fi
    if ! python3 -c "import PIL" >/dev/null 2>&1; then
        msg "Note: Pillow is missing, so the MTG tokens tab is off (sudo dnf install python3-pillow)" \
            "Bemærk: Pillow mangler, så MTG-fanen er slået fra (sudo dnf install python3-pillow)"
    fi
    if ! python3 -c "import customtkinter" >/dev/null 2>&1; then
        msg "Note: CustomTkinter is missing, so fields are square (pip install --user customtkinter)" \
            "Bemærk: CustomTkinter mangler, så felterne er firkantede (pip install --user customtkinter)"
    fi
    exec python3 "$HERE/gui/thermagull_gui.py"
}

cmd_appimage() {
    # Build a self-contained AppImage. The source can stay here (even on an SMB
    # share); build-appimage.sh puts the build folder and the finished AppImage
    # on the local disk, because a share usually cannot run programs. Nothing of
    # the project is copied - only the build output lands locally.
    [[ $EUID -ne 0 ]] || die "do not run this with sudo" "kør ikke dette med sudo"
    bash "$HERE/build-appimage.sh"
}

cmd_selftest() {
    bash "$HERE/tests/run_tests.sh"
}

menu() {
    echo "Thermagull - $(msg 'queue' 'kø'): $QUEUE"
    local items=(install remove ip options repair status print gui selftest appimage quit)
    local choice
    select choice in "${items[@]}"; do
        case "$choice" in
            quit) exit 0 ;;
            "")   continue ;;
            *)    run "$choice"; break ;;
        esac
    done
}

run() {
    local cmd="$1"; shift || true
    case "$cmd" in
        install)  cmd_install "$@" ;;
        remove)   cmd_remove ;;
        ip)       cmd_ip "$@" ;;
        options)  cmd_options ;;
        repair)   cmd_repair ;;
        status)   cmd_status ;;
        print)    cmd_print ;;
        gui|start) cmd_gui ;;
        selftest) cmd_selftest ;;
        appimage) cmd_appimage ;;
        -h|--help|help) sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//' ;;
        *) die "unknown command '$cmd' (try: $0 help)" "ukendt kommando '$cmd' (prøv: $0 help)" ;;
    esac
}

if [[ $# -eq 0 ]]; then menu; else run "$@"; fi

#!/usr/bin/python3
"""
qrbon.py - print a little QR receipt on an Epson TM receipt printer.

It talks ESC/POS straight to the printer on port 9100 and uses the printer's
OWN built-in QR command, so the code comes out crisp and there is nothing
extra to install (standard library only).

Examples:
    # A link, printer found from the Thermagull queue:
    qrbon.py url https://github.com/iPeekAFchu/thermagull

    # WiFi the guests can scan to join (type = WPA by default):
    qrbon.py wifi "Seagull-WiFi" "hunter2" --title "Gæste-WiFi"

    # Any text / message:
    qrbon.py text "Mågen siger hej" --ip 192.168.1.106

Pick the printer with --ip, or with --queue (default: the Thermagull CUPS
queue, whose IP is read with lpstat). --title prints big text above the QR,
--caption small text below it.
"""

import argparse
import re
import socket
import subprocess
import sys

CUT_FEED_LINES = 4          # blank lines before the cut, so the QR clears the head
DEFAULT_QUEUE = "Thermagull"

# ---------------------------------------------------------------------------
# Messages: English by default, Danish when LANG starts with "da"
# ---------------------------------------------------------------------------
def _da():
    import os
    return os.environ.get("LANG", "").startswith("da")


def msg(english, danish):
    return danish if _da() else english


def die(english, danish):
    print(msg("Error: ", "Fejl: ") + msg(english, danish), file=sys.stderr)
    sys.exit(1)


# ---------------------------------------------------------------------------
# ESC/POS helpers (the raw bytes the printer understands)
# ---------------------------------------------------------------------------
ESC = b"\x1b"
GS = b"\x1d"


def gs_k(function_bytes):
    """Wrap a GS ( k command body with its length header (pL, pH).

    GS ( k is: 1D 28 6B pL pH <body>, where pL + pH*256 = len(body).
    All the QR commands below share this wrapper.
    """
    length = len(function_bytes)
    return GS + b"(k" + bytes([length & 0xFF, (length >> 8) & 0xFF]) + function_bytes


def qr_commands(data, module_size=6, ecc="M"):
    """The four ESC/POS commands that draw one QR code.

    data        the bytes to encode (already UTF-8)
    module_size dot size of one QR square, 1-16 (bigger = bigger code)
    ecc         error correction: L, M, Q or H (H survives more smudging)
    """
    ecc_byte = {"L": 48, "M": 49, "Q": 50, "H": 51}[ecc.upper()]
    out = bytearray()
    # cn = 49 ('1') selects the QR-code function group for every command below
    out += gs_k(bytes([49, 65, 50, 0]))              # fn 65: model 2
    out += gs_k(bytes([49, 67, module_size]))        # fn 67: module size
    out += gs_k(bytes([49, 69, ecc_byte]))           # fn 69: error correction
    out += gs_k(bytes([49, 80, 48]) + data)          # fn 80: store the data
    out += gs_k(bytes([49, 81, 48]))                 # fn 81: print what is stored
    return bytes(out)


def text_block(title, caption):
    """Centered title (big) and caption (small) around the QR."""
    out = bytearray()
    out += ESC + b"\x40"                 # ESC @  : reset the printer
    out += ESC + b"a\x01"                # ESC a 1: center everything
    if title:
        out += GS + b"!\x11"             # GS ! 0x11: double width + height
        out += title.encode("cp865", "replace") + b"\n"
        out += GS + b"!\x00"             # back to normal size
        out += b"\n"
    return bytes(out), caption


def build_receipt(data, title="", caption="", module_size=6, ecc="M"):
    """Put the whole receipt together: title, QR, caption, feed and cut."""
    head, caption = text_block(title, caption)
    out = bytearray(head)
    out += qr_commands(data, module_size, ecc)
    if caption:
        out += b"\n" + GS + b"!\x00" + caption.encode("cp865", "replace") + b"\n"
    out += b"\n" * CUT_FEED_LINES
    out += GS + b"V\x42\x00"             # GS V 66 0: feed a little and cut
    return bytes(out)


# ---------------------------------------------------------------------------
# Building the QR payload for each kind of content
# ---------------------------------------------------------------------------
def wifi_payload(ssid, password, auth="WPA", hidden=False):
    """The standard 'WIFI:' string a phone camera understands to join a network.

    Special characters (\\ ; , : ") must be escaped with a backslash.
    """
    def esc(text):
        return re.sub(r'([\\;,:"])', r"\\\1", text)

    auth = auth.upper()
    if auth == "NOPASS":
        return f"WIFI:T:nopass;S:{esc(ssid)};{'H:true;' if hidden else ''};"
    return (f"WIFI:T:{auth};S:{esc(ssid)};P:{esc(password)};"
            f"{'H:true;' if hidden else ''};")


# ---------------------------------------------------------------------------
# Finding the printer and sending the bytes
# ---------------------------------------------------------------------------
def queue_ip(queue):
    """Read the printer IP from a CUPS queue's socket:// address."""
    try:
        out = subprocess.run(["lpstat", "-v", queue], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=5).stdout.decode()
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"socket://([^:/\s]+)", out)
    return match.group(1) if match else None


def send(ip, data, port=9100, timeout=10):
    """Open a TCP connection to the printer and write the ESC/POS bytes."""
    with socket.create_connection((ip, port), timeout=timeout) as sock:
        sock.sendall(data)


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------
def main(argv=None):
    parser = argparse.ArgumentParser(description="Print a QR receipt on an Epson TM printer.")
    parser.add_argument("--ip", help="printer IP (otherwise taken from the queue)")
    parser.add_argument("--queue", default=DEFAULT_QUEUE, help="CUPS queue to read the IP from")
    parser.add_argument("--title", default="", help="big text above the QR code")
    parser.add_argument("--caption", default="", help="small text below the QR code")
    parser.add_argument("--size", type=int, default=6, choices=range(1, 17),
                        metavar="1-16", help="QR module (dot) size, default 6")
    parser.add_argument("--ecc", default="M", choices=["L", "M", "Q", "H"],
                        help="error correction level, default M")
    parser.add_argument("--dry-run", action="store_true",
                        help="build the bytes but do not send them (prints the payload)")

    sub = parser.add_subparsers(dest="kind", required=True)
    p_url = sub.add_parser("url", help="encode a link")
    p_url.add_argument("url")
    p_text = sub.add_parser("text", help="encode plain text")
    p_text.add_argument("text", nargs="+")
    p_wifi = sub.add_parser("wifi", help="encode WiFi credentials to scan and join")
    p_wifi.add_argument("ssid")
    p_wifi.add_argument("password", nargs="?", default="")
    p_wifi.add_argument("--auth", default="WPA", choices=["WPA", "WEP", "nopass"])
    p_wifi.add_argument("--hidden", action="store_true")

    args = parser.parse_args(argv)

    # Work out what to encode and a sensible default caption
    if args.kind == "url":
        data, default_caption = args.url, args.url
    elif args.kind == "text":
        data, default_caption = " ".join(args.text), ""
    else:  # wifi
        data = wifi_payload(args.ssid, args.password, args.auth, args.hidden)
        default_caption = f"WiFi: {args.ssid}"
    caption = args.caption or default_caption

    payload = data.encode("utf-8")
    if len(payload) > 7089:                 # the absolute QR limit (numeric, version 40)
        die("too much data for one QR code", "for meget data til én QR-kode")

    receipt = build_receipt(payload, args.title, caption, args.size, args.ecc)

    if args.dry_run:
        sys.stdout.write(msg("Would encode: ", "Ville kode: ") + data + "\n")
        sys.stdout.write(f"{len(receipt)} bytes ESC/POS\n")
        return 0

    ip = args.ip or queue_ip(args.queue)
    if not ip:
        die(f"no printer IP (give --ip, or check the queue '{args.queue}')",
            f"ingen printer-IP (brug --ip, eller tjek køen '{args.queue}')")
    try:
        send(ip, receipt)
    except OSError as err:
        die(f"could not reach the printer at {ip}:9100 ({err})",
            f"kunne ikke nå printeren på {ip}:9100 ({err})")
    print(msg(f"Printed QR to {ip}", f"Printede QR til {ip}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

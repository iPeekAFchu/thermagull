#!/usr/bin/python3
"""
qrbon.py - print a little QR receipt on an Epson TM receipt printer.

It uses the printer's own built-in QR command (via escpos.py), so the code
comes out crisp and there is nothing extra to install.

Examples:
    # A link, printer found from the Thermagull queue:
    qrbon.py url https://github.com/iPeekAFchu/thermagull

    # WiFi the guests can scan to join (type = WPA by default):
    qrbon.py wifi "Seagull-WiFi" "hunter2" --title "Guest WiFi"

    # Any text / message:
    qrbon.py text "The seagull says hi" --ip 192.168.1.106

Pick the printer with --ip, or with --queue (default: the Thermagull CUPS
queue, whose IP is read with lpstat). --title prints big text above the QR,
--caption small text below it.
"""

import argparse
import re
import sys

import escpos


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


def build(data, title="", caption="", module_size=6, ecc="M"):
    """Title (big) above, QR in the middle, caption (small) below, then cut."""
    r = escpos.Receipt().center()
    if title:
        r.size(2, 2).line(title).size(1, 1).feed(1)
    r.qr(data, module_size, ecc)
    if caption:
        r.feed(1).line(caption)
    r.cut()
    return r


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print a QR receipt on an Epson TM printer.")
    parser.add_argument("--ip", help="printer IP (otherwise taken from the queue)")
    parser.add_argument("--queue", default=escpos.DEFAULT_QUEUE, help="CUPS queue to read the IP from")
    parser.add_argument("--title", default="", help="big text above the QR code")
    parser.add_argument("--caption", default="", help="small text below the QR code")
    parser.add_argument("--size", type=int, default=6, choices=range(1, 17),
                        metavar="1-16", help="QR module (dot) size, default 6")
    parser.add_argument("--ecc", default="M", choices=["L", "M", "Q", "H"],
                        help="error correction level, default M")
    parser.add_argument("--dry-run", action="store_true",
                        help="build the bytes but do not send them")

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

    if len(data.encode("utf-8")) > 7089:        # the absolute QR limit
        print(escpos.msg("too much data for one QR code", "for meget data til én QR-kode"),
              file=sys.stderr)
        return 1

    receipt = build(data, args.title, caption, args.size, args.ecc)

    if args.dry_run:
        print(escpos.msg("Would encode: ", "Ville kode: ") + data)
        print(f"{len(receipt.bytes())} bytes ESC/POS")
        return 0

    ip = escpos.resolve_ip(args.ip, args.queue)
    if not ip:
        print(escpos.msg(f"no printer IP (give --ip, or check the queue '{args.queue}')",
                         f"ingen printer-IP (brug --ip, eller tjek køen '{args.queue}')"),
              file=sys.stderr)
        return 1
    try:
        escpos.print_receipt(ip, receipt)
    except OSError as err:
        print(escpos.msg(f"could not reach the printer at {ip}:9100 ({err})",
                         f"kunne ikke nå printeren på {ip}:9100 ({err})"), file=sys.stderr)
        return 1
    print(escpos.msg(f"Printed QR to {ip}", f"Printede QR til {ip}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

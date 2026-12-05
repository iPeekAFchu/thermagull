#!/usr/bin/python3
"""
escpos.py - shared helpers for the little receipt tools (qrbon, oracle, dice...).

It talks ESC/POS straight to the printer on port 9100, so the tools need
nothing installed (standard library only). Build a receipt with the Receipt
class, then send it with print_receipt().

    r = Receipt().center().size(2, 2).line("HELLO").size(1, 1).line("world").cut()
    print_receipt(resolve_ip(None, "Thermagull"), r)
"""

import os
import re
import socket
import subprocess

ESC = b"\x1b"
GS = b"\x1d"

# Epson TM code table 5 = PC865 (Nordic), so æøå print correctly. We encode
# our text as cp865 to match it.
CODEPAGE_CMD = ESC + b"t\x05"
ENCODING = "cp865"

PRINTER_PORT = 9100
DEFAULT_QUEUE = "Thermagull"


def _da():
    return os.environ.get("LANG", "").startswith("da")


def msg(english, danish):
    return danish if _da() else english


class Receipt:
    """Builds the ESC/POS byte string for one receipt, step by step.

    Every method returns self, so calls can be chained.
    """

    def __init__(self):
        # ESC @ resets the printer; then select the Nordic code page
        self.buf = bytearray(ESC + b"@" + CODEPAGE_CMD)

    # --- alignment
    def left(self):
        self.buf += ESC + b"a\x00"
        return self

    def center(self):
        self.buf += ESC + b"a\x01"
        return self

    def right(self):
        self.buf += ESC + b"a\x02"
        return self

    # --- text size: width and height are 1..8 (1 = normal)
    def size(self, width=1, height=1):
        w = max(1, min(8, width)) - 1
        h = max(1, min(8, height)) - 1
        self.buf += GS + b"!" + bytes([(w << 4) | h])
        return self

    def bold(self, on=True):
        self.buf += ESC + b"E" + (b"\x01" if on else b"\x00")
        return self

    def underline(self, on=True):
        self.buf += ESC + b"-" + (b"\x01" if on else b"\x00")
        return self

    def invert(self, on=True):
        """White text on a black bar (GS B)."""
        self.buf += GS + b"B" + (b"\x01" if on else b"\x00")
        return self

    # --- text
    def text(self, string):
        self.buf += string.encode(ENCODING, "replace")
        return self

    def line(self, string=""):
        return self.text(string + "\n")

    def rule(self, char="-", width=32):
        return self.line(char * width)

    def feed(self, lines=1):
        self.buf += b"\n" * lines
        return self

    # --- QR code (uses the printer's built-in QR command, so it is crisp)
    def qr(self, data, module_size=6, ecc="M"):
        if isinstance(data, str):
            data = data.encode("utf-8")

        def wrap(body):                         # GS ( k with its length header
            n = len(body)
            return GS + b"(k" + bytes([n & 0xFF, (n >> 8) & 0xFF]) + body

        ecc_byte = {"L": 48, "M": 49, "Q": 50, "H": 51}[ecc.upper()]
        self.buf += wrap(bytes([49, 65, 50, 0]))             # model 2
        self.buf += wrap(bytes([49, 67, module_size]))       # module size
        self.buf += wrap(bytes([49, 69, ecc_byte]))          # error correction
        self.buf += wrap(bytes([49, 80, 48]) + data)         # store data
        self.buf += wrap(bytes([49, 81, 48]))                # print it
        return self

    # --- finish: feed a little so the content clears the head, then cut
    def cut(self, feed=4):
        self.buf += b"\n" * feed + GS + b"V\x42\x00"
        return self

    def bytes(self):
        return bytes(self.buf)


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


def resolve_ip(ip, queue):
    """Use --ip if given, otherwise read it from the CUPS queue."""
    return ip or queue_ip(queue)


def print_receipt(ip, receipt, port=PRINTER_PORT, timeout=10):
    """Send a built Receipt (or raw bytes) to the printer."""
    data = receipt.bytes() if isinstance(receipt, Receipt) else receipt
    with socket.create_connection((ip, port), timeout=timeout) as sock:
        sock.sendall(data)

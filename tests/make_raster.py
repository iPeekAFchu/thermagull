#!/usr/bin/python3
"""
make_raster.py - build a synthetic CUPS raster file for testing the filter.

Usage:
    make_raster.py OUT [--version 1|2|3] [--little] [--space W|K]
                       [--bits 8|1] [--dpi 180] [--pages 2] [--blank-top N]

Each page is 567 px wide (80 mm at 180 dpi) and 400 rows long:
    rows   0- 99 : gray gradient (tests dithering)
    rows 100-299 : checkerboard  (tests sharp edges)
    rows 300-399 : blank paper   (should be trimmed away)
With --blank-top N, N blank rows are added at the top of each page
(like a small A4 page centered on long paper).
"""

import argparse
import struct

HEADER_SIZE = 1796
WIDTH, HEIGHT = 567, 400

# Sync words: (version, little endian?) -> 4 bytes
SYNC = {(1, False): b"RaSt", (1, True): b"tSaR",
        (2, False): b"RaS2", (2, True): b"2SaR",
        (3, False): b"RaS3", (3, True): b"3SaR"}


def make_header(endian, dpi, bits, space, height=HEIGHT):
    """Fill in only the header fields the filter reads."""
    raw = bytearray(HEADER_SIZE)
    bytes_per_line = WIDTH if bits == 8 else (WIDTH + 7) // 8

    def put(offset, value):
        struct.pack_into(endian + "I", raw, offset, value)

    put(276, dpi)              # HWResolution x
    put(280, dpi)              # HWResolution y
    put(372, WIDTH)            # cupsWidth
    put(376, height)           # cupsHeight
    put(384, bits)             # cupsBitsPerColor
    put(388, bits)             # cupsBitsPerPixel
    put(392, bytes_per_line)   # cupsBytesPerLine
    put(400, space)            # cupsColorSpace (0 = W, 3 = K)
    return bytes(raw)


def gray_row(y):
    """One row of the test picture as gray values (0 = black, 255 = white)."""
    if y < 100:
        return bytes(x * 255 // (WIDTH - 1) for x in range(WIDTH))
    if y < 300:
        return bytes(0 if (x // 32 + y // 32) % 2 else 255 for x in range(WIDTH))
    return b"\xff" * WIDTH


def to_raw(gray, bits, space):
    """Convert a gray row into the bytes the raster stream carries."""
    if bits == 8:
        # K space is inverted: 0 = white, 255 = black
        return gray if space == 0 else bytes(255 - g for g in gray)
    # 1 bit: pack 8 pixels per byte. Set bit = black in K, white in W.
    out = bytearray((WIDTH + 7) // 8)
    for x, g in enumerate(gray):
        black = g < 128
        if black == (space == 3):
            out[x >> 3] |= 0x80 >> (x & 7)
    if space == 0:
        # Padding bits at the end of the row should be white (= set in W)
        for x in range(WIDTH, len(out) * 8):
            out[x >> 3] |= 0x80 >> (x & 7)
    return bytes(out)


def compress(row, pixel_size):
    """Version 2 run-length encoding of one row (no row repeat)."""
    pixels = [row[i:i + pixel_size] for i in range(0, len(row), pixel_size)]
    out = bytearray([0])               # row repeat byte: used 0+1 times
    i = 0
    while i < len(pixels):
        run = 1
        while i + run < len(pixels) and pixels[i + run] == pixels[i] and run < 128:
            run += 1
        if run > 1:
            out += bytes([run - 1]) + pixels[i]          # repeated pixel
            i += run
        else:
            start = i                                     # literal pixels
            while (i < len(pixels) and i - start < 128 and
                   (i + 1 >= len(pixels) or pixels[i + 1] != pixels[i])):
                i += 1
            count = max(1, i - start)
            i = start + count
            if count == 1:
                # A single pixel is "repeat 0+1 times" (257-1 would not fit in a byte)
                out += bytes([0]) + pixels[start]
            else:
                out += bytes([257 - count]) + b"".join(pixels[start:i])
    return bytes(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--version", type=int, default=3, choices=[1, 2, 3])
    ap.add_argument("--little", action="store_true", help="little endian")
    ap.add_argument("--space", default="W", choices=["W", "K"])
    ap.add_argument("--bits", type=int, default=8, choices=[8, 1])
    ap.add_argument("--dpi", type=int, default=180)
    ap.add_argument("--pages", type=int, default=2)
    ap.add_argument("--blank-top", type=int, default=0)
    args = ap.parse_args()

    endian = "<" if args.little else ">"
    space = 0 if args.space == "W" else 3
    with open(args.out, "wb") as f:
        f.write(SYNC[(args.version, args.little)])
        for _ in range(args.pages):
            f.write(make_header(endian, args.dpi, args.bits, space,
                                HEIGHT + args.blank_top))
            for y in range(-args.blank_top, HEIGHT):
                # negative y = the extra blank rows at the top
                raw = to_raw(gray_row(y) if y >= 0 else b"\xff" * WIDTH, args.bits, space)
                f.write(compress(raw, 1) if args.version == 2 else raw)


if __name__ == "__main__":
    main()

#!/usr/bin/python3
"""
decode_escpos.py - turn the filter's ESC/POS output back into a picture.

Usage: decode_escpos.py IN.bin OUT.pgm

Prints the commands it found, e.g.  INIT CUT@300 CUT@600 rows=600
(CUT@300 means "a cut after 300 printed rows"). The picture is saved as
PGM, which almost any image viewer can open (or: convert OUT.pgm OUT.png).
Only the commands the filter sends are understood; anything else is an error.
"""

import sys


def decode(data):
    rows, cmds, i, width = [], [], 0, 0
    while i < len(data):
        if data[i:i + 2] == b"\x1b@":                    # ESC @  init
            cmds.append("INIT")
            i += 2
        elif data[i:i + 3] == b"\x1dv0":                 # GS v 0  bit image
            _mode, xl, xh, yl, yh = data[i + 3:i + 8]
            width = xl + xh * 256                        # bytes per row
            height = yl + yh * 256
            i += 8
            for _ in range(height):
                rows.append(data[i:i + width])
                i += width
        elif data[i:i + 2] == b"\x1dV":                  # GS V 66 0  cut
            cmds.append(f"CUT@{len(rows)}")
            i += 4
        elif data[i:i + 2] == b"\x1bd":                  # ESC d n  feed
            cmds.append("FEED")
            i += 3
        else:
            raise ValueError(f"unknown bytes at offset {i}: {data[i:i + 4]!r}")
    return cmds, rows, width


def main():
    data = open(sys.argv[1], "rb").read()
    cmds, rows, width = decode(data)
    print(" ".join(cmds), f"rows={len(rows)}")
    dots = width * 8
    with open(sys.argv[2], "wb") as f:
        f.write(f"P5 {dots} {len(rows)} 255\n".encode())
        for r in rows:
            # bit set = black dot = 0 in the picture
            f.write(bytes(0 if (r[x >> 3] >> (7 - (x & 7))) & 1 else 255
                          for x in range(dots)))


if __name__ == "__main__":
    main()

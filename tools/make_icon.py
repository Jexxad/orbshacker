"""Regenerate assets/orbshacker.ico (stdlib only)."""

import math
import struct
import zlib
from pathlib import Path

BG = (17, 18, 20)
ORB = (232, 232, 230)
RING = (70, 73, 80)
DOT = (159, 232, 112)


def _rounded_sq(x, y, r):
    # signed-ish test for a rounded square spanning [0,1]
    cx = min(max(x, r), 1 - r)
    cy = min(max(y, r), 1 - r)
    return math.hypot(x - cx, y - cy) <= r


def render(size: int, ss: int = 4) -> bytes:
    rows = []
    for py in range(size):
        row = bytearray([0])
        for px in range(size):
            acc = [0.0, 0.0, 0.0, 0.0]
            for sy in range(ss):
                for sx in range(ss):
                    x = (px + (sx + 0.5) / ss) / size
                    y = (py + (sy + 0.5) / ss) / size
                    if not _rounded_sq(x, y, 0.22):
                        continue
                    col = BG
                    d = math.hypot(x - 0.5, y - 0.5)
                    if abs(d - 0.34) < 0.018:
                        col = RING
                    if d < 0.2:
                        col = ORB
                    dx, dy = 0.5 + 0.34 * math.cos(-0.75), 0.5 + 0.34 * math.sin(-0.75)
                    if math.hypot(x - dx, y - dy) < 0.075:
                        col = DOT
                    acc[0] += col[0]; acc[1] += col[1]; acc[2] += col[2]; acc[3] += 255
            n = ss * ss
            a = acc[3] / n
            if a:
                k = acc[3] / 255
                row += bytes([int(acc[0] / k), int(acc[1] / k), int(acc[2] / k), int(a)])
            else:
                row += b"\0\0\0\0"
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def main():
    sizes = [16, 24, 32, 48, 64, 128, 256]
    pngs = [render(s) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries = b""
    for s, p in zip(sizes, pngs):
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(p), offset)
        offset += len(p)
    out = Path(__file__).resolve().parents[1] / "assets" / "orbshacker.ico"
    out.write_bytes(header + entries + b"".join(pngs))
    (out.with_suffix(".png")).write_bytes(pngs[-1])
    print("wrote", out)


if __name__ == "__main__":
    main()

"""Draws assets/LeadFinder.ico (blue rounded square + white magnifying glass). Pure Python, no extra packages."""
import math
import struct
import sys
import zlib

N = 256


def px(x, y):
    # rounded square
    r, m = 48, 8
    dx = max(m + r - x, 0, x - (N - 1 - m - r))
    dy = max(m + r - y, 0, y - (N - 1 - m - r))
    inside = math.hypot(dx, dy) <= r
    if not inside:
        return (0, 0, 0, 0)
    t = y / N
    bg = (int(37 + 20 * t), int(99 + 25 * t), int(235 - 35 * t))
    # magnifying glass ring
    d = math.hypot(x - 112, y - 112)
    ring = 38 <= d <= 58
    # handle: distance from segment
    ax, ay, bx, by = 152, 152, 198, 198
    t2 = max(0, min(1, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / ((bx - ax) ** 2 + (by - ay) ** 2)))
    handle = math.hypot(x - (ax + t2 * (bx - ax)), y - (ay + t2 * (by - ay))) <= 11
    if ring or handle:
        return (255, 255, 255, 255)
    return bg + (255,)


def png():
    raw = b"".join(b"\x00" + b"".join(bytes(px(x, y)) for x in range(N)) for y in range(N))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", N, N, 8, 6, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def main(out):
    data = png()
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(data), 22)
    with open(out, "wb") as f:
        f.write(header + entry + data)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "assets/LeadFinder.ico")

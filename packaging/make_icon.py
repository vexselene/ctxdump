"""Draws the app icon with the standard library only: ctxdump.png, ctxdump.ico and ctxdump.icns."""
from __future__ import annotations

import math
import struct
import sys
import zlib
from pathlib import Path

BG = (154, 139, 124)     # the interface's accent colour
FG = (254, 253, 251)
SS = 2                   # samples per pixel along each axis, for smooth edges

CHEVRONS = [((0.41, 0.31), (0.25, 0.50)), ((0.25, 0.50), (0.41, 0.69)),
            ((0.59, 0.31), (0.75, 0.50)), ((0.75, 0.50), (0.59, 0.69)),
            ((0.54, 0.28), (0.46, 0.72))]                       # < / >


def _rounded_square(x: float, y: float) -> float:
    radius, half = 0.2, 0.46
    dx = abs(x - 0.5) - (half - radius)
    dy = abs(y - 0.5) - (half - radius)
    return math.hypot(max(dx, 0.0), max(dy, 0.0)) + min(max(dx, dy), 0.0) - radius


def _segment_distance(px, py, ax, ay, bx, by) -> float:
    abx, aby = bx - ax, by - ay
    t = ((px - ax) * abx + (py - ay) * aby) / (abx * abx + aby * aby)
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (ax + t * abx), py - (ay + t * aby))


def _on_glyph(x: float, y: float) -> bool:
    return any(_segment_distance(x, y, *a, *b) <= 0.04 for a, b in CHEVRONS)


def render(size: int) -> bytes:
    rows = bytearray()
    n = SS * SS
    for j in range(size):
        rows.append(0)                                           # PNG filter type: none
        for i in range(size):
            r = g = b = alpha = 0
            for sj in range(SS):
                for si in range(SS):
                    x = (i + (si + 0.5) / SS) / size
                    y = (j + (sj + 0.5) / SS) / size
                    if _rounded_square(x, y) <= 0:
                        c = FG if _on_glyph(x, y) else BG
                        r, g, b, alpha = r + c[0], g + c[1], b + c[2], alpha + 255
            covered = alpha // 255
            rows += bytes((r // covered, g // covered, b // covered, alpha // n)) if covered else bytes(4)
    return bytes(rows)


def png(size: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(render(size), 9)) + chunk(b"IEND", b""))


def ico(images: dict[int, bytes]) -> bytes:
    sizes = sorted(images)
    out = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    blobs = b""
    for s in sizes:
        dim = 0 if s >= 256 else s
        out += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(images[s]), offset)
        blobs += images[s]
        offset += len(images[s])
    return out + blobs


def icns(images: dict[int, bytes]) -> bytes:
    kinds = {128: b"ic07", 256: b"ic08", 512: b"ic09"}
    body = b"".join(kinds[s] + struct.pack(">I", len(images[s]) + 8) + images[s] for s in sorted(kinds))
    return b"icns" + struct.pack(">I", len(body) + 8) + body


def main() -> None:
    out = Path(__file__).parent / "icons"
    out.mkdir(exist_ok=True)
    images = {s: png(s) for s in (16, 32, 48, 64, 128, 256, 512)}
    (out / "ctxdump.png").write_bytes(images[256])
    (out / "ctxdump.ico").write_bytes(ico({s: images[s] for s in (16, 32, 48, 64, 128, 256)}))
    (out / "ctxdump.icns").write_bytes(icns(images))
    print(f"icons written to {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
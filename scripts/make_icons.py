#!/usr/bin/env python3
"""Generate simple placeholder icons for the extension (pure stdlib, no PIL)."""
import os
import struct
import zlib


def png_chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(
        ">I", zlib.crc32(tag + data) & 0xFFFFFFFF
    )


def make_png(path, size, rgba):
    row = b"\x00" + bytes(rgba) * size  # filter byte 0 + one row of pixels
    raw = row * size
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)  # 8-bit RGBA
    data = b"\x89PNG\r\n\x1a\n"
    data += png_chunk(b"IHDR", ihdr)
    data += png_chunk(b"IDAT", zlib.compress(raw))
    data += png_chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(data)


def main():
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "extension", "icons")
    os.makedirs(base, exist_ok=True)
    color = (34, 139, 120, 255)  # teal
    for size in (16, 48, 128):
        make_png(os.path.join(base, f"icon{size}.png"), size, color)
    print("icons written to", base)


if __name__ == "__main__":
    main()

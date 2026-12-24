"""Small stdlib PNG reader/compositor for the bundled QR badge.

Supports non-interlaced, 8-bit indexed and RGBA PNGs, including asset_8.png.
PNG filters and palette alpha follow https://www.w3.org/TR/png-3/.
Other badge formats can be skipped without losing the QR image.
"""

import binascii
import struct
import zlib

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", binascii.crc32(kind + data) & 0xffffffff))


def encode_rgba(width, height, pixels):
    """Write opaque QR pixels and composited badge pixels as a standard PNG."""
    stride = width * 4
    if len(pixels) != stride * height:
        raise ValueError("Invalid RGBA pixel buffer")
    raw = b"".join(b"\0" + bytes(pixels[y:y + stride])
                   for y in range(0, len(pixels), stride))
    return (PNG_SIGNATURE
            + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + _chunk(b"IDAT", zlib.compress(raw, 9)) + _chunk(b"IEND", b""))


def _paeth(left, above, upper_left):
    prediction = left + above - upper_left
    distances = (abs(prediction - left), abs(prediction - above),
                 abs(prediction - upper_left))
    return (left, above, upper_left)[distances.index(min(distances))]


def read_rgba(path):
    """Decode the shipped palette/alpha badge without any image library."""
    data = path.read_bytes()
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("Invalid badge PNG signature")
    offset, header, palette, alpha = 8, None, b"", b""
    compressed = bytearray()
    while offset + 12 <= len(data):
        size = struct.unpack_from(">I", data, offset)[0]
        kind = data[offset + 4:offset + 8]
        end = offset + 8 + size
        if end + 4 > len(data):
            raise ValueError("Truncated badge PNG chunk")
        payload = data[offset + 8:end]
        checksum = struct.unpack_from(">I", data, end)[0]
        if checksum != binascii.crc32(kind + payload) & 0xffffffff:
            raise ValueError("Invalid badge PNG checksum")
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", payload)
        elif kind == b"PLTE":
            palette = payload
        elif kind == b"tRNS":
            alpha = payload
        elif kind == b"IDAT":
            compressed.extend(payload)
        elif kind == b"IEND":
            break
        offset = end + 4
    else:
        raise ValueError("Missing badge PNG trailer")
    if header is None:
        raise ValueError("Missing badge PNG header")
    width, height, depth, color, compression, filtering, interlace = header
    if (not width or not height or depth != 8 or color not in (3, 6)
            or compression or filtering or interlace):
        raise ValueError("Unsupported badge PNG format")
    if color == 3 and (not palette or len(palette) % 3 or len(alpha) > len(palette) // 3):
        raise ValueError("Invalid badge PNG palette")
    channels = 1 if color == 3 else 4
    stride = width * channels
    raw = zlib.decompress(compressed)
    if len(raw) != (stride + 1) * height:
        raise ValueError("Invalid badge PNG scanlines")
    previous = bytearray(stride)
    pixels = bytearray()
    for y in range(height):
        start = y * (stride + 1)
        filter_type = raw[start]
        if filter_type > 4:
            raise ValueError("Unsupported badge PNG filter")
        row = bytearray(raw[start + 1:start + 1 + stride])
        for x in range(stride):
            left = row[x - channels] if x >= channels else 0
            above = previous[x]
            upper_left = previous[x - channels] if x >= channels else 0
            predictors = (0, left, above, (left + above) // 2,
                          _paeth(left, above, upper_left))
            row[x] = (row[x] + predictors[filter_type]) & 255
        if color == 6:
            pixels.extend(row)
        else:
            for index in row:
                entry = palette[index * 3:index * 3 + 3]
                if len(entry) != 3:
                    raise ValueError("Invalid badge PNG palette index")
                pixels.extend(entry)
                pixels.append(alpha[index] if index < len(alpha) else 255)
        previous = row
    return width, height, pixels


def composite_badge(pixels, width, height, badge, bounds=(54, 62)):
    """Fit the badge at the center, blending its alpha over opaque QR pixels."""
    source_w, source_h, source = badge
    scale = min(bounds[0] / source_w, bounds[1] / source_h, 1)
    target_w, target_h = max(1, round(source_w * scale)), max(1, round(source_h * scale))
    left, top = (width - target_w) // 2, (height - target_h) // 2
    for y in range(target_h):
        # Bilinear sampling keeps the small badge smooth; weight alpha with color
        # so transparent palette entries cannot introduce a dark/colored fringe.
        sy = min(source_h - 1, max(0, (y + .5) * source_h / target_h - .5))
        y0, fy = int(sy), sy - int(sy)
        for x in range(target_w):
            sx = min(source_w - 1, max(0, (x + .5) * source_w / target_w - .5))
            x0, fx = int(sx), sx - int(sx)
            samples = (
                (x0, y0, (1 - fx) * (1 - fy)),
                (min(x0 + 1, source_w - 1), y0, fx * (1 - fy)),
                (x0, min(y0 + 1, source_h - 1), (1 - fx) * fy),
                (min(x0 + 1, source_w - 1), min(y0 + 1, source_h - 1), fx * fy),
            )
            opacity, colors = 0, [0., 0., 0.]
            for bx, by, weight in samples:
                index = (by * source_w + bx) * 4
                alpha_weight = source[index + 3] * weight
                opacity += alpha_weight
                for channel in range(3):
                    colors[channel] += source[index + channel] * alpha_weight
            dest = ((top + y) * width + left + x) * 4
            for channel in range(3):
                pixels[dest + channel] = round(
                    (colors[channel] + pixels[dest + channel] * (255 - opacity)) / 255)

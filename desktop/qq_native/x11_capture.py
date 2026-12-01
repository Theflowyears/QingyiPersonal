"""Read a region of the private Linux test display as a PNG on stdout."""

import argparse
from contextlib import contextmanager
import ctypes as c
import struct
import sys
import zlib


class _Image(c.Structure):
    _fields_ = [("width", c.c_int), ("height", c.c_int), ("xoffset", c.c_int),
                ("format", c.c_int), ("data", c.c_void_p), ("byte_order", c.c_int),
                ("bitmap_unit", c.c_int), ("bitmap_bit_order", c.c_int),
                ("bitmap_pad", c.c_int), ("depth", c.c_int), ("bytes_per_line", c.c_int),
                ("bits_per_pixel", c.c_int), ("red_mask", c.c_ulong),
                ("green_mask", c.c_ulong), ("blue_mask", c.c_ulong)]


def _bind(lib, name, result, *args):
    method = getattr(lib, name)
    method.restype = result
    method.argtypes = args
    return method


@contextmanager
def _display():
    lib = c.CDLL("libX11.so.6")
    session = _bind(lib, "XOpenDisplay", c.c_void_p, c.c_char_p)(None)
    if not session:
        raise RuntimeError("The authenticated X display is unavailable.")
    try:
        yield lib, session
    finally:
        _bind(lib, "XCloseDisplay", c.c_int, c.c_void_p)(session)


def _chunk(name, data):
    payload = name + data
    return struct.pack(">I", len(data)) + payload + struct.pack(">I", zlib.crc32(payload))


def capture(region=None):
    with _display() as (lib, session):
        pointer, integer, ulong = c.c_void_p, c.c_int, c.c_ulong
        screen = _bind(lib, "XDefaultScreen", integer, pointer)(session)
        width = _bind(lib, "XDisplayWidth", integer, pointer, integer)(session, screen)
        height = _bind(lib, "XDisplayHeight", integer, pointer, integer)(session, screen)
        x, y, w, h = region if region is not None else (0, 0, width, height)
        if x < 0 or y < 0 or w < 1 or h < 1 or x + w > width or y + h > height or w * h > 4_000_000:
            raise ValueError("The capture region is outside the display or exceeds the size limit.")
        root = _bind(lib, "XRootWindow", ulong, pointer, integer)(session, screen)
        image = _bind(lib, "XGetImage", c.POINTER(_Image), pointer, ulong,
                      integer, integer, c.c_uint, c.c_uint, ulong, integer)(session, root, x, y, w, h, -1, 2)
        if not image:
            raise RuntimeError("X11 could not read the selected region.")
        try:
            img = image.contents
            masks = (img.red_mask, img.green_mask, img.blue_mask)
            if not all(masks):
                raise RuntimeError("The selected display does not expose RGB pixel masks.")
            scan = bytearray()
            if img.byte_order == 0 and img.bits_per_pixel in (24, 32) and masks == (0xFF0000, 0x00FF00, 0x0000FF) and img.data:
                step = img.bits_per_pixel // 8
                bpl = img.bytes_per_line
                row_buf = bytearray(1 + w * 3)
                for row in range(h):
                    raw_row = c.string_at(img.data + row * bpl, w * step)
                    row_buf[1::3] = raw_row[2::step]
                    row_buf[2::3] = raw_row[1::step]
                    row_buf[3::3] = raw_row[0::step]
                    scan.extend(row_buf)
            else:
                shifts = [(mask & -mask).bit_length() - 1 for mask in masks]
                maxima = [mask >> shift for mask, shift in zip(masks, shifts)]
                pixel = _bind(lib, "XGetPixel", ulong, c.POINTER(_Image), integer, integer)
                for row in range(h):
                    scan.append(0)
                    for column in range(w):
                        value = pixel(image, column, row)
                        for mask, shift, maximum in zip(masks, shifts, maxima):
                            scan.append(((value & mask) >> shift) * 255 // maximum)
        finally:
            _bind(lib, "XDestroyImage", integer, c.POINTER(_Image))(image)
    header = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header)
            + _chunk(b"IDAT", zlib.compress(scan, 5)) + _chunk(b"IEND", b""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", type=int, nargs=4, metavar=("X", "Y", "WIDTH", "HEIGHT"))
    args = parser.parse_args()
    try:
        sys.stdout.buffer.write(capture(args.region))
    except (OSError, RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Build-time glyph atlas for news-image-20261129 v4 (Harbour Atlas).

Uses Pillow (build time only) to rasterise Liberation fonts into atlas.bin,
a format of our own ("NW29D"): 4-byte magic, 4-byte LE header length, a JSON
header, then raw 8-bit alpha bytes for every glyph, concatenated in order.

main.py (pure stdlib) reads atlas.bin at run time; no font files ship.
Run from the repo root:  python3 tools/make_atlas.py
"""
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

FONTS = {
    # name: (ttf path, [sizes])
    "serif_b": ("/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
                [44, 19, 17, 12]),
    "serif_i": ("/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf",
                [15]),
    "sans_b": ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
               [19, 13, 12, 11, 10, 9]),
    "sans": ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
             [11, 10, 9]),
}

CHARSET = ([chr(c) for c in range(32, 127)]
           + [chr(c) for c in range(160, 256)]
           + ["\u2018", "\u2019", "\u201c", "\u201d"])


def build():
    from PIL import Image, ImageDraw, ImageFont
    header = {"format": "NW29D", "fonts": {}}
    blob = bytearray()
    for name, (path, sizes) in FONTS.items():
        header["fonts"][name] = {}
        for size in sizes:
            font = ImageFont.truetype(path, size)
            ascent, descent = font.getmetrics()
            chars = {}
            pad = size + 4
            for ch in CHARSET:
                adv = int(round(font.getlength(ch)))
                tmp = Image.new("L", (pad * 3, pad * 3), 0)
                d = ImageDraw.Draw(tmp)
                d.text((pad, pad), ch, font=font, fill=255)
                bbox = tmp.getbbox()
                if bbox is None:
                    chars[ch] = [0, 0, 0, 0, adv, len(blob)]
                    continue
                x0, y0, x1, y1 = bbox
                w, h = x1 - x0, y1 - y0
                # offset of the glyph's ink relative to the anchor point
                # (pad, pad), which sits on the ascender line.
                dx, dy = x0 - pad, y0 - pad
                crop = tmp.crop(bbox)
                off = len(blob)
                blob.extend(crop.tobytes())
                chars[ch] = [dx, dy, w, h, adv, off]
            header["fonts"][name][str(size)] = {
                "ascent": ascent, "descent": descent, "chars": chars}
    hbytes = json.dumps(header, ensure_ascii=False, separators=(",", ":")
                        ).encode("utf-8")
    out = b"NW29" + struct.pack("<I", len(hbytes)) + hbytes + bytes(blob)
    with open(os.path.join(ROOT, "atlas.bin"), "wb") as f:
        f.write(out)
    total = sum(len(v["chars"]) for f in header["fonts"].values()
                for v in f.values())
    print("atlas.bin: %d bytes, %d glyphs" % (len(out), total))


if __name__ == "__main__":
    build()

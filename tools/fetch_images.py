#!/usr/bin/env python3
"""One-time helper: copy images out of the Webflow CDN into assets/img.

The build does not need this script. It is kept so the image step can be
repeated if the originals change. It needs Pillow (pip install pillow).

Usage:
    python3 tools/fetch_images.py <folder of downloaded originals>

Each original keeps its Webflow file id at the start of its name, so the
build can map a CDN URL to the local copy. Large images are reduced to
1600 px wide. Photographs are saved as progressive JPEG.
"""
import os
import re
import sys
import urllib.parse

from PIL import Image

MAX_W = 1600
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets", "img")


def local_name(original):
    """'67c7..._Some Name.png' -> '67c7...-some-name' (no extension)."""
    original = urllib.parse.unquote(urllib.parse.unquote(original))
    stem = os.path.splitext(original)[0]
    file_id = stem.split("_", 1)[0]
    rest = stem.split("_", 1)[1] if "_" in stem else ""
    rest = re.sub(r"^[0-9a-f]{24}_", "", rest)  # nested Webflow id
    rest = re.sub(r"[^a-z0-9]+", "-", rest.lower()).strip("-")
    return f"{file_id}-{rest}" if rest else file_id


def main(src):
    os.makedirs(OUT, exist_ok=True)
    for name in sorted(os.listdir(src)):
        im = Image.open(os.path.join(src, name))
        im.load()
        if im.width > MAX_W:
            h = round(im.height * MAX_W / im.width)
            im = im.resize((MAX_W, h), Image.LANCZOS)
        has_alpha = im.mode in ("RGBA", "LA") or "transparency" in im.info
        if has_alpha:
            alpha = im.convert("RGBA").getchannel("A")
            has_alpha = alpha.getextrema()[0] < 255
        base = os.path.join(OUT, local_name(name))
        if has_alpha:
            im.save(base + ".png", optimize=True)
            out = base + ".png"
        else:
            rgb = im.convert("RGB")
            # Flat illustrations stay PNG when that is smaller.
            rgb.save(base + ".jpg", quality=82, optimize=True, progressive=True)
            out = base + ".jpg"
            if name.lower().endswith(".png"):
                rgb.save(base + ".png", optimize=True)
                if os.path.getsize(base + ".png") < os.path.getsize(base + ".jpg"):
                    os.remove(base + ".jpg")
                    out = base + ".png"
                else:
                    os.remove(base + ".png")
        print(f"{os.path.getsize(out) // 1024:>6} KB  {os.path.basename(out)}")


if __name__ == "__main__":
    main(sys.argv[1])

"""The README's annotated die render, from a hardened GDS (needs the `klayout` package).

    python site/tools/die_annotated.py GDS --version 3.4.2 [--out PNG] [--font TTF --bold TTF]

Draws every layer from active to Metal4 in the site's colours (die_assets.py), outlines both
SRAMs, and prints the first twelve digits of the GDS's SHA-256 in the caption, so the picture
names the file it was drawn from.
"""
import argparse
import hashlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import die_assets as da

ROOT = Path(__file__).resolve().parents[2]
FONTS = [("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/segoeuib.ttf"),
         ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
          "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")]
BG, INK, DIM, RULE = (15, 20, 31), (243, 245, 250), (162, 170, 186), (74, 84, 104)
W, H = 1849, 869                                    # the picture
X0, Y0, DIE_W = 44, 124, 1540                       # the die's corner and width in it


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("gds")
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", type=Path, default=ROOT / "docs/img/usb-full-die-annotated.png")
    ap.add_argument("--font")
    ap.add_argument("--bold")
    a = ap.parse_args()
    regular, bold = (a.font, a.bold or a.font) if a.font else next(
        (f for f in FONTS if Path(f[0]).exists() and Path(f[1]).exists()), (None, None))
    if not regular:
        ap.error("no font found; give --font and --bold")

    def text(d, xy, s, size, colour, face=regular, anchor="ls"):
        d.text(xy, s, font=ImageFont.truetype(face, size), fill=colour, anchor=anchor)

    die, macros = da.macro_boxes(a.gds)
    s = DIE_W / die.width()                         # px per um
    dh = round(die.height() * s)
    big = da.composite(da.Masks(a.gds), die, DIE_W * 2, dh * 2)
    im = Image.new("RGB", (W, H), BG)
    im.paste(Image.fromarray(big).resize((DIE_W, dh), Image.LANCZOS), (X0, Y0))
    d = ImageDraw.Draw(im)
    d.rectangle((X0 - 1, Y0 - 1, X0 + DIE_W, Y0 + dh), outline=RULE)

    sha = hashlib.sha256(Path(a.gds).read_bytes()).hexdigest()
    text(d, (X0, 78), f"Escapement v{a.version} layout", 40, INK, bold)
    text(d, (X0, 106), f"Local sign-off GDS {sha[:12]}, IHP SG13CMOS5L, "
         f"{die.width():,.2f} × {die.height():.2f} µm", 18, DIM)

    for mc in macros:
        l, b, r, t = mc["box"]
        box = (X0 + (l - die.left) * s, Y0 + (die.top - t) * s,
               X0 + (r - die.left) * s, Y0 + (die.top - b) * s)
        program = "1024" in mc["cell"]
        colour = (242, 196, 92) if program else (112, 220, 196)
        d.rectangle(box, outline=colour, width=2)
        y = (box[1] + box[3]) / 2
        d.line((box[2], y, box[2] + 38, y), fill=colour, width=2)
        text(d, (box[2] + 47, y - 3), "Program SRAM" if program else "Data tape SRAM", 22, INK, bold)
        text(d, (box[2] + 47, y + 21), "1,024 × 32 bits" if program else "256 × 32 bits", 17, DIM)

    x = X0
    for (_, key, label, colour, *_rest) in da.LAYERS:
        if key == "topmetal1":                      # a Tiny Tapeout block has none
            continue
        d.rectangle((x, 799, x + 16, 815), fill=colour)
        text(d, (x + 24, 814), label, 17, DIM)
        x += 24 + d.textlength(label, font=ImageFont.truetype(regular, 17)) + 28
    x1, x0 = X0 + DIE_W, X0 + DIE_W - 200 * s
    d.line((x0, 803, x1, 803), fill=INK, width=2)
    for x in (x0, x1):
        d.line((x, 798, x, 808), fill=INK, width=2)
    text(d, ((x0 + x1) / 2, 830), "200 µm", 17, DIM, anchor="ms")
    im.save(a.out, optimize=True)
    print(a.out, im.size)


if __name__ == "__main__":
    main()

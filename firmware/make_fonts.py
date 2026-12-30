"""Make the HUD lettering from Lato (SIL Open Font License 1.1), installed as LatoWeb-*.ttf.

Writes firmware/agent_dial/hud_fonts.h. Only needed to change the font or its sizes.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONTS = Path("C:/Windows/Fonts")
# name: (weight, pixel size, characters or None for all)
FACES = {"hudXS": ("Semibold", 17, None), "hudS": ("Regular", 20, None), "hudM": ("Regular", 25, None),
         "hudL": ("Light", 78, "0123456789%-Of")}

out = ["// Made by firmware/make_fonts.py from Lato, (c) Lukasz Dziedzic, SIL Open Font License 1.1.", "#pragma once",
       "#include <stdint.h>",
       "struct HudGlyph { uint32_t at; uint8_t w, h, advance; int8_t x, y; };  // 8-bit coverage, from the baseline"]
for name, (weight, size, only) in FACES.items():
    font = ImageFont.truetype(str(FONTS / f"LatoWeb-{weight}.ttf"), size)
    table, body = [], b""
    for c in map(chr, range(0x20, 0x7F)):
        if only and c not in only:
            table.append((0, 0, 0, 0, 0, 0))
            continue
        im = Image.new("L", (size * 3, size * 3))
        ImageDraw.Draw(im).text((size, size * 2), c, font=font, fill=255, anchor="ls")
        x0, y0, x1, y1 = im.getbbox() or (size, size * 2, size, size * 2)
        table.append((len(body), x1 - x0, y1 - y0, round(font.getlength(c)), x0 - size, y0 - size * 2))
        body += im.crop((x0, y0, x1, y1)).tobytes()
    cap = -table[ord("O" if only else "H") - 0x20][5]
    out.append(f"static const int {name}Cap = {cap};\nstatic const HudGlyph {name}Glyphs[{len(table)}] = {{")
    out += ["  {" + ", ".join(map(str, g)) + "}," for g in table]
    out.append(f"}};\nstatic const uint8_t {name}Pixels[{len(body)}] = {{")
    out += ["  " + ",".join(map(str, body[i:i + 32])) + "," for i in range(0, len(body), 32)]
    out.append("};")
    print(name, "capitals", cap, "px,", len(body), "bytes")
(ROOT / "firmware/agent_dial/hud_fonts.h").write_text("\n".join(out) + "\n", "utf-8", newline="\n")

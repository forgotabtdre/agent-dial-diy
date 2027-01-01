"""The .app icon: the menu bar ring on a dark tile, at every size iconutil wants.

Remakes bridge/AgentDial.icns, which package-mac.sh needs; run from the repo root."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bridge"))
from PIL import Image, ImageDraw
from tray import COLOURS

OUT = Path("/tmp/AgentDial.iconset")
OUT.mkdir(exist_ok=True)
for old in OUT.glob("*.png"):
    old.unlink()


def draw(status, size):
    """The ring, on a rounded tile the way macOS icons sit."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    u = size / 64
    pad = 5 * u
    d.rounded_rectangle([pad, pad, size - pad, size - pad], radius=13 * u, fill="#15191E")
    c = size / 2
    r = 19 * u
    d.ellipse([c - r, c - r, c + r, c + r], fill=COLOURS[status])
    inner = 11 * u
    d.ellipse([c - inner, c - inner, c + inner, c + inner], fill="#15191E")
    knob = 4.5 * u
    d.ellipse([c - knob, c - r + knob, c + knob, c - r + 3 * knob], fill="white")
    return img


# iconutil names each slot icon_<points>@<scale>, and wants the icon_ prefix.
for px, name in ((16, "icon_16x16"), (32, "icon_16x16@2x"), (32, "icon_32x32"),
                 (64, "icon_32x32@2x"), (128, "icon_128x128"), (256, "icon_128x128@2x"),
                 (256, "icon_256x256"), (512, "icon_256x256@2x"), (512, "icon_512x512"),
                 (1024, "icon_512x512@2x")):
    draw("i", px).save(OUT / f"{name}.png")
print("wrote", len(list(OUT.glob("*.png"))), "pngs to", OUT)
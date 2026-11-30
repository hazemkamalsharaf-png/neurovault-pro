"""Generate assets/icon.png and assets/icon.ico (rounded tile with an N)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
ASSETS.mkdir(exist_ok=True)

SIZE = 512
BG = "#0a0e17"
ACCENT = "#06d6a0"
TILE = "#0d2f26"

image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((16, 16, SIZE - 16, SIZE - 16), radius=112, fill=BG)
draw.rounded_rectangle((48, 48, SIZE - 48, SIZE - 48), radius=88, fill=TILE)

font = None
for candidate in (
    "C:/Windows/Fonts/seguisb.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
):
    if Path(candidate).exists():
        font = ImageFont.truetype(candidate, 300)
        break
if font is None:  # pragma: no cover — non-Windows fallback
    font = ImageFont.load_default()

text = "N"
left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
draw.text(
    ((SIZE - (right - left)) / 2 - left, (SIZE - (bottom - top)) / 2 - top),
    text,
    font=font,
    fill=ACCENT,
)

png_path = ASSETS / "icon.png"
image.save(png_path)
image.save(
    ASSETS / "icon.ico",
    sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
)
print(f"saved {png_path} and {ASSETS / 'icon.ico'}")

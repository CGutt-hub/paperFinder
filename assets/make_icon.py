#!/usr/bin/env python3
"""Icon erzeugen: dunkler Grund #0f0f0f, Paper-Stapel, goldener Psi-Ring.
Braucht Pillow (nur Build-Zeit): pip install pillow
Erzeugt icon.png (512) und icon.ico (multi-size) neben dieser Datei.
"""
import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
S = 512
img = Image.new("RGBA", (S, S), (15, 15, 15, 255))
d = ImageDraw.Draw(img, "RGBA")
d.rounded_rectangle([8, 8, S - 8, S - 8], radius=72,
                    outline=(51, 51, 51, 255), width=6)
# hinteres Blatt
d.rounded_rectangle([128, 108, 340, 380], radius=10,
                    fill=(26, 26, 26, 255), outline=(85, 85, 85, 255), width=5)
# vorderes Blatt
d.rounded_rectangle([150, 120, 362, 392], radius=10,
                    fill=(34, 34, 34, 255), outline=(201, 162, 39, 255), width=6)
for y, x2 in [(176, 330), (216, 330), (256, 290)]:
    d.line([182, y, x2, y], fill=(138, 138, 138, 255), width=9)
# Psi-Ring
cx, cy, r = 330, 330, 74
d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(15, 15, 15, 255),
          outline=(201, 162, 39, 255), width=14)
try:
    font = ImageFont.truetype("DejaVuSerif.ttf", 92)
except OSError:
    font = ImageFont.load_default()
d.text((cx, cy), "Ψ", font=font, fill=(201, 162, 39, 255), anchor="mm")

img.save(os.path.join(HERE, "icon.png"))
img.save(os.path.join(HERE, "icon.ico"),
         sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
                (128, 128), (256, 256)])
print("icon.png + icon.ico erzeugt")

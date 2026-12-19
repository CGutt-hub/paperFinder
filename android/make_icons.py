"""Generate launcher mipmaps from ../assets/icon.png (needs Pillow).

The PNGs are build artifacts, not committed as binaries; run this
once before building the APK from a fresh checkout.
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).parent
SRC = ROOT.parent / "assets" / "icon.png"
SIZES = {"mipmap-mdpi": 48, "mipmap-hdpi": 72, "mipmap-xhdpi": 96,
         "mipmap-xxhdpi": 144, "mipmap-xxxhdpi": 192}

if __name__ == "__main__":
    im = Image.open(SRC).convert("RGBA")
    for name, size in SIZES.items():
        out = ROOT / "app" / "src" / "main" / "res" / name
        out.mkdir(parents=True, exist_ok=True)
        im.resize((size, size)).save(out / "ic_launcher.png")
    print("launcher icons written")

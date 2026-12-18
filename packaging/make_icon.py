"""Generuje ikonę aplikacji (PNG + ICO) – uruchom raz: python packaging/make_icon.py"""
import os

from PIL import Image, ImageDraw, ImageFont

here = os.path.dirname(os.path.abspath(__file__))
assets = os.path.join(os.path.dirname(here), "adarie", "assets")
os.makedirs(assets, exist_ok=True)
S = 512
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((16, 16, S - 16, S - 16), radius=110, fill=(37, 99, 235))
# kartka z zagiętym rogiem
d.polygon([(150, 100), (310, 100), (380, 170), (380, 420), (150, 420)], fill="white")
d.polygon([(310, 100), (310, 170), (380, 170)], fill=(191, 219, 254))
try:
    font = ImageFont.truetype("DejaVuSans-Bold.ttf", 170)
except OSError:
    font = ImageFont.load_default()
d.text((265, 300), "a", fill=(37, 99, 235), font=font, anchor="mm")
img.save(os.path.join(assets, "adarie.png"))
img.save(os.path.join(assets, "adarie.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("ok")

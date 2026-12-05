"""Regenerate the three original inline email illustrations (requires Pillow)."""
from pathlib import Path
import math
import random

from PIL import Image, ImageDraw


def render(desk, palette):
    rng = random.Random(1776)
    w, h = 1000, 376
    bg, ink, accent = palette
    image = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(image)
    for _ in range(6000):
        x, y = rng.randrange(w), rng.randrange(h)
        d.point((x, y), fill=tuple(max(0, c - rng.randrange(7, 31)) for c in bg))
    d.rectangle((23, 21, 976, 353), outline=ink, width=2)
    for y in range(39, 350, 21):
        d.line((40, y, 960, y), fill=tuple((a + b * 6) // 7 for a, b in zip(ink, bg)))
    if desk == "models":
        for r in (105, 137, 163):
            d.ellipse((500-r, 187-r, 500+r, 187+r), outline=accent, width=2)
        d.rounded_rectangle((407, 104, 593, 269), radius=16, outline=ink, fill=bg, width=5)
        d.rounded_rectangle((431, 128, 569, 245), radius=8, outline=accent, width=4)
        for i in range(7):
            y = 119+i*22
            for sign in (-1, 1):
                a = 500+sign*94
                b = 500+sign*(158+i*17)
                c = 500+sign*(218+i*28)
                d.line((a,y,b,y,c,y+sign*18), fill=ink, width=3)
                d.ellipse((c-5,y+sign*18-5,c+5,y+sign*18+5), fill=accent)
        for i in range(3):
            for j in range(4):
                x,y = 457+j*29, 152+i*34
                d.rectangle((x,y,x+13,y+13), fill=accent if (i+j) % 2 else ink)
    elif desk == "market":
        for i in range(21):
            x = 65+i*42
            height = 21 + int(i*3.6) + rng.randint(0, 92)
            d.rectangle((x, 313-height, x+24, 313), fill=ink if i%4 else accent)
        points = [(75+i*77, 240-i*12+int(29*math.sin(i))) for i in range(12)]
        d.line(points, fill=accent, width=6)
        for x,y in points:
            d.ellipse((x-7,y-7,x+7,y+7), fill=bg, outline=accent, width=3)
    else:
        for r in (18, 36, 63):
            d.ellipse((500-r,188-r,500+r,188+r), outline=accent, width=3)
        for i in range(14):
            a=i*math.tau/14
            x,y=500+int(360*math.cos(a)),188+int(136*math.sin(a))
            mx,my=500+int(125*math.cos(a)),188+int(90*math.sin(a))
            d.line((500,188,mx,my,x,y), fill=ink, width=3)
            d.rounded_rectangle((x-17,y-12,x+17,y+12), radius=4, fill=bg, outline=accent, width=3)
        d.ellipse((486,174,514,202),fill=accent)
    path = Path(__file__).resolve().parents[1] / "assets" / f"cover-{desk}.png"
    image.quantize(colors=48).save(path, optimize=True)


if __name__ == "__main__":
    render("models", ((234,222,197),(48,47,41),(147,59,43)))
    render("market", ((231,221,203),(54,71,62),(155,71,49)))
    render("engineering", ((226,222,208),(47,65,77),(152,86,51)))

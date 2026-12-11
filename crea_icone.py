"""Crea le icone dell'app (una volta sola)."""
from PIL import Image, ImageDraw, ImageFont
from pathlib import Path
out = Path(__file__).parent / "web"
for lato in (180, 192, 512):
    im = Image.new("RGB", (lato, lato), "#5a0f1c")
    d = ImageDraw.Draw(im)
    m = lato // 10
    d.rounded_rectangle([m, m, lato - m, lato - m], radius=lato // 12, outline="#e8b64c", width=max(3, lato // 40))
    for i in range(7):  # lampadine dell'insegna
        x = m + (lato - 2 * m) * (i + 0.5) / 7
        for y in (m * 1.9, lato - m * 1.9):
            r = lato / 70
            d.ellipse([x - r, y - r, x + r, y + r], fill="#ffd98a")
    try:
        f = ImageFont.truetype("C:/Windows/Fonts/impact.ttf", int(lato * 0.30))
    except OSError:
        f = ImageFont.load_default()
    for testo, y in (("CINE", 0.40), ("MA", 0.66)):
        d.text((lato / 2, lato * y), testo, font=f, fill="#fff3d6", anchor="mm")
    im.save(out / f"icona-{lato}.png")

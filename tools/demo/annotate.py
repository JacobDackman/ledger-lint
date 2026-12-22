"""Crop a real Sentry screenshot and draw numbered highlight boxes on it (no pixels of the UI are altered
except the drawn overlays). Usage: annotate(src, dst, crop=(x0,y0,x1,y1), boxes=[(x0,y0,x1,y1,label), ...])"""
from PIL import Image, ImageDraw, ImageFont

ACCENT = (255, 196, 0)       # amber highlight, readable on Sentry's dark UI
BADGE_BG = (255, 196, 0)
BADGE_FG = (20, 20, 20)


def _font(size):
    for f in ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]:
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default()


def annotate(src, dst, crop=None, boxes=(), scale=1.0, note=None):
    im = Image.open(src).convert("RGB")
    if crop:
        im = im.crop(crop)
        ox, oy = crop[0], crop[1]
    else:
        ox = oy = 0
    if scale != 1.0:
        im = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
    d = ImageDraw.Draw(im)
    f = _font(int(17 * max(scale, 0.8)))
    for b in boxes:
        x0, y0, x1, y1, label = b[:5]
        pos = b[5] if len(b) > 5 else "above"
        x0, y0, x1, y1 = [(v - o) * scale for v, o in zip((x0, y0, x1, y1), (ox, oy, ox, oy))]
        d.rounded_rectangle((x0, y0, x1, y1), radius=6, outline=ACCENT, width=3)
        if label:
            tw = d.textlength(label, font=f)
            if pos == "inside-right":
                bx0, by0 = x1 - tw - 22, (y0 + y1) / 2 - 12
            else:
                bx0, by0 = min(max(x0, 2), im.width - tw - 16), max(y0 - 26, 2)
            d.rounded_rectangle((bx0, by0, bx0 + tw + 14, by0 + 24), radius=5, fill=BADGE_BG)
            d.text((bx0 + 7, by0 + 2), label, fill=BADGE_FG, font=f)
    if note:
        pad = 10
        tw = d.textlength(note, font=f)
        d.rounded_rectangle((im.width - tw - 2 * pad - 8, im.height - 34, im.width - 8, im.height - 8), radius=6, fill=(20, 20, 20))
        d.text((im.width - tw - pad - 8, im.height - 31), note, fill=(255, 255, 255), font=f)
    im.save(dst, quality=92)
    return im.size

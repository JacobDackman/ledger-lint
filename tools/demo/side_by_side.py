"""Put a real LibreOffice screenshot of a Ledger Lint workbook next to the real Sentry screenshot of the span one of
its cells links to, with numbered amber boxes on the matching IDs and an arrow between them. Only overlays are added.

    python side_by_side.py spec.json out.jpg
spec: {"left": {"path", "crop": [x0,y0,x1,y1], "boxes": [[x0,y0,x1,y1,"1"(,"above|below|left|right")], ...]},
       "right": {...same...}, "arrow": [[lx, ly], [rx, ry]] (in source coords of each image),
       "title": "...", "caption": "...", "height": 600}
"""
import json, sys
from PIL import Image, ImageDraw, ImageFont

ACCENT, BG, FG = (255, 196, 0), (21, 18, 31), (236, 233, 245)
SANS_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def panel(p, h):
    im = Image.open(p["path"]).convert("RGB").crop(p["crop"])
    s = h / im.height
    im = im.resize((int(im.width * s), h), Image.LANCZOS)
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(SANS_B, 17)
    x0c, y0c = p["crop"][0], p["crop"][1]
    for b in p.get("boxes", []):
        x0, y0, x1, y1 = [(v - o) * s for v, o in zip(b[:4], (x0c, y0c, x0c, y0c))]
        d.rounded_rectangle((x0 - 3, y0 - 3, x1 + 3, y1 + 3), radius=6, outline=ACCENT, width=3)
        if b[4]:
            tw = d.textlength(b[4], font=f)
            where = b[5] if len(b) > 5 else ("above" if y0 > 34 else "below")
            if where == "right":
                bx, by = x1 + 12, (y0 + y1) / 2 - 12
            elif where == "left":
                bx, by = x0 - tw - 30, (y0 + y1) / 2 - 12
            else:
                bx, by = max(min(x0, im.width - tw - 16), 2), (y0 - 30 if where == "above" else y1 + 6)
            d.rounded_rectangle((bx, by, bx + tw + 14, by + 24), radius=5, fill=ACCENT)
            d.text((bx + 7, by + 2), b[4], fill=(20, 20, 20), font=f)
    return im, s


def main(spec_path, out):
    sp = json.load(open(spec_path))
    h = sp.get("height", 600)
    L, sl = panel(sp["left"], h)
    R, sr = panel(sp["right"], h)
    pad, gap, top, bottom = 28, 90, 84, 74
    W = pad + L.width + gap + R.width + pad
    H = top + h + bottom
    im = Image.new("RGB", (W, H), BG)
    im.paste(L, (pad, top)); im.paste(R, (pad + L.width + gap, top))
    d = ImageDraw.Draw(im)
    ft, fc, fl = ImageFont.truetype(SANS_B, 24), ImageFont.truetype(SANS, 19), ImageFont.truetype(SANS_B, 15)
    d.text((pad, 22), sp["title"], font=ft, fill=(255, 255, 255))
    d.text((pad, top - 22), sp.get("left_label", ""), font=fl, fill=(157, 151, 179))
    d.text((pad + L.width + gap, top - 22), sp.get("right_label", ""), font=fl, fill=(157, 151, 179))
    words, lines, cur = sp["caption"].split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=fc) > W - 2 * pad and cur:
            lines.append(cur); cur = w
        else:
            cur = t
    lines.append(cur)
    if len(lines) > 1:
        im2 = Image.new("RGB", (W, H + 28 * (len(lines) - 1)), BG); im2.paste(im, (0, 0)); im = im2
        d = ImageDraw.Draw(im)
    for i, ln in enumerate(lines):
        d.text((pad, top + h + 22 + 28 * i), ln, font=fc, fill=FG)
    if sp.get("arrow"):
        (lx, ly), (rx, ry) = sp["arrow"]
        ax = pad + (lx - sp["left"]["crop"][0]) * sl
        ay = top + (ly - sp["left"]["crop"][1]) * sl
        bx = pad + L.width + gap + (rx - sp["right"]["crop"][0]) * sr
        by = top + (ry - sp["right"]["crop"][1]) * sr
        d.line((ax, ay, bx - 10, by), fill=ACCENT, width=4)
        import math
        ang = math.atan2(by - ay, bx - 10 - ax)
        for da in (2.6, -2.6):
            d.line((bx - 10, by, bx - 10 + 16 * math.cos(ang + da), by + 16 * math.sin(ang + da)), fill=ACCENT, width=4)
    im.save(out, quality=92)
    print(out, im.size)


if __name__ == "__main__":
    main(*sys.argv[1:3])

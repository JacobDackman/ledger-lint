"""Draw the DEV post's cover (docs/shots/00-cover.png): the one story the post tells.

Held-out file h203i2: v0.4 run a256bb99's review flagged $23,974.00 but the workbook was already saved and the API
ended the run before any fix; v0.5 run a102dd84 (same file, same memo, same $23,974.00) held the draft until a fix passed.

    python tools/demo/cover.py docs/shots/00-cover.png
"""
import sys
from PIL import Image, ImageDraw, ImageFont

W, H = 2000, 840
BG, RULE, MARGIN = (21, 18, 31), (33, 28, 49), (91, 42, 58)
FG, DIM, LAV, RED, RED_BG, GREEN = (255, 255, 255), (201, 196, 222), (178, 160, 255), (255, 107, 107), (66, 26, 38), (95, 214, 120)
INTER = "/usr/share/fonts/opentype/inter/"
MONO = "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Regular.ttf"
MONO_B = "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Bold.ttf"


def f(path, size):
    return ImageFont.truetype(path, size)


def main(out):
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    for y in range(25, H, 60):
        d.line([(0, y), (W, y)], fill=RULE, width=2)
    d.line([(130, 0), (130, H)], fill=MARGIN, width=3)

    tag1, tag2 = "Ledger Lint", " · Sentry Agent Tracing"
    ft = f(INTER + "Inter-Medium.otf", 32)
    w2 = d.textlength(tag2, font=ft)
    w1 = d.textlength(tag1, font=f(INTER + "Inter-Bold.otf", 32))
    d.text((W - 80 - w2 - w1, 40), tag1, font=f(INTER + "Inter-Bold.otf", 32), fill=LAV)
    d.text((W - 80 - w2, 40), tag2, font=ft, fill=DIM)

    big = f(INTER + "InterDisplay-Bold.otf", 104)
    amt = "$23,974"
    x, y = 200, 135
    d.text((x, y), "A bank memo hid", font=big, fill=FG)
    x += d.textlength("A bank memo hid ", font=big) + 30
    aw = d.textlength(amt, font=big)
    d.rounded_rectangle([x - 18, y + 4, x + aw + 18, y + 126], radius=16, fill=RED_BG, outline=RED, width=5)
    d.text((x, y), amt, font=big, fill=RED)
    d.text((200, 285), "Sign-off held the file.", font=big, fill=FG)

    for i, ln in enumerate(["A review that only warned left the wrong workbook saved.",
                            "Now nothing is published until a fix passes."]):
        d.text((200, 440 + i * 56), ln, font=f(INTER + "Inter-Regular.otf", 42), fill=DIM)

    fm = f(MONO, 40)
    LIGHT = (232, 228, 245)
    rows = [
        [("v0.4  review flags ", LIGHT), ("$23,974", RED), ("  wrong file already saved ", LIGHT), ("✗", RED)],
        [("v0.5  review flags ", LIGHT), ("$23,974", RED), ("  draft held, fixed, published ", LIGHT), ("✓", GREEN)],
    ]
    for i, row in enumerate(rows):
        x = 200
        for text, col in row:
            d.text((x, 640 + i * 58), text, font=fm, fill=col)
            x += d.textlength(text, font=fm)
    im.save(out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "docs/shots/00-cover.png")

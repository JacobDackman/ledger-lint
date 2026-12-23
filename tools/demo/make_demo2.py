"""Assemble the demo video from real material only: the terminal recording of a live run (render_cast.py), screen
recordings of LibreOffice opening the run's workbook (lo_record.py), and real screenshots of the run in Sentry
(taken in the browser while clicking through the trace). Additions: a caption bar, numbered amber boxes on
screenshots, title and end cards. Output: MP4 (1200x780) and a smaller GIF.

    python make_demo2.py spec.json out.mp4 out.gif

docs/shots/demo.mp4 is specs/demo_a102dd84.json. Its parts: term_a102dd84.mp4 =
    render_cast.py runs/ablation5-v0.5-h203i2-gemma-norule-r2/terminal.cast term_a102dd84.mp4 specs/captions_a102dd84.json
                   --speed 4 --max-gap 0.9 --dwell 4.8 --hold 5 --show-cmd
lo_a102dd84.mp4 = lo_record.py <that run>/input_clean.xlsx lo_a102dd84.mp4 specs/lo_actions_a102dd84.json stills/
sbs_a102dd84.jpg = side_by_side.py specs/side_by_side_a102dd84.json sbs_a102dd84.jpg (the side-by-side layout; docs/shots/14-*
                   was later restacked for the post)
The recording's caption and box times follow the sheet and cell changes of the recording they were set against
(LibreOffice's load time varies a little between recordings): re-check them by frame-differencing a new recording.
and browser screenshots of the run's trace under raw/ (not in the repo: uncropped, they show account details).
spec.json: a list of segments, each one of
  {"kind": "card", "title": "...", "lines": ["..."], "seconds": 3}
  {"kind": "video", "path": "segment.mp4"}                     # already 1200x780 with its own captions
  {"kind": "recording", "path": "lo.mp4", "captions": [[0, "text"], [3.5, "text"]], "trim": [0.5, 14],
   "crop": [x0, y0, x1, y1], "boxes": [[x0, y0, x1, y1, "label", t_from, t_to]]}   # boxes in uncropped coords
  {"kind": "still", "path": "shot.jpg", "crop": [x0, y0, x1, y1], "caption": "...", "seconds": 3.5,
   "boxes": [[x0, y0, x1, y1, "1"]], "zoom": 1.04}
"""
import json, os, subprocess, sys, tempfile
from PIL import Image, ImageDraw, ImageFont

W, H, BAR, FPS = 1200, 780, 64, 12
BG = (21, 18, 31)
ACCENT = (255, 196, 0)
SANS_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
F_CAP, F_SMALL = ImageFont.truetype(SANS_B, 20), ImageFont.truetype(SANS, 15)


def encoder(out):
    return subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                             "-r", str(FPS), "-i", "-", "-vf", "format=yuv420p", "-c:v", "libx264", "-crf", "18",
                             "-movflags", "+faststart", out], stdin=subprocess.PIPE)


def wrap(d, text, fnt, width):
    words, lines, cur = text.split(), [], ""
    for w_ in words:
        nxt = (cur + " " + w_).strip()
        if d.textlength(nxt, font=fnt) > width and cur:
            lines.append(cur); cur = w_
        else:
            cur = nxt
    return lines + ([cur] if cur else [])


def caption_bar(im, caption, tag=""):
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, W, BAR), fill=BG)
    lines = wrap(d, caption, F_CAP, W - 60 - (d.textlength(tag, font=F_SMALL) if tag else 0))
    y = 10 if len(lines) > 1 else 19
    for ln in lines[:2]:
        d.text((22, y), ln, font=F_CAP, fill=(255, 255, 255)); y += 25
    if tag:
        d.text((W - 22 - d.textlength(tag, font=F_SMALL), 24), tag, font=F_SMALL, fill=(157, 151, 179))
    return im


def fit(im, box_w=W, box_h=H - BAR, bg=BG):
    s = min(box_w / im.width, box_h / im.height)
    im2 = im.resize((max(int(im.width * s), 1), max(int(im.height * s), 1)), Image.LANCZOS)
    canvas = Image.new("RGB", (W, H), bg)
    canvas.paste(im2, ((W - im2.width) // 2, BAR + (box_h - im2.height) // 2))
    return canvas


def boxes_on(im, boxes, ox=0, oy=0):
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(SANS_B, 17)
    for b in boxes:
        x0, y0, x1, y1, label = b[0] - ox, b[1] - oy, b[2] - ox, b[3] - oy, b[4]
        d.rounded_rectangle((x0, y0, x1, y1), radius=6, outline=ACCENT, width=3)
        if label:
            tw = d.textlength(label, font=f)
            bx, by = min(max(x0, 2), im.width - tw - 16), max(y0 - 26, 2)
            d.rounded_rectangle((bx, by, bx + tw + 14, by + 24), radius=5, fill=ACCENT)
            d.text((bx + 7, by + 2), label, fill=(20, 20, 20), font=f)
    return im


def seg_card(seg, out):
    ff = encoder(out)
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    ft = ImageFont.truetype(SANS_B, 40)
    y = 250
    for ln in wrap(d, seg["title"], ft, W - 160):
        d.text(((W - d.textlength(ln, font=ft)) / 2, y), ln, font=ft, fill=(255, 255, 255)); y += 52
    y += 18
    fl = ImageFont.truetype(SANS, 22)
    for ln in seg.get("lines", []):
        color = (255, 210, 120) if ln.startswith("!") else (200, 196, 214)
        ln = ln.lstrip("!")
        d.text(((W - d.textlength(ln, font=fl)) / 2, y), ln, font=fl, fill=color); y += 34
    raw = im.tobytes()
    for _ in range(int(seg.get("seconds", 3) * FPS)):
        ff.stdin.write(raw)
    ff.stdin.close(); ff.wait()


def seg_still(seg, out):
    src = Image.open(seg["path"]).convert("RGB")
    ox, oy = 0, 0
    if seg.get("crop"):
        ox, oy = seg["crop"][0], seg["crop"][1]
        src = src.crop(seg["crop"])
    src = boxes_on(src, seg.get("boxes", []), ox, oy)
    n = int(seg.get("seconds", 3.5) * FPS)
    zoom = seg.get("zoom", 1.0)
    ff = encoder(out)
    for i in range(n):
        z = 1 + (zoom - 1) * (i / max(n - 1, 1))
        if z > 1.0001:  # slow push-in toward the centre of the first box (or the middle)
            cx, cy = ((seg["boxes"][0][0] + seg["boxes"][0][2]) / 2 - ox, (seg["boxes"][0][1] + seg["boxes"][0][3]) / 2 - oy) \
                if seg.get("boxes") else (src.width / 2, src.height / 2)
            w2, h2 = src.width / z, src.height / z
            x0 = min(max(cx - w2 / 2, 0), src.width - w2); y0 = min(max(cy - h2 / 2, 0), src.height - h2)
            frame_src = src.crop((int(x0), int(y0), int(x0 + w2), int(y0 + h2)))
        else:
            frame_src = src
        im = caption_bar(fit(frame_src), seg["caption"], seg.get("tag", ""))
        ff.stdin.write(im.tobytes())
    ff.stdin.close(); ff.wait()


def seg_recording(seg, out):
    """Decode a screen recording frame by frame, fit it under a caption bar that changes at the given times."""
    t0, t1 = seg.get("trim", [0, None])
    args = ["ffmpeg", "-loglevel", "error", "-ss", str(t0)] + (["-to", str(t1)] if t1 else []) + \
           ["-i", seg["path"], "-vf", f"fps={FPS}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                            "-of", "csv=p=0", seg["path"]], capture_output=True, text=True, check=True)
    sw, sh = map(int, probe.stdout.strip().split(","))
    dec = subprocess.Popen(args, stdout=subprocess.PIPE)
    ff = encoder(out)
    caps = seg["captions"]
    i = 0
    while True:
        buf = dec.stdout.read(sw * sh * 3)
        if len(buf) < sw * sh * 3:
            break
        t = i / FPS
        cap = caps[0][1]
        for ts, text in caps:
            if t >= ts:
                cap = text
        im = Image.frombytes("RGB", (sw, sh), buf)
        if seg.get("boxes"):
            for b in seg["boxes"]:  # boxes: [x0, y0, x1, y1, label, t_from, t_to]
                if b[5] <= t <= b[6]:
                    boxes_on(im, [b[:5]])
        if seg.get("crop"):
            im = im.crop(seg["crop"])
        frame = caption_bar(fit(im, bg=(240, 240, 240) if seg.get("light") else BG), cap, seg.get("tag", ""))
        ff.stdin.write(frame.tobytes())
        i += 1
    dec.wait(); ff.stdin.close(); ff.wait()


def main(spec_path, mp4, gif):
    spec = json.load(open(spec_path))
    tmp = tempfile.mkdtemp()
    parts = []
    for k, seg in enumerate(spec):
        out = os.path.join(tmp, f"seg{k:02d}.mp4")
        if seg["kind"] == "card":
            seg_card(seg, out)
        elif seg["kind"] == "still":
            seg_still(seg, out)
        elif seg["kind"] == "recording":
            seg_recording(seg, out)
        elif seg["kind"] == "video":
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", seg["path"], "-vf", f"fps={FPS},scale={W}:{H},format=yuv420p",
                            "-c:v", "libx264", "-crf", "18", out], check=True)
        parts.append(out)
    lst = os.path.join(tmp, "list.txt")
    open(lst, "w").write("".join(f"file '{p}'\n" for p in parts))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c:v", "libx264",
                    "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", mp4], check=True)
    pal = os.path.join(tmp, "pal.png")
    vf = "fps=6,scale=900:-1:flags=lanczos"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp4, "-vf", vf + ",palettegen=max_colors=96:stats_mode=diff", pal], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp4, "-i", pal, "-lavfi",
                    vf + "[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle", gif], check=True)
    dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", mp4],
                         capture_output=True, text=True).stdout.strip()
    print(mp4, os.path.getsize(mp4) // 1024, "KB,", dur, "s;", gif, os.path.getsize(gif) // 1024, "KB")


if __name__ == "__main__":
    main(*sys.argv[1:4])

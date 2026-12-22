"""Render an asciicast v2 recording (eval/record_cast.py) to an MP4 segment for the demo video.

Every character on screen comes from the recording, replayed through a terminal emulator (pyte). The only
additions are a caption bar on top and a corner clock that shows the REAL elapsed time of the run, because the
video is a time-lapse: output is played SPEED times faster and any quiet stretch (the agent waiting on the model
API) is cut to at most MAX_GAP seconds of video.

    python render_cast.py run.cast out.mp4 captions.json [--speed 3] [--max-gap 0.9] [--fps 12] [--hold 3]
                          [--dwell 4.5] [--show-cmd]
captions.json: [[0, "text shown from t=0 s of the run"], [41.5, "text shown from t=41.5 s"], ...]
"""
import argparse, json, subprocess
import pyte
from PIL import Image, ImageDraw, ImageFont

W, H, BAR = 1200, 780, 64
BG, TERM_BG = (21, 18, 31), (13, 11, 20)
FG, DIM = (226, 223, 236), (120, 114, 140)
ANSI = {"black": (60, 56, 72), "red": (255, 107, 107), "green": (125, 220, 140), "brown": (240, 190, 90),
        "yellow": (240, 190, 90), "blue": (120, 160, 255), "magenta": (214, 150, 255), "cyan": (110, 210, 220),
        "white": FG, "default": FG}
MONO = "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Regular.ttf"
MONO_B = "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Bold.ttf"
SANS_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def line_tint(text):
    """Colour whole lines by what they say (presentation only; the text is untouched)."""
    t = text.strip()
    if t.startswith("RESULT: done") or "verify ok=True" in t:
        return ANSI["green"], True
    if t.startswith("RESULT: NOT DONE") or "verify ok=False" in t or t.startswith("Traceback"):
        return ANSI["red"], True
    if "gate:" in t or "tie-out failed" in t:
        return ANSI["yellow"], True
    if "retrying in" in t:
        return DIM, False
    return None, False


def wrap_caption(d, text, fnt, width):
    words, lines, cur = text.split(), [], ""
    for w_ in words:
        nxt = (cur + " " + w_).strip()
        if d.textlength(nxt, font=fnt) > width and cur:
            lines.append(cur)
            cur = w_
        else:
            cur = nxt
    return lines + [cur] if cur else lines


def draw(screen, caption, real_t, speed_note, fonts):
    f, fb, fcap, fsmall = fonts
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    # caption bar (one or two lines)
    lines = wrap_caption(d, caption, fcap, W - 230)
    y = 10 if len(lines) > 1 else 19
    for ln in lines[:2]:
        d.text((22, y), ln, font=fcap, fill=(255, 255, 255))
        y += 25
    clock = f"run time {int(real_t // 60):02d}:{int(real_t % 60):02d}"
    d.text((W - 22 - d.textlength(clock, font=fsmall), 14), clock, font=fsmall, fill=(255, 210, 120))
    d.text((W - 22 - d.textlength(speed_note, font=fsmall), 36), speed_note, font=fsmall, fill=(157, 151, 179))
    # terminal window
    x0, y0, x1, y1 = 14, BAR + 8, W - 14, H - 12
    d.rounded_rectangle((x0, y0, x1, y1), radius=10, fill=TERM_BG, outline=(52, 46, 70))
    for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        d.ellipse((x0 + 14 + i * 20, y0 + 10, x0 + 26 + i * 20, y0 + 22), fill=c)
    cw = f.getlength("M")
    lh = 19
    tx, ty = x0 + 16, y0 + 34
    for row in range(screen.lines):
        line = screen.buffer[row]
        text = "".join(line[col].data for col in range(screen.columns))
        tint, bold = line_tint(text)
        if not text.strip():
            continue
        for col in range(screen.columns):
            ch = line[col]
            if ch.data == " ":
                continue
            color = tint or ANSI.get(ch.fg, FG)
            d.text((tx + col * cw, ty + row * lh), ch.data, font=fb if (bold or ch.bold) else f, fill=color)
    return im


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cast"); ap.add_argument("out"); ap.add_argument("captions")
    ap.add_argument("--speed", type=float, default=3.0)
    ap.add_argument("--max-gap", type=float, default=0.9)
    ap.add_argument("--fps", type=int, default=12)
    ap.add_argument("--hold", type=float, default=3.0)
    ap.add_argument("--start", type=float, default=0.0, help="skip output before this run time (s)")
    ap.add_argument("--dwell", type=float, default=0.0, help="keep each caption on screen at least this long (s of video)")
    ap.add_argument("--show-cmd", action="store_true", help="print the command from the cast header first, as a $ line")
    a = ap.parse_args()
    head, *rows = open(a.cast).read().splitlines()
    hdr = json.loads(head)
    events = [json.loads(r) for r in rows if r.strip()]
    events = [(t, data) for t, kind, data in events if kind == "o"]
    if a.show_cmd and hdr.get("title"):
        events.insert(0, (0.0, "$ " + hdr["title"] + "\r\n"))
    caps = json.load(open(a.captions))
    screen = pyte.Screen(hdr["width"], hdr["height"])
    stream = pyte.Stream(screen)
    fonts = (ImageFont.truetype(MONO, 15), ImageFont.truetype(MONO_B, 15), ImageFont.truetype(SANS_B, 20),
             ImageFont.truetype(SANS, 15))
    note = "time-lapse: waits shortened"
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                           "-r", str(a.fps), "-i", "-", "-vf", "format=yuv420p", "-c:v", "libx264", "-crf", "18",
                           "-movflags", "+faststart", a.out], stdin=subprocess.PIPE)

    def caption_at(t):
        cur = caps[0][1]
        for ts, text in caps:
            if t >= ts:
                cur = text
        return cur

    vt_prev, rt_prev, frames = 0.0, 0.0, 0
    # map run time -> video time: gaps compressed, then each video frame shows the screen state at that moment
    timeline = []  # (video_time, run_time, data)
    starts = sorted(ts for ts, _ in caps)
    vcap = 0.0  # video time at which the caption now on screen appeared
    for t, data in events:
        gap = max(t - rt_prev, 0)
        step = min(gap / a.speed, a.max_gap)
        if any(rt_prev < ts <= t for ts in starts) and t > 0:  # a new caption starts with this event
            step = max(step, a.dwell - (vt_prev - vcap))
            vcap = vt_prev + step
        vt_prev += step
        rt_prev = t
        timeline.append((vt_prev, t, data))
    end_v = (timeline[-1][0] + max(a.hold, a.dwell - (timeline[-1][0] - vcap))) if timeline else a.hold
    i, n, last_rt = 0, len(timeline), 0.0
    # fast-forward output before --start without drawing
    while i < n and timeline[i][1] < a.start:
        stream.feed(timeline[i][2]); last_rt = timeline[i][1]; i += 1
    v0 = timeline[i][0] if i < n else 0.0
    vt = v0
    while vt <= end_v:
        while i < n and timeline[i][0] <= vt:
            stream.feed(timeline[i][2]); last_rt = timeline[i][1]; i += 1
        # the clock interpolates real time between events so it keeps ticking during compressed waits
        if i < n:
            pv, pr = (timeline[i - 1][0], timeline[i - 1][1]) if i else (v0, 0.0)
            nv, nr = timeline[i][0], timeline[i][1]
            real = pr + (nr - pr) * ((vt - pv) / (nv - pv) if nv > pv else 1)
        else:
            real = last_rt
        im = draw(screen, caption_at(real), real, note, fonts)
        ff.stdin.write(im.tobytes())
        frames += 1
        vt += 1 / a.fps
    ff.stdin.close(); ff.wait()
    print(a.out, frames, "frames", round(frames / a.fps, 1), "s")


if __name__ == "__main__":
    main()

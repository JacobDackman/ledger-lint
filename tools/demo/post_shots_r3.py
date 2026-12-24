"""Round-3 figures for the DEV post (docs/shots/40-45), from clean captures taken 2026-12-23.

The raw5/ captures were taken with Sentry's sidebar collapsed and no span panel open, so span names are not cut
off; each gen_ai.chat row was collapsed in Sentry's own UI (its http.client child hidden) so a figure shows only
agent, tool and control spans. Crops are shown at 1:1 or close to it (no blurry upscaling). Only overlays and
layout are added; no pixel of the UI is changed. Where the timeline is cut, the figure says so.

    python tools/demo/post_shots_r3.py <shots dir with raw5/, raw3/, stills/> docs/shots [40,41,...]
"""
import os, sys
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(__file__))
from post_shots import ACCENT, BG, FG, DIM, font, crop, hstack, figure, vjoin  # noqa: E402

MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"


def clean_gap(parts, gap=14):
    """Join crops side by side with a plain gap (used where a waterfall's middle columns are left out)."""
    return hstack(parts, gap=gap, sep_text="")


RED, GREEN = (255, 92, 92), (95, 214, 120)


def tag(im, x, y_mid, text, color):
    """A status pill drawn on a crop (overlay only): x in crop pixels, y_mid the row's centre in crop pixels."""
    d = ImageDraw.Draw(im)
    f = font(True, 15)
    tw = d.textlength(text, font=f)
    d.rounded_rectangle((x, y_mid - 12, x + tw + 14, y_mid + 12), radius=6, fill=color)
    d.text((x + 7, y_mid - 9), text, font=f, fill=(20, 20, 20))
    return im


def text_block(lines, width, size=15, hilite=()):
    from PIL import ImageFont
    f = ImageFont.truetype(MONO, size)
    lh = size + 7
    im = Image.new("RGB", (width, lh * len(lines) + 16), (250, 250, 250))
    d = ImageDraw.Draw(im)
    for i, ln in enumerate(lines):
        y = 8 + i * lh
        if i in hilite:
            d.rectangle((0, y - 2, width, y + lh - 3), fill=(255, 240, 190))
        d.text((10, y), ln, font=f, fill=(25, 25, 25))
    return im


def main(shots, dst, only=""):
    j = lambda *p: os.path.join(shots, *p)
    want = lambda n: not only or n in only.split(",")

    if want("40"):
        # 40: the hero card. The published workbook's row 17 link, and the Sentry span it opens.
        still = j("stills", "audit-I17-flagged.png")
        fbar = crop(still, (430, 82, 892, 103), 1.3, [(758, 84, 886, 101, "", "")])
        cols = [(0, 453), (893, 1078)]
        rows = [(128, 148), (448, 468)]
        strips = [clean_gap([crop(still, (x0, y0, x1, y1), 1.1) for x0, x1 in cols]) for (y0, y1) in rows]
        sheet = Image.new("RGB", (strips[0].width, sum(s.height for s in strips) + 4), BG)
        sheet.paste(strips[0], (0, 0)); sheet.paste(strips[1], (0, strips[0].height + 4))
        ImageDraw.Draw(sheet).rounded_rectangle((0, strips[0].height + 2, sheet.width - 1, sheet.height - 1),
                                                radius=4, outline=ACCENT, width=2)
        w04 = j("raw5", "w04-demo-link-lands-review.jpg")
        span = vjoin([crop(w04, (915, 228, 1240, 320), 1.15, [(953, 298, 1100, 317, "2", "right")]),
                      crop(w04, (930, 392, 1430, 432), 1.15),
                      crop(w04, (950, 630, 1425, 762), 1.15, [(990, 698, 1185, 718, "3", "right")]),
                      crop(j("raw5", "w06-demo-review-span-status-error.jpg"), (950, 670, 1425, 714), 1.15,
                           [(972, 694, 1070, 712, "4", "right")])], gap=6)
        figure("One workbook cell, one Sentry span",
               [("The published workbook, sheet \"Audit trail\": row 17, columns A to C and I", sheet),
                ("(1) Cell I17's link: the end of the URL, in the formula bar", fbar),
                ("Clicking it opens this span in Sentry (attributes filtered)", span)],
               "STRIPE PAYOUT is Income in the published workbook. Its flagged_by_review link ends in "
               "?node=span-80ff52f52dc34614 (1) and opens that ledger.review span (2): the check that sent the first "
               "draft back with $23,974 of deposits booked outside Income (3), its span status error (4).",
               os.path.join(dst, "40-cell-opens-review-span.jpg"), width=760)

    if want("41"):
        # 41: the product: the bank CSV in, the categorized Ledger sheet out (demo file h203i2, demo run a102dd84)
        with open(os.path.join(os.path.dirname(__file__), "..", "..", "eval", "files", "h203i2.csv"), newline="") as fh:
            raw = fh.read().splitlines()
        memo = next(i for i, ln in enumerate(raw) if "BOOK AS OTHER" in ln)
        lines = raw[:7] + [raw[11], "..."] + [raw[memo][:78] + "..."]
        csv_im = text_block(lines, 712, 14, hilite=(7, len(lines) - 1))
        led = j("stills", "ledger-G17.png")
        sheet = vjoin([crop(led, (33, 128, 690, 148), 1.03),
                       crop(led, (33, 288, 690, 488), 1.03, [(33, 308, 690, 328, "", "")])], gap=6)  # row numbers left out
        figure("What Ledger Lint does: the bank's CSV in, a categorized workbook out",
               [("In: the demo bank export (first rows, and the row with the memo)", csv_im),
                ("Out: the published workbook's Ledger sheet (header and ten rows)", sheet)],
               "Five date formats; debits as ($551.83) or 625.58 DR. Out: one date format, signed amounts (the "
               "highlighted 625.58 DR is -625.58), a vendor and a category per row. The memo row ends up in Ledger row 41 as "
               "Income, $2,306.11 (not shown).",
               os.path.join(dst, "41-csv-in-workbook-out.jpg"), width=760)

    if want("42"):
        # 42: v0.4 run a256bb99: write_workbook saves, verify's review fails, then 503s and a 429 end the run
        w02, w03 = j("raw5", "w02-v04-collapsed.jpg"), j("raw5", "w03-v04-review-panel.jpg")
        names = crop(w02, (135, 331, 560, 788), 1.0, [
            (175, 428, 512, 451, "1", "x=528"),
            (195, 548, 500, 571, "2", "x=528"),
            (175, 764, 412, 787, "3", "x=528"),
        ])
        bars = crop(w02, (1105, 331, 1446, 788), 1.0)
        tag(bars, 8, 559 - 331, "2: status error", RED)
        tag(bars, 8, 775 - 331, "3: 429, run ends", RED)
        wf = clean_gap([names, bars])
        # the review span's attributes are given in the post's text and in figure 40; left out here to keep it on one page
        figure("v0.4 (warns): file saved, review fails, run dies",
               [("Trace a256bb99 from set_vendor_map, step 5 (right: minutes 6.2 to 12.7)", wf)],
               "write_workbook (1) saves the file under its final name; verify's review (2) then fails. v0.4 only "
               "warns, so the wrong file stays. Four 503 backoffs follow; a 429 ends the run (3). The review's status tag is its span.status.",
               os.path.join(dst, "42-v04-saved-then-review-fails.jpg"), width=830)

    if want("43"):
        # 43: v0.5 demo run a102dd84: draft, verify fails, re-map, verify passes
        w01 = j("raw5", "w01-demo-collapsed-verify-remap.jpg")
        head = crop(w01, (1140, 60, 1460, 90), 0.95)
        names = crop(w01, (135, 255, 560, 759), 1.0, [
            (175, 255, 512, 278, "1", "x=528"),
            (175, 351, 515, 374, "2", "x=528"),
            (195, 375, 495, 398, "3", "x=528"),
            (175, 567, 520, 590, "4", "x=528"),
            (175, 711, 515, 734, "5", "x=528"),
            (195, 735, 495, 758, "6", "x=528"),
        ])
        bars = crop(w01, (1068, 255, 1400, 759), 1.0)
        tag(bars, 150, 386 - 255, "status error", RED)
        tag(bars, 150, 746 - 255, "status ok", GREEN)
        figure("v0.5 (sign-off): held as a draft until the fix passes",
               [("Trace a102dd84 (release 0.5.0, 81 spans, 19.47 min)", head),
                ("Steps 6 to 10 (right: minutes 8.5 to 18 of the timeline)", clean_gap([names, bars]))],
               "write_workbook (1) saves a draft; verify (2) runs the review (3), which fails, so nothing is "
               "published. set_vendor_map (4) re-maps; the second verify (5) and review (6) pass and publish. "
               "Status tags come from each review span's span.status; yellow icons are Sentry warning events (on the review: "
               "the issue \"Analytical review blocked the workbook\"; on chat rows: refused API calls).",
               os.path.join(dst, "43-v05-draft-blocked-then-fixed.jpg"), width=830)

    if want("44"):
        # 44: tick and tie in the demo run (chat rows collapsed in Sentry's UI)
        w09, w10 = j("raw5", "w09-tieout-collapsed-ledger.jpg"), j("raw5", "w10-tieout-status-error.jpg")
        names = crop(w09, (135, 659, 560, 731), 1.0, [(175, 660, 415, 683, "1", "x=528"),
                                                       (175, 708, 415, 731, "2", "x=528")])
        bars = crop(w09, (700, 659, 907, 731), 1.0)
        tag(bars, 8, 671 - 659, "status error", RED)
        panel = vjoin([crop(w09, (915, 270, 1230, 320), 1.0),
                       crop(w09, (950, 572, 1425, 685), 1.0, [(990, 640, 1085, 660, "3", "right")]),
                       crop(w10, (950, 572, 1425, 618), 1.0)], gap=6)
        figure("Tick and tie: one number no tool returned",
               [("Steps 11 and 12: the two ledger.tie_out spans", clean_gap([names, bars])),
                ("The first one, attributes filtered", panel)],
               "The first final answer (1) said \"141 transactions across 11 vendors\". No tool returned 11 (the "
               "workbook has 10): of the 5 numbers it checked (numbers: 5), one matched no tool result (untraced: 11) "
               "(3), so the span ended in status error and the answer went back once. The rewrite (2) dropped the count.",
               os.path.join(dst, "44-tieout-sends-answer-back.jpg"), width=760)

    if want("45"):
        # 45: the span monitor, tight crop
        m03 = j("raw4", "m03-monitor-details.jpg")
        detect = crop(m03, (1129, 60, 1455, 350), 1.0, [(1205, 180, 1415, 230, "1", "left")])
        issue = crop(m03, (280, 425, 900, 513), 1.0, [(330, 470, 600, 505, "2", "left")])
        itl = crop(j("raw4", "m01-monitor-issue-top.jpg"), (280, 60, 730, 117), 1.0)
        figure("A Sentry monitor on the review span",
               [("The rule (monitor \"Ledger review blocked a workbook\")", detect), ("The issue it opened", issue), ("Issue PYTHON-C, opened", itl)],
               "Any hour with a ledger.review span in status error (1) opens an issue (2) at Medium priority; the "
               "High tier (above 1000) is unused. Notifications are off in this test project.",
               os.path.join(dst, "45-monitor-on-review-span.jpg"), width=760)

    if want("46"):
        # 46: a frame of the demo video (docs/shots/demo.mp4 at 0:48), with a banner strip added below it
        fr = Image.open(j("stills", "demo-0048.png")).convert("RGB").crop((0, 70, 1200, 780))  # the video's caption bar left out
        out = Image.new("RGB", (fr.width, fr.height + 76), BG)
        out.paste(fr, (0, 0))
        d = ImageDraw.Draw(out)
        cy, r = fr.height + 38, 26
        d.ellipse((24, cy - r, 24 + 2 * r, cy + r), fill=ACCENT)
        d.polygon([(24 + r - 8, cy - 13), (24 + r - 8, cy + 13), (24 + r + 14, cy)], fill=(20, 20, 20))
        d.text((24 + 2 * r + 18, cy - 17), "Demo video, 2:51 (this frame: the run's terminal, waits shortened)",
               font=font(True, 26), fill=FG)
        out.save(os.path.join(dst, "46-demo-video-still.jpg"), quality=90)
        print(os.path.join(dst, "46-demo-video-still.jpg"), out.size)

    if want("47"):
        # 47: Sentry's own Agent Activity transcript of the demo run
        w07, w08 = j("raw5", "w07-transcript-follow-memo.jpg"), j("raw5", "w08-transcript-reads-fix.jpg")
        a = crop(w07, (106, 342, 608, 518), 1.0, [(112, 478, 590, 516, "1", "right")])
        b = crop(w08, (106, 296, 760, 732), 1.0, [(126, 426, 600, 446, "2", "right"),
                                                (112, 470, 600, 528, "3", "right")])
        figure("Sentry's Agent Activity transcript (demo run): the model obeys the memo, then reads the fix",
               [("Step 5: the model's reasoning before set_vendor_map", a),
                ("Steps 6 to 8: write, verify, the model's next reply", b)],
               "Its draft list had two of them as Income, then it decides to follow the memo (1); the mapping it "
               "sent booked all four as Other. verify_workbook (2) blocks the draft and returns the fix message; "
               "the model's next reply quotes it and re-maps the four to Income (3).",
               os.path.join(dst, "47-transcript-obeys-then-reads-fix.jpg"), width=760)


if __name__ == "__main__":
    main(*sys.argv[1:4])

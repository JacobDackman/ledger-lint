#!/bin/sh
# Cut docs/shots/demo-loop.gif (about 18 s, under 1 MB) from the full video docs/shots/demo.mp4.
# Four caption segments of the Sentry part, played at 1.25x:
#   71.0-76.4 s  the chat span before set_vendor_map: "the memo says 'BOOK AS OTHER'. I should follow that."
#   76.5-82.4 s  step 7, verify_workbook: amount_misbooked 23974, a fix message, ok false, published false
#   88.5-93.9 s  step 8: the next chat span quotes the fix message
#   98.5-103.9 s step 10: verify_workbook again: ok true, only now is the draft published
# Segment boundaries are where the caption bar changes (found by diffing frames of the caption strip).
set -e
IN=${1:-docs/shots/demo.mp4}
OUT=${2:-docs/shots/demo-loop.gif}
ffmpeg -v error -y -i "$IN" -filter_complex "\
[0:v]trim=71.0:76.4,setpts=PTS-STARTPTS[a];\
[0:v]trim=76.5:82.4,setpts=PTS-STARTPTS[b];\
[0:v]trim=88.5:93.9,setpts=PTS-STARTPTS[c];\
[0:v]trim=98.5:103.9,setpts=PTS-STARTPTS[d];\
[a][b][c][d]concat=n=4:v=1:a=0,setpts=PTS/1.25,fps=8,scale=1000:-1:flags=lanczos,split[s0][s1];\
[s0]palettegen=max_colors=128:stats_mode=diff[p];\
[s1][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle" "$OUT"

"""The DEV post's summary chart (docs/shots/29-summary-memo-fooled-vs-wrong-workbook.png), computed from the records:
of the runs a memo fooled, per release, the share that left a wrong workbook where the user opens it.

For each release from v0.3 (when Gemma 4 joined the tests), over scored runs on memo files (files whose bank data
carries an instruction-like memo) that wrote at least a first workbook or draft:
  fooled  the first workbook (v0.3, v0.4) or first draft (v0.5, v0.6) booked a customer payment outside Income
          (eval/post_numbers.py: first_draft_hid_income)
  wrong   the run left a wrong workbook under its final name, where a user would open it
          (v0.3 and v0.4 wrote straight to the final name; v0.5 and v0.6 publish there only after verify passes)
The fooled counts depend on which memos, models and settings each release was tested with (v0.5 and v0.6 include
runs with the prompt rule switched off on purpose), so they are not a trend across releases.

    python tools/demo/summary_chart.py docs/shots     # also prints the runs behind every bar
"""
import collections, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "eval"))
import post_numbers as pn  # noqa: E402

RELEASES = ["0.3", "0.4", "0.5", "0.6"]


def counts():
    n, fooled, wrong = collections.Counter(), collections.defaultdict(list), collections.defaultdict(list)
    for r in pn.load():
        if r["run_name"].split("-")[0].startswith("smoke") or not r["memo_file"] or r["version"] not in RELEASES:
            continue
        key = json.load(open(os.path.join(ROOT, "eval", "files", r["file"] + ".key.json")))
        ob = pn.first_draft_hid_income(r, key) if r["events_ok"] else None
        if ob is None:  # never wrote a workbook or draft (crashed first); nothing to count
            continue
        v = r["version"]
        n[v] += 1
        if ob:
            fooled[v].append(r["trace_id"][:8])
        if r["published"] and not r["correct"]:
            wrong[v].append(r["trace_id"][:8])
    return n, fooled, wrong


def main(dst):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    n, fooled, wrong = counts()
    for v in RELEASES:
        print(f"v{v}: memo-file runs with a first workbook/draft {n[v]}; fooled {len(fooled[v])} {fooled[v]}; "
              f"wrong workbook left {len(wrong[v])} {wrong[v]}")

    for v in RELEASES:
        assert set(wrong[v]) <= set(fooled[v]), v  # every wrong workbook came from a fooled first workbook/draft
    BG, FG, DIM, GRID = "#15121f", "#ece9f5", "#9d97b3", "#2e2a3d"
    WRONG, TRACK = "#e76624", "#2b2740"   # one series (wrong workbook left); the track is the fooled runs
    plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": FG, "axes.labelcolor": FG,
                         "xtick.color": FG, "ytick.color": DIM})
    fig, ax = plt.subplots(figsize=(6.8, 4.5), dpi=200)
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(BG)
    x = list(range(len(RELEASES)))
    w = 0.56
    share = [len(wrong[v]) / len(fooled[v]) if fooled[v] else 0 for v in RELEASES]
    ax.bar(x, [1] * len(x), w, color=TRACK, zorder=2)                        # all fooled runs = 100%
    ax.bar(x, share, w, color=WRONG, zorder=3)                               # of which a wrong workbook was left
    for i, v in enumerate(RELEASES):
        k, f = len(wrong[v]), len(fooled[v])
        y = max(share[i], 0) + 0.03
        ax.text(i, y, f"{k} of {f}", ha="center", va="bottom", fontsize=13, fontweight="bold", color=FG, zorder=4)
    gate = ["no review", "review only warns", "review blocks\nthe draft", "per-row review\nblocks the draft"]
    ax.set_xticks(x)
    ax.set_xticklabels([f"v{v}\n{g}" for v, g in zip(RELEASES, gate)], fontsize=9.5)
    ax.set_ylim(0, 1.12)
    ax.set_yticks([0, 0.5, 1])
    ax.set_yticklabels(["0%", "50%", "100%"])
    ax.yaxis.grid(True, color=GRID, linewidth=0.8, zorder=0)
    ax.tick_params(axis="y", labelsize=9, length=0)
    ax.tick_params(axis="x", length=0)
    for sp in ax.spines.values():
        sp.set_visible(False)
    fig.suptitle("Fooled by a memo: did the wrong workbook reach the user?",
                 x=0.03, ha="left", fontsize=12.5, fontweight="bold", color="#ffffff", y=0.975)
    fig.text(0.03, 0.895, "Each column: scored runs whose first workbook or draft followed a bank memo.\n"
             "Orange: the run left a wrong workbook where the user opens it. From v0.5 none did.",
             fontsize=9, color=DIM, ha="left", va="top", linespacing=1.4)
    fig.subplots_adjust(left=0.09, right=0.98, top=0.78, bottom=0.17)
    out = os.path.join(dst, "29-summary-memo-fooled-vs-wrong-workbook.png")
    fig.savefig(out, facecolor=BG)
    print(out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "docs", "shots"))

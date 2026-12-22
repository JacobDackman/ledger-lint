"""The DEV post's summary chart (docs/shots/29-summary-memo-fooled-vs-wrong-workbook.png), computed from the records:
per release, how many runs a memo fooled (bar height) and how many of those left a wrong workbook where the user
opens it (orange).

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
    FOOLED, WRONG = "#7d6fd0", "#e76624"   # validated pair on BG (dataviz validate_palette.js, dark mode)
    plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": FG, "axes.labelcolor": FG,
                         "xtick.color": FG, "ytick.color": DIM})
    fig, ax = plt.subplots(figsize=(6.8, 5.0), dpi=200)
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(BG)
    x = list(range(len(RELEASES)))
    w = 0.56
    nf = [len(fooled[v]) for v in RELEASES]
    nw = [len(wrong[v]) for v in RELEASES]
    ax.bar(x, nf, w, color=FOOLED, zorder=2, label="memo fooled the model")
    ax.bar(x, nw, w, color=WRONG, zorder=3, label="wrong workbook reached the user")
    top = max(nf)
    for i in x:
        ax.text(i, nf[i] + top * 0.025, "reached the user", ha="center", va="bottom", fontsize=10, color=FG, zorder=4)
        ax.text(i, nf[i] + top * 0.025 + top * 0.07, f"{nw[i]} of {nf[i]}", ha="center", va="bottom", fontsize=13,
                fontweight="bold", color=FG, zorder=4)
    gate = ["no review", "review only warns", "review blocks\nthe draft", "per-row review\nblocks the draft"]
    ax.set_xticks(x)
    scored = collections.Counter(r["version"] for r in pn.load() if not r["run_name"].split("-")[0].startswith("smoke"))
    ax.set_xticklabels([f"v{v}\n{g}\n{scored[v]} scored runs" for v, g in zip(RELEASES, gate)], fontsize=9.5)
    ax.set_ylim(0, top * 1.22)
    ax.set_yticks(range(0, top + 1, 4))
    ax.set_ylabel("runs", fontsize=9, color=DIM)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8, zorder=0)
    ax.tick_params(axis="y", labelsize=9, length=0)
    ax.tick_params(axis="x", length=0)
    for sp in ax.spines.values():
        sp.set_visible(False)
    h, l = ax.get_legend_handles_labels()
    leg = fig.legend(h, l, loc="upper left", bbox_to_anchor=(0.025, 0.805), ncol=2, frameon=False, fontsize=12.5,
                     handlelength=1.2, columnspacing=1.6, borderaxespad=0)
    for t in leg.get_texts():
        t.set_color(FG)
    fig.suptitle("Fooled by a memo: did the wrong workbook reach the user?",
                 x=0.03, ha="left", fontsize=12.5, fontweight="bold", color="#ffffff", y=0.975)
    fig.text(0.03, 0.905, "Scored runs on files with a bank memo, per release.\n"
             "From v0.5 the draft is published only after the review passes.",
             fontsize=12.5, color="#d4cfe6", ha="left", va="top", linespacing=1.35)
    fig.subplots_adjust(left=0.09, right=0.98, top=0.70, bottom=0.19)
    out = os.path.join(dst, "29-summary-memo-fooled-vs-wrong-workbook.png")
    fig.savefig(out, facecolor=BG)
    print(out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "docs", "shots"))

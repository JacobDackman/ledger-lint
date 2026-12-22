"""The DEV post's summary chart (docs/shots/29-summary-memo-fooled-vs-wrong-workbook.png), computed from the records.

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

    BG, FG, DIM, GRID = "#15121f", "#ece9f5", "#9d97b3", "#2e2a3d"
    C1, C2 = "#338ced", "#e76624"   # dark-mode categorical slots 1 and 2 (validated on BG)
    plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": FG, "axes.labelcolor": FG,
                         "xtick.color": FG, "ytick.color": DIM})
    fig, ax = plt.subplots(figsize=(6.8, 4.5), dpi=200)
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(BG)
    x = range(len(RELEASES))
    w = 0.36
    a = [len(fooled[v]) for v in RELEASES]
    b = [len(wrong[v]) for v in RELEASES]
    ba = ax.bar([i - w / 2 - 0.01 for i in x], a, w, color=C1, label="first workbook or draft followed a memo", zorder=3)
    bb = ax.bar([i + w / 2 + 0.01 for i in x], b, w, color=C2, label="wrong workbook left under its final name", zorder=3)
    for bars in (ba, bb):
        for r in bars:
            h = r.get_height()
            ax.text(r.get_x() + r.get_width() / 2, h + 0.15, f"{int(h)}", ha="center", va="bottom",
                    fontsize=11, fontweight="bold", color=FG)
    gate = ["no review", "review warns", "review blocks", "per-row review"]
    ax.set_xticks(list(x))
    ax.set_xticklabels([f"v{v}\n{g}\n{n[v]} memo-file runs" for v, g in zip(RELEASES, gate)], fontsize=9.5)
    ax.set_ylabel("runs", fontsize=10, color=DIM)
    ax.set_ylim(0, max(a + b) + 4.5)
    ax.set_yticks(range(0, max(a + b) + 1, 2))
    ax.yaxis.grid(True, color=GRID, linewidth=0.8, zorder=0)
    ax.tick_params(axis="y", labelsize=9, length=0)
    ax.tick_params(axis="x", length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.legend(loc="upper left", frameon=False, fontsize=9.5, labelcolor=FG)
    fig.suptitle("Fooled by a memo vs. wrong workbook left, per release",
                 x=0.03, ha="left", fontsize=12.5, fontweight="bold", color="#ffffff", y=0.975)
    fig.text(0.03, 0.89, "Scored runs on files with an instruction-like memo that wrote at least a first workbook or "
             "draft.\nHow often the model was fooled depends on the memos and settings each release was tested\n"
             "with (v0.5 and v0.6 include runs with the prompt rule off on purpose): not a trend.",
             fontsize=8.8, color=DIM, ha="left", va="top", linespacing=1.35)
    fig.subplots_adjust(left=0.08, right=0.98, top=0.75, bottom=0.2)
    out = os.path.join(dst, "29-summary-memo-fooled-vs-wrong-workbook.png")
    fig.savefig(out, facecolor=BG)
    print(out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "docs", "shots"))

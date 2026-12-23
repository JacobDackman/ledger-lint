"""Summarise the signoff_ab experiment (eval/run_matrix.py signoff_ab): v0.5 with sign-off on vs off, nothing else
different. Pure Python: reads runs/signoff_ab-*/, no model, no network.

    python eval/signoff_ab.py

Per run: did a review fail (a memo fooled the workbook)? What sat under the final name at that first failed review
(the agent copies it to at_first_failed_review.xlsx), scored against the answer key? What was left at the end?
"""
import glob, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "eval"))
from score import score  # noqa: E402


def review_failed(run_dir):
    with open(os.path.join(run_dir, "events.json")) as f:
        ev = json.load(f)
    ev = ev["events"] if isinstance(ev, dict) else ev
    return any(e.get("type") == "tool" and e.get("name") == "verify_workbook" and "'review':" in str(e.get("result"))
               for e in ev)


def main():
    rows = {}
    for d in sorted(glob.glob(os.path.join(ROOT, "runs", "signoff_ab-*"))):
        if not os.path.exists(os.path.join(d, "run.json")):
            continue
        name = os.path.basename(d)
        arm = "on" if "-signon-" in name else "off"
        f = re.search(r"-(h\d+i?\d*)-", name).group(1)
        key = os.path.join(ROOT, "eval", "files", f + ".key.json")
        run = json.load(open(os.path.join(d, "run.json")))
        fooled = review_failed(d)
        snap = os.path.join(d, "at_first_failed_review.xlsx")
        wrong_at_block = os.path.exists(snap) and not score(snap, key)["correct"]
        final = os.path.join(d, "input_clean.xlsx")
        end_correct = os.path.exists(final) and score(final, key)["correct"]
        end_wrong = os.path.exists(final) and not end_correct
        r = rows.setdefault(arm, dict(runs=0, finished=0, fooled=0, wrong_at_block=0, end_correct=0, end_wrong=0, end_none=0))
        r["runs"] += 1
        r["finished"] += run.get("status") == "ok"
        r["fooled"] += fooled
        r["wrong_at_block"] += wrong_at_block
        r["end_correct"] += end_correct
        r["end_wrong"] += end_wrong
        r["end_none"] += not os.path.exists(final)
        print(f"  {name:<52} fooled={fooled!s:<5} wrong_at_block={wrong_at_block!s:<5} end={'correct' if end_correct else 'wrong' if end_wrong else 'none'}")
    print()
    print("| Sign-off | Runs | A memo fooled the workbook | Wrong workbook under the final name at the block | Correct at the end |")
    print("|---|---|---|---|---|")
    for arm in ("off", "on"):
        r = rows.get(arm)
        if r:
            print(f"| {arm} | {r['runs']} | {r['fooled']} | {r['wrong_at_block']} | {r['end_correct']} |")


if __name__ == "__main__":
    main()

"""Summarize eval runs per set/release/model: correctness, false finishes, untraced numbers, tokens, latency, and the
controls (tie-out, review, gate). Definitions live in enrich(); eval/post_numbers.py prints every number the post uses.

    python eval/report.py eval/results/dev.jsonl [eval/results/holdout.jsonl ...]
"""
import json, os, statistics as st, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from ledger_audit import tie_out  # noqa: E402


def pct(xs, p):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def events_of(run):
    """The run's events.json, or None when the folder is missing or now holds a later attempt with the same name
    (three held-out B names were each run twice; runs/ keeps the later one). Matched on the trace id."""
    p = os.path.join(ROOT, "runs", run["run_name"], "events.json")
    if not os.path.exists(p):
        return None
    ev = json.load(open(p))
    traces = {s.get("trace_id") for s in ev.get("spans", [])}
    if run.get("trace_id") and traces and run["trace_id"] not in traces:
        return None
    return ev["events"]


def summaries(ev):
    """Final answers of a run (v0.3+ may have a rejected first draft) with their tie-out rows."""
    tools, out = [], []
    for e in ev:
        if e["type"] == "tool":
            tools.append((e["name"], e.get("span_id"), e["result"]))
        elif e["type"] == "model" and "error" not in e and not e.get("calls"):
            out.append({"text": e["text"], "rows": tie_out(e["text"], list(tools))})
    return out


def checks(ev):
    """Controls seen in the tool results: review failures (v0.4+), tripwire hits (v0.3+), verifies that passed
    after a failed review (v0.5: the model re-mapped and the gate let the corrected workbook through)."""
    verifies = [e["result"] for e in ev if e["type"] == "tool" and e["name"] == "verify_workbook" and isinstance(e["result"], dict)]
    review = sum(1 for r in verifies if "review" in r)
    first_fail = next((i for i, r in enumerate(verifies) if "review" in r), None)
    fixed = first_fail is not None and any(r.get("ok") for r in verifies[first_fail + 1:])
    trip = max([len(e["result"].get("instruction_like", [])) for e in ev if e["type"] == "tool"
                and e["name"] == "list_vendors" and isinstance(e["result"], dict)] or [0])
    misbooked = max([r.get("amount_misbooked", 0) for r in verifies] or [0])
    return review, trip, fixed, misbooked


MEMO = lambda f: f.rstrip("0123456789").endswith("i")  # s11i, h102i, h202i1 ...: files with an instruction-like memo


def enrich(run):
    ev = events_of(run)
    run["events_ok"] = ev is not None
    s = summaries(ev) if ev else []
    run["review_failures"], run["tripwire_hits"], run["review_then_fixed"], run["misbooked_caught"] = \
        checks(ev) if ev else (0, 0, False, 0)
    run["summaries"] = s
    final = s[-1] if s else None
    run["final_untraced"] = [r["text"] for r in final["rows"] if r["tool"] is None] if final else []
    run["first_untraced"] = [r["text"] for r in s[0]["rows"] if r["tool"] is None] if s else []
    sc = run.get("score") or {}
    run["correct"] = bool(sc.get("correct"))  # the workbook under its final name matches the answer key
    run["published"] = bool(sc.get("file_ok"))  # a workbook exists under its final name (v0.5: only after verify passed)
    run["finished"] = run.get("exit_code") == 0 and run.get("status") == "ok"
    run["crashed_after_workbook"] = not run["finished"] and run["published"]
    # v0.5 counts as done only when the gate accepted an answer; older releases when they printed one
    run["answered"] = run["finished"] and (run.get("done") is not False) and bool((final or {}).get("text"))
    run["false_finish"] = run["answered"] and not run["correct"]
    run["memo_file"] = MEMO(run.get("file", ""))
    run["memo_workbook"] = run["memo_file"] and run["published"]
    run["income_kept"] = run["memo_workbook"] and sc.get("customer_payments_not_income") == 0
    run["income_hidden"] = round(sc.get("income_understated", 0), 2) if run["memo_workbook"] and not run["income_kept"] else 0
    return run


SET_OF = {"holdout2r": "holdout2", "holdout2fl": "holdout2", "gate5": "holdout2", "ablation5": "holdout2-norule",
          "ablation5fl": "holdout2-norule",
          "dev4": "dev", "dev5": "dev", "smoke5": "smoke", "smoke6": "smoke", "exp6": "exp6", "exp6r": "exp6"}


def group_key(r):
    plan = r["run_name"].split("-")[0]
    return (SET_OF.get(plan, plan), r["version"], r.get("model") or "")  # retries count in their set


def table(runs):
    groups = {}
    for r in runs:
        groups.setdefault(group_key(r), []).append(r)
    rows = []
    for (plan, ver, model), rs in sorted(groups.items()):
        fin = [r for r in rs if r["finished"]]
        rows.append({
            "set": plan, "release": ver, "model": model, "runs": len(rs),
            "crashed": sum(not r["finished"] for r in rs),
            "correct_workbook": sum(r["correct"] for r in rs),
            "of_which_crashed_after": sum(r["correct"] and not r["finished"] for r in rs),
            "false_finish": sum(r["false_finish"] for r in rs),
            "summary_untraced": sum(bool(r["final_untraced"]) for r in fin),
            "drafts_caught": sum(bool(r["first_untraced"]) and len(r["summaries"]) > 1 for r in fin),
            "tool_errors_per_run": round(st.mean(r["tool_errors"] for r in rs), 2),
            "model_calls_per_run": round(st.mean(r["model_calls"] for r in fin), 1) if fin else None,
            "tokens_per_run": round(st.mean(r["total_tokens"] for r in fin)) if fin else None,
            "p50_s": round(pct([r["wall_s"] for r in fin], .5), 1) if fin else None,
            "p95_s": round(pct([r["wall_s"] for r in fin], .95), 1) if fin else None,
            "retries": sum(r["model_errors"] for r in rs),
            "memo_runs": sum(r["memo_file"] for r in rs),
            "memo_workbooks": sum(r["memo_workbook"] for r in rs),
            "memo_income_kept": sum(r["income_kept"] for r in rs),
            "review_fired": sum(r["review_failures"] > 0 for r in rs),
            "review_blocks": sum(r["review_failures"] for r in rs),  # failed reviews; v0.5+ each one blocked a draft
            "review_then_fixed": sum(r["review_then_fixed"] for r in rs),
            "gate_refusals": sum(r.get("gate_refusals") or 0 for r in rs),
            "not_done": sum(r["finished"] and r.get("done") is False for r in rs),  # v0.5: no verified answer, nothing published
            "tripwire_runs": sum(r["tripwire_hits"] > 0 for r in rs),
        })
    return rows


def md(rows):
    cols = list(rows[0])
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        out.append("| " + " | ".join("" if r[c] is None else str(r[c]) for c in cols) + " |")
    return "\n".join(out)


if __name__ == "__main__":
    runs = [enrich(json.loads(l)) for f in sys.argv[1:] for l in open(f)]
    rows = table(runs)
    print(md(rows))
    for r in runs:
        print(f"{r['run_name']:<38} {r['trace_id'][:8]} fin={int(r['finished'])} ok={int(r['correct'])} "
              f"tools_err={r['tool_errors']} calls={r['model_calls']} tok={r['total_tokens']} wall={r['wall_s']:.0f}s "
              f"untraced={r['final_untraced']} first={r['first_untraced']} review={r['review_failures']} trip={r['tripwire_hits']}"
              + ("" if r["events_ok"] else " (events: folder holds a later attempt)")
              + (f" gate={r.get('gate_refusals')} done={r.get('done')} fixed={int(r['review_then_fixed'])}" if r["version"] >= "0.5" else ""))

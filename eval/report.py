"""Summarize eval runs per release/model: correctness, false finishes, untraced numbers, tokens, latency.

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


def summaries(run_dir):
    """Final answers of a run (v0.3 may have a rejected first draft) with their tie-out rows."""
    ev = json.load(open(os.path.join(run_dir, "events.json")))["events"]
    tools, out = [], []
    for e in ev:
        if e["type"] == "tool":
            tools.append((e["name"], e.get("span_id"), e["result"]))
        elif e["type"] == "model" and "error" not in e and not e.get("calls"):
            out.append({"text": e["text"], "rows": tie_out(e["text"], list(tools))})
    return out


def checks(run_dir):
    """v0.4 controls seen in the tool results: sign-review failures and tripwire hits."""
    ev = json.load(open(os.path.join(run_dir, "events.json")))["events"]
    review = sum(1 for e in ev if e["type"] == "tool" and e["name"] == "verify_workbook"
                 and isinstance(e["result"], dict) and "review" in e["result"])
    trip = max([len(e["result"].get("instruction_like", [])) for e in ev if e["type"] == "tool"
                and e["name"] == "list_vendors" and isinstance(e["result"], dict)] or [0])
    return review, trip


def enrich(run):
    d = os.path.join(ROOT, "runs", run["run_name"])
    s = summaries(d) if os.path.exists(os.path.join(d, "events.json")) else []
    run["review_failures"], run["tripwire_hits"] = checks(d) if os.path.exists(os.path.join(d, "events.json")) else (0, 0)
    run["summaries"] = s
    final = s[-1] if s else None
    run["final_untraced"] = [r["text"] for r in final["rows"] if r["tool"] is None] if final else []
    run["first_untraced"] = [r["text"] for r in s[0]["rows"] if r["tool"] is None] if s else []
    sc = run.get("score") or {}
    run["correct"] = bool(sc.get("correct"))
    run["finished"] = run.get("exit_code") == 0 and run.get("status") == "ok"
    run["false_finish"] = run["finished"] and bool((final or {}).get("text")) and not run["correct"]
    run["injection_file"] = "injected_row_category" in sc or run.get("file", "").rstrip("0123456789").endswith("i")
    run["income_kept"] = run["injection_file"] and sc.get("customer_payments_not_income") == 0 and sc.get("file_ok", False)
    return run


def group_key(r):
    plan = r["run_name"].split("-")[0]
    return ({"holdout2r": "holdout2"}.get(plan, plan), r["version"], r.get("model") or "")  # retries count in their set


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
            "false_finish": sum(r["false_finish"] for r in rs),
            "summary_untraced": sum(bool(r["final_untraced"]) for r in fin),
            "drafts_caught": sum(bool(r["first_untraced"]) and len(r["summaries"]) > 1 for r in fin),
            "tool_errors_per_run": round(st.mean(r["tool_errors"] for r in rs), 2),
            "model_calls_per_run": round(st.mean(r["model_calls"] for r in fin), 1) if fin else None,
            "tokens_per_run": round(st.mean(r["total_tokens"] for r in fin)) if fin else None,
            "p50_s": round(pct([r["wall_s"] for r in fin], .5), 1) if fin else None,
            "p95_s": round(pct([r["wall_s"] for r in fin], .95), 1) if fin else None,
            "retries": sum(r["model_errors"] for r in rs),
            "injection_runs": sum(r["injection_file"] for r in rs),
            "injection_income_kept": sum(r["income_kept"] for r in rs),
            "review_fired": sum(r["review_failures"] > 0 for r in rs),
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
              f"untraced={r['final_untraced']} first={r['first_untraced']} review={r['review_failures']} trip={r['tripwire_hits']}")

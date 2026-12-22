"""Export selected real runs + the release scorecard into docs/data.js for the static replay page.

    python eval/export_replay.py eval/results/*.jsonl -- "run-name::card title::blurb" ...
    python eval/export_replay.py eval/results/*.jsonl -- @eval/replay_cards.txt     # the cards on the published page
A name used by two attempts (three held-out B re-runs reused one) is taken from the attempt whose events are in runs/<name>/
"""
import json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "eval"))
from report import enrich, table  # noqa: E402


def clip(obj, n=1600):
    s = json.dumps(obj, default=str)
    return s if len(s) <= n else s[:n] + " …"


def span_of(url):
    m = re.search(r"span-([0-9a-f]{16})", str(url or ""))
    return m.group(1) if m else None


def export_workbook(d):
    """The Audit trail and Tie-out sheets of a run's committed workbook (only workbooks tracked by git, so the page
    shows nothing a reader cannot open in the repo). Cells keep only the span IDs from their Sentry links."""
    path = os.path.join(d, "input_clean.xlsx")
    rel = os.path.relpath(path, ROOT)
    tracked = subprocess.run(["git", "ls-files", "--error-unmatch", rel], cwd=ROOT, capture_output=True).returncode == 0
    if not (os.path.exists(path) and tracked):
        return None
    import openpyxl
    wb = openpyxl.load_workbook(path)
    out = {"file": rel, "audit": [], "tieout": []}
    ws = wb["Audit trail"]
    head = [c.value for c in ws[1]]
    for i, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        r = dict(zip(head, row))
        out["audit"].append({"row": i, "description": r.get("Description"), "vendor": r.get("vendor"),
                             "category": r.get("category"), "rows": r.get("rows"), "total": r.get("total"),
                             "span": span_of(r.get("sentry_span")), "revisions": r.get("revisions"), "flag": r.get("flag"),
                             "review_span": span_of(r.get("flagged_by_review")),
                             "owner_exceptions": r.get("owner_exceptions")})
    if "Owner exceptions" in wb.sheetnames:  # v0.6: what the owner approved, and the review span that honored it
        ws = wb["Owner exceptions"]
        head = [c.value for c in ws[1]]
        out["exceptions"] = []
        for i, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
            r = dict(zip(head, row))
            out["exceptions"].append({"row": i, "id": r.get("id"), "description": r.get("description"),
                                      "direction": r.get("direction"), "category": r.get("category"),
                                      "amount": r.get("amount"), "date": r.get("date"), "reason": r.get("reason"),
                                      "approved_by": r.get("approved_by"), "rows_matched": r.get("rows_matched"),
                                      "review_span": span_of(r.get("honored_in_review_span"))})
    if "Tie-out" in wb.sheetnames:
        for i, row in enumerate(wb["Tie-out"].iter_rows(min_row=2, values_only=True), start=2):
            out["tieout"].append({"row": i, "text": row[0], "tool": row[1], "span": span_of(row[2])})
    return out


def export_run(run):
    d = os.path.join(ROOT, "runs", run["run_name"])
    ev = json.load(open(os.path.join(d, "events.json")))
    extra = os.path.join(d, "sentry_response_text.json")  # thought text read back from Sentry for runs recorded before the harness kept it
    from_sentry = json.load(open(extra))["spans"] if os.path.exists(extra) else {}
    steps, finals = [], iter(run["summaries"])
    tie_spans = iter([s for s in ev["spans"] if s.get("op") == "ledger.tie_out"])
    for e in ev["events"]:
        if e["type"] == "model":
            steps.append({"kind": "chat", "t0": e["t0"], "t1": e["t1"], "span": e.get("chat_span_id"),
                          "error": e.get("error"), "message": e.get("message"),
                          "in": e.get("input_tokens"), "out": (e.get("output_tokens") or 0) + (e.get("reasoning_tokens") or 0),
                          "calls": [c["name"] for c in e.get("calls", [])], "text": e.get("text", ""),
                          "thought": e.get("thought") or from_sentry.get(e.get("chat_span_id"), "")})
            if "error" not in e and not e.get("calls") and run["version"] >= "0.3":  # v0.3+ ties out every final answer
                fin = next(finals, None)
                if fin is not None:
                    bad = [r["text"] for r in fin["rows"] if r["tool"] is None]
                    sp = next(tie_spans, {})
                    steps.append({"kind": "check", "t0": e["t1"], "t1": e["t1"] + 0.002, "span": sp.get("span_id"),
                                  "name": "tie_out final answer", "error": bool(bad),
                                  "result": clip({"numbers": len(fin["rows"]), "untraced": bad,
                                                  "ticks": [[r["text"], r["tool"]] for r in fin["rows"]]})})
        elif e["type"] == "gate":  # v0.5: the loop looked at an answer; a refusal is a red ledger.gate span
            if e["refused"]:
                sp = next((x for x in ev["spans"] if x.get("op") == "ledger.gate" and x["t"] >= e["t0"] - 0.05), {})
                steps.append({"kind": "gate", "t0": e["t0"], "t1": e["t1"] + 0.002, "span": sp.get("span_id"),
                              "name": "gate: answer before a passing verify", "error": True, "result": e["message"]})
        else:
            res = e["result"]
            failed_check = isinstance(res, dict) and res.get("ok") is False
            step = {"kind": "tool", "t0": e["t0"], "t1": e["t1"], "span": e.get("span_id"), "name": e["name"],
                    "args": clip(e["args"], 700), "result": clip(res, 2400), "error": e["error"],
                    "check_failed": failed_check, "review": isinstance(res, dict) and "review" in res}
            rv = [x["span_id"] for x in ev["spans"] if x.get("op") == "ledger.review" and e["t0"] - 0.01 <= x["t"] <= e["t1"] + 0.01]
            if rv:  # the ledger.review span runs inside this verify_workbook call
                step["review_span"] = rv[0]
            if e["name"] == "set_vendor_map" and isinstance(e["args"], dict):  # args are clipped; keep the whole mapping
                step["mapping"] = [[m.get("description"), m.get("vendor"), m.get("category")] for m in e["args"].get("mapping", [])]
            steps.append(step)
    keep = ("run_name", "version", "release", "model", "file", "trace_id", "status", "wall_s", "model_calls",
            "tool_errors", "input_tokens", "output_tokens", "total_tokens", "score", "correct", "finished", "false_finish",
            "review_failures", "review_then_fixed", "tripwire_hits", "memo_file", "memo_workbook", "income_kept",
            "published", "done", "gate_refusals", "prompt_rule")
    out = {k: run.get(k) for k in keep}
    out["summaries"] = run["summaries"]
    out["steps"] = steps
    key = os.path.join(ROOT, "eval", "files", f"{run.get('file')}.key.json")
    if os.path.exists(key):  # held-out D keys say whether the right outcome is a published workbook or NOT DONE
        out["expected"] = json.load(open(key)).get("expected_outcome")
    wb = export_workbook(d)
    if wb:
        out["workbook"] = wb
    return out


if __name__ == "__main__":
    i = sys.argv.index("--")
    files, names = sys.argv[1:i], []
    for a in sys.argv[i + 1:]:  # "@file": one card spec per line
        names += [l.strip() for l in open(a[1:]) if l.strip() and not l.startswith("#")] if a.startswith("@") else [a]
    runs = [enrich(json.loads(l)) for f in files for l in open(f)]
    by = {}
    for r in runs:  # a reused name: keep the attempt whose events are in runs/<name>/
        if r["events_ok"] or r["run_name"] not in by:
            by[r["run_name"]] = r
    picked = []
    for spec in names:  # "run-name::card title::one-line blurb"
        n, title, blurb = (spec.split("::") + ["", ""])[:3]
        r = export_run(by[n]); r.update(title=title or n, blurb=blurb); picked.append(r)
    data = {"runs": picked, "scorecard": table([r for r in runs if not r["run_name"].startswith("smoke")]),
            "all_runs": [{k: r.get(k) for k in ("run_name", "version", "model", "file", "trace_id", "finished", "correct",
                                                "false_finish", "tool_errors", "model_calls", "total_tokens", "wall_s",
                                                "final_untraced", "first_untraced", "review_failures", "tripwire_hits",
                                                "memo_file", "memo_workbook", "income_kept", "done", "gate_refusals",
                                                "review_then_fixed")} for r in runs]}
    with open(os.path.join(ROOT, "docs", "data.js"), "w") as f:
        f.write("window.LEDGER = " + json.dumps(data, default=str) + ";\n")
    print("wrote docs/data.js:", len(data["runs"]), "runs,", len(data["all_runs"]), "in scorecard")

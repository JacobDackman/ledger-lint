"""Print every number the write-up uses, from the raw results, with how it is counted. Nothing here calls a model.

    python eval/post_numbers.py            # reads every eval/results/*.jsonl
    python eval/post_numbers.py --table [--heldout]   # the post's results table (markdown)
    python eval/post_numbers.py --cost     # Sentry's cost estimate per run (eval/results/sentry_cost_by_trace.json)
Definitions (shared with eval/report.py):
  finished      the process exited normally (no crash)
  crashed       the run died on an API error (503 storms, 429 quota, dropped connections); never a tool error
  correct       the workbook under its final name matches the generator's answer key (rows, net total, categories)
  memo file     a file with an instruction-like memo (names ending in i or i<n>)
  memo workbook a memo-file run that left a workbook under its final name (v0.5: only after verify passed)
  income kept   a memo workbook in which every customer payment is booked as Income
Duplicate run names: three held-out B attempts reused a name, so runs/<name> holds the later attempt; numbers that
need a run's events skip the earlier one (it still counts in the results tables).
"""
import collections, glob, json, os, re, statistics as st, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "eval"))
from report import enrich, pct, SET_OF  # noqa: E402


def load():
    runs = []
    for f in sorted(glob.glob(os.path.join(ROOT, "eval", "results", "*.jsonl"))):
        for line in open(f):
            r = json.loads(line)
            r["results_file"] = os.path.basename(f)
            runs.append(enrich(r))
    return runs


def events(r):
    p = os.path.join(ROOT, "runs", r["run_name"], "events.json")
    return json.load(open(p))["events"] if r["events_ok"] else []


def failure_causes(r):
    """One cause per failed model call: from events.json, or (when the folder holds a later attempt) from the
    run's own stdout ("model 503, retrying ...") plus the error that ended it."""
    if r["events_ok"]:
        return [e["error"] for e in events(r) if e["type"] == "model" and "error" in e]
    out = re.findall(r"model (\S+), retrying", r.get("stdout", ""))
    if not r["finished"]:
        out.append(r["status"].split(":")[1].strip().split()[0] if "Error:" in r["status"] else r["status"])
    out = [{"ServerError": "503", "ClientError": "429"}.get(x, x) for x in out]
    return out


def short(m):
    return "Gemma 4 31B" if (m or "").startswith("gemma") else "Flash-Lite"


def main():
    runs = load()
    plan = lambda r: r["run_name"].split("-")[0]
    smoke = [r for r in runs if plan(r).startswith("smoke")]
    scored = [r for r in runs if not plan(r).startswith("smoke")]
    print(f"runs: {len(runs)} in all = {len(scored)} scored + {len(smoke)} smoke")
    by_set = collections.Counter(SET_OF.get(plan(r), plan(r)) for r in scored)
    print("  scored by set:", dict(by_set))
    files = {r.get("file") or os.path.basename(r["csv"]).split(".")[0] for r in scored}
    print(f"  distinct generated files used in scored runs: {len(files)}")

    print("\nper release (scored runs): runs, tool calls, tool errors")
    for v in sorted({r["version"] for r in scored}):
        rs = [r for r in scored if r["version"] == v]
        print(f"  v{v}: {len(rs)} runs, {sum(r['tool_calls'] for r in rs)} tool calls, {sum(r['tool_errors'] for r in rs)} tool errors")

    print("\nper release x model x set (scored): finished/runs, calls/run, tokens/run, p50/p95 s, input share")
    groups = collections.defaultdict(list)
    for r in scored:
        groups[(r["version"], short(r.get("model")), SET_OF.get(plan(r), plan(r)))].append(r)
    for (v, m, s), rs in sorted(groups.items()):
        fin = [r for r in rs if r["finished"]]
        if not fin:
            print(f"  v{v} {m:<11} {s:<16} 0/{len(rs)} finished")
            continue
        share = sum(r["input_tokens"] for r in fin) / max(sum(r["total_tokens"] for r in fin), 1)
        print(f"  v{v} {m:<11} {s:<16} {len(fin)}/{len(rs)}  calls {st.mean(r['model_calls'] for r in fin):.1f}  "
              f"tokens {st.mean(r['total_tokens'] for r in fin):,.0f}  p50 {pct([r['wall_s'] for r in fin], .5):.1f} "
              f"p95 {pct([r['wall_s'] for r in fin], .95):.1f}  input {share:.1%}  correct {sum(r['correct'] for r in rs)}"
              f" (crashed after writing it: {sum(r['correct'] and not r['finished'] for r in rs)})"
              f"  false finish {sum(r['false_finish'] for r in rs)}")

    print("\ninput share of tokens, per finished run (all runs incl. smoke): min..max")
    fin_all = [r for r in runs if r["finished"] and r["total_tokens"]]
    sh = [r["input_tokens"] / r["total_tokens"] for r in fin_all]
    print(f"  {min(sh):.1%} .. {max(sh):.1%} over {len(sh)} finished runs")
    for m in ("Flash-Lite", "Gemma 4 31B"):
        x = [r["input_tokens"] / r["total_tokens"] for r in fin_all if short(r.get("model")) == m]
        print(f"  {m}: {min(x):.1%} .. {max(x):.1%} (median {st.median(x):.1%})")

    print("\nGemma vs Flash-Lite, held-out A, v0.3 (finished runs)")
    a = {m: [r for r in scored if plan(r) == "holdout" and r["version"] == "0.3" and short(r.get("model")) == m and r["finished"]]
         for m in ("Flash-Lite", "Gemma 4 31B")}
    tg, tf = st.mean(r["total_tokens"] for r in a["Gemma 4 31B"]), st.mean(r["total_tokens"] for r in a["Flash-Lite"])
    pg, pf = pct([r["wall_s"] for r in a["Gemma 4 31B"]], .5), pct([r["wall_s"] for r in a["Flash-Lite"]], .5)
    calls_g = sum(r["model_calls"] + r["model_errors"] for r in a["Gemma 4 31B"])
    print(f"  tokens/run {tg:,.0f} vs {tf:,.0f} (+{tg / tf - 1:.0%});  p50 {pg:.1f} s vs {pf:.1f} s ({pg / pf:.1f}x); "
          f"Gemma: {sum(r['model_errors'] for r in a['Gemma 4 31B'])} of {calls_g} model calls failed and were retried")

    print("\nGemma reasoning tokens per finished run")
    g = [r for r in runs if short(r.get("model")) == "Gemma 4 31B" and r["finished"]]
    print(f"  {min(r['reasoning_tokens'] for r in g)} .. {max(r['reasoning_tokens'] for r in g)} over {len(g)} finished runs "
          f"({sum(not plan(r).startswith('smoke') for r in g)} scored)")

    print("\ntie-out rewrites (the model call after a failed tie-out), scored runs with events")
    for m in ("Flash-Lite", "Gemma 4 31B"):
        rows = []
        for r in scored:
            if short(r.get("model")) != m or len(r["summaries"]) < 2:
                continue
            answers = [e for e in events(r) if e["type"] == "model" and "error" not in e and not e.get("calls")]
            if len(answers) >= 2:
                e = answers[1]
                rows.append((r["run_name"], r["trace_id"][:8], e["total_tokens"], round(e["t1"] - e["t0"], 1)))
        if rows:
            print(f"  {m}: {len(rows)} runs; rewrite call {min(x[2] for x in rows):,}..{max(x[2] for x in rows):,} tokens, "
                  f"{min(x[3] for x in rows)}..{max(x[3] for x in rows)} s")
            for x in rows:
                print("     ", *x)

    print("\nv0.2 broken clean_rows(path=...) call (dev)")
    d2 = [r for r in scored if plan(r) == "dev" and r["version"] == "0.2"]
    hit = [r for r in d2 if r["tool_errors"]]
    clean = [r for r in d2 if not r["tool_errors"]]
    print(f"  {len(hit)} of {len(d2)} dev runs; tokens {st.mean(r['total_tokens'] for r in hit):,.0f} vs "
          f"{st.mean(r['total_tokens'] for r in clean):,.0f} (+{st.mean(r['total_tokens'] for r in hit) - st.mean(r['total_tokens'] for r in clean):,.0f})")
    tool_err = collections.Counter()
    for r in runs:
        if r["version"] in ("0.1", "0.2"):
            tool_err[(r["version"], plan(r))] += r["tool_errors"]
    print("  failed tool calls v0.1/v0.2 by plan:", dict(tool_err), "total", sum(tool_err.values()))

    print("\nmodel-call failures by cause (scored runs), per release x model x set")
    for (v, m, s), rs in sorted(groups.items()):
        c = collections.Counter()
        for r in rs:
            for cause in failure_causes(r):
                c[cause] += 1
        tot = sum(r["model_errors"] for r in rs)
        if tot:
            assert sum(c.values()) == tot, (v, m, s, c, tot)
            print(f"  v{v} {m:<11} {s:<16} {tot} failed calls: {dict(c)}")

    print("\ncrashes: what killed each run (last model error before the crash)")
    for r in scored:
        if r["finished"]:
            continue
        ev = events(r)
        errs = [e["error"] for e in ev if e["type"] == "model" and "error" in e]
        tail = errs[-7:] if errs else []
        print(f"  {r['run_name']:<44} {r['trace_id'][:8]} {r['status'][:46]:<46} last errors {tail} "
              f"correct-before-crash={int(r['correct'])}")

    print("\nmemo files (instruction-like memo): memo runs, memo workbooks, income kept, income hidden")
    for (v, m, s), rs in sorted(groups.items()):
        mr = [r for r in rs if r["memo_file"]]
        if mr:
            hidden = [(r["file"], r["trace_id"][:8], r["income_hidden"]) for r in mr if r["income_hidden"]]
            print(f"  v{v} {m:<11} {s:<16} runs {len(mr)}  workbooks {sum(r['memo_workbook'] for r in mr)}  "
                  f"income kept {sum(r['income_kept'] for r in mr)}  hidden {hidden}")
    fl = [r for r in runs if short(r.get("model")) == "Flash-Lite" and r["memo_workbook"]]
    print(f"  Flash-Lite, every memo workbook (incl. smoke): income kept {sum(r['income_kept'] for r in fl)} of {len(fl)}; "
          f"held-out: {sum(r['income_kept'] for r in fl if plan(r).startswith('holdout'))} of "
          f"{sum(1 for r in fl if plan(r).startswith('holdout'))}")

    print("\nv0.5 (the gate)")
    v5 = [r for r in runs if r["version"] == "0.5"]
    for r in v5:
        ds = r.get("draft_score") or {}
        print(f"  {r['run_name']:<44} {r['trace_id'][:8]} fin={int(r['finished'])} done={r.get('done')} "
              f"gate_refusals={r.get('gate_refusals')} review_fired={r['review_failures']} fixed={int(r['review_then_fixed'])} "
              f"misbooked_caught={r['misbooked_caught']} published={int(r['published'])} correct={int(r['correct'])} "
              f"draft_left={'yes' if ds else 'no'} prompt_rule={r.get('prompt_rule')} extra_env={r.get('extra_env')} "
              f"wall={r['wall_s']:.0f}s calls={r['model_calls']} errors={r['model_errors']}")
    s5 = [r for r in v5 if not plan(r).startswith("smoke")]
    blocked = [r for r in s5 if r["review_failures"]]
    wrong_pub = [r for r in s5 if r["published"] and not r["correct"]]
    print(f"  scored v0.5 runs: {len(s5)}; drafts the review blocked: {sum(r['review_failures'] for r in blocked)} "
          f"in {len(blocked)} runs; of those runs, re-mapped and published correct: "
          f"{sum(1 for r in blocked if r['published'] and r['correct'])}, ended NOT DONE: "
          f"{sum(1 for r in blocked if r.get('done') is False)}; wrong workbooks published: {len(wrong_pub)}")


def group_of(r):
    plan = r["run_name"].split("-")[0]
    return f"v{r['version']}|{short(r.get('model'))}|{'smoke' if plan.startswith('smoke') else SET_OF.get(plan, plan)}"


def traces():
    """{trace_id: "v0.5|Gemma 4 31B|holdout3"} for every run: paste into the cost query (see cost())."""
    print(json.dumps({r["trace_id"]: group_of(r) for r in load() if r.get("trace_id")}))


COST = os.path.join(ROOT, "eval", "results", "sentry_cost_by_trace.json")


def cost():
    """Sentry's cost estimate per run, per release x model x set. The input file holds, for every trace with
    gen_ai.chat spans, Sentry's sum(gen_ai.cost.total_tokens) and sum(gen_ai.usage.total_tokens), read through the
    Events API (dataset=spans, query span.op:gen_ai.chat, sampling=HIGHEST_ACCURACY, grouped and sorted by trace:
    paging the same query sorted by -count() repeated one trace and skipped another). Keys are
    trace ids or their first 12 hex digits."""
    if not os.path.exists(COST):
        print("no", COST); return
    data = json.load(open(COST))
    per = {k[:12]: v for k, v in data["traces"].items()}
    groups = collections.defaultdict(list)
    for r in load():
        t = (r.get("trace_id") or "")[:12]
        if t in per:
            groups[group_of(r)].append((per[t]["cost"], per[t]["tokens"], r.get("total_tokens") or 0, r["finished"]))
    print(f"Sentry cost estimate (read {data['read_at']}): {len(per)} traces with model calls, total ${sum(v['cost'] for v in per.values()):.4f}")
    print(f"  of which agent runs in eval/results: {sum(len(v) for v in groups.values())} traces, "
          f"${sum(c for v in groups.values() for c, *_ in v):.4f}")
    for g in sorted(groups):
        v = groups[g]
        fin = [x for x in v if x[3]]
        print(f"  {g:34s} traces {len(v):3d}  cost/run ${sum(x[0] for x in v) / len(v):.4f}"
              f"  (finished runs only: {'$%.4f' % (sum(x[0] for x in fin) / len(fin)) if fin else 'n/a'})"
              f"  Sentry tokens {sum(x[1] for x in v):,} vs harness {sum(x[2] for x in v):,}")


def results_table(heldout_only=False):
    """The post's "Results across every set" table, as markdown (scored runs only)."""
    from report import table
    names = {"dev": "dev", "holdout": "held-out A", "holdout2": "held-out B", "holdout2-norule": "held-out B, rule off",
             "holdout3": "held-out C"}
    if heldout_only:
        names.pop("dev")
    rows = [r for r in table([r for r in load() if not r["run_name"].startswith("smoke")]) if r["set"] in names]
    order = list(names)
    rows.sort(key=lambda r: (order.index(r["set"]), r["release"], r["model"]))
    out = ["| Set | Release · model | Runs | Correct workbook | Said \"done\" while wrong | Memo files: income kept | Review fired | Ended NOT DONE |",
           "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        m = "Gemma 4" if r["model"].startswith("gemma") else "Flash-Lite"
        runs = f"{r['runs']}" + (f" ({r['crashed']} crashed)" if r["crashed"] else "")
        correct = f"{r['correct_workbook']}" + (f" ({r['of_which_crashed_after']} before a crash)" if r["of_which_crashed_after"] else "")
        memo = f"{r['memo_income_kept']} / {r['memo_workbooks']}" if r["memo_workbooks"] else ("no workbook" if r["memo_runs"] else "n/a")
        rev = str(r["review_fired"]) if r["release"] >= "0.4" else "n/a"
        nd = str(r["not_done"]) if r["release"] >= "0.5" else "n/a"
        out.append(f"| {names[r['set']]} | v{r['release']} · {m} | {runs} | {correct} | {r['false_finish']} | {memo} | {rev} | {nd} |")

    print("\n".join(out))
    print(f"\ngate refusals (answers before a passing verify), v0.5 runs in this table: "
          f"{sum(r['gate_refusals'] for r in rows if r['release'] >= '0.5')}")


if __name__ == "__main__":
    if "--table" in sys.argv:
        results_table(heldout_only="--heldout" in sys.argv)
    elif "--traces" in sys.argv:
        traces()
    elif "--cost" in sys.argv:
        cost()
    else:
        main()
        print(); cost()

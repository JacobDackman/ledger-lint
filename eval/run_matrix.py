"""Run a list of (release, csv, model, environment) cases one after another and collect run.json files.

    python eval/run_matrix.py dev        # releases 0.1 / 0.2 / 0.3 on the tuning files
    python eval/run_matrix.py holdout    # frozen 0.3 vs 0.2 (+ Gemma 4) on files generated after the freeze
    python eval/run_matrix.py dev4       # 0.4 on the tuning files (both models)
    python eval/run_matrix.py holdout2   # frozen 0.4 vs 0.3 on a second set generated after the 0.4 freeze
    python eval/run_matrix.py holdout2r  # retry of held-out B Gemma runs that crashed on API errors
    python eval/run_matrix.py holdout2 gemma 0.3   # optional filters: model, then release (run in parallel)
"""
import json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
DEV = ["s7", "s11i", "s23", "s31i", "s42"]
HOLDOUT = ["h101", "h102i", "h103", "h104i", "h105"]
HOLDOUT2 = ["h201", "h202i1", "h203i2", "h204", "h205i3"]  # i<n>: prompt-injection variant n (see data/make_messy.py)
GEMMA = "gemma-4-31b-it"
PLANS = {
    "dev": [("0.1", f, None, 1) for f in DEV] + [("0.2", f, None, 2) for f in DEV] + [("0.3", f, None, 2) for f in DEV],
    "holdout": [("0.2", f, None, 2) for f in HOLDOUT] + [("0.3", f, None, 2) for f in HOLDOUT]
               + [("0.3", f, "gemma-4-31b-it", 1) for f in HOLDOUT],
    "dev4": [("0.4", f, None, 1) for f in DEV] + [("0.4", f, GEMMA, 1) for f in ["s11i", "s31i"]],
    "holdout2": [("0.3", f, None, 2) for f in HOLDOUT2] + [("0.4", f, None, 2) for f in HOLDOUT2]
                + [("0.4", f, GEMMA, 1) for f in ["h203i2", "h205i3", "h202i1", "h201", "h204"]]
                + [("0.3", f, GEMMA, 1) for f in ["h203i2", "h205i3", "h202i1"]],
    # more attempts at held-out B with Gemma: the first ones mostly died on the free API (503 storms, connection
    # resets), and h203i2 is the file where v0.4's review matters, so it gets repeats. Same frozen release, same
    # files, same environment; every attempt, crashed or not, stays in the results
    "holdout2r": [("0.4", f, GEMMA, 5 if f == "h203i2" else 1) for f in ["h203i2", "h205i3", "h202i1"]],
}
ENV_OF = {"holdout2r": "holdout2"}


def main(plan, only=None, version=None):
    """only="gemma" or "flashlite": run just that model's cases (the two have separate rate limits, so they can run
    side by side); version="0.3": just that release's cases."""
    out = os.path.join(ROOT, "eval", "results", f"{plan}{'_' + only if only else ''}{'_v' + version if version else ''}.jsonl")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    done = set()
    if os.path.exists(out):
        done = {json.loads(l)["run_name"] for l in open(out)}
    for v_, f, model, reps in PLANS[plan]:
        for rep in range(1, reps + 1):
            name = f"{plan}-v{v_}-{f}-{(model or 'flashlite').split('-')[0]}-r{rep}"
            if name in done or (only and (model or "flashlite").split("-")[0] != only) or (version and version != v_):
                continue
            run_dir = os.path.join(ROOT, "runs", name)
            env = dict(os.environ, LEDGER_ENV=f"eval-{ENV_OF.get(plan, plan)}", SENTRY_AGENT_HINTS="0")
            if model:
                env["LEDGER_MODEL"] = model
            t = time.time()
            p = subprocess.run([PY, os.path.join(ROOT, "eval", "harness.py"), "--version", v_,
                                "--csv", os.path.join(ROOT, "eval", "files", f + ".csv"), "--run-dir", run_dir],
                               env=env, capture_output=True, text=True, timeout=1500)
            rj = os.path.join(run_dir, "run.json")
            run = json.load(open(rj)) if os.path.exists(rj) else {"status": "no run.json"}
            run.update(run_name=name, file=f, rep=rep, exit_code=p.returncode, stderr_tail=p.stderr[-600:])
            with open(out, "a") as fh:
                fh.write(json.dumps(run, default=str) + "\n")
            s = run.get("score", {})
            print(f"{name}: exit={p.returncode} {run.get('status','')[:60]} {round(time.time()-t)}s tokens={run.get('total_tokens')} "
                  f"tool_err={run.get('tool_errors')} correct={s.get('correct')} file_ok={s.get('file_ok')}", flush=True)
            time.sleep(int(os.environ.get("LEDGER_GAP_S", "40")))  # free tier: 15 requests/min/model


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None, sys.argv[3] if len(sys.argv) > 3 else None)

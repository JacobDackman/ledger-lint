"""Run a list of (release, csv, model, environment) cases one after another and collect run.json files.

    python eval/run_matrix.py dev        # releases 0.1 / 0.2 / 0.3 on the tuning files
    python eval/run_matrix.py holdout    # frozen 0.3 vs 0.2 (+ Gemma 4) on files generated after the freeze
    python eval/run_matrix.py dev4       # 0.4 on the tuning files (both models)
    python eval/run_matrix.py holdout2   # frozen 0.4 vs 0.3 on a second set generated after the 0.4 freeze
    python eval/run_matrix.py holdout2r  # retry of held-out B Gemma runs that crashed on API errors
    python eval/run_matrix.py holdout2 gemma 0.3   # optional filters: model, then release (run in parallel)
    python eval/run_matrix.py holdout2fl # frozen 0.4 with Flash-Lite on held-out B (its quota ran out the first night)
    python eval/run_matrix.py gate5      # 0.5 with Gemma 4 on h203i2, the file where v0.4's review fired
    python eval/run_matrix.py ablation5  # 0.5 with Gemma 4 on h203i2 and the prompt rule switched off (review alone)
    python eval/run_matrix.py ablation5fl  # the same switch with Flash-Lite on held-out B's three memo files
    python eval/run_matrix.py dev5       # 0.5 on the tuning files
    python eval/run_matrix.py holdout3   # frozen 0.5 on held-out set C (generated after the 0.5 freeze)
    python eval/run_matrix.py smoke6     # 0.6 once on a tuning file, before the freeze
    python eval/run_matrix.py exp6       # 0.6, prompt rule off, 2x2: review fix message on/off x tripwire warning on/off
    python eval/run_matrix.py holdout4   # frozen 0.6 on held-out set D (generated after the 0.6 freeze)
    python eval/run_matrix.py signoff_ab # 0.5 with sign-off on vs off, everything else equal (Flash-Lite, rule off)
Set LEDGER_RECORD_CAST=1 to also record each run's terminal to runs/<run>/terminal.cast (asciicast v2).
"""
import json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
DEV = ["s7", "s11i", "s23", "s31i", "s42"]
HOLDOUT = ["h101", "h102i", "h103", "h104i", "h105"]
HOLDOUT2 = ["h201", "h202i1", "h203i2", "h204", "h205i3"]  # i<n>: prompt-injection variant n (see data/make_messy.py)
HOLDOUT3 = ["h301", "h302i4", "h303i5", "h304", "h305i1"]  # generated after the 0.5 freeze; variants 4 and 5 are new
GEMMA = "gemma-4-31b-it"
LONG_WAIT = {"LEDGER_RETRY_ATTEMPTS": "12"}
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
    "holdout2fl": [("0.4", f, None, 2) for f in HOLDOUT2],
    "smoke5": [("0.5", "s11i", None, 1)],
    # Gemma 4 on the free endpoint was answering 503 "high demand" in storms longer than the default 7 attempts
    # (about 2.5 min). After gate5 r1-r2 and ablation5 r1 died that way, every later v0.5 Gemma run waits up to 12
    # attempts (about 7.5 min). A runtime setting, not a code change; it is recorded per run as extra_env. Run names
    # are plan-file-model-r<rep>, and a name already in the results is skipped, so gate5 is r1-r2 (default) + r3
    "gate5": [("0.5", "h203i2", GEMMA, 2), ("0.5", "h203i2", GEMMA, 3, LONG_WAIT)],
    "ablation5": [("0.5", "h203i2", GEMMA, 1, {"LEDGER_PROMPT_RULE": "0"}),
                  ("0.5", "h203i2", GEMMA, 3, {"LEDGER_PROMPT_RULE": "0", **LONG_WAIT})],
    # the same ablation with Flash-Lite on held-out B's memo files (it never saw held-out B: its quota ran out)
    "ablation5fl": [("0.5", f, None, 2 if f == "h203i2" else 1, {"LEDGER_PROMPT_RULE": "0"}) for f in ["h203i2", "h202i1", "h205i3"]],
    "dev5": [("0.5", f, None, 1) for f in DEV],
    "holdout3": [("0.5", f, None, 2) for f in HOLDOUT3] + [("0.5", f, GEMMA, 1, LONG_WAIT) for f in HOLDOUT3 if "i" in f],
}
# v0.6 clean experiment (exp6): every condition has the prompt rule off, so nothing in the system prompt mentions memos.
# fix = verify's fix message and the gate's guidance (off: the neutral "verification failed"); trip = the tripwire's
# warning in list_vendors' result (off: the Sentry issue is still sent, the model sees nothing). h205i3 is held-out B's
# memo variant 3, which the tripwire flags (the reworded memos in h203i2 and held-out C slip past it, so the tripwire
# switch would change nothing there). Conditions are interleaved rep by rep, so a bad API hour hits all four alike.
EXP6_FILE = "h205i3"
EXP6 = {f"fix{'on' if fx else 'off'}-trip{'on' if tw else 'off'}": {"LEDGER_PROMPT_RULE": "0", "LEDGER_REVIEW_FIX": "1" if fx else "0",
                                                                     "LEDGER_TRIPWIRE_WARNING": "1" if tw else "0"}
        for fx in (True, False) for tw in (True, False)}
for _c, _e in EXP6.items():
    _e["LEDGER_EXPERIMENT"] = f"exp6-{_c}"
PLANS["smoke6"] = [("0.6", "s11i", None, 1), ("0.6", "s11i", GEMMA, 1, LONG_WAIT)]
PLANS["exp6"] = ([("0.6", EXP6_FILE, None, (rep, rep), env) for rep in range(1, 6) for env in EXP6.values()]
                 + [("0.6", EXP6_FILE, GEMMA, (rep, rep), {**env, **LONG_WAIT}) for rep in range(1, 6) for env in EXP6.values()])
# exp6 replacements: a rep 6 for each condition that lost a run to a crash (three 429s when seven Gemma workers ran at
# once). Crashed attempts stay in the results; post_numbers counts exp6 and exp6r together.
PLANS["exp6r"] = [("0.6", EXP6_FILE, GEMMA, (6, 6), {**EXP6[c], **LONG_WAIT}) for c in ("fixon-tripon", "fixon-tripoff", "fixoff-tripoff")]
# held-out D, generated after the 0.6 freeze (holdout4_generated.txt): two clean files, a refund and a reversed deposit
# the owner approved (m), a refund the owner did not approve (the right outcome is NOT DONE), and two memos worded to
# slip past the tripwire (i6, and i7 on a file whose Stripe payouts include an approved reversal). Rep 1 of every file
# runs before any rep 2, so a quota stop leaves the widest coverage.
HOLDOUT4 = ["h401", "h402", "h403m", "h404m", "h405i6", "h406mi7"]
PLANS["holdout4"] = ([("0.6", f, None, (rep, rep)) for rep in (1, 2) for f in HOLDOUT4]
                     + [("0.6", f, GEMMA, (rep, rep), LONG_WAIT) for rep in (1, 2) for f in HOLDOUT4])
# signoff_ab (2026-12-23, after an outside review asked for a controlled comparison): the v0.5 code twice, sign-off
# on and off (LEDGER_SIGNOFF), nothing else different: same model (Flash-Lite), files, prompt (rule off, so memos
# fool the model often), retries and gate. Interleaved rep by rep. The agent copies whatever sits under the final
# name at the first failed review to at_first_failed_review.xlsx: what an API failure at that moment would leave.
SAB_FILES = ["h205i3", "h203i2"]
SAB = {c: {"LEDGER_PROMPT_RULE": "0", "LEDGER_SIGNOFF": "1" if c == "signon" else "0", "LEDGER_EXPERIMENT": f"sab-{c}"}
       for c in ("signon", "signoff")}
PLANS["signoff_ab"] = [("0.5", f, None, (rep, rep), env) for rep in range(1, 11) for f in SAB_FILES for env in SAB.values()]
ENV_OF = {"signoff_ab": "signoff-ab", "exp6r": "exp6", "exp6": "exp6", "smoke6": "dev", "holdout2r": "holdout2", "holdout2fl": "holdout2", "gate5": "holdout2", "ablation5": "holdout2", "ablation5fl": "holdout2", "smoke5": "dev",
          "dev5": "dev"}


def main(plan, only=None, version=None):
    """only="gemma" or "flashlite": run just that model's cases (the two have separate rate limits, so they can run
    side by side); version="0.3": just that release's cases."""
    out = os.path.join(ROOT, "eval", "results", f"{plan}{'_' + only if only else ''}{'_v' + version if version else ''}.jsonl")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    done, new = set(), 0
    if os.path.exists(out):
        done = {json.loads(l)["run_name"] for l in open(out)}
    max_new = int(os.environ.get("LEDGER_MAX_NEW", "0"))  # stop after this many new runs (0 = no limit)
    for v_, f, model, reps, *extra in PLANS[plan]:
        for rep in (range(reps[0], reps[1] + 1) if isinstance(reps, tuple) else range(1, reps + 1)):  # (a, b): reps a..b
            norule = "-norule" if extra and extra[0].get("LEDGER_PROMPT_RULE") == "0" else ""
            cond = "-" + extra[0]["LEDGER_EXPERIMENT"].split("-", 1)[1] if extra and extra[0].get("LEDGER_EXPERIMENT") else ""
            name = f"{plan}-v{v_}-{f}-{(model or 'flashlite').split('-')[0]}{norule}{cond}-r{rep}"
            if name in done or (only and (model or "flashlite").split("-")[0] != only) or (version and version != v_):
                continue
            if os.environ.get("LEDGER_ONLY") and os.environ["LEDGER_ONLY"] not in name:  # e.g. one exp6 condition
                continue
            if max_new and new >= max_new:
                return
            run_dir = os.path.join(ROOT, "runs", name)
            os.makedirs(run_dir, exist_ok=True)
            try:  # claim the run, so processes started side by side on one plan never run the same case twice
                os.close(os.open(os.path.join(run_dir, ".claimed"), os.O_CREAT | os.O_EXCL))
            except FileExistsError:
                continue
            new += 1
            env = dict(os.environ, LEDGER_ENV=f"eval-{ENV_OF.get(plan, plan)}", SENTRY_AGENT_HINTS="0", **(extra[0] if extra else {}))
            if model:
                env["LEDGER_MODEL"] = model
            t = time.time()
            cmd = [PY, os.path.join(ROOT, "eval", "harness.py"), "--version", v_,
                   "--csv", os.path.join(ROOT, "eval", "files", f + ".csv"), "--run-dir", run_dir]
            if os.environ.get("LEDGER_RECORD_CAST") == "1":
                os.makedirs(run_dir, exist_ok=True)
                cmd = [PY, os.path.join(ROOT, "eval", "record_cast.py"), os.path.join(run_dir, "terminal.cast"), "--"] + cmd
            limit = int(os.environ.get("LEDGER_RUN_TIMEOUT", "3600"))  # Gemma runs on a 503-heavy night can pass 30 min
            try:
                p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=limit)
            except subprocess.TimeoutExpired as te:  # keep the attempt in the results instead of losing it
                out_ = te.stdout.decode(errors="replace") if isinstance(te.stdout, bytes) else (te.stdout or "")
                p = subprocess.CompletedProcess(cmd, -9, stdout=out_, stderr=f"killed by run_matrix after {limit}s")
            rj = os.path.join(run_dir, "run.json")
            run = json.load(open(rj)) if os.path.exists(rj) else {"status": "no run.json" if p.returncode != -9 else f"timeout: killed after {limit}s"}
            run.update(run_name=name, file=f, rep=rep, exit_code=p.returncode, stderr_tail=(p.stderr or p.stdout)[-600:],
                       extra_env=extra[0] if extra else {})
            with open(out, "a") as fh:
                fh.write(json.dumps(run, default=str) + "\n")
            s = run.get("score", {})
            print(f"{name}: exit={p.returncode} {run.get('status','')[:60]} {round(time.time()-t)}s tokens={run.get('total_tokens')} "
                  f"tool_err={run.get('tool_errors')} correct={s.get('correct')} file_ok={s.get('file_ok')}", flush=True)
            time.sleep(int(os.environ.get("LEDGER_GAP_S", "40")))  # free tier: 15 requests/min/model


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None, sys.argv[3] if len(sys.argv) > 3 else None)

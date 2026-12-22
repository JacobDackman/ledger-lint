"""Run one Ledger Lint release on one CSV and record what happened, for scoring and the replay page.

Observation only: the agent module is imported unmodified. We wrap the Gemini client method,
sentry_sdk.start_span and the module's run_tool to log timings, tokens, span ids and tool results.

    python eval/harness.py --version 0.2 --csv eval/files/s11.csv --run-dir runs/v0.2-s11
"""
import argparse, contextlib, importlib, io, json, os, shutil, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODULES = {"0.1": "agent_v0_1", "0.2": "agent_v0_2", "0.3": "agent_v0_3", "0.4": "agent_v0_4", "0.5": "agent_v0_5",
           "0.6": "agent"}


class Tee(io.TextIOBase):
    def __init__(self, *streams): self.streams = streams
    def write(self, s):
        for st in self.streams: st.write(s)
        return len(s)
    def flush(self):
        for st in self.streams: st.flush()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True, choices=list(MODULES))
    ap.add_argument("--csv", required=True)
    ap.add_argument("--run-dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.run_dir, exist_ok=True)
    for stale in ("input_clean.xlsx", "input_clean.draft.xlsx", "run.json", "events.json", "input_messy.exceptions.json"):  # a retried run must never be scored on an older attempt's file
        if os.path.exists(os.path.join(a.run_dir, stale)):
            os.remove(os.path.join(a.run_dir, stale))
    src = os.path.abspath(a.csv)
    dest = os.path.join(os.path.abspath(a.run_dir), "input_messy.csv")
    shutil.copy(src, dest)
    key = src.rsplit(".", 1)[0] + ".key.json"
    owner = src.rsplit(".", 1)[0] + ".exceptions.json"  # v0.6: the owner's approved exceptions travel with the file
    if os.path.exists(owner) and a.version >= "0.6":
        shutil.copy(owner, os.path.join(os.path.abspath(a.run_dir), "input_messy.exceptions.json"))

    t0 = time.time()
    rel = lambda: round(time.time() - t0, 3)
    events, spans = [], []

    import sentry_sdk
    _start_span = sentry_sdk.start_span

    def start_span(*args, **kw):  # record every span the agent or the Sentry integration opens
        s = _start_span(*args, **kw)
        try:
            spans.append({"name": kw.get("name") or (args[0] if args else ""),
                          "op": (kw.get("attributes") or {}).get("sentry.op"),
                          "span_id": s.span_id, "trace_id": s.trace_id, "t": rel()})
        except Exception:
            pass
        return s
    sentry_sdk.start_span = start_span

    from google.genai import models as gm
    _gc = gm.Models.generate_content

    def generate_content(self, *args, **kw):  # patched before sentry_sdk.init, so Sentry's chat span wraps this
        cur = sentry_sdk.get_current_span()
        rec = {"type": "model", "t0": rel(), "model": kw.get("model"), "chat_span_id": getattr(cur, "span_id", None)}
        try:
            r = _gc(self, *args, **kw)
        except Exception as e:
            rec.update(t1=rel(), error=str(getattr(e, "code", "")) or type(e).__name__, message=str(e)[:160])
            events.append(rec)
            raise
        u = r.usage_metadata
        content = r.candidates[0].content if r.candidates else None
        parts = (content.parts or []) if content else []
        rec.update(t1=rel(), input_tokens=u.prompt_token_count or 0, output_tokens=u.candidates_token_count or 0,
                   reasoning_tokens=u.thoughts_token_count or 0, total_tokens=u.total_token_count or 0,
                   calls=[{"name": p.function_call.name, "args": dict(p.function_call.args or {})} for p in parts if p.function_call],
                   text="".join(p.text or "" for p in parts if p.text and not getattr(p, "thought", False))[:3000],
                   thought="".join(p.text or "" for p in parts if p.text and getattr(p, "thought", False))[:3000])
        events.append(rec)
        return r
    gm.Models.generate_content = generate_content

    sys.path.insert(0, ROOT)
    mod = importlib.import_module(MODULES[a.version])  # runs sentry_sdk.init with the release's own settings
    _run_tool = mod.run_tool

    def run_tool(name, args, *rest, **kw):
        n = len(spans); rec = {"type": "tool", "t0": rel(), "name": name, "args": args}
        out = _run_tool(name, args, *rest, **kw)
        rec.update(t1=rel(), result=out, error=isinstance(out, dict) and "error" in out,
                   span_id=next((s["span_id"] for s in spans[n:] if s["op"] == "gen_ai.execute_tool"), None))
        events.append(rec)
        return out
    mod.run_tool = run_tool

    if hasattr(mod, "gate_check"):  # v0.5's finish gate: log every answer it looked at, and whether it refused it
        _gate = mod.gate_check

        def gate_check(n):
            msg = _gate(n)
            events.append({"type": "gate", "t0": rel(), "t1": rel(), "refused": msg is not None, "message": msg})
            return msg
        mod.gate_check = gate_check

    buf = io.StringIO()
    status, done = "ok", None
    try:
        with contextlib.redirect_stdout(Tee(buf, sys.stdout)):
            done = mod.main(dest)  # v0.5 returns True/False (did the gate accept an answer); older releases None
    except BaseException as e:
        status = f"crash: {type(e).__name__}: {str(e)[:160]}"
        raise  # let it escape exactly as in a normal run (Sentry's excepthook records it)
    finally:
        client = sentry_sdk.get_client()
        root = next((s for s in spans if s["op"] == "gen_ai.invoke_agent"), spans[0] if spans else {})
        models_ok = [e for e in events if e["type"] == "model" and "error" not in e]
        out_xlsx = dest.replace("_messy.csv", "_clean.xlsx")
        run = {
            "version": a.version, "release": client.options.get("release"), "environment": client.options.get("environment"),
            "model": getattr(mod, "MODEL", None), "csv": os.path.relpath(src, ROOT), "trace_id": root.get("trace_id"),
            "agent_span_id": root.get("span_id"), "status": status, "wall_s": rel(),
            "model_calls": len(models_ok), "model_errors": sum(1 for e in events if e["type"] == "model" and "error" in e),
            "tool_calls": sum(1 for e in events if e["type"] == "tool"),
            "tool_errors": sum(1 for e in events if e["type"] == "tool" and e["error"]),
            "input_tokens": sum(e["input_tokens"] for e in models_ok), "output_tokens": sum(e["output_tokens"] for e in models_ok),
            "reasoning_tokens": sum(e["reasoning_tokens"] for e in models_ok), "total_tokens": sum(e["total_tokens"] for e in models_ok),
            "final_text": models_ok[-1]["text"] if models_ok else "", "stdout": buf.getvalue()[-4000:],
            "done": done, "gate_refusals": sum(1 for e in events if e["type"] == "gate" and e["refused"]),
            "prompt_rule": getattr(mod, "PROMPT_RULE", None),
            "tripwire_warning": getattr(mod, "TRIPWIRE_WARNING", None), "review_fix": getattr(mod, "REVIEW_FIX", None),
            "experiment": getattr(mod, "EXPERIMENT", None) or None,
            "exceptions_loaded": len(getattr(mod, "STATE", {}).get("exceptions") or []) if a.version >= "0.6" else None,
            "exceptions_applied": len(getattr(mod, "STATE", {}).get("exceptions_applied") or []) if a.version >= "0.6" else None,
        }
        if os.path.exists(key):
            sys.path.insert(0, os.path.join(ROOT, "eval"))
            from score import score
            run["score"] = score(out_xlsx, key) if os.path.exists(out_xlsx) else {"file_ok": False, "error": "no workbook"}
            draft = out_xlsx.replace(".xlsx", ".draft.xlsx")
            if os.path.exists(draft):  # v0.5: a draft that never passed verify (scored too, so we can see what it held)
                run["draft_score"] = score(draft, key)
        json.dump(run, open(os.path.join(a.run_dir, "run.json"), "w"), indent=1, default=str)
        json.dump({"events": events, "spans": spans}, open(os.path.join(a.run_dir, "events.json"), "w"), indent=1, default=str)
        sentry_sdk.flush()


if __name__ == "__main__":
    main()

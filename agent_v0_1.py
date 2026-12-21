"""Ledger Lint: an AI agent that turns a messy bank/card export into a clean,
categorized bookkeeping workbook. Instrumented with Sentry Agent Tracing.

Run:  SENTRY_DSN=... GEMINI_API_KEY=... python agent.py data/transactions_2026_messy.csv
"""
import json, os, re, sys, time, uuid, datetime as dt

import pandas as pd
import sentry_sdk
from sentry_sdk.integrations.google_genai import GoogleGenAIIntegration
from google import genai
from google.genai import types

MODEL = os.environ.get("LEDGER_MODEL", "gemini-3.5-flash-lite")
MAX_STEPS = int(os.environ.get("LEDGER_MAX_STEPS", "12"))
TOKEN_BUDGET = int(os.environ.get("LEDGER_TOKEN_BUDGET", "60000"))

sentry_sdk.init(
    dsn=os.environ["SENTRY_DSN"],
    traces_sample_rate=1.0,
    environment=os.environ.get("LEDGER_ENV", "dev"),
    release=os.environ.get("LEDGER_RELEASE", "ledger-lint@0.1.0"),
    integrations=[GoogleGenAIIntegration()],
)

# --------------------------------------------------------------------------
# Deterministic tools. The model decides *when* and *with what*; Python does
# the arithmetic so numbers are never hallucinated.
# --------------------------------------------------------------------------
STATE = {"df": None, "path": None, "vendor_map": {}}
DATE_FORMATS = ["%m/%d/%Y", "%Y-%m-%d", "%d-%b-%y", "%b %d, %Y", "%m/%d/%y"]


def _parse_date(s):
    s = str(s).strip()
    for f in DATE_FORMATS:
        try:
            return dt.datetime.strptime(s, f).date()
        except ValueError:
            pass
    return None


def _parse_amount(s):
    s = str(s).strip()
    if not s:
        return None
    neg = s.startswith("(") and s.endswith(")") or s.endswith("DR") or s.startswith("-")
    num = re.sub(r"[^0-9.]", "", s)
    if not num:
        return None
    v = float(num)
    return -v if neg else v


def inspect_file(path: str) -> dict:
    """Load a CSV export and report its columns, row count and a few sample rows."""
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    STATE.update(df=df, path=path)
    return {"columns": list(df.columns), "rows": len(df), "sample": df.head(5).to_dict("records")}


def clean_rows() -> dict:
    """Drop blank/footer junk rows, parse every date and amount into a standard form.
    Returns counts and any values that could not be parsed."""
    df = STATE["df"].copy()
    before = len(df)
    df["date"] = df["Date"].map(_parse_date)
    df["amount"] = df["Amount"].map(_parse_amount)
    bad = df[df["date"].isna() | df["amount"].isna()]
    junk = bad[(bad["Description"].str.strip() == "") | bad["Description"].str.upper().eq("TOTAL") | bad["Date"].str.contains("Page", na=False)]
    unparsed = bad.drop(junk.index)
    df = df.drop(bad.index)
    STATE["df"] = df
    return {"rows_before": before, "junk_rows_removed": len(junk), "unparsed_rows": unparsed[["Date", "Description", "Amount"]].to_dict("records"), "rows_after": len(df)}


def dedupe() -> dict:
    """Remove duplicate transactions (same date, amount and description, ignoring case/spacing)."""
    df = STATE["df"]
    key = df["date"].astype(str) + "|" + df["amount"].astype(str) + "|" + df["Description"].str.upper().str.split().str.join(" ")
    dup = key.duplicated()
    STATE["df"] = df[~dup]
    return {"duplicates_removed": int(dup.sum()), "rows_after": int((~dup).sum())}


def list_vendors() -> dict:
    """List the distinct raw bank descriptions that still need a vendor name and category."""
    raw = sorted(STATE["df"]["Description"].str.strip().unique())
    return {"descriptions": [d for d in raw if d not in STATE["vendor_map"]]}


def set_vendor_map(mapping: list[dict]) -> dict:
    """Save vendor names and bookkeeping categories. Each item needs: description (raw text,
    exactly as listed), vendor (clean name), category (one of: Income, Materials & Supplies,
    Fuel & Auto, Software & Subscriptions, Phone & Internet, Meals & Groceries, Other)."""
    allowed = {"Income", "Materials & Supplies", "Fuel & Auto", "Software & Subscriptions", "Phone & Internet", "Meals & Groceries", "Other"}
    known = set(STATE["df"]["Description"].str.strip())
    rejected = []
    for m in mapping:
        d = m.get("description", "").strip()
        if d not in known or m.get("category") not in allowed:
            rejected.append(m)
            continue
        STATE["vendor_map"][d] = (m.get("vendor", d), m["category"])
    return {"saved": len(mapping) - len(rejected), "rejected": rejected, "remaining": len(known - set(STATE["vendor_map"]))}


def write_workbook(output_path: str) -> dict:
    """Write the clean ledger plus a monthly category summary to an .xlsx workbook."""
    df = STATE["df"].copy()
    d = df["Description"].str.strip()
    df["vendor"] = d.map(lambda x: STATE["vendor_map"].get(x, (x, "Uncategorized"))[0])
    df["category"] = d.map(lambda x: STATE["vendor_map"].get(x, (x, "Uncategorized"))[1])
    df["month"] = pd.to_datetime(df["date"]).dt.to_period("M").astype(str)
    ledger = df[["date", "vendor", "category", "amount", "Description", "Memo"]].sort_values("date")
    summary = df.pivot_table(index="category", columns="month", values="amount", aggfunc="sum", fill_value=0).round(2)
    with pd.ExcelWriter(output_path) as xw:
        ledger.to_excel(xw, "Ledger", index=False)
        summary.to_excel(xw, "Monthly by category")
    return {"path": output_path, "rows": len(ledger), "uncategorized": int((df["category"] == "Uncategorized").sum()),
            "net_total": round(float(df["amount"].sum()), 2)}


TOOLS = {f.__name__: f for f in [inspect_file, clean_rows, dedupe, list_vendors, set_vendor_map, write_workbook]}

SYSTEM = """You are Ledger Lint, a careful bookkeeping assistant. Clean the user's transaction export
with the tools: inspect it, clean rows, remove duplicates, then name and categorize EVERY vendor
description (call list_vendors, then set_vendor_map; repeat until remaining is 0), then write the
workbook. Never invent numbers; tools do all arithmetic. Finish with a 3-line summary."""


# --------------------------------------------------------------------------
# Agent loop with explicit Sentry agent spans
# --------------------------------------------------------------------------
def run_tool(name, args):
    with sentry_sdk.start_span(
        name=f"execute_tool {name}",
        attributes={"sentry.op": "gen_ai.execute_tool", "gen_ai.operation.name": "execute_tool",
                    "gen_ai.tool.name": name, "gen_ai.tool.type": "function",
                    "gen_ai.tool.description": (TOOLS[name].__doc__ or "").strip()[:500],
                    "gen_ai.tool.call.arguments": json.dumps(args)[:4000]},
    ) as span:
        try:
            out = TOOLS[name](**args)
        except Exception as e:  # report to Sentry, hand the error back to the model
            sentry_sdk.capture_exception(e)
            span.set_attribute("tool.error", repr(e)[:300])
            out = {"error": repr(e)[:300]}
        span.set_attribute("gen_ai.tool.call.result", json.dumps(out, default=str)[:4000])
        return out


def main(path):
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    out_path = os.path.splitext(path)[0].replace("_messy", "") + "_clean.xlsx"
    contents = [types.Content(role="user", parts=[types.Part(text=f"Clean {path} and write the workbook to {out_path}.")])]
    cfg = types.GenerateContentConfig(system_instruction=SYSTEM, tools=list(TOOLS.values()),
                                      automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                                      temperature=0)
    used = 0
    with sentry_sdk.start_span(
        name="invoke_agent Ledger Lint",
        attributes={"sentry.op": "gen_ai.invoke_agent", "gen_ai.operation.name": "invoke_agent",
                    "gen_ai.agent.name": "Ledger Lint", "gen_ai.request.model": MODEL,
                    "gen_ai.conversation.id": str(uuid.uuid4()), "ledger.input_file": os.path.basename(path)},
    ) as agent_span:
        for step in range(1, MAX_STEPS + 1):
            resp = client.models.generate_content(model=MODEL, contents=contents, config=cfg)
            used += (resp.usage_metadata.total_token_count or 0) if resp.usage_metadata else 0
            cand = resp.candidates[0].content
            contents.append(cand)
            calls = [p.function_call for p in cand.parts or [] if p.function_call]
            if not calls:
                print(resp.text)
                break
            parts = []
            for c in calls:
                print(f"[step {step}] {c.name}({json.dumps(dict(c.args or {}))[:120]})")
                parts.append(types.Part.from_function_response(name=c.name, response={"result": run_tool(c.name, dict(c.args or {}))}))
            contents.append(types.Content(role="user", parts=parts))
            if used > TOKEN_BUDGET:
                sentry_sdk.capture_message(f"Ledger Lint stopped: token budget {TOKEN_BUDGET} exceeded ({used})", level="warning")
                break
        agent_span.set_attribute("gen_ai.usage.total_tokens", used)
        agent_span.set_attribute("ledger.steps", step)
    sentry_sdk.flush()
    print(f"steps={step} tokens={used}")


if __name__ == "__main__":
    main(sys.argv[1])

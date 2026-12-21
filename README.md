# Ledger Lint

An AI agent that turns a messy bank/card export (mixed date formats, `($1,234.00)` vs `381.87 DR` amounts,
re-imported duplicates, footer junk, four spellings of "Amazon") into a clean, categorized bookkeeping workbook.

The model (Gemini 3.5 Flash-Lite) decides *what* to do; deterministic Python tools do every piece of arithmetic,
so numbers are never hallucinated. Every run is traced end to end with **Sentry Agent Tracing**:
`invoke_agent` -> `chat` (tokens, latency, model) -> `execute_tool` (arguments, results, errors).

```bash
pip install -r requirements.txt
python data/make_messy.py            # synthetic, seeded sample data
SENTRY_DSN=... GEMINI_API_KEY=... python agent.py data/transactions_2026_messy.csv
```

`agent_v0_1.py` is the first version, kept for comparison: its traces exposed a false "success" on a corrupt
workbook, a wasted tool call, and crashes on model overload. `agent.py` (v0.2) fixes all three.

All data in this repo is synthetic. Built with AI assistance.

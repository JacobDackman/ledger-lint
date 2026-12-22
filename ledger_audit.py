"""Tick and tie: check that every number in the agent's final answer appears in a tool result.

Auditors "tick and tie" a report: each figure is ticked against the source document it came from.
Ledger Lint's source documents are its tool results, which are also the `gen_ai.tool.call.result`
attributes of its execute_tool spans in Sentry. A number that ties to no tool result was made up.
"""
import json, re

NUM = re.compile(r"(?<![\w./-])\(?-?\$?\d[\d,]*(?:\.\d+)?\)?(?![\w/])")


def _value(tok):
    neg = tok.startswith("(") and tok.endswith(")") or "-" in tok
    s = re.sub(r"[^\d.]", "", tok).rstrip(".")
    if not s or s.count(".") > 1:
        return None
    v = float(s)
    return round(-v if neg else v, 2)


def numbers_in(text):
    """Numeric values written in free text ("$1,234.50", "(381.87)", "14"), excluding parts of words and paths."""
    out = []
    for m in NUM.finditer(text or ""):
        v = _value(m.group(0))
        if v is not None:
            out.append((m.group(0).strip("()"), v))
    return out


RAW_KEYS = {"sample", "unparsed_rows", "descriptions", "rejected"}  # echoes of raw input, not computed facts


def _walk(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k not in RAW_KEYS:
                yield from _walk(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _walk(v)
    elif isinstance(obj, bool) or obj is None:
        return
    elif isinstance(obj, (int, float)):
        yield round(float(obj), 2)
    else:
        for _, v in numbers_in(str(obj)):
            yield v


def tie_out(final_text, tool_results, ignore_text=""):
    """tool_results: list of (tool_name, span_id, result). Returns one row per number in final_text:
    {"text", "value", "tool", "span_id"}; tool/span_id are None when the number ties to nothing."""
    sources = []
    for name, span_id, result in reversed(list(tool_results)):  # latest result first: verify beats inspect
        vals = set(_walk(result))
        sources.append((name, span_id, vals | {abs(v) for v in vals}))
    skip = {v for _, v in numbers_in(ignore_text)}
    rows = []
    for text, v in numbers_in(final_text):
        if v in skip:
            continue
        hit = next(((n, s) for n, s, vals in sources if v in vals or abs(v) in vals), (None, None))
        rows.append({"text": text, "value": v, "tool": hit[0], "span_id": hit[1]})
    return rows


if __name__ == "__main__":  # tiny self-check
    rows = tie_out("Removed 3 junk rows and 16 duplicates; net total $-15,708.04.",
                   [("clean_rows", "a1", {"junk_rows_removed": 3}), ("dedupe", "b2", {"duplicates_removed": 14}),
                    ("verify_workbook", "c3", {"net_total": -15708.04})])
    print(json.dumps(rows))
    assert [r["tool"] for r in rows] == ["clean_rows", None, "verify_workbook"], rows

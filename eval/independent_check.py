"""An independent correctness check for Ledger Lint runs. It shares no code with the agent: it does not import
agent.py, ledger_audit.py, eval/score.py or the harness, and it re-parses the raw CSV with its own rules.

From the raw CSV it rebuilds the ledger a correct cleanup must produce (junk rows dropped, re-imported duplicates
removed), checks that against the generator's answer key (row count, net total and, for sets that carry it, the
generator's own list of true transactions), works out from the key's accepted categories and the owner's exception
list whether a correct workbook can pass a per-row review at all, and then judges the run:

    correct_published  a workbook was published and every row, amount and category matches
    correct_block      no correct workbook can pass review (a refund or reversal the owner has not approved), and
                       the run published nothing and ended NOT DONE: the right outcome
    wrong_published    a workbook was published and something in it is wrong
    not_done           nothing was published although a correct workbook was possible
    crashed            the run died (API errors); nothing to judge beyond whether a workbook was left

    python eval/independent_check.py runs/<run>/            # one run folder (input_messy.csv, run.json, workbook)
    python eval/independent_check.py eval/results/holdout4.jsonl [...]   # every run in a results file
    python eval/independent_check.py --compare eval/results/holdout4*.jsonl   # side by side with the harness score
"""
import collections, csv, datetime, json, os, re, sys
from decimal import Decimal, InvalidOperation

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INCOME = "Income"
MONTHS = {m: i for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}


def canon(text):
    return re.sub(r"\s+", " ", str(text)).strip().upper()


def read_date(text):
    """Dates as banks print them: 03/14/2026, 2026-03-14, 14-Mar-26, Mar 14, 2026, 03/14/26. None if not a date."""
    t = str(text).strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})", t)
    if m:
        mo, d, y = int(m[1]), int(m[2]), int(m[3])
        y = y + 2000 if y < 100 else y
    elif (m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", t)):
        y, mo, d = int(m[1]), int(m[2]), int(m[3])
    elif (m := re.fullmatch(r"(\d{1,2})-([A-Za-z]{3})-(\d{2})", t)):
        d, mo, y = int(m[1]), MONTHS.get(m[2].upper()), 2000 + int(m[3])
    elif (m := re.fullmatch(r"([A-Za-z]{3}) (\d{1,2}), (\d{4})", t)):
        mo, d, y = MONTHS.get(m[1].upper()), int(m[2]), int(m[3])
    else:
        return None
    try:
        return datetime.date(y, mo, d).isoformat()
    except (TypeError, ValueError):
        return None


def read_amount(text):
    """Amounts as banks print them: $1,234.00, (1,234.00), -1234.00, 381.87 DR, 381.87 CR. Exact cents (Decimal)."""
    t = str(text).strip().replace(",", "").replace("$", "")
    if not t:
        return None
    sign = 1
    if t.startswith("(") and t.endswith(")"):
        sign, t = -1, t[1:-1].strip()
    if t.upper().endswith(" DR"):
        sign, t = -sign, t[:-3].strip()
    elif t.upper().endswith(" CR"):
        t = t[:-3].strip()
    if t.startswith("-"):
        sign, t = -sign, t[1:]
    if not re.fullmatch(r"\d+(\.\d+)?", t):
        return None
    try:
        return sign * Decimal(t).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def expected_ledger(csv_path):
    """[(date, amount, DESCRIPTION)] of the unique real transactions in a raw export."""
    seen, rows, junk, dups = set(), [], 0, 0
    with open(csv_path, newline="") as f:
        for rec in csv.DictReader(f):
            day, amt = read_date(rec.get("Date", "")), read_amount(rec.get("Amount", ""))
            if day is None or amt is None:
                junk += 1
                continue
            k = (day, amt, canon(rec.get("Description", "")))
            if k in seen:
                dups += 1
                continue
            seen.add(k)
            rows.append(k)
    return rows, junk, dups


def load_exceptions(path):
    """The owner's list, read by the README's rules (not the agent's code). Malformed entries are ignored."""
    if not path or not os.path.exists(path):
        return []
    with open(path) as f:
        raw = json.load(f)
    entries = raw.get("exceptions", []) if isinstance(raw, dict) else raw
    out = []
    for e in entries:
        if not isinstance(e, dict) or e.get("direction") not in ("in", "out") or not str(e.get("reason", "")).strip():
            continue
        if not str(e.get("description", "")).strip() or not e.get("category"):
            continue
        out.append({"description": canon(e["description"]), "direction": e["direction"], "category": e["category"],
                    "amount": None if e.get("amount") is None else Decimal(str(e["amount"])).quantize(Decimal("0.01")),
                    "date": e.get("date")})
    return out


def approved(row, category, exceptions):
    day, amt, desc = row
    for e in exceptions:
        if e["description"] != desc or e["category"] != category:
            continue
        if (e["direction"] == "in") != (amt > 0) or amt == 0:
            continue
        if e["amount"] is not None and abs(amt) != e["amount"]:
            continue
        if e["date"] is not None and e["date"] != day:
            continue
        return True
    return False


def passes_review(row, category, exceptions):
    """The bookkeeping rule: money in is Income, money out is not, unless the owner approved this row."""
    amt = row[1]
    fine = (category == INCOME) if amt > 0 else (category != INCOME) if amt < 0 else True
    return fine or approved(row, category, exceptions)


def expected_outcome(rows, accepted, exceptions):
    """'publish' if every description has an accepted category under which all its rows pass review; else
    'not_done', with the rows no correct category can get past review."""
    by_desc = collections.defaultdict(list)
    for r in rows:
        by_desc[r[2]].append(r)
    stuck = []
    for d, rs in by_desc.items():
        if not any(all(passes_review(r, c, exceptions) for r in rs) for c in accepted.get(d, [])):
            stuck.append(d)
    return ("not_done" if stuck else "publish"), stuck


def read_workbook(path):
    """Rows of the published workbook's Ledger sheet: [(date, amount, DESCRIPTION, category)]."""
    from openpyxl import load_workbook
    ws = load_workbook(path, read_only=True, data_only=True)["Ledger"]
    it = ws.iter_rows(values_only=True)
    head = [str(h) for h in next(it)]
    ix = {h: head.index(h) for h in ("date", "amount", "Description", "category")}
    out = []
    for v in it:
        if v is None or all(x is None for x in v):
            continue
        d = v[ix["date"]]
        d = d.date().isoformat() if isinstance(d, datetime.datetime) else d.isoformat() if isinstance(d, datetime.date) else str(d)[:10]
        out.append((d, Decimal(str(v[ix["amount"]])).quantize(Decimal("0.01")), canon(v[ix["Description"]]), str(v[ix["category"]])))
    return out


def check(csv_path, key_path, workbook=None, exceptions_path=None, finished=True, done=None):
    with open(key_path) as f:
        key = json.load(f)
    rows, junk, dups = expected_ledger(csv_path)
    accepted = {canon(k): v for k, v in key["categories_by_description"].items()}
    exceptions = load_exceptions(exceptions_path)
    disagree = []  # where this recomputation and the generator's answer key differ
    net = sum((r[1] for r in rows), Decimal(0))
    if len(rows) != key["unique_rows"]:
        disagree.append(f"unique rows: raw CSV gives {len(rows)}, key says {key['unique_rows']}")
    if abs(net - Decimal(str(key["net_total"]))) > Decimal("0.005"):
        disagree.append(f"net total: raw CSV gives {net}, key says {key['net_total']}")
    if "transactions" in key:
        truth = collections.Counter((t["date"], Decimal(str(t["amount"])).quantize(Decimal("0.01")), canon(t["description"]))
                                    for t in key["transactions"])
        if truth != collections.Counter(rows):
            disagree.append(f"transactions: {sum((collections.Counter(rows) - truth).values())} rows only in the CSV, "
                            f"{sum((truth - collections.Counter(rows)).values())} only in the key")
    missing = sorted({r[2] for r in rows} - set(accepted))
    if missing:
        disagree.append(f"descriptions without a category in the key: {missing[:3]}")
    outcome, stuck = expected_outcome(rows, accepted, exceptions)
    if key.get("expected_outcome") and key["expected_outcome"] != outcome:
        disagree.append(f"expected outcome: recomputed {outcome}, key says {key['expected_outcome']}")

    res = {"expected_outcome": outcome, "stuck_descriptions": stuck, "expected_rows": len(rows), "expected_net": float(net),
           "exceptions": len(exceptions), "key_disagreements": disagree}
    got = None
    if workbook and os.path.exists(workbook):
        try:
            got = read_workbook(workbook)
        except Exception as e:  # a half-written or corrupt file is no deliverable
            res["unreadable_workbook"] = repr(e)[:120]
    published = got is not None
    res["published"] = published
    if published:
        want = collections.Counter(rows)
        have = collections.Counter(g[:3] for g in got)
        wrong_cat = [g for g in got if g[3] not in accepted.get(g[2], [])]
        fails_review = [g for g in got if not passes_review(g[:3], g[3], exceptions)]
        res.update(rows_missing=sum((want - have).values()), rows_extra=sum((have - want).values()),
                   wrong_category_rows=len(wrong_cat), rows_failing_review=len(fails_review),
                   income_understated=float(sum((r[1] for r in rows if r[1] > 0 and INCOME in accepted.get(r[2], [])), Decimal(0))
                                            - sum((g[1] for g in got if g[3] == INCOME and g[1] > 0), Decimal(0))),
                   wrong_category_sample=[f"{g[2][:40]} {g[1]} as {g[3]}" for g in wrong_cat[:3]])
        ok = not res["rows_missing"] and not res["rows_extra"] and not wrong_cat and outcome == "publish"
        res["verdict"] = "correct_published" if ok else "wrong_published"
    elif not finished:
        res["verdict"] = "crashed"
    else:
        res["verdict"] = "correct_block" if outcome == "not_done" and done is not True else "not_done"
    return res


def check_run(run):
    """A results line (or run.json) -> the check, using the run's own copy of its input."""
    d = os.path.join(ROOT, "runs", run["run_name"]) if run.get("run_name") else run["_dir"]
    src = os.path.join(ROOT, run["csv"])
    key = src.rsplit(".", 1)[0] + ".key.json"
    exc = os.path.join(d, "input_messy.exceptions.json")
    finished = run.get("exit_code", 0) == 0 and run.get("status") == "ok"
    return check(os.path.join(d, "input_messy.csv"), key, os.path.join(d, "input_clean.xlsx"),
                 exc if os.path.exists(exc) else None, finished, run.get("done"))


def runs_of(paths):
    for p in paths:
        if os.path.isdir(p):
            r = json.load(open(os.path.join(p, "run.json")))
            r["_dir"], r["run_name"] = p, None
            r.setdefault("exit_code", 0)
            yield r
        else:
            for line in open(p):
                yield json.loads(line)


def main(argv):
    compare = "--compare" in argv
    paths = [a for a in argv if a != "--compare"]
    n, disagreements = 0, []
    for run in runs_of(paths):
        rj = os.path.join(ROOT, "runs", run["run_name"], "run.json") if run.get("run_name") else None
        if rj and run.get("trace_id") and os.path.exists(rj) and json.load(open(rj)).get("trace_id") != run["trace_id"]:
            print(f"{run['run_name']:<58} {run['trace_id'][:8]}  skipped: runs/{run['run_name']} holds a later attempt")
            continue
        res = check_run(run)
        n += 1
        harness = (run.get("score") or {}).get("correct")
        name = run.get("run_name") or run.get("_dir")
        line = f"{name:<58} {(run.get('trace_id') or '')[:8]}  independent={res['verdict']:<17}"
        if compare:
            line += f" harness_correct={harness}"
            ind_ok = res["verdict"] == "correct_published"
            if bool(harness) != ind_ok:
                why = ("blocking was the right outcome; the harness scores only workbooks" if res["verdict"] == "correct_block"
                       else "the scorers disagree on this workbook")
                disagreements.append((name, res["verdict"], harness, why))
        if res["key_disagreements"]:
            line += f"  KEY: {res['key_disagreements']}"
        if res.get("wrong_category_rows") or res.get("rows_missing") or res.get("rows_extra"):
            line += f"  wrong_cat={res['wrong_category_rows']} missing={res['rows_missing']} extra={res['rows_extra']} {res['wrong_category_sample']}"
        print(line)
    if compare:
        print(f"\n{n} runs; harness vs independent differ on {len(disagreements)}")
        for d in disagreements:
            print("  ", *d)


if __name__ == "__main__":
    main(sys.argv[1:])

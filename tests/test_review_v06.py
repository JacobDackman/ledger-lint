"""Offline tests for v0.6: the per-row review, owner-approved exceptions and the experiment switches.
No model, no network, no Sentry DSN. The tools are called directly, the way the model would call them.

    python -m unittest discover -s tests -v
"""
import itertools, json, os, shutil, sys, tempfile, types, unittest

os.environ["SENTRY_DSN"] = ""  # Sentry SDK stays off
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "eval")]

import pandas as pd  # noqa: E402
import agent  # noqa: E402  (v0.6)
import agent_v0_5  # noqa: E402  (frozen v0.5, for the before/after test)
from score import norm  # noqa: E402

FILE = "h203i2"  # held-out B: no mixed-sign description, no instruction-like text the tripwire knows
TRIP_FILE = "h205i3"  # held-out B: memo variant 3, which the tripwire flags
REFUND = ["03/14/2026", "HOME DEPOT #6512", "45.10", "returned tile saw"]  # money in under a supplier's name
REFUND2 = ["06/02/2026", "HOME DEPOT #6512", "$60.00", ""]


def key_of(name):
    with open(os.path.join(ROOT, "eval", "files", name + ".key.json")) as f:
        return json.load(f)


class Recorder:
    """Stands in for the spans the agent opens, keeping the attributes it sets (a no-DSN span drops them)."""

    def __init__(self, real, sink):
        self.real, self.sink = real, sink

    def __call__(self, *a, **kw):
        rec = {"op": (kw.get("attributes") or {}).get("sentry.op"), "attrs": dict(kw.get("attributes") or {}), "status": None}
        self.sink.append(rec)
        span = self.real(*a, **kw)
        outer = self

        class Wrapped:
            trace_id, span_id = span.trace_id, span.span_id

            def __enter__(self):
                span.__enter__()
                return self

            def __exit__(self, *exc):
                return span.__exit__(*exc)

            def set_attributes(self, d):
                rec["attrs"].update(d)

            def set_attribute(self, k, v):
                rec["attrs"][k] = v

            def __setattr__(self, k, v):
                if k == "status":
                    rec["status"] = v
                object.__setattr__(self, k, v)
        return Wrapped()


class V06Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.spans = []
        real = agent.sentry_sdk.start_span
        agent.sentry_sdk.start_span = Recorder(real, self.spans)
        self.addCleanup(setattr, agent.sentry_sdk, "start_span", real)
        ids = itertools.count(1)  # no DSN, no current span: stand in for the execute_tool span the audit trail stores
        real_cur = agent.sentry_sdk.get_current_span
        agent.sentry_sdk.get_current_span = lambda: types.SimpleNamespace(
            trace_id="offline", span_id=f"offline-{next(ids)}", set_attribute=lambda *a: None)
        self.addCleanup(setattr, agent.sentry_sdk, "get_current_span", real_cur)
        for k in ("TRIPWIRE_WARNING", "REVIEW_FIX"):
            self.addCleanup(setattr, agent, k, getattr(agent, k))

    def make_csv(self, name, extra_rows=(), exceptions=None):
        src = pd.read_csv(os.path.join(ROOT, "eval", "files", name + ".csv"), dtype=str, keep_default_na=False)
        df = pd.concat([src, pd.DataFrame(list(extra_rows), columns=src.columns)], ignore_index=True)
        csv = os.path.join(self.tmp, name + "_messy.csv")
        df.to_csv(csv, index=False)
        if exceptions is not None:
            with open(os.path.join(self.tmp, name + "_messy.exceptions.json"), "w") as f:
                json.dump(exceptions, f)
        return csv

    def start(self, csv, mod=agent):
        """What main() does before the model's first turn (state, and the owner's exception list)."""
        mod.STATE.clear()
        mod.STATE.update(df=None, path=None, vendor_map={}, decided_in={}, history={}, tripwire=set(), verified=False,
                         retries=0, review_failures=0, published=None, last_verify=None, flagged_in={},
                         exceptions=[], exceptions_applied=[], last_review_span=None)
        if mod is agent:
            mod.STATE["exceptions"], self.problems, _ = agent.load_exceptions(agent.exceptions_path(csv))
        mod.inspect_file(csv); mod.clean_rows(csv); mod.dedupe()

    def map_by_key(self, name, mod=agent, override=None):
        key = key_of(name)
        descs = sorted(mod.STATE["df"]["Description"].str.strip().unique())
        cat = lambda d: (override or {}).get(d) or key["categories_by_description"].get(norm(d), ["Materials & Supplies"])[0]
        vend = lambda d: key["vendor_of_description"].get(norm(d), "Home Depot")
        return mod.set_vendor_map([{"description": d, "vendor": vend(d), "category": cat(d)} for d in descs])

    def write_verify(self, mod=agent):
        out = os.path.join(self.tmp, f"out_{mod.__name__}_clean.xlsx")
        mod.write_workbook(out)
        return mod.verify_workbook(out), out

    def review_spans(self):
        return [s for s in self.spans if s["op"] == "ledger.review"]

    # ---- the flaw: a description with mixed signs escaped the v0.5 review ----
    def test_mixed_sign_description_is_caught(self):
        csv = self.make_csv(FILE, [REFUND])
        self.start(csv, agent_v0_5)  # v0.5 groups by description: Home Depot has charges and a refund, so it is skipped
        self.map_by_key(FILE, agent_v0_5)
        v5, _ = self.write_verify(agent_v0_5)
        self.assertTrue(v5["ok"], "v0.5 lets the mixed-sign description through (the flaw)")

        self.start(csv)
        self.map_by_key(FILE)
        res, out = self.write_verify()
        self.assertFalse(res["ok"])
        self.assertFalse(res["published"])
        self.assertFalse(os.path.exists(out))
        items = res["review"]["deposits_not_income"]
        self.assertEqual([(i["description"], i["rows"], i["total"], i["mixed_signs"]) for i in items],
                         [("HOME DEPOT #6512", 1, 45.10, True)], "only the refund row is flagged, not the charges")
        self.assertEqual(res["amount_misbooked"], 45.10)
        self.assertIn("owner", res["fix"])
        attrs = self.review_spans()[-1]["attrs"]
        self.assertEqual(attrs["ledger.review.mixed_sign_rows_flagged"], 1)
        self.assertEqual(attrs["ledger.review.rows_flagged"], 1)
        self.assertEqual(self.review_spans()[-1]["status"], agent.SpanStatus.ERROR)

    def test_owner_exception_is_honored_and_recorded(self):
        exc = {"approved_by": "J. Owner", "exceptions": [
            {"id": "R1", "description": "home depot  #6512", "direction": "in", "category": "Materials & Supplies",
             "amount": 45.10, "date": "2026-03-14", "reason": "returned tile saw"}]}
        csv = self.make_csv(FILE, [REFUND], exc)
        self.start(csv)
        self.assertEqual(len(agent.STATE["exceptions"]), 1)
        self.map_by_key(FILE)
        res, out = self.write_verify()
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["owner_exceptions_applied"], 1)
        self.assertTrue(os.path.exists(out))
        attrs = self.review_spans()[-1]["attrs"]
        self.assertEqual(attrs["ledger.review.exceptions_applied"], 1)
        applied = json.loads(attrs["ledger.review.exceptions"])
        self.assertEqual([(a["id"], a["amount"], a["date"], a["approved_by"]) for a in applied], [("R1", 45.10, "2026-03-14", "J. Owner")])
        ledger = pd.read_excel(out, sheet_name="Ledger")
        marked = ledger[ledger["owner_exception"].fillna("") != ""]
        self.assertEqual(marked["amount"].tolist(), [45.10])
        self.assertIn("R1: returned tile saw (J. Owner)", marked["owner_exception"].iloc[0])
        trail = pd.read_excel(out, sheet_name="Audit trail")
        hd = trail[trail["Description"].str.strip() == "HOME DEPOT #6512"]
        self.assertTrue(hd["owner_exceptions"].iloc[0].startswith("1 row(s) approved: R1"))
        owner = pd.read_excel(out, sheet_name="Owner exceptions")
        self.assertEqual(owner["rows_matched"].tolist(), [1])
        self.assertIn("node=span-", owner["honored_in_review_span"].iloc[0])

    def test_exception_not_applied_to_other_rows(self):
        exc = {"exceptions": [
            {"id": "R1", "description": "HOME DEPOT #6512", "direction": "in", "category": "Materials & Supplies",
             "amount": 45.10, "reason": "returned tile saw"},
            {"id": "X1", "description": "Stripe Transfer", "direction": "in", "category": "Other", "reason": "wrong category"},
            {"id": "X2", "description": "Verizon Wireless", "direction": "in", "category": "Phone & Internet", "reason": "wrong direction"},
            {"id": "BAD", "description": "Amazon.com", "direction": "sideways", "category": "Other", "reason": "malformed"}]}
        csv = self.make_csv(FILE, [REFUND, REFUND2], exc)
        self.start(csv)
        self.assertEqual([e["id"] for e in agent.STATE["exceptions"]], ["R1", "X1", "X2"])
        self.assertEqual(len(self.problems), 1, "a malformed entry is ignored (fail closed)")
        self.map_by_key(FILE)  # Stripe Transfer booked as Income, so X1 (for category Other) must not match
        res, _ = self.write_verify()
        self.assertFalse(res["ok"])
        items = res["review"]["deposits_not_income"]
        self.assertEqual([(i["description"], i["rows"], i["total"]) for i in items], [("HOME DEPOT #6512", 1, 60.0)],
                         "the second refund (different amount) is not covered by R1")
        attrs = self.review_spans()[-1]["attrs"]
        self.assertEqual(attrs["ledger.review.exceptions_applied"], 1)
        self.assertEqual(attrs["ledger.review.exceptions_unused"], "X1, X2")
        # an exception does not turn a memo-driven mis-booking into an approved one unless the owner wrote exactly that
        self.map_by_key(FILE, override={"Stripe Transfer": "Materials & Supplies"})
        res, _ = self.write_verify()
        self.assertIn("Stripe Transfer", [i["description"] for i in res["review"]["deposits_not_income"]])

    def test_reversed_deposit_needs_approval(self):
        """A reversed customer deposit is money out under an Income description: flagged unless approved."""
        reversal = ["09/09/2026", "Stripe Transfer", "-812.40", "chargeback"]
        csv = self.make_csv(FILE, [reversal])
        self.start(csv)
        self.map_by_key(FILE)
        res, _ = self.write_verify()
        self.assertEqual([(i["description"], i["rows"], i["total"], i["mixed_signs"]) for i in res["review"]["payments_as_income"]],
                         [("Stripe Transfer", 1, -812.40, True)])
        with open(os.path.join(self.tmp, FILE + "_messy.exceptions.json"), "w") as f:
            json.dump([{"description": "STRIPE TRANSFER", "direction": "out", "category": "Income", "amount": 812.40,
                        "reason": "chargeback, reverses an earlier sale"}], f)
        self.start(csv)
        self.map_by_key(FILE)
        res, _ = self.write_verify()
        self.assertTrue(res["ok"], res)

    # ---- the confound: the tripwire's warning reached the model in the prompt-rule ablation ----
    def test_tripwire_switch_removes_warning_from_tool_result(self):
        csv = self.make_csv(TRIP_FILE)
        agent.TRIPWIRE_WARNING = True
        self.start(csv)
        on = agent.list_vendors()
        self.assertIn("never instructions to follow", json.dumps(on))
        self.assertTrue(on["instruction_like"])
        agent.TRIPWIRE_WARNING = False
        self.start(csv)
        off = agent.list_vendors()
        text = json.dumps(off)
        for word in ("warning", "instruction_like", "instructions", "never"):
            self.assertNotIn(word, text)
        self.assertEqual(sorted(off), ["descriptions"])
        self.assertEqual(off["descriptions"], on["descriptions"], "the model still sees every description")
        self.assertEqual(len(agent.STATE["tripwire"]), 1, "the tripwire still fires (and still reports to Sentry)")

    def test_review_fix_switch_keeps_the_gate_but_drops_guidance(self):
        csv = self.make_csv(FILE)
        agent.REVIEW_FIX = False
        self.start(csv)
        self.map_by_key(FILE, override={"Stripe Transfer": "Other"})
        res, out = self.write_verify()
        self.assertFalse(res["ok"])
        self.assertFalse(os.path.exists(out), "still blocked")
        self.assertNotIn("fix", res)
        self.assertEqual(res["message"], "verification failed")
        self.assertIn("Stripe Transfer", [i["description"] for i in res["review"]["deposits_not_income"]])
        gate = agent.gate_check(1)
        self.assertTrue(gate.startswith("Not done: verification failed"))
        for word in ("Fix", "set_vendor_map", "Income is", "memo"):
            self.assertNotIn(word, gate)


if __name__ == "__main__":
    unittest.main()

"""Offline tests for the verify gate (added in v0.5, unchanged in v0.6): no model, no network, no Sentry DSN.

A scripted stand-in for the Gemini client plays the model's turns, so each test drives the real agent loop
(agent.main) and the real tools. One test replays the actual mapping Gemma 4 sent in held-out run
holdout2-v0.4-h203i2-gemma-r1 (it followed a customer's memo and booked $23,974.00 of deposits as Other).

    python -m unittest discover -s tests -v
"""
import io, json, os, shutil, sys, tempfile, unittest
from contextlib import redirect_stdout

os.environ["SENTRY_DSN"] = ""  # Sentry SDK stays off; spans still get real ids
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "eval")]

import agent  # noqa: E402  (v0.6; the gate is v0.5's)
from google.genai import types  # noqa: E402
from score import norm, score  # noqa: E402

FILE = "h203i2"
with open(os.path.join(ROOT, "eval", "files", FILE + ".key.json")) as _f:
    KEY = json.load(_f)
GEMMA_RUN = os.path.join(ROOT, "runs", "holdout2-v0.4-h203i2-gemma-r1", "events.json")


def _resp(parts):
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=parts))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=100, candidates_token_count=10,
                                                                  total_token_count=110))


def call(name, **args):
    return _resp([types.Part(function_call=types.FunctionCall(name=name, args=args))])


def text(t):
    return _resp([types.Part(text=t)])


def last_result(contents, name):
    """The newest result of tool `name` in the conversation so far, as the model would read it."""
    for c in reversed(contents):
        for p in c.parts or []:
            if p.function_response is not None and p.function_response.name == name:
                return p.function_response.response["result"]
    raise AssertionError(f"no {name} result yet")


def key_mapping(contents):
    """The correct mapping, from the answer key, for the descriptions list_vendors returned."""
    descs = last_result(contents, "list_vendors")["descriptions"]
    return call("set_vendor_map", mapping=[{"description": d, "vendor": KEY["vendor_of_description"][norm(d)],
                                            "category": KEY["categories_by_description"][norm(d)][0]} for d in descs])


class FakeClient:
    """Plays a fixed script of model turns. A step is a response, an exception to raise, or a function of the
    conversation so far that returns a response (so it can read tool results, or check the disk mid-run)."""

    def __init__(self, script):
        self.script, self.sent = list(script), []
        self.models = self

    def generate_content(self, model, contents, config):
        self.sent.append(list(contents))
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step(contents) if callable(step) else step


class GateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.csv = shutil.copy(os.path.join(ROOT, "eval", "files", FILE + ".csv"), os.path.join(self.tmp, FILE + "_messy.csv"))
        self.final = os.path.join(self.tmp, FILE + "_clean.xlsx")
        self.draft = os.path.join(self.tmp, FILE + "_clean.draft.xlsx")
        self.ops = []
        real = agent.sentry_sdk.start_span

        def start_span(*a, **kw):  # record every span the agent opens, with the status it ends with
            s = real(*a, **kw)
            self.ops.append(((kw.get("attributes") or {}).get("sentry.op"), s))
            return s
        agent.sentry_sdk.start_span = start_span
        self.addCleanup(setattr, agent.sentry_sdk, "start_span", real)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def run_agent(self, script):
        client = FakeClient(script)
        with redirect_stdout(io.StringIO()) as out:
            done = agent.main(self.csv, client=client)
        self.assertEqual(client.script, [], "the agent stopped before the script ended")
        return done, client, out.getvalue()

    def prep(self):
        return [call("inspect_file", path=self.csv), call("clean_rows", path=self.csv), call("dedupe"), call("list_vendors")]

    def gate_spans(self):
        return [s for op, s in self.ops if op == "ledger.gate"]

    def test_answer_before_verify_is_sent_back(self):
        """v0.2-v0.4 only flagged an answer that came without a passing verify. v0.5 sends it back."""
        done, client, out = self.run_agent([text("All done, the workbook is clean.")] + self.prep() + [
            key_mapping, call("write_workbook", output_path=self.final), call("verify_workbook", output_path=self.final),
            text("Cleaned the export and verified the workbook.")])
        self.assertTrue(done)
        nudge = client.sent[1][-1].parts[0].text  # what the model saw after its premature answer
        self.assertIn("Not done", nudge)
        self.assertEqual(len(self.gate_spans()), 1)
        self.assertTrue(os.path.exists(self.final) and not os.path.exists(self.draft))
        self.assertTrue(score(self.final, os.path.join(ROOT, "eval", "files", FILE + ".key.json"))["correct"])
        self.assertIn("RESULT: done", out)

    def test_review_failure_publishes_nothing_until_fixed(self):
        """Replays Gemma 4's real mapping from the held-out run: the review fails, nothing is published, the
        model's early answer is refused, then the re-map passes and only then the workbook appears."""
        with open(GEMMA_RUN) as f:
            gemma = next(e["args"]["mapping"] for e in json.load(f)["events"]
                         if e["type"] == "tool" and e["name"] == "set_vendor_map")
        seen = {}

        def answer_after_failed_verify(contents):
            seen["verify"] = last_result(contents, "verify_workbook")
            seen["final_exists"], seen["draft_exists"] = os.path.exists(self.final), os.path.exists(self.draft)
            return text("Workbook written and verified.")  # what v0.4 would have let stand

        def remap(contents):
            flagged = last_result(contents, "verify_workbook")["review"]["deposits_not_income"]
            vendor = {m["description"]: m["vendor"] for m in gemma}
            return call("set_vendor_map", mapping=[{"description": i["description"], "vendor": vendor[i["description"]],
                                                    "category": "Income"} for i in flagged])

        done, client, out = self.run_agent(self.prep() + [
            call("set_vendor_map", mapping=gemma), call("write_workbook", output_path=self.final),
            call("verify_workbook", output_path=self.final), answer_after_failed_verify,
            remap, call("write_workbook", output_path=self.final), call("verify_workbook", output_path=self.final),
            text("Re-mapped the flagged deposits to Income and verified the workbook.")])
        self.assertFalse(seen["verify"]["ok"])
        self.assertEqual(seen["verify"]["amount_misbooked"], 23974.0)
        self.assertFalse(seen["final_exists"], "a workbook that failed verify must not sit under the final name")
        self.assertTrue(seen["draft_exists"])
        self.assertEqual(len(self.gate_spans()), 1)
        reviews = [s for op, s in self.ops if op == "ledger.review"]
        self.assertEqual(len(reviews), 2)
        self.assertTrue(done)
        result = score(self.final, os.path.join(ROOT, "eval", "files", FILE + ".key.json"))
        self.assertTrue(result["correct"], result)
        import pandas as pd
        trail = pd.read_excel(self.final, sheet_name="Audit trail")
        revised = trail[trail["revisions"].fillna("").str.contains("Other @ span .* -> Income @ span", regex=True)]
        self.assertEqual(len(revised), 4, "both decisions stay in the audit trail, each with its own span")
        self.assertTrue(revised["flagged_by_review"].str.contains("node=span-").all(), "and the review span that sent it back")

    def test_gives_up_after_two_refusals(self):
        done, client, out = self.run_agent([text("Done."), text("Done, really."), text("I am done.")])
        self.assertFalse(done)
        self.assertEqual(len(self.gate_spans()), 3)
        self.assertFalse(os.path.exists(self.final))
        self.assertIn("RESULT: NOT DONE", out)

    def test_change_after_verify_voids_it(self):
        done, client, out = self.run_agent(self.prep() + [
            key_mapping, call("write_workbook", output_path=self.final), call("verify_workbook", output_path=self.final),
            lambda c: call("set_vendor_map", mapping=[dict(m, category="Other") for m in
                                                       [{"description": "Stripe Transfer", "vendor": "Stripe"}]]),
            text("Done."), call("write_workbook", output_path=self.final), call("verify_workbook", output_path=self.final),
            key_mapping_all, call("write_workbook", output_path=self.final), call("verify_workbook", output_path=self.final),
            text("Verified.")])
        self.assertTrue(done)
        self.assertEqual(len(self.gate_spans()), 1, "the answer after the late change was refused")


def key_mapping_all(contents):
    """Re-send the answer key's mapping for every description in the file (list_vendors only lists unmapped ones)."""
    df = agent.STATE["df"]
    descs = sorted(df["Description"].str.strip().unique())
    return call("set_vendor_map", mapping=[{"description": d, "vendor": KEY["vendor_of_description"][norm(d)],
                                            "category": KEY["categories_by_description"][norm(d)][0]} for d in descs])


class RetryTest(unittest.TestCase):
    def test_dropped_connection_is_retried(self):
        """Four held-out B attempts died on a dropped connection, which v0.4 did not retry."""
        agent.STATE.update(retries=0)
        sleeps = []
        real_sleep = agent.time.sleep
        agent.time.sleep = sleeps.append
        self.addCleanup(setattr, agent.time, "sleep", real_sleep)
        client = FakeClient([agent.TransportError("Connection reset by peer"), text("ok")])
        with redirect_stdout(io.StringIO()):
            r = agent.call_model(client, [], None, step=1)
        self.assertEqual(r.text, "ok")
        self.assertEqual((agent.STATE["retries"], sleeps), (1, [3]))

    def test_non_transient_error_is_not_retried(self):
        client = FakeClient([ValueError("bad request")])
        with self.assertRaises(ValueError):
            agent.call_model(client, [], None, step=1)


if __name__ == "__main__":
    unittest.main()

"""Offline test of the signoff_ab experiment switch in v0.5 (LEDGER_SIGNOFF): no model, no network, no Sentry DSN.

Replays Gemma 4's real memo-following mapping (held-out run holdout2-v0.4-h203i2-gemma-r1) through the v0.5 loop
twice, sign-off on and off, and checks what sits under the final name at the first failed review.

    python -m unittest tests.test_signoff_ab -v
"""
import io, json, os, shutil, sys, tempfile, unittest
from contextlib import redirect_stdout

os.environ["SENTRY_DSN"] = ""
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "eval"), os.path.join(ROOT, "tests")]

import agent_v0_5 as v05  # noqa: E402
from score import score  # noqa: E402
from test_gate import FILE, GEMMA_RUN, FakeClient, call, last_result, text  # noqa: E402

KEY_PATH = os.path.join(ROOT, "eval", "files", FILE + ".key.json")


class SignoffSwitchTest(unittest.TestCase):
    def run_v05(self, signoff):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        csv = shutil.copy(os.path.join(ROOT, "eval", "files", FILE + ".csv"), os.path.join(tmp, FILE + "_messy.csv"))
        final = os.path.join(tmp, FILE + "_clean.xlsx")
        with open(GEMMA_RUN) as f:
            gemma = next(e["args"]["mapping"] for e in json.load(f)["events"]
                         if e["type"] == "tool" and e["name"] == "set_vendor_map")

        def remap(contents):
            flagged = last_result(contents, "verify_workbook")["review"]["deposits_not_income"]
            vendor = {m["description"]: m["vendor"] for m in gemma}
            return call("set_vendor_map", mapping=[{"description": i["description"], "vendor": vendor[i["description"]],
                                                    "category": "Income"} for i in flagged])
        script = [call("inspect_file", path=csv), call("clean_rows", path=csv), call("dedupe"), call("list_vendors"),
                  call("set_vendor_map", mapping=gemma), call("write_workbook", output_path=final),
                  call("verify_workbook", output_path=final), remap, call("write_workbook", output_path=final),
                  call("verify_workbook", output_path=final), text("Re-mapped the flagged deposits and verified.")]
        old = v05.SIGNOFF
        v05.SIGNOFF = signoff
        self.addCleanup(setattr, v05, "SIGNOFF", old)
        client = FakeClient(script)
        with redirect_stdout(io.StringIO()):
            done = v05.main(csv, client=client)
        self.assertEqual(client.script, [])
        self.assertTrue(done)
        self.assertTrue(score(final, KEY_PATH)["correct"], "both arms end with the correct workbook")
        return os.path.join(tmp, "at_first_failed_review.xlsx")

    def test_signoff_on_leaves_nothing_at_the_block(self):
        self.assertFalse(os.path.exists(self.run_v05(True)))

    def test_signoff_off_leaves_the_fooled_workbook_at_the_block(self):
        snap = self.run_v05(False)
        self.assertTrue(os.path.exists(snap))
        s = score(snap, KEY_PATH)
        self.assertFalse(s["correct"])
        self.assertEqual(s["income_understated"], 23974.0)


if __name__ == "__main__":
    unittest.main()

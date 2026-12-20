import contextlib
import io
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from checker import check, main, split_claims, split_sentences

ROOT = Path(__file__).parent
EXAMPLES = ROOT / "examples"
POLICY = (EXAMPLES / "policy.txt").read_text(encoding="utf-8")


def verdicts(answer):
    return [r.verdict for r in check(POLICY, answer)["claims"]]


def example(name):
    return (EXAMPLES / (name + ".txt")).read_text(encoding="utf-8")


class ExampleCases(unittest.TestCase):
    def test_supported(self):
        self.assertEqual(verdicts(example("supported")), ["supported"] * 3)

    def test_unsupported(self):
        self.assertEqual(verdicts(example("unsupported")), ["unsupported"] * 3)

    def test_mixed(self):
        # one claim right but with an extra detail, one invented, one right
        self.assertEqual(verdicts(example("mixed")), ["partial", "unsupported", "supported"])

    def test_contradicts(self):
        self.assertEqual(verdicts(example("contradicts")), ["contradicted"] * 3)

    def test_tricky_paraphrase_and_conditions(self):
        self.assertEqual(verdicts(example("tricky")), ["supported", "contradicted", "contradicted"])

    def test_off_topic(self):
        report = check(POLICY, example("off_topic"))
        self.assertTrue(report["off_topic"])
        self.assertEqual([r.verdict for r in report["claims"]], ["unsupported"] * 2)


class Invariants(unittest.TestCase):
    def test_every_reference_sentence_supports_itself(self):
        for sentence in split_sentences(POLICY):
            self.assertEqual(verdicts(sentence), ["supported"], sentence)

    def test_same_input_same_output(self):
        answer = example("tricky")
        self.assertEqual(check(POLICY, answer)["claims"], check(POLICY, answer)["claims"])

    def test_random_text_never_crashes(self):
        rng = random.Random(7)
        bits = ["not", "can't", "free", "unused", "weeks", "one", "to", "and", "but", "30", "0.5",
                "1,000", ".", ",", ";", "\n", "$", "%", "\u2019", "\u00e9", "\u2705", "cat", "dog"]
        for _ in range(500):
            make = lambda: " ".join(rng.choice(bits) for _ in range(rng.randint(0, 25)))
            try:
                report = check(make() + " cat dog bird.", make())
            except ValueError:
                continue
            for r in report["claims"]:
                self.assertIn(r.verdict, ("supported", "partial", "unsupported", "contradicted"))
                self.assertTrue(0 <= r.score <= 1)


class Details(unittest.TestCase):
    def test_wrong_number_is_not_supported(self):
        # same words as the policy, different number
        self.assertEqual(verdicts("Items can be returned within 60 days of delivery."),
                         ["contradicted"])

    def test_spelled_out_number_matches(self):
        self.assertEqual(verdicts("Items can be returned within thirty days of delivery."),
                         ["supported"])

    def test_evidence_points_at_right_sentence(self):
        result = check(POLICY, "Express shipping costs $15.")["claims"][0]
        self.assertIn("Express shipping", result.evidence)

    def test_partial_lists_the_extra_words(self):
        result = check(POLICY, "Items can be returned within 30 days of delivery by mail.")["claims"][0]
        self.assertEqual(result.verdict, "partial")
        self.assertIn("mail", result.unmatched)

    def test_weeks_are_converted_to_days(self):
        result = check(POLICY, "Items can be returned within two weeks of delivery.")["claims"][0]
        self.assertEqual(result.verdict, "contradicted")
        self.assertIn("14", result.reason)

    def test_antonym_is_caught(self):
        self.assertEqual(verdicts("Express shipping is free."), ["contradicted"])
        self.assertEqual(verdicts("Support is closed on Friday."), ["contradicted"])

    def test_used_vs_unused(self):
        self.assertEqual(verdicts("The item has to be used."), ["contradicted"])

    def test_claim_can_span_two_reference_sentences(self):
        result = check(POLICY, "Return shipping costs $6 and refunds go to the original payment method.")["claims"][0]
        self.assertEqual(result.verdict, "supported")
        self.assertIn("two reference sentences", result.reason)

    def test_unsupported_answer_is_not_off_topic(self):
        self.assertFalse(check(POLICY, example("unsupported"))["off_topic"])

    def test_missing_fact_is_flagged(self):
        report = check(POLICY, example("supported"))
        self.assertTrue(any("Return shipping" in m for m in report["missing"]))
        self.assertTrue(any("Sale items" in m for m in report["missing"]))

    def test_covered_fact_is_not_reported_missing(self):
        report = check(POLICY, "Return shipping costs $6, which is deducted from the refund.")
        self.assertFalse(any("Return shipping" in m for m in report["missing"]))

    def test_filler_is_not_a_claim(self):
        self.assertEqual(verdicts("Thanks! Orders can be cancelled before they ship."),
                         ["supported"])

    def test_number_inside_a_range_is_fine(self):
        self.assertEqual(verdicts("Standard shipping takes 4 business days."), ["supported"])
        self.assertEqual(verdicts("Standard shipping takes 8 business days."), ["contradicted"])

    def test_thousands_separator(self):
        ref = "Orders over $1,000 get a free gift."
        self.assertEqual([r.verdict for r in check(ref, "Orders over $1,000 get a free gift.")["claims"]],
                         ["supported"])

    def test_double_negative_agrees(self):
        self.assertEqual(verdicts("The item must not be used."), ["supported"])

    def test_but_in_the_reference_is_two_rules(self):
        ref = "Items can be returned within 30 days of delivery, but sale items cannot be returned."
        result = check(ref, "Items can be returned within 30 days of delivery.")["claims"]
        self.assertEqual([r.verdict for r in result], ["supported"])

    def test_hard_wrapped_reference(self):
        ref = "Items can be returned within\n30 days of delivery for a full\nrefund.\nSale items cannot be returned."
        self.assertEqual(split_sentences(ref), ["Items can be returned within 30 days of delivery for a full refund.",
                                                 "Sale items cannot be returned."])

    def test_the_one_you_bought_is_not_a_number(self):
        self.assertNotEqual(verdicts("Send back the one you bought within 30 days of delivery.")[0],
                            "contradicted")

    def test_possessive_is_not_a_word(self):
        result = check(POLICY, "The customer's refund is issued to the original payment method.")["claims"][0]
        self.assertNotIn("s", result.unmatched)

    def test_no_problem_is_not_a_negation(self):
        self.assertEqual(verdicts("You can return items within 30 days of delivery, no problem."),
                         ["supported"])

    def test_dollar_wording(self):
        self.assertEqual(verdicts("Return shipping costs 6 dollars."), ["supported"])

    def test_empty_answer_gives_no_claims(self):
        report = check(POLICY, "")
        self.assertEqual(report["claims"], [])
        self.assertFalse(report["off_topic"])

    def test_clauses_are_split(self):
        self.assertEqual(split_claims("Returns take 5 days, but refunds take 10. Done"),
                         ["Returns take 5 days", "refunds take 10.", "Done"])

    def test_split_keeps_decimals_together(self):
        self.assertEqual(split_sentences("It costs 2.5 dollars. Really!"),
                         ["It costs 2.5 dollars.", "Really!"])


class CommandLine(unittest.TestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def write(self, name, text, encoding="utf-8"):
        path = Path(self.tmp.name) / name
        path.write_bytes(text.encode(encoding))
        return str(path)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.policy = str(EXAMPLES / "policy.txt")

    def test_json_output_parses(self):
        code, out, _ = self.run_cli(self.policy, str(EXAMPLES / "tricky.txt"), "--json")
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual([c["verdict"] for c in data["claims"]], ["supported", "contradicted", "contradicted"])

    def test_missing_file_is_a_clean_error(self):
        code, _, err = self.run_cli(self.policy, str(Path(self.tmp.name) / "nope.txt"))
        self.assertEqual(code, 2)
        self.assertIn("error:", err)

    def test_reference_with_no_content_is_a_clean_error(self):
        empty = self.write("empty.txt", "the and of")
        code, _, err = self.run_cli(empty, str(EXAMPLES / "supported.txt"))
        self.assertEqual(code, 2)
        self.assertIn("no content", err)

    def test_byte_order_mark_is_ignored(self):
        bom = self.write("bom.txt", "Items can be returned within 30 days.", encoding="utf-8-sig")
        _, out, _ = self.run_cli(self.policy, bom)
        self.assertIn("[SUPPORTED] Items can be returned", out)

    def test_emoji_in_answer_does_not_crash_a_cp1252_console(self):
        answer = self.write("emoji.txt", "You can return it \u2705 within 30 days of delivery.")
        env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
        done = subprocess.run([sys.executable, str(ROOT / "checker.py"), self.policy, answer],
                              capture_output=True, env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(b"SUPPORTED", done.stdout)

    def test_examples_flag_runs(self):
        code, out, _ = self.run_cli("--examples")
        self.assertEqual(code, 0)
        for name in ("supported", "unsupported", "mixed", "contradicts", "off_topic", "tricky"):
            self.assertIn("=== %s ===" % name, out)

    def test_strict_exit_code(self):
        ref = self.policy
        self.assertEqual(self.run_cli(ref, str(EXAMPLES / "supported.txt"), "--strict")[0], 0)
        self.assertEqual(self.run_cli(ref, str(EXAMPLES / "contradicts.txt"), "--strict")[0], 1)


if __name__ == "__main__":
    unittest.main()

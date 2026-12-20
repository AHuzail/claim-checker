import contextlib
import io
import unittest
from pathlib import Path

from checker import check, main, split_claims, split_sentences

EXAMPLES = Path(__file__).parent / "examples"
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
        # the sentence is split at ", and": the return window is right, the pickup is invented
        self.assertEqual(verdicts(example("mixed")), ["supported", "unsupported", "supported"])

    def test_contradicts(self):
        self.assertEqual(verdicts(example("contradicts")), ["contradicted"] * 3)

    def test_tricky_paraphrase_and_conditions(self):
        self.assertEqual(verdicts(example("tricky")), ["supported", "contradicted", "contradicted"])

    def test_off_topic(self):
        report = check(POLICY, example("off_topic"))
        self.assertTrue(report["off_topic"])
        self.assertEqual([r.verdict for r in report["claims"]], ["unsupported"] * 2)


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

    def test_strict_exit_code(self):
        ref = str(EXAMPLES / "policy.txt")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main([ref, str(EXAMPLES / "supported.txt"), "--strict"]), 0)
            self.assertEqual(main([ref, str(EXAMPLES / "contradicts.txt"), "--strict"]), 1)

    def test_missing_fact_is_flagged(self):
        report = check(POLICY, example("supported"))
        self.assertTrue(any("Return shipping" in m for m in report["missing"]))

    def test_filler_is_not_a_claim(self):
        self.assertEqual(verdicts("Thanks! Orders can be cancelled before they ship."),
                         ["supported"])

    def test_clauses_are_split(self):
        self.assertEqual(split_claims("Returns take 5 days, but refunds take 10. Done"),
                         ["Returns take 5 days", "refunds take 10.", "Done"])

    def test_split_keeps_decimals_together(self):
        self.assertEqual(split_sentences("It costs 2.5 dollars. Really!"),
                         ["It costs 2.5 dollars.", "Really!"])


if __name__ == "__main__":
    unittest.main()

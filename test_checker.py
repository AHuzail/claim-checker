import unittest
from pathlib import Path

from checker import check, split_sentences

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
        # first sentence is right but adds a pickup service nobody mentioned
        self.assertEqual(verdicts(example("mixed")), ["partial", "supported"])

    def test_contradicts(self):
        self.assertEqual(verdicts(example("contradicts")), ["contradicted"] * 3)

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
        result = check(POLICY, example("mixed"))["claims"][0]
        self.assertIn("collect", result.unmatched)

    def test_missing_fact_is_flagged(self):
        report = check(POLICY, example("supported"))
        self.assertTrue(any("Return shipping" in m for m in report["missing"]))

    def test_filler_is_not_a_claim(self):
        self.assertEqual(verdicts("Thanks! Orders can be cancelled before they ship."),
                         ["supported"])

    def test_split_keeps_decimals_together(self):
        self.assertEqual(split_sentences("It costs 2.5 dollars. Really!"),
                         ["It costs 2.5 dollars.", "Really!"])


if __name__ == "__main__":
    unittest.main()

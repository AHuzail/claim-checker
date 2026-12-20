"""Check which parts of an answer are backed by a reference document.

Usage:
    python checker.py reference.txt answer.txt
    python checker.py reference.txt answer.txt --json
    python checker.py --examples

The answer is split into sentences (the "claims"). Each claim is compared to
the sentences of the reference by shared content words, and numbers and
negations are checked separately so "60 days" doesn't pass for "30 days".
"""

import argparse
import json
import re
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path

STOPWORDS = set("""
a an the and or but if so of to in on at by for from with within into onto
is are was were be been being am do does did have has had
it its this that these those they them their we us our you your i my me he she his her
will would can could should may might must shall
as than then there here also just very all any every each some more most other
what which who whom when where how why about over under up out
""".split())

NEGATIONS = {"not", "no", "never", "cannot", "without", "non", "none"}

NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "fourteen": 14,
    "thirty": 30, "sixty": 60, "ninety": 90,
}

# words that make a reference sentence a "hard" fact an answer shouldn't skip
RESTRICTION_WORDS = {"must", "only", "cannot", "not", "never", "final"}

SUPPORTED_AT = 0.8
PARTIAL_AT = 0.5
SAME_TOPIC_AT = 0.4   # below this we don't trust a number/negation comparison
ON_TOPIC_AT = 0.2


@dataclass
class Sentence:
    text: str
    words: dict          # stem -> the word as written
    numbers: set
    negated: bool


@dataclass
class ClaimResult:
    claim: str
    verdict: str         # supported | partial | unsupported | contradicted
    score: float
    evidence: str = ""
    reason: str = ""
    unmatched: list = field(default_factory=list)


def split_sentences(text):
    parts = re.split(r"(?<=[.!?])\s+|\n+|;\s*", text.strip())
    out = []
    for p in parts:
        p = re.sub(r"^\s*(?:[-*]|\d+[.)])\s+", "", p).strip()
        if p:
            out.append(p)
    return out


def stem(word):
    for suffix in ("ing", "ed", "s"):
        if word.endswith(suffix) and not word.endswith("ss") and len(word) - len(suffix) >= 3:
            word = word[:-len(suffix)]
            break
    if len(word) >= 4 and word[-1] == word[-2]:
        word = word[:-1]
    if len(word) >= 5 and word[-1] in "ey":
        word = word[:-1]
    return word


def analyse(text):
    lowered = text.lower().replace("n't", " not ")
    tokens = re.findall(r"[a-z]+|\d+(?:\.\d+)?", lowered)
    words, numbers, negated = {}, set(), False
    for tok in tokens:
        if tok[0].isdigit():
            numbers.add(float(tok))
        elif tok in NUMBER_WORDS:
            numbers.add(float(NUMBER_WORDS[tok]))
        elif tok in NEGATIONS:
            negated = True
        elif tok not in STOPWORDS:
            words[stem(tok)] = tok
    return Sentence(text, words, numbers, negated)


def overlap(claim, ref):
    if not claim.words:
        return 0.0
    return len(claim.words.keys() & ref.words.keys()) / len(claim.words)


def fmt_nums(nums):
    return ", ".join(str(int(n)) if n == int(n) else str(n) for n in sorted(nums))


def judge(claim, refs):
    # best reference sentence: highest word overlap, then most shared numbers
    best_i = max(
        range(len(refs)),
        key=lambda i: (overlap(claim, refs[i]), len(claim.numbers & refs[i].numbers)),
    )
    ref = refs[best_i]
    score = overlap(claim, ref)
    unmatched = [claim.words[s] for s in claim.words if s not in ref.words]

    result = ClaimResult(claim.text, "unsupported", round(score, 2), ref.text, "", unmatched)
    if score < ON_TOPIC_AT:
        result.evidence = ""
        result.reason = "nothing in the reference covers this"
        return result, best_i

    if score >= SAME_TOPIC_AT:
        if claim.negated != ref.negated:
            result.verdict = "contradicted"
            result.reason = "reference says the opposite (negation differs)"
            return result, best_i
        if claim.numbers and ref.numbers and not claim.numbers <= ref.numbers:
            result.verdict = "contradicted"
            result.reason = "number differs: answer says %s, reference says %s" % (
                fmt_nums(claim.numbers), fmt_nums(ref.numbers))
            return result, best_i

    if score >= SUPPORTED_AT:
        extra = claim.numbers - ref.numbers
        if extra:
            result.verdict = "partial"
            result.reason = "number %s is not in the reference" % fmt_nums(extra)
        else:
            result.verdict = "supported"
    elif score >= PARTIAL_AT:
        result.verdict = "partial"
        result.reason = "part of the claim is not in the reference"
    else:
        result.reason = "only loosely related to the reference"
    return result, best_i


def missing_facts(refs, answer, covered):
    """Reference sentences with hard facts (numbers, restrictions) on the same
    topic as the answer that no claim touched."""
    out = []
    for i, ref in enumerate(refs):
        if i in covered:
            continue
        raw = set(re.findall(r"[a-z]+", ref.text.lower()))
        is_hard = bool(ref.numbers) or bool(raw & RESTRICTION_WORDS) or ref.negated
        if is_hard and len(ref.words.keys() & answer.words.keys()) >= 2:
            out.append(ref.text)
    return out


def check(reference, answer):
    refs = [analyse(s) for s in split_sentences(reference)]
    refs = [r for r in refs if r.words or r.numbers]
    if not refs:
        raise ValueError("reference has no content")

    claims = []
    for text in split_sentences(answer):
        c = analyse(text)
        if len(c.words) >= 2 or (c.words and c.numbers):  # skip "Thanks!" and the like
            claims.append(c)

    results, covered = [], set()
    for c in claims:
        r, idx = judge(c, refs)
        results.append(r)
        if r.score >= SAME_TOPIC_AT:
            covered.add(idx)

    all_answer = analyse(answer)
    return {
        "claims": results,
        "missing": missing_facts(refs, all_answer, covered),
        "off_topic": bool(results) and all(r.score < ON_TOPIC_AT for r in results),
    }


def render(report):
    lines = []
    for r in report["claims"]:
        lines.append("[%s] %s" % (r.verdict.upper(), r.claim))
        if r.reason:
            lines.append("    why: %s" % r.reason)
        if r.verdict in ("partial", "unsupported") and r.unmatched:
            lines.append("    not found in reference: %s" % ", ".join(r.unmatched))
        if r.evidence:
            lines.append("    closest reference: %s" % r.evidence)
    counts = {}
    for r in report["claims"]:
        counts[r.verdict] = counts.get(r.verdict, 0) + 1
    summary = ", ".join("%d %s" % (n, v) for v, n in sorted(counts.items()))
    lines.append("")
    lines.append("%d claims: %s" % (len(report["claims"]), summary or "none"))
    if report["off_topic"]:
        lines.append("This answer looks off topic for the reference.")
    if report["missing"]:
        lines.append("Possibly left out:")
        for m in report["missing"]:
            lines.append("  - %s" % m)
    return "\n".join(lines)


def to_json(report):
    return json.dumps(
        {
            "claims": [asdict(r) for r in report["claims"]],
            "missing": report["missing"],
            "off_topic": report["off_topic"],
        },
        indent=2,
    )


def run_examples():
    folder = Path(__file__).parent / "examples"
    reference = (folder / "policy.txt").read_text(encoding="utf-8")
    for path in sorted(folder.glob("*.txt")):
        if path.name == "policy.txt":
            continue
        print("=== %s ===" % path.stem)
        print(render(check(reference, path.read_text(encoding="utf-8"))))
        print()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check an answer against a reference document.")
    parser.add_argument("reference", nargs="?", help="path to the reference text")
    parser.add_argument("answer", nargs="?", help="path to the answer text")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    parser.add_argument("--examples", action="store_true", help="run every file in examples/")
    args = parser.parse_args(argv)

    if args.examples:
        run_examples()
        return 0
    if not args.reference or not args.answer:
        parser.error("give a reference file and an answer file, or use --examples")

    reference = Path(args.reference).read_text(encoding="utf-8")
    answer = Path(args.answer).read_text(encoding="utf-8")
    report = check(reference, answer)
    print(to_json(report) if args.json else render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())

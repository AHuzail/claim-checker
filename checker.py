"""Check which parts of an answer are backed by a reference document.

Usage:
    python checker.py reference.txt answer.txt
    python checker.py reference.txt answer.txt --json
    python checker.py reference.txt answer.txt --strict
    python checker.py --examples

The answer is cut into claims (sentences, then clauses joined by "but" or
", and"). Each claim is matched against the reference by weighted word overlap,
where rare words count for more than words the document repeats everywhere.
Numbers, negation, antonyms and "used"/"unused" style flips are checked
separately so a claim with the right words but the wrong meaning is caught.
"""

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path

import lexicon

SUPPORTED_AT = 0.8
PARTIAL_AT = 0.5
SAME_TOPIC_AT = 0.4   # below this we don't trust a number/negation comparison
ON_TOPIC_AT = 0.2
PAIR_GAIN = 0.1       # two joined reference sentences must beat one by this much
PAIRED_SUPPORTED_AT = 0.75  # slightly looser: two sentences rarely line up as neatly as one
MISSING_TOPIC_AT = 0.3
OFF_TOPIC_BELOW = 0.1  # share of the answer's words that appear anywhere in the reference

CLAUSE_BREAK = re.compile(r",\s+(?:and|but|while|although)\s+|\s+but\s+", re.I)
NUM = r"\d+(?:\.\d+)?"
WEEKS = re.compile(r"\b(%s|%s)[\s-]*weeks?\b" % (NUM, "|".join(lexicon.NUMBER_WORDS)))
WEEK_RANGE = re.compile(r"\b(%s)\s*(?:to|-)\s*(%s)[\s-]*weeks?\b" % (NUM, NUM))
RANGE = re.compile(r"\b(%s)\s*(?:to|-|through)\s*(%s)\b" % (NUM, NUM))
ONE_UNIT = re.compile(r"\bone(?=[\s-]+(?:day|week|month|year|hour|business|dollar))")


@dataclass
class Sentence:
    text: str
    words: dict          # stem -> the word as written
    numbers: set
    negated: bool
    flipped: set         # stems written with a prefix like "un-"
    ranges: list = field(default_factory=list)   # (low, high) from "3 to 5"

    @property
    def polarity(self):
        # "must be unused" and "must not be used" say the same thing
        return self.negated != (len(self.flipped) % 2 == 1)

    def has_number(self, n):
        return n in self.numbers or any(lo <= n <= hi for lo, hi in self.ranges)


@dataclass
class ClaimResult:
    claim: str
    verdict: str         # supported | partial | unsupported | contradicted
    score: float
    evidence: str = ""
    reason: str = ""
    unmatched: list = field(default_factory=list)


def split_sentences(text):
    # undo hard line wraps: a line that stops mid-sentence and the next one continues it
    text = re.sub(r"(?<![.!?:;\n])[ \t]*\n(?=[a-z]|\d+\s)", " ", text)
    parts = re.split(r"(?<=[.!?])\s+|\n+|;\s*", text.strip())
    out = []
    for p in parts:
        p = re.sub(r"^\s*(?:[-*]|\d+[.)])\s+", "", p).strip()
        if p:
            out.append(p)
    return out


def split_claims(text):
    claims = []
    for sentence in split_sentences(text):
        claims.extend(c.strip() for c in CLAUSE_BREAK.split(sentence) if c.strip())
    return claims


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


def _week_range_to_days(match):
    return " %g to %g days " % (float(match.group(1)) * 7, float(match.group(2)) * 7)


def _weeks_to_days(match):
    raw = match.group(1)
    value = float(raw) if raw[0].isdigit() else lexicon.NUMBER_WORDS[raw]
    return " %g days " % (value * 7)


def analyse(text):
    low = text.lower().replace("\u2019", "'")
    low = low.replace("can't", "cannot").replace("won't", "will not").replace("n't", " not ")
    for phrase in lexicon.IGNORED:
        low = low.replace(phrase, " ")
    for phrase, replacement in lexicon.PHRASES.items():
        low = low.replace(phrase, replacement)
    low = re.sub(r"(?<=\d),(?=\d{3}\b)", "", low)          # 1,000 -> 1000
    low = ONE_UNIT.sub("1", low)
    low = WEEK_RANGE.sub(_week_range_to_days, low)
    low = WEEKS.sub(_weeks_to_days, low)
    ranges = [(float(a), float(b)) for a, b in RANGE.findall(low) if float(a) < float(b)]

    words, numbers, flipped, negated = {}, set(), set(), False
    for tok in re.findall(r"[a-z]+|\d+(?:\.\d+)?", low):
        if tok[0].isdigit():
            numbers.add(float(tok))
        elif tok in lexicon.NUMBER_WORDS:
            numbers.add(float(lexicon.NUMBER_WORDS[tok]))
        elif tok in lexicon.NEGATIONS:
            negated = True
        elif tok not in lexicon.STOPWORDS and len(tok) > 1:   # len check drops the "s" of "customer's"
            was_flipped = tok in lexicon.PREFIXED
            tok = lexicon.PREFIXED.get(tok, tok)
            tok = lexicon.SYNONYMS.get(tok, tok)
            s = stem(tok)
            words[s] = tok
            if was_flipped:
                flipped.add(s)
    return Sentence(text, words, numbers, negated, flipped, ranges)


def join(a, b):
    return Sentence(a.text + " " + b.text, {**a.words, **b.words}, a.numbers | b.numbers,
                    a.negated or b.negated, a.flipped | b.flipped, a.ranges + b.ranges)


def make_weights(refs):
    """Rare words in the reference weigh more; unseen words weigh the most."""
    df = {}
    for r in refs:
        for s in r.words:
            df[s] = df.get(s, 0) + 1
    n = len(refs)
    return lambda s: math.log(1 + n / df.get(s, 0.5))


def overlap(claim, ref, weight):
    total = sum(weight(s) for s in claim.words)
    if not total:
        return 0.0
    return sum(weight(s) for s in claim.words if s in ref.words) / total


def fmt_nums(nums):
    return ", ".join(str(int(n)) if n == int(n) else str(n) for n in sorted(nums))


ANTONYM_MAP = {}
for _a, _b in lexicon.ANTONYMS:
    ANTONYM_MAP.setdefault(stem(_a), set()).add(stem(_b))
    ANTONYM_MAP.setdefault(stem(_b), set()).add(stem(_a))


def lexical_conflict(claim, ref):
    """A word in the claim that the reference says the opposite of."""
    for s, word in claim.words.items():
        if s in ref.words and (s in claim.flipped or s in ref.flipped):
            claim_says = (s in claim.flipped) != claim.negated
            ref_says = (s in ref.flipped) != ref.negated
            if claim_says != ref_says:
                return "answer says '%s' but the reference says the opposite" % word
        if s not in ref.words:
            for other in ANTONYM_MAP.get(s, ()):
                if other in ref.words:
                    return "answer says '%s' but the reference says '%s'" % (word, ref.words[other])
    return ""


def judge(claim, refs, weight):
    scores = [overlap(claim, r, weight) for r in refs]
    best_i = max(range(len(refs)),
                 key=lambda i: (scores[i], len(claim.numbers & refs[i].numbers)))
    ref, score = refs[best_i], scores[best_i]
    covered, paired = {best_i}, False

    # the claim may be spread over two neighbouring reference sentences
    if score < SUPPORTED_AT:
        pairs = [(overlap(claim, join(refs[i], refs[i + 1]), weight), i) for i in range(len(refs) - 1)]
        pair_score, i = max(pairs, default=(0.0, 0))
        if pair_score >= score + PAIR_GAIN:
            ref, score, covered, paired = join(refs[i], refs[i + 1]), pair_score, {i, i + 1}, True

    unmatched = [w for s, w in claim.words.items() if s not in ref.words]
    result = ClaimResult(claim.text, "unsupported", round(score, 2), ref.text, "", unmatched)
    if score < ON_TOPIC_AT:
        result.evidence = ""
        result.reason = "nothing in the reference covers this"
        return result, covered

    if score >= SAME_TOPIC_AT:
        if not paired and claim.polarity != ref.polarity:
            result.verdict = "contradicted"
            result.reason = lexical_conflict(claim, ref) or "reference says the opposite (negation differs)"
            return result, covered
        wrong = {n for n in claim.numbers if not ref.has_number(n)}
        if wrong and ref.numbers:
            result.verdict = "contradicted"
            result.reason = "number differs: answer says %s, reference says %s" % (
                fmt_nums(claim.numbers), fmt_nums(ref.numbers))
            return result, covered

    # a rule in a neighbouring sentence can still contradict the claim
    for i, r in enumerate(refs):
        if scores[i] >= SAME_TOPIC_AT:
            why = lexical_conflict(claim, r)
            if why:
                result.verdict = "contradicted"
                result.reason = why
                result.evidence = r.text
                result.score = round(scores[i], 2)
                return result, covered | {i}

    if score >= (PAIRED_SUPPORTED_AT if paired else SUPPORTED_AT):
        extra = {n for n in claim.numbers if not ref.has_number(n)}
        if extra:
            result.verdict = "partial"
            result.reason = "number %s is not in the reference" % fmt_nums(extra)
        else:
            result.verdict = "supported"
            if paired:
                result.reason = "combines two reference sentences"
    elif score >= PARTIAL_AT:
        result.verdict = "partial"
        result.reason = "part of the claim is not in the reference"
    else:
        result.reason = "only loosely related to the reference"
    return result, covered


def missing_facts(refs, answer, covered, weight):
    """Reference sentences with hard facts (numbers, restrictions) on the same
    topic as the answer that no claim touched."""
    out = []
    for i, ref in enumerate(refs):
        if i in covered:
            continue
        raw = set(re.findall(r"[a-z]+", ref.text.lower()))
        is_hard = bool(ref.numbers) or bool(raw & lexicon.RESTRICTION_WORDS) or ref.negated
        if is_hard and overlap(ref, answer, weight) >= MISSING_TOPIC_AT:
            out.append(ref.text)
    return out


def check(reference, answer):
    # clauses too: "Items can be returned, but sale items cannot" holds two separate rules
    refs = [analyse(s) for s in split_claims(reference)]
    refs = [r for r in refs if r.words or r.numbers]
    if not refs:
        raise ValueError("reference has no content")
    weight = make_weights(refs)

    results, covered = [], set()
    for text in split_claims(answer):
        c = analyse(text)
        if len(c.words) >= 2 or (c.words and c.numbers):  # skip "Thanks!" and the like
            r, used = judge(c, refs, weight)
            results.append(r)
            if r.score >= SAME_TOPIC_AT:
                covered |= used

    answer_words = analyse(answer).words
    vocab = set().union(*(r.words for r in refs))
    known = len(answer_words.keys() & vocab) / len(answer_words) if answer_words else 1.0
    return {
        "claims": results,
        "missing": missing_facts(refs, analyse(answer), covered, weight),
        "off_topic": bool(results) and known < OFF_TOPIC_BELOW,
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
    total = len(report["claims"])
    summary = ", ".join("%d %s" % (n, v) for v, n in sorted(counts.items()))
    lines.append("")
    lines.append("%d claims: %s" % (total, summary or "none"))
    if not total:
        lines.append("No checkable claims found in the answer.")
    if total:
        lines.append("%d%% of claims fully supported" % round(100 * counts.get("supported", 0) / total))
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
    reference = (folder / "policy.txt").read_text(encoding="utf-8-sig")
    for path in sorted(folder.glob("*.txt")):
        if path.name == "policy.txt":
            continue
        print("=== %s ===" % path.stem)
        print(render(check(reference, path.read_text(encoding="utf-8-sig"))))
        print()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check an answer against a reference document.")
    parser.add_argument("reference", nargs="?", help="path to the reference text")
    parser.add_argument("answer", nargs="?", help="path to the answer text")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    parser.add_argument("--strict", action="store_true",
                        help="exit with status 1 if any claim is unsupported or contradicted")
    parser.add_argument("--examples", action="store_true", help="run every file in examples/")
    args = parser.parse_args(argv)

    if args.examples:
        run_examples()
        return 0
    if not args.reference or not args.answer:
        parser.error("give a reference file and an answer file, or use --examples")

    # claims often hold emoji or curly quotes a Windows console can't print
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    try:
        reference = Path(args.reference).read_text(encoding="utf-8-sig")
        answer = Path(args.answer).read_text(encoding="utf-8-sig")
        report = check(reference, answer)
    except (OSError, ValueError) as err:   # missing file, bad encoding, empty reference
        print("error: %s" % err, file=sys.stderr)
        return 2
    print(to_json(report) if args.json else render(report))
    if args.strict and any(r.verdict in ("unsupported", "contradicted") for r in report["claims"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

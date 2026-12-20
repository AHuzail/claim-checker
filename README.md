# claim-checker

Give it a reference document (say, a support policy) and an AI answer. It splits the answer into claims and says which ones the document backs up and which it doesn't.

No dependencies and no API calls, just Python 3 (written and tested on 3.14).

## Run it

```
python checker.py examples/policy.txt examples/mixed.txt
```

Run every example case:

```
python checker.py --examples
```

Run the tests:

```
python -m unittest
```

Add `--json` to get machine readable output, or `--strict` to exit with status 1 when any claim is unsupported or contradicted (handy in a script).

## Output

Each claim (a sentence or clause) in the answer gets one verdict:

| verdict | meaning |
| --- | --- |
| `supported` | a reference sentence says the same thing |
| `partial` | on topic, but part of the claim (words or a number) isn't in the reference |
| `unsupported` | the reference doesn't cover it |
| `contradicted` | the reference covers it but with a different number, or the opposite polarity ("cannot" vs "can") |

Example (`examples/tricky.txt`):

```
[SUPPORTED] You get your money back within five business days.
    closest reference: Refunds are issued to the original payment method within 5 business days of us receiving the return.
[CONTRADICTED] Return shipping is free.
    why: answer says 'free' but the reference says 'costs'
    closest reference: Return shipping costs $6, which is deducted from the refund.
[CONTRADICTED] Items can be returned within 30 days of delivery if they are used.
    why: answer says 'used' but the reference says the opposite
    closest reference: The item must be unused and in its original packaging.
```

It also prints `Possibly left out:` for reference sentences with hard facts (numbers, "must", "cannot") that are on the answer's topic but that no claim touched, and a note if the whole answer looks off topic.

## How it works

1. Cut the answer into claims: sentences, then clauses joined by "but" or ", and". The reference is cut the same way, and hard line wraps are undone first.
2. Normalise words: lowercase, drop stopwords, strip simple suffixes (`returned` -> `return`), rewrite paraphrases from `lexicon.py` ("money back" -> "refund"), turn number words and weeks into numbers and days, and read "3 to 5" as a range.
3. Weight each word by how rare it is in the reference, so "return" (in several sentences) counts for less than "warranty". Words the reference never uses weigh the most.
4. For each claim find the reference sentence that covers the biggest weighted share of its words. If two neighbouring sentences cover it much better, use both.
5. If that share is high enough, check for conflicts and call the claim `contradicted` whatever the overlap says:
   - a number that doesn't match (`60` vs `30`, `two weeks` vs `30 days`). A number inside a reference range is fine: "4 days" matches "3 to 5 days".
   - negation on one side only ("cannot" vs "can"). `unused` counts as a negation of `used`, so "must not be used" agrees with "must be unused".
   - a flipped word: `used` vs `unused`, or an antonym pair such as `free` vs `costs`, `closed` vs `available`. These are checked against every reference sentence, because the rule that breaks a claim is often in a neighbouring sentence.
6. Otherwise the share decides: 0.8+ supported, 0.5+ partial, below that unsupported.

The thresholds are at the top of `checker.py`. The word lists (stopwords, paraphrases, antonyms) are in `lexicon.py`.

## Files

```
checker.py        the checker and the CLI
lexicon.py        word lists: stopwords, paraphrases, antonyms
test_checker.py   unit tests
examples/         policy.txt plus one answer per case
```

Cases: `supported`, `unsupported`, `mixed` (one claim right with an extra detail, one invented, one right), `contradicts`, `off_topic`, `tricky` (a paraphrase plus two contradictions that plain word overlap misses).

## Where it gets things wrong

These are real outputs from running `checker.py` on `examples/policy.txt`.

- **Paraphrases only work if they're in `lexicon.py`.** "Express delivery costs fifteen dollars." is `unsupported`: it doesn't know delivery means shipping here, and "fifteen" isn't in the number list. "money back" works only because I added it.
- **Durations are only partly understood.** Weeks with a number become days, but "Shipping takes about a week." is `unsupported` instead of `contradicted` (the policy says 3 to 5 business days), and ranges like "3 to 5" are compared as two separate numbers.
- **Two facts joined by a plain "and" are judged as one.** "Standard shipping takes 3 to 5 business days and orders over $50 ship free." comes out `contradicted`, because it's matched against one reference sentence and the other fact's numbers don't fit. Only ", and" and "but" split a claim.
- **A negated way of stating a true rule counts as a contradiction.** "You cannot return items after 30 days of delivery." is `contradicted`, though it agrees with the policy. The checker sees a negation the reference doesn't have and can't tell it's the same rule seen from the other side.
- **"a week" isn't a number.** "Items can be returned within a week of delivery." is `partial` instead of `contradicted`. Only digits and the number words in `lexicon.py` are read.
- **Antonyms and flips only catch what's listed.** "...even if they have been worn." is just `partial`. "worn" is not in the policy and nothing says it conflicts with "unused".
- **"Possibly left out" is noisy.** It guesses at topic from shared words, so "business days" in an answer about refunds also pulls in the shipping times.
- Sentence splitting is a regex, so abbreviations like "e.g." split in the wrong place.

## How I checked it

- `python -m unittest` runs 40 tests: the example cases, a self-check (every sentence of the policy fed back in as an answer must come out supported), 500 seeded random inputs that must never crash, and the command line (missing file, empty reference, BOM, emoji on a cp1252 console).
- I broke the checker on purpose, one piece at a time (no number check, no negation check, no word weighting, no pair matching, no range handling, and so on) and confirmed at least one test fails each time. The first round left two pieces untested and a bug in the tests themselves, which I fixed.
- Reading the output of odd inputs found real bugs that tests had missed, for example "the one you ordered" counting as the number 1 and "no problem" counting as a negation.

## What I'd change

Replace the hand-written word lists with something that learns paraphrase, such as a small local entailment model if dependencies are allowed, and keep the number, negation and antonym checks as a deterministic layer on top. Those are the part that is easy to explain, and they catch the confident wrong answers that plain word overlap lets through.

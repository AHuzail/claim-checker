# claim-checker

Give it a reference document (say, a support policy) and an AI answer. It splits the answer into claims and says which ones the document backs up and which it doesn't.

No dependencies and no API calls. Python 3.8+ is enough.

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

Add `--json` to get machine readable output.

## Output

Each claim (sentence) in the answer gets one verdict:

| verdict | meaning |
| --- | --- |
| `supported` | a reference sentence says the same thing |
| `partial` | on topic, but part of the claim (words or a number) isn't in the reference |
| `unsupported` | the reference doesn't cover it |
| `contradicted` | the reference covers it but with a different number, or the opposite polarity ("cannot" vs "can") |

Example (`examples/mixed.txt`):

```
[PARTIAL] Items can be returned within 30 days of delivery, and we will collect them from your home.
    why: part of the claim is not in the reference
    not found in reference: collect, home
    closest reference: Items can be returned within 30 days of delivery for a full refund.
[SUPPORTED] Refunds are issued within 5 business days.
    closest reference: Refunds are issued to the original payment method within 5 business days of us receiving the return.
```

It also prints `Possibly left out:` for reference sentences with hard facts (numbers, "must", "cannot") that are on the answer's topic but that no claim touched, and a note if the whole answer looks off topic.

## How it works

1. Split the answer and the reference into sentences.
2. Lowercase, drop stopwords, and strip simple suffixes (`returned` -> `return`).
3. For each claim, find the reference sentence that contains the biggest share of the claim's words.
4. If the share is high enough, compare numbers (`60` vs `30`, `thirty` counts as 30) and negation. A mismatch means `contradicted`, whatever the word overlap says.
5. Otherwise the share decides: 0.8+ supported, 0.5+ partial, below that unsupported.

The thresholds are at the top of `checker.py`.

## Files

```
checker.py        the checker and the CLI
test_checker.py   unit tests
examples/         policy.txt plus one answer per case
```

Cases: `supported`, `unsupported`, `mixed` (one partial, one supported), `contradicts`, `off_topic`.

## Where it gets things wrong

These are real outputs from running `checker.py` on `examples/policy.txt`.

- **Paraphrases are missed.** "You get your money back within five business days." comes out `unsupported` because the policy says "refund" and "original payment method", not "money back". It only knows shared words.
- **A contradiction made of new words looks like a partial match.** "Return shipping is free." is `partial`: it shares "return shipping" with the sentence about the $6 fee, and "free" is just an extra word. The right verdict is `contradicted`. It only catches opposites that show up as a number or a negation.
- **Conditions get lost.** "Items can be returned within 30 days of delivery if they are used." is `supported`. It matches the first policy sentence and never looks at the "must be unused" rule next to it.
- **Claims that need two sentences.** Each claim is matched against a single reference sentence, so an answer that correctly combines two policy sentences scores low.
- **"Possibly left out" is noisy.** It guesses at topic from shared words, so "business days" in an answer about refunds also pulls in the shipping times.
- Sentence splitting is a regex, so abbreviations like "e.g." split in the wrong place.

## What I'd change

Replace the word-overlap matching with something that understands paraphrase (synonym lists at minimum, a small local entailment model if dependencies are allowed), and keep the number and negation checks as they are, since those are the part that works reliably.

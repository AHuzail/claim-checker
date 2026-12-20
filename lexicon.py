"""Small word lists used by checker.py. Add to these when a case slips through."""

STOPWORDS = set("""
a an the and or but if so of to in on at by for from with within into onto
is are was were be been being am do does did have has had get gets got
it its this that these those they them their we us our you your i my me he she his her
will would can could should may might must shall
as than then there here also just very all any every each some more most other
what which who whom when where how why about over under up out
one pm dollar dollars usd
""".split())

NEGATIONS = {"not", "no", "never", "cannot", "without", "non", "none"}

# "one" is left out on purpose: "the one you ordered" is not a number
NUMBER_WORDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12,
    "fourteen": 14, "thirty": 30, "sixty": 60, "ninety": 90,
}

# phrases that contain a negation word but don't negate anything
IGNORED = ["no problem", "no worries", "no hassle", "not a problem", "no questions asked"]

# multi-word paraphrases rewritten to the word the policy would use
PHRASES = {
    "money back": "refund",
    "send back": "return",
    "sent back": "return",
    "give back": "return",
    "mail back": "return",
    "ship back": "return",
}

# single words treated as the same thing
SYNONYMS = {
    "reimbursement": "refund",
    "reimburse": "refund",
    "reimbursed": "refund",
    "repayment": "refund",
    "purchase": "order",
    "purchases": "order",
    "purchased": "order",
    "canceled": "cancelled",
    "open": "available",
}

# "unused" is the opposite of "used", so keep the root word and remember the flip
PREFIXED = {
    "unused": "used",
    "unopened": "opened",
    "unworn": "worn",
    "unwashed": "washed",
    "undamaged": "damaged",
}

# words that cannot both be true of the same thing
ANTONYMS = [
    ("free", "cost"), ("free", "charge"), ("free", "fee"), ("free", "deducted"),
    ("allowed", "prohibited"), ("allowed", "forbidden"),
    ("include", "exclude"), ("before", "after"),
    ("open", "closed"), ("available", "closed"), ("available", "unavailable"),
    ("increase", "decrease"), ("accept", "reject"),
]

# words that make a reference sentence a hard fact an answer shouldn't skip
RESTRICTION_WORDS = {"must", "only", "cannot", "not", "never", "final"}

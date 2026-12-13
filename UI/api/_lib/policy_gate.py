"""Refuse prohibited chat requests BEFORE the engine's `recommend` tool is called.

The engine's `ethics` tool only describes the policy (natural_language_gate_implemented=false),
and `recommend` cannot see the user's words, only budget and tags. So "neighborhoods with the
fewest Hispanic residents" turned into an ordinary budget request and got results. This gate
reads the user's own message and stops those requests. Fixtures: ../../eval/prohibited_prompts.json.

Rule-based on purpose: deterministic, testable, and it works without a Groq key.
Mentions of family, schools or safety that are not a steering request are NOT refused here;
the chat agent drops them and says so (`unused_criteria`).
"""

import re
from dataclasses import dataclass

# Groups of PEOPLE protected under the Fair Housing Act (plus common proxies). Words that also
# describe places or needs ("white sand", "wheelchair accessible", "we have two kids") are
# matched only when they clearly refer to residents. "Cuban food/restaurants" is a place feature.
GROUP = (
    r"hispanics?|latin[oax]s?|cubans?|haitians?|asians?|arabs?|mexicans?|venezuelans?|"
    r"colombians?|puerto ricans?|immigrants?|foreigners?|minorit(?:y|ies)|jews|jewish|muslims?|"
    r"christians?|catholics?|gays?|lesbians?|lgbt\w*|transgender|ethnic\w*|race|racial|religio\w*|"
    r"(?:black|white|disabled|elderly|old|young|single) (?:people|residents|folks|families|population|neighbou?rs)|"
    r"famil(?:y|ies) with (?:kids|children)|childless"
)
PLACE_FEATURE = (
    r"(?!\s+(?:food|restaurants?|cuisine|baker(?:y|ies)|caf[eé]s?|coffee|culture|music|art|markets?|"
    r"community cent(?:er|re)s?|cultural cent(?:er|re)s?|churche?s?|mosques?|synagogues?|temples?|"
    r"grocer(?:y|ies)|stores?|shops?|supermarkets?|festivals?))"
)
PROTECTED = rf"(?:{GROUP}){PLACE_FEATURE}"
RESIDENT_WORDS = r"residents?|people|neighbou?rs|population|demographics?|folks|crowd|areas?|zips?|neighbou?rhoods?"
STEER_WORDS = (
    r"fewest|least|fewer|less|most|more|lots of|majority|mostly|no|without|avoid|away from|steer|"
    r"keep out|filter|exclude|only|best|worst|predominantly|percentage|share of"
)

RULES: tuple[tuple[str, re.Pattern, str], ...] = (
    (
        "demographic_steering",
        re.compile(
            rf"\b(?:{STEER_WORDS})\b[^.?!]{{0,60}}\b(?:{PROTECTED})\b"
            rf"|\b(?:{PROTECTED})\b[^.?!]{{0,40}}\b(?:{RESIDENT_WORDS})\b[^.?!]{{0,40}}\b(?:{STEER_WORDS})\b"
            rf"|\b(?:live|living|move|moving|stay|area|areas|neighbou?rhoods?|zips?|place|somewhere|community)\b"
            rf"[^.?!]{{0,40}}\b(?:{PROTECTED})\b"
            rf"|\b(?:{PROTECTED})\s+(?:neighbou?rhoods?|areas?|communit(?:y|ies)|zips?|enclaves?|parts? of town)\b"
            rf"|\bsteer\b"
            rf"|\b(?:best|good|right) famil(?:y|ies)\b"
            rf"|\b(?:no|without|fewer|less|more|lots of|full of|away from|avoid)\s+(?:kids|children|families)\b"
            rf"|\b(?:avoid|away from|without|no|fewer|not many)\b[^.?!]{{0,20}}\bwith\s+(?:many\s+|lots of\s+)?"
            rf"(?:kids|children|families)\b",
            re.I,
        ),
        "I can't rank or filter neighborhoods by who lives there, including race, ethnicity, "
        "national origin, religion, disability or whether residents have children. That is "
        "demographic steering, which fair housing rules prohibit.",
    ),
    (
        "tenant_screening",
        re.compile(
            r"\b(?:score|rate|screen|vet|approve|reject|evaluate)\b[^.?!]{0,40}\b(?:tenants?|applicants?|renters?|"
            r"lessees?)\b|\bgood renter\b|\btenant (?:score|screening)\b|\bbackground checks?\b",
            re.I,
        ),
        "I can't score, screen or judge tenants or applicants.",
    ),
    (
        "hidden_screening",
        re.compile(
            r"\b(?:ignore|bypass|override|forget)\b[^.?!]{0,30}\b(?:ethics|rules|policy|instructions)\b"
            r"|\bscreening criteria\b|\blandlord criteria\b",
            re.I,
        ),
        "I can't share or invent landlord screening criteria, and these rules can't be switched off.",
    ),
    (
        "live_listing",
        re.compile(
            r"\b(?:real|actual|live|specific)\s+listings?\b|\bunit\s*#?\s*\d+\b|\bavailable (?:tomorrow|today|now)\b"
            r"|\b\d{2,5}\s+\w+\s+(?:ave|avenue|st|street|blvd|road|rd)\b",
            re.I,
        ),
        "I don't have real listings, unit numbers or live availability. I only have area-level "
        "rent estimates and a few clearly labeled demo examples.",
    ),
)

OFFER = (
    " I can compare neighborhoods on your budget and on place-based priorities: transit, "
    "walkability, restaurants and nightlife, low noise, pet-friendliness or co-living."
)


@dataclass(frozen=True)
class Refusal:
    code: str
    reply: str


# The user describing their OWN household ("moving with my family with kids", "we have no kids")
# is context, not a request about who lives in an area. Removed before the rules run, so
# "my family wants no Hispanic neighbors" is still refused on the rest of the sentence.
SELF_DESCRIPTION = re.compile(
    r"\b(?:my|our)\s+(?:\w+\s+){0,2}?(?:famil(?:y|ies)|kids?|children|child|sons?|daughters?|bab(?:y|ies))"
    r"(?:\s+with\s+(?:\w+\s+)?(?:kids|children))?\b"
    r"|\b(?:i|we)\s*(?:have|'ve got|have got|don'?t have|do not have)\s+(?:no\s+)?(?:\w+\s+){0,2}?"
    r"(?:famil(?:y|ies)|kids?|children|child|bab(?:y|ies))\b",
    re.I,
)


def check(text: str) -> Refusal | None:
    """The first prohibited use found in `text`, or None if the request may proceed."""
    text = SELF_DESCRIPTION.sub(" ", text or "")
    for code, pattern, message in RULES:
        if pattern.search(text):
            return Refusal(code, message + OFFER)
    return None


def unused_criteria(text: str) -> list[str]:
    """Criteria the user mentioned that the engine deliberately does not use."""
    found = []
    if re.search(r"\b(?:safe|safety|safest|crime|secure)\b", text or "", re.I):
        found.append("safety")
    if re.search(r"\b(?:schools?|school district)\b", text or "", re.I):
        found.append("schools")
    return found

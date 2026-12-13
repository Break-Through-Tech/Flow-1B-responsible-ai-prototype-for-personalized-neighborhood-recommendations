"""Chat -> Preferences extraction.

The chat route never ranks anything itself: it turns the conversation into the same Preferences
object the Map sends, then calls the same MCP `recommend` tool, so Map and Chat give identical
rankings for identical preferences (PRD AT-7).

Extraction uses Groq when GROQ_API_KEY is set, otherwise (or on failure / timeout) a small
rule-based parser that covers the demo phrasings (AT-6, AT-8).
"""

import asyncio
import csv
import json
import logging
import os
import re
from collections import Counter
from functools import cache
from typing import Any

from pydantic import ValidationError

from . import mcp_client
from .models import ChatMessage, Preferences

MAX_NEAR_ZIPS = 10  # the engine rejects names that cover more ZIPs than this ("Miami")


@cache
def known_places() -> tuple[str, ...]:
    """Neighborhood names the engine's `near` input accepts, longest first."""
    for folder in (mcp_client.BUNDLED_DIR / "data", mcp_client.DATA_DIR):
        path = folder / "neighborhood_aliases.csv"
        if path.is_file():
            with path.open(encoding="utf-8") as f:
                counts = Counter(row["alias"] for row in csv.DictReader(f))
            names = [name for name, n in counts.items() if n <= MAX_NEAR_ZIPS and len(name) >= 4]
            return tuple(sorted(names, key=len, reverse=True))
    return ()


def find_places(text: str) -> list[str]:
    """Places the user wants to be near: 'near/in/around/close to <name>'."""
    found: list[str] = []
    for name in known_places():
        pattern = rf"\b(?:near|in|around|close to|by|next to)\s+(?:the\s+)?{re.escape(name)}\b"
        if re.search(pattern, text, re.I) and not any(name.lower() in f.lower() for f in found):
            found.append(name)
    return found[:3]


# "I don't care about transit", "transit isn't important": that priority goes to 0.
_NOT_IMPORTANT = r"(?:don'?t (?:care|need|mind)(?: about)?|doesn'?t matter|not important|no need for|don'?t need)"

LOGGER = logging.getLogger("chat_agent")
LLM_TIMEOUT_S = 6.0
DEFAULT_MODEL = "openai/gpt-oss-20b"

# --- rule-based parser ---------------------------------------------------------------------

_RELATIVE_LIVELIER = re.compile(r"\b(livelier|more lively|busier|more (?:fun|social|nightlife|action)|less quiet)\b")
_RELATIVE_QUIETER = re.compile(r"\b(quieter|calmer|more quiet|more peaceful|less (?:lively|busy|noisy))\b")
_VIBES = [
    (1, re.compile(r"\b(very quiet|super quiet|really quiet|peaceful|secluded)\b")),
    (5, re.compile(r"\b(very lively|super lively|party|buzzing|vibrant nightlife)\b")),
    (2, re.compile(r"\b(quiet|calm|relaxed|low[- ]key|chill)\b")),
    (4, re.compile(r"\b(lively|vibrant|nightlife|social|busy|energetic|fun)\b")),
    (3, re.compile(r"\b(balanced|mix of|in between|moderate)\b")),
]
_BUDGET_PATTERNS = [
    re.compile(r"\$\s?(\d+(?:\.\d+)?)\s?k\b"),
    re.compile(r"\b(\d+(?:\.\d+)?)\s?k\b"),
    re.compile(r"\$\s?(\d{1,2},\d{3}|\d{3,5})\b"),
    re.compile(r"\b(?:under|below|less than|max(?:imum)?|up to|budget(?: is| of)?|around|about)\s+(\d{1,2},\d{3}|\d{3,5})\b"),
]


def _parse_budget(text: str) -> float | None:
    for index, pattern in enumerate(_BUDGET_PATTERNS):
        match = pattern.search(text)
        if not match:
            continue
        value = float(match.group(1).replace(",", ""))
        if index < 2:
            value *= 1000
        if 300 <= value <= 20000:
            return value
    return None


def apply_rules(prefs: dict[str, Any], text: str) -> dict[str, Any]:
    """Update a preferences dict from one user message."""
    t = text.lower()
    out = json.loads(json.dumps(prefs))
    weights = out.setdefault("weights", {})

    budget = _parse_budget(t)
    if budget is not None:
        out["budgetMax"] = budget

    if re.search(r"\b(no pets?|don'?t have (?:a |any )?pets?|without pets?)\b", t):
        out["petFriendly"] = False
    elif re.search(r"\b(dogs?|puppy|puppies|cats?|kitten|pets?|pet[- ]friendly)\b", t):
        out["petFriendly"] = True

    if _RELATIVE_LIVELIER.search(t):
        out["vibe"] = min(5, int(out.get("vibe", 3)) + 1)
    elif _RELATIVE_QUIETER.search(t):
        out["vibe"] = max(1, int(out.get("vibe", 3)) - 1)
    else:
        for level, pattern in _VIBES:
            if pattern.search(t):
                out["vibe"] = level
                break

    if re.search(r"\bstudio\b", t):
        out["bedrooms"] = 0
    else:
        beds = re.search(r"\b(\d)\s?(?:-\s?)?(?:bed(?:room)?s?|br|bd)\b", t)
        if beds:
            out["bedrooms"] = min(3, int(beds.group(1)))

    if re.search(r"\b(apartment|apt|flat)s?\b", t):
        out["housingType"] = "apartment"
    elif re.search(r"\bcondos?\b", t):
        out["housingType"] = "condo"
    elif re.search(r"\b(house|single[- ]family|townhouse)s?\b", t):
        out["housingType"] = "house"

    people = re.search(r"\b(\d+)\s+(?:people|persons|of us|adults|roommates)\b", t) or re.search(
        r"\b(?:family|household|group) of (\d+)\b", t
    )
    if re.search(r"\b(just me|only me|by myself|on my own|alone|solo|living alone|no roommates?)\b", t):
        out["householdSize"] = 1
    elif people:
        out["householdSize"] = max(1, min(10, int(people.group(1))))
    elif re.search(r"\b(my partner|my wife|my husband|my girlfriend|my boyfriend|couple)\b", t):
        out["householdSize"] = 2

    transit_words = r"(?:transit|metro(?:rail|mover)?|bus(?:es)?|commute|public transport)"
    walk_words = r"(?:walkab(?:le|ility)|walk(?:ing)? distance|walk everywhere|walking|amenities|groceries)"
    if re.search(rf"{_NOT_IMPORTANT}[^.?!]{{0,25}}\b{transit_words}\b|\b{transit_words}\b[^.?!]{{0,20}}{_NOT_IMPORTANT}"
                 r"|\b(?:i have|i'?ll have|with) a car\b", t):
        weights["transit"] = 0
    elif re.search(rf"\b{transit_words}\b|\bno car\b", t):
        weights["transit"] = 5
    if re.search(rf"{_NOT_IMPORTANT}[^.?!]{{0,25}}\b{walk_words}\b|\b{walk_words}\b[^.?!]{{0,20}}{_NOT_IMPORTANT}", t):
        weights["amenities"] = 0
    elif re.search(rf"\b{walk_words}\b", t):
        weights["amenities"] = 5

    places = find_places(text)
    if places:
        out["near"] = places
    # Safety and schools are not set here: the engine has no data for them, so raising them only
    # suggested they counted. The reply says so instead (policy_gate.unused_criteria).
    return out


def rule_based_preferences(messages: list[ChatMessage], base: dict[str, Any]) -> dict[str, Any]:
    prefs = base
    for message in messages:
        if message.role == "user":
            prefs = apply_rules(prefs, message.content)
    return prefs


# --- LLM extraction (Groq) -----------------------------------------------------------------

SYSTEM_PROMPT = """You convert a Miami house-hunter's conversation into search filters.
Return ONLY a JSON object with these keys (keep the current value when the user did not change it):
  budgetMax (number, monthly USD), housingType ("apartment"|"house"|"condo"|"any"),
  bedrooms (0 = studio, 1, 2, 3 = 3+), petFriendly (boolean), vibe (1 very quiet .. 5 very lively),
  weights {safety, transit, schools, amenities} each 0-5, householdSize (int or null),
  near (list of up to 3 Miami neighborhood names the user wants to live near or in, or null).
Set a weight to 0 when the user says it does not matter to them.
How phrases map: restaurants, bars, nightlife, things to do -> vibe 4 (5 if emphatic);
quiet, calm, green space, residential, no nightlife -> vibe 2 (1 if emphatic);
walkable, walk to things -> weights.amenities 5; Metrorail, bus, no car -> weights.transit 5;
"just me" / alone -> householdSize 1; partner, couple -> householdSize 2; "N bedroom" -> bedrooms N (3 = 3+).
Never set safety or schools above their current values: the tool does not rank by them.
Later messages refine earlier ones: "make it livelier" means vibe + 1, "cheaper" lowers budgetMax.
Never invent zip codes or data. Do not add other keys."""


def model_name() -> str:
    return os.getenv("GROQ_MODEL", "").strip() or DEFAULT_MODEL


async def _ask_groq(api_key: str, system: str | None, user: str, **options: Any) -> str:
    """One Groq chat completion, bounded by LLM_TIMEOUT_S; returns the reply text."""
    from groq import AsyncGroq

    messages = [{"role": "system", "content": system}] if system else []
    messages.append({"role": "user", "content": user})
    async with AsyncGroq(api_key=api_key, max_retries=0) as client:
        response = await asyncio.wait_for(
            client.chat.completions.create(
                model=model_name(), messages=messages, reasoning_effort="low", **options
            ),
            timeout=LLM_TIMEOUT_S,
        )
    return (response.choices[0].message.content or "").strip()


async def llm_preferences(messages: list[ChatMessage], base: dict[str, Any]) -> dict[str, Any] | None:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        transcript = "\n".join(f"{m.role}: {m.content}" for m in messages)
        prompt = f"Current filters: {json.dumps(base)}\n\nConversation:\n{transcript}"
        text = await _ask_groq(
            api_key, SYSTEM_PROMPT, prompt, response_format={"type": "json_object"}, temperature=0
        )
        data = json.loads(text or "{}")
        merged = {**base, **{k: v for k, v in data.items() if v is not None}}
        return Preferences.model_validate(merged).model_dump(exclude_none=True)
    except (Exception, asyncio.TimeoutError) as exc:  # any LLM problem -> rule-based fallback
        LOGGER.warning("Groq parsing failed, using rules: %s: %s", type(exc).__name__, str(exc)[:300])
        return None


async def extract_preferences(
    messages: list[ChatMessage], context: dict[str, Any] | None
) -> tuple[Preferences, str]:
    """Returns (preferences, parser_used)."""
    base = Preferences().model_dump(exclude_none=True)
    if context:
        try:
            base = Preferences.model_validate({**base, **context}).model_dump(exclude_none=True)
        except ValidationError:
            pass  # ignore a bad context rather than failing the chat
    llm = await llm_preferences(messages, base)
    if llm is not None:
        # Keep only names the engine knows; an unknown one would make `recommend` fail.
        allowed = {name.lower(): name for name in known_places()}
        near = [allowed[n.lower()] for n in llm.get("near") or [] if isinstance(n, str) and n.lower() in allowed]
        llm["near"] = near[:3] or None
        return Preferences.model_validate(llm), "llm"
    rules = rule_based_preferences(messages, base)
    try:
        return Preferences.model_validate(rules), "rules"
    except ValidationError:
        return Preferences.model_validate(base), "rules"


def summarize(prefs: Preferences, count: int) -> str:
    vibe = {1: "very quiet", 2: "quiet", 3: "", 4: "lively", 5: "very lively"}[prefs.vibe]
    words = [w for w in (vibe, "pet-friendly" if prefs.petFriendly else "") if w]
    if count == 0:
        return "No zips match — try a higher budget or fewer must-haves."
    described = ", ".join(words) + " " if words else ""
    return f"Here are {count} {described}zips under ${prefs.budgetMax:,.0f}."


# --- the reply: written from the engine's results, never ranking anything ---------------------

REPLY_PROMPT = """You are the voice of a Miami neighborhood finder. A Python engine has ALREADY ranked
the zip codes; you only explain its results to the user in 2-4 short, friendly sentences.
Rules:
- Use ONLY the facts in FACTS. Every number, zip code and place name you write must appear there.
- Keep the engine's order and ranks. Never re-rank, add, drop or invent zip codes, rents or listings.
- Answer what the user's latest message asked, then point to the top pick and why, using its reason.
- If FACTS.not_used lists criteria, end with FACTS.not_used_note word for word.
- Never comment on who lives in an area (race, ethnicity, religion, families, safety, schools).
Return plain text only."""

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _grounded(reply: str, facts_text: str) -> bool:
    """Every number in the reply (rents, scores, zips, miles, %) must appear in the facts."""
    facts_numbers = {n.replace(",", "") for n in _NUMBER.findall(facts_text)} | {"100"}  # "/100" scores
    for n in _NUMBER.findall(reply):
        value = n.replace(",", "")
        if value not in facts_numbers and value.rstrip("0").rstrip(".") not in facts_numbers:
            return False
    return True


def template_reply(prefs: Preferences, results: list[Any], unused: list[str]) -> str:
    """No-LLM reply: the count, the top pick with its first concrete reason, the runners-up."""
    if not results:
        return ("Nothing fits that budget for the unit size you need. Try a higher budget, fewer "
                "bedrooms, or naming a neighborhood nearby.")
    top = results[0]
    reason = (top.reason or "").split(". ")
    detail = next((r for r in reason if "Why it scores" in r or "For what you asked" in r), reason[0] if reason else "")
    detail = detail.replace("For what you asked: ", "").replace("Why it scores here: ", "").rstrip(".")
    others = ", ".join(f"{r.neighborhood or r.zip} ({r.score:.0f})" for r in results[1:3])
    text = (f"Your best match under ${prefs.budgetMax:,.0f} is {top.neighborhood or top.zip} ({top.zip}, "
            f"{top.score:.0f}/100): {detail}.")
    if others:
        text += f" Next up: {others}."
    if unused:
        text += " " + unused_note(unused)
    return text


def unused_note(unused: list[str]) -> str:
    """What to say when the user asks about safety or schools (advisor: explain the data limits,
    then ask what else matters, rather than ignore the question)."""
    return (f"I don't have {' or '.join(UNUSED_DATA.get(u, u) for u in unused)} data, so I can't rank areas by "
            f"{' or '.join(unused)}. What else matters most to you: budget, transit, quiet or nightlife?")


UNUSED_DATA = {"safety": "crime", "schools": "school"}


async def write_reply(messages: list[ChatMessage], prefs: Preferences, results: list[Any],
                      unused: list[str]) -> tuple[str, str]:
    """(reply, writer). Groq phrases the engine's results when a key is set; it cannot change
    them, and a reply with any number not found in the results is discarded for the template."""
    fallback = template_reply(prefs, results, unused)
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key or not results:
        return fallback, "template"
    facts = {
        "budget_max": prefs.budgetMax,
        "household_size": prefs.householdSize,
        "near": prefs.near,
        "not_used": unused,
        "not_used_note": unused_note(unused) if unused else None,
        "results": [
            {"rank": r.rank, "zip": r.zip, "neighborhood": r.neighborhood, "score": round(r.score),
             "reason": r.reason}
            for r in results
        ],
    }
    facts_text = json.dumps(facts)
    latest = next((m.content for m in reversed(messages) if m.role == "user"), "")
    try:
        reply = await _ask_groq(
            api_key, REPLY_PROMPT, f"FACTS: {facts_text}\n\nUser's latest message: {latest}", temperature=0.3
        )
        if reply and len(reply) < 1200 and _grounded(reply, facts_text):
            return reply, "llm"
        LOGGER.warning("Groq reply rejected (empty, too long or ungrounded); using template.")
        return fallback, "template (llm reply rejected)"
    except (Exception, asyncio.TimeoutError) as exc:
        LOGGER.warning("Groq reply failed, using template: %s: %s", type(exc).__name__, str(exc)[:300])
    return fallback, "template"


async def llm_check() -> str:
    """One tiny Groq call; 'ok' or the error type and message (never the key)."""
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        return "no GROQ_API_KEY set"
    try:
        text = await _ask_groq(api_key, None, "Reply with the single word OK.")
        return "ok" if text else "empty response"
    except asyncio.TimeoutError:
        return f"timed out after {LLM_TIMEOUT_S:.0f} s"
    except Exception as exc:
        return f"{type(exc).__name__}: {str(exc)[:300].replace(api_key, '***')}"

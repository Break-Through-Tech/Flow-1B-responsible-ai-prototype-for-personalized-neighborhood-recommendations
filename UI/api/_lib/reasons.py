"""Reasons a ZIP fits, written from the numbers the engine returned for it. Never invents data.

Each sentence quotes a real measurement (commute shares, restaurant density, noise, transit
lines, distance, rent) and says how it compares across Miami-Dade, so two ZIPs with similar
scores read differently. `feature_value` from the engine is a 0-1 percentile among Miami-Dade
ZIPs, so 0.9 means "higher than about 90% of ZIPs".
"""

import csv
import re
from functools import cache
from typing import Any

from . import mcp_client
from .models import Preferences, ZipResult

# A ZIP this big (Florida City's covers 1,173 sq mi, mostly Everglades) makes area-based measures
# such as noise share and restaurants per sq mi describe swamp and farmland, not its streets.
LARGE_ZIP_SQMI = 50


@cache
def land_sqmi() -> dict[str, float]:
    for folder in (mcp_client.BUNDLED_DIR / "data", mcp_client.DATA_DIR):
        path = folder / "zcta_geography.csv"
        if path.is_file():
            with path.open(encoding="utf-8") as f:
                return {r["zip"]: float(r["land_sqmi"]) for r in csv.DictReader(f) if r.get("land_sqmi")}
    return {}


def _pct(share: float) -> str:
    """0.0004 -> 'almost none', 0.04 -> '4%': never print a misleading '0%'."""
    if share < 0.005:
        return "almost none"
    return f"{share:.0%}"

VIBE_WORDS = {1: "very quiet", 2: "quiet", 3: "balanced", 4: "lively", 5: "very lively"}
TAG_NAMES = {
    "transit": "transit", "walkable": "walkability", "social": "restaurants and nightlife",
    "quiet": "quiet", "low_noise": "low noise", "near": "closeness to your area",
    "pet_friendly": "pet-friendliness", "co_living": "co-living",
}


def _standing(p: float | None) -> str:
    if p is None:
        return ""
    if p >= 0.9:
        return "top 10% in Miami-Dade"
    if p >= 0.75:
        return "top quarter in Miami-Dade"
    if p >= 0.5:
        return "above the Miami-Dade middle"
    if p >= 0.25:
        return "below the Miami-Dade middle"
    return "bottom quarter in Miami-Dade"


def _unit(basis: str) -> str:
    size = re.search(r"(\d)-bedroom", basis)
    if size:
        return f"{size.group(1)}-bedroom"
    if "studio" in basis.lower() or "efficiency" in basis.lower():
        return "studio"
    if "listing" in basis.lower():
        return "co-living room"
    return "rental"


def _fact(tag: str, item: dict[str, Any], prefs: Preferences, value: float | None) -> str | None:
    """One concrete, sourced phrase for a requested tag, or None if there is nothing real to say."""
    m = item.get("measures") or {}
    where = _standing(value)
    if tag == "transit" and m.get("transit_commute_share") is not None:
        text = f"{_pct(m['transit_commute_share'])} of working residents commute by bus or rail ({where})"
        service = item.get("transit_service") or {}
        rail = [n for k, n in (("metrorail_routes", "Metrorail"), ("metromover_routes", "Metromover")) if service.get(k)]
        if rail:
            text += f", with {' and '.join(rail)} in the ZIP"
        return text
    if tag == "walkable" and m.get("walk_commute_share") is not None:
        return f"{_pct(m['walk_commute_share'])} of workers walk to work ({where})"
    if tag == "social" and m.get("food_drink_per_sqmi") is not None:
        return f"about {m['food_drink_per_sqmi']:.0f} restaurants and bars per square mile ({where})"
    if tag in ("quiet", "low_noise") and m.get("noise_share_ge_55db") is not None:
        noise = m["noise_share_ge_55db"]
        amount = _pct(noise)
        lead = amount if noise >= 0.1 or amount == "almost none" else f"only {amount}"
        text = f"{lead} of its land gets loud road or aircraft noise ({where} for quiet)"
        return text
    if tag == "near" and item.get("distance_miles") is not None:
        places = " / ".join(prefs.near or []) or "the area you named"
        miles = item["distance_miles"]
        return f"it is in {places}" if miles < 0.5 else f"it is {miles:g} miles from {places}"
    if tag == "co_living" and item.get("co_living_listings"):
        return f"{len(item['co_living_listings'])} co-living building(s) here have a room in your budget"
    return None


def personal_reason(item: dict[str, Any], prefs: Preferences, best: dict[str, Any] | None = None) -> str:
    name = item.get("neighborhood") or item.get("area_name") or item["zip"]
    rank, score = item.get("rank", 0), round(100 * float(item.get("score") or 0))
    sentences: list[str] = []

    rent = item.get("rent_usd")
    if isinstance(rent, (int, float)):
        unit = _unit(str(item.get("rent_basis") or ""))
        left = prefs.budgetMax - rent
        sentences.append(
            f"A {unit} in {name} benchmarks around ${rent:,.0f}/mo, leaving about ${left:,.0f} of your "
            f"${prefs.budgetMax:,.0f} budget."
        )

    prefs_by_tag = {p["tag"]: p for p in item.get("matched_preferences", [])}
    # Strongest first: what earned this ZIP its score.
    ordered = sorted(prefs_by_tag.values(), key=lambda p: p.get("contribution") or 0, reverse=True)
    facts = [f for p in ordered if (f := _fact(p["tag"], item, prefs, p.get("feature_value")))]
    if facts:
        sentences.append(("For what you asked: " if rank == 1 else "Why it scores here: ") + "; ".join(facts[:3]) + ".")

    # The honest trade-off: the requested priority where this ZIP is weakest.
    weak = [p for p in ordered if p["tag"] != "pet_friendly" and (p.get("feature_value") or 0) < 0.5]
    if weak:
        worst = min(weak, key=lambda p: p.get("feature_value") or 0)
        sentences.append(f"Trade-off: it is weaker on {TAG_NAMES.get(worst['tag'], worst['tag'])} "
                         f"({_standing(worst.get('feature_value'))}).")

    if best and best.get("zip") != item.get("zip") and rank > 1:
        best_prefs = {p["tag"]: p for p in best.get("matched_preferences", [])}
        gaps = {t: (best_prefs[t].get("contribution") or 0) - (p.get("contribution") or 0)
                for t, p in prefs_by_tag.items() if t in best_prefs}
        gap_tag = max(gaps, key=gaps.get) if gaps else None
        best_name = best.get("neighborhood") or best.get("zip")
        behind = round(100 * float(best.get("score") or 0)) - score
        if gap_tag and gaps[gap_tag] > 0 and behind > 0:
            sentences.append(f"It trails your #1, {best_name}, by {behind} points, mostly on "
                             f"{TAG_NAMES.get(gap_tag, gap_tag)}.")

    size = land_sqmi().get(item["zip"])
    area_tags = {"quiet", "low_noise", "social"}
    if size and size >= LARGE_ZIP_SQMI and area_tags & set(prefs_by_tag):
        sentences.append(f"Note: this ZIP covers {size:,.0f} square miles, much of it undeveloped, so its "
                         "noise and restaurant figures are spread over a big area and can look quieter "
                         "than the streets where people live.")

    if any(p["tag"] == "pet_friendly" for p in ordered) and rank == 1:
        sentences.append("Pet-friendliness isn't measured per ZIP yet, so it didn't change the order.")
    return " ".join(sentences) or f"{name} ranks #{rank} with a score of {score}/100."


# --- fallback for ZIPs the engine didn't score (over budget or missing data) ----------------

def _rent(result: ZipResult) -> float | None:
    for feature in result.features:
        if feature.key.startswith("median_rent") and isinstance(feature.value, (int, float)):
            return float(feature.value)
    return None


def template_reason(result: ZipResult, prefs: Preferences) -> str:
    name = result.neighborhood or result.zip
    if result.rank == 0:
        rent = _rent(result)
        unit = "studio" if prefs.bedrooms == 0 else f"{min(prefs.bedrooms, 3)}-bedroom"
        if rent is None:
            return (f"{name} isn't ranked: HUD publishes no {unit} rent benchmark for it (it may have little "
                    "or no rental housing), so it can't be checked against your budget.")
        if rent > prefs.budgetMax:
            return (f"{name} isn't ranked: a {unit} here benchmarks around ${rent:,.0f}/mo, over your "
                    f"${prefs.budgetMax:,.0f} budget. Raise the budget to see where it would place.")
        return f"{name} fits your budget but is missing data needed to score it, so it isn't ranked."
    return f"{name} ranks #{result.rank} with a score of {result.score:.0f}/100 ({VIBE_WORDS.get(prefs.vibe, 'balanced')} vibe)."

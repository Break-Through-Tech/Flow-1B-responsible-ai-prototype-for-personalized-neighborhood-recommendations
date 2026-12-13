"""Translate between the UI's contract (lib/types.ts) and the MCP server's tools in src/.

Field renaming and unit conversion only. NO ranking, filtering or scoring happens here: the order,
scores, rents and contributions all come unchanged from the engine's `recommend` and
`area_stats` tools.
"""

import csv
import re
from functools import cache
from typing import Any

from . import mcp_client
from .models import Meta, Preferences, ZipFeature, ZipResult

MAX_K = 5  # the engine returns at most 5 ZIPs
# Columns of rents_hud.csv by the UI's bedrooms value (0 studio .. 3 = 3+).
HUD_UNITS = ("efficiency", "one_bedroom", "two_bedroom", "three_bedroom")
# The UI does not show also_consider, so its warning would describe nothing on screen.
HIDDEN_WARNINGS = ("also_consider",)

TAG_LABELS = {
    "transit": "Transit",
    "walkable": "Walkability",
    "social": "Social / nightlife",
    "quiet": "Quiet",
    "low_noise": "Low noise",
    "pet_friendly": "Pet-friendly",
    "co_living": "Co-living friendly",
    "near": "Near your places",
}


def _priority(weight: int) -> int | None:
    """UI slider 0-5 -> engine priority 1-3 (0 = not asked for).

    The default slider value (3) maps to the lowest priority, so untouched defaults can't
    outweigh what the user actually asked for (a quiet vibe, pets, a neighborhood). Before,
    the defaults for transit and walkability counted as much as an explicit request, and most
    searches returned the same downtown ZIPs.
    """
    if weight <= 0:
        return None
    return 1 if weight <= 3 else 2 if weight == 4 else 3


def to_recommend_args(prefs: Preferences) -> dict[str, Any]:
    """UI Preferences -> arguments of the engine's `recommend` tool.

    The engine has no data for safety, schools, housing type or bedrooms, so those UI settings
    are not sent.
    """
    weights: dict[str, int] = {}
    for tag, weight in (("transit", prefs.weights.transit), ("walkable", prefs.weights.amenities)):
        priority = _priority(weight)
        if priority:
            weights[tag] = priority
    if prefs.vibe <= 2:
        weights["quiet"] = 3 if prefs.vibe == 1 else 2
    elif prefs.vibe >= 4:
        weights["social"] = 3 if prefs.vibe == 5 else 2
    if prefs.petFriendly:
        weights["pet_friendly"] = 2
    if not weights:  # the engine needs at least one priority; transit is the neutral fallback
        weights["transit"] = 1
    args = {
        "budget_max": prefs.budgetMax,
        "household": "with_co_leaser" if (prefs.householdSize or 1) >= 2 else "alone",
        "housing_preference": "own_apartment",
        "tags": list(weights),
        "weights": weights,
        "k": min(prefs.topN, MAX_K),
        # Unit size for the rent filter (0 studio, 1, 2, 3 = 3+). Before, the engine only knew
        # household size, so changing bedrooms on the map did nothing.
        "bedrooms": prefs.bedrooms,
    }
    if prefs.near:
        args["near"] = list(prefs.near)[:3]
        args["weights"] = {**weights, "near": 3}  # a named neighborhood is an explicit request
    return args


PRIORITY_WORDS = {1: "nice to have", 2: "important", 3: "top priority"}
UNIT_WORDS = {0: "studio", 1: "1-bedroom", 2: "2-bedroom", 3: "3-bedroom", 4: "4-bedroom"}


def describe_drivers(args: dict[str, Any]) -> list[str]:
    """Plain-English list of what the engine ranked on for these arguments (no scoring here)."""
    drivers = []
    for tag, weight in sorted((args.get("weights") or {}).items(), key=lambda kv: -kv[1]):
        label = TAG_LABELS.get(tag, tag)
        if tag == "near" and args.get("near"):
            label = "Near " + " / ".join(args["near"])
        drivers.append(f"{label} · {PRIORITY_WORDS.get(weight, weight)}")
    if args.get("bedrooms") is not None:
        drivers.append(f"Rent for a {UNIT_WORDS.get(args['bedrooms'], 'unit')}")
    if "pet_friendly" in (args.get("weights") or {}):
        drivers = [d.replace("Pet-friendly · important", "Pet-friendly (no data yet, no effect)") for d in drivers]
    return drivers


def _match(value: float | None) -> str:
    """Display icon only (✓ / ~ / ✗) for a 0-1 engine value."""
    if value is None:
        return "partial"
    return "yes" if value >= 0.67 else "partial" if value >= 0.34 else "no"


def _percent(value: float | None) -> float | None:
    return None if value is None else round(value * 100, 1)


def from_recommend_item(item: dict[str, Any]) -> ZipResult:
    """One entry of recommend.results -> ZipResult."""
    # e.g. "HUD Small Area Fair Market Rent, 2-bedroom" -> "Rent benchmark (HUD 2BR)"
    basis = str(item.get("rent_basis") or "")
    size = re.search(r"(\d)-bedroom", basis)
    rent_label = (
        f"Rent benchmark (HUD {size.group(1)}BR)" if size
        else "Rent benchmark (HUD studio)" if "studio" in basis.lower()
        else "Rent per bedroom (co-living)" if "listing" in basis.lower()
        else "Rent benchmark"
    )
    features = [
        ZipFeature(
            key="median_rent",
            label=rent_label,
            value=item.get("rent_usd"),
            unit="$/mo",
            match="yes",  # the engine only returns in-budget ZIPs
            contribution=0.0,
        )
    ]
    for pref in item.get("matched_preferences", []):
        tag = pref.get("tag", "")
        features.append(
            ZipFeature(
                key=tag,
                label=TAG_LABELS.get(tag, tag.replace("_", " ").capitalize()),
                value=_percent(pref.get("feature_value")),
                unit="%",
                match=_match(pref.get("feature_value")),
                contribution=_percent(pref.get("contribution")) or 0.0,
            )
        )
    # Transit service (Miami-Dade GTFS). Shown, not scored. Raw stop counts are left out: every
    # bus stop inside the ZIP counts, one per side of the street, so a big suburban ZIP can show
    # 120 "stops" while Downtown shows 36. Routes and the typical wait say more to a renter.
    transit = item.get("transit_service") or {}
    if transit.get("routes") is not None:
        rail = [name for key, name in (("metrorail_routes", "Metrorail"), ("metromover_routes", "Metromover"))
                if transit.get(key)]
        features.append(
            ZipFeature(key="transit_routes", label="Bus & rail lines",
                       value=f"{int(transit['routes'])} lines" + (f" incl. {' & '.join(rail)}" if rail else ""),
                       match="partial", contribution=0.0)
        )
    if transit.get("weekday_median_headway_minutes") is not None:
        features.append(
            ZipFeature(key="transit_wait", label="Typical weekday wait",
                       value=f"~{round(float(transit['weekday_median_headway_minutes']))} min",
                       match="partial", contribution=0.0)
        )
    if item.get("distance_miles") is not None:
        features.append(
            ZipFeature(key="distance", label="Distance to your area", value=f"{item['distance_miles']} mi",
                       match="partial", contribution=0.0)
        )
    return ZipResult(
        zip=item["zip"],
        neighborhood=item.get("neighborhood") or item.get("area_name") or "",
        rank=item.get("rank", 0),
        score=_percent(item.get("score")) or 0.0,
        features=features,
    )


def from_recommendation(payload: Any) -> tuple[list[ZipResult], Meta]:
    """The `recommend` tool's whole response -> (results, meta), in the engine's order."""
    if not isinstance(payload, dict):
        raise ValueError("Recommendation engine returned an unexpected response.")
    results = [from_recommend_item(item) for item in payload.get("results", [])]
    eligible = int(payload.get("eligible_count", len(results)))
    excluded = sum(int(v) for v in (payload.get("excluded_counts") or {}).values())
    warnings = [w for w in payload.get("warnings") or [] if isinstance(w, str) and not w.startswith(HIDDEN_WARNINGS)]
    return results, Meta(zipsScored=eligible + excluded, matched=eligible, warnings=warnings)


@cache
def _hud_rents() -> dict[str, dict[str, str]]:
    """rents_hud.csv by ZIP: the same benchmark file the engine filters on (a lookup, not scoring)."""
    for folder in (mcp_client.BUNDLED_DIR / "data", mcp_client.DATA_DIR):
        path = folder / "rents_hud.csv"
        if path.is_file():
            with path.open(encoding="utf-8") as f:
                return {row["zip"]: row for row in csv.DictReader(f)}
    return {}


def hud_rent(zip_code: str, bedrooms: int) -> float | None:
    """HUD benchmark for the unit size the user picked, or None if HUD has none for this ZIP."""
    value = _hud_rents().get(zip_code, {}).get(HUD_UNITS[min(max(bedrooms, 0), 3)], "")
    try:
        return float(value) if value.strip() else None
    except ValueError:
        return None


def from_area_stats(payload: dict[str, Any], prefs: Preferences) -> ZipResult:
    """`area_stats` for one ZIP (not in the user's ranking) -> ZipResult with rank 0.

    Rent is the HUD benchmark for the user's unit size, the figure the budget filter uses. The
    Census median (2018-22, all unit sizes) is older and lower, so showing it here made ZIPs
    look in budget next to a message saying they were over budget.
    """
    rent = hud_rent(payload["zip"], prefs.bedrooms)
    unit = "studio" if prefs.bedrooms == 0 else f"{prefs.bedrooms}BR"
    features = [
        ZipFeature(key="median_rent", label=f"Rent benchmark (HUD {unit})", value=rent, unit="$/mo",
                   match="partial" if rent is None else "yes" if rent <= prefs.budgetMax else "no"),
        ZipFeature(key="population", label="Population", value=(payload.get("public_stats") or {}).get("population"),
                   match="partial"),
    ]
    # Leave out scores that say nothing about this ZIP: constant ones (same everywhere) and
    # co_living_friendly, which is still a starter placeholder, not a measurement.
    skip = set(payload.get("constant_scores") or []) | {"co_living_friendly"}
    for tag, value in (payload.get("lifestyle_scores") or {}).items():
        if tag in skip:
            continue
        features.append(
            ZipFeature(key=tag, label=TAG_LABELS.get(tag, tag.replace("_", " ").capitalize()),
                       value=_percent(value), unit="%", match=_match(value))
        )
    return ZipResult(zip=payload["zip"], neighborhood=payload.get("area_name") or "", rank=0, score=0.0,
                     features=features)

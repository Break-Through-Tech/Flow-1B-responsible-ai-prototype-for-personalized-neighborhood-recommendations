"""Every in-budget ZIP, ranked: the same scoring as `recommend`, without the top-5 cut-off.

`recommend` returns at most 5 results (k <= 5), so a UI that shows other areas had no score
for them. This tool reuses Recommender.rank(), so the order and scores match `recommend`
exactly; the budget stays a hard filter and over-budget ZIPs are only counted, never scored.
"""

from typing import Any, Literal, TypedDict

from ..contracts import Request
from ..engine import Recommender


class Ranking(TypedDict):
    schema_version: str
    model_version: str
    status: Literal["ok", "no_matches", "needs_clarification"]
    ranking: list[dict[str, Any]]
    eligible_count: int
    excluded_counts: dict[str, int]
    warnings: list[str]


def rank_all(
    engine: Recommender,
    budget_max: float,
    household: str,
    housing_preference: str,
    tags: list[str],
    weights: dict[str, int] | None = None,
    near: list[str] | None = None,
    bedrooms: int | None = None,
) -> Ranking:
    payload: dict[str, Any] = {
        "budget_max": budget_max,
        "household": household,
        "housing_preference": housing_preference,
        "tags": tags,
    }
    if weights is not None:
        payload["weights"] = weights
    if near is not None:
        payload["near"] = near
    if bedrooms is not None:
        payload["bedrooms"] = bedrooms
    request = Request.parse(payload)
    response: Ranking = {
        "schema_version": "1",
        "model_version": engine.model_version,
        "status": "ok",
        "ranking": [],
        "eligible_count": 0,
        "excluded_counts": {"missing_rent": 0, "over_budget": 0, "missing_features": 0},
        "warnings": [],
    }
    clarification = request.clarification()
    if clarification:
        response["status"] = "needs_clarification"
        response["warnings"].append(clarification)
        return response
    candidates, excluded = engine.rank(request)
    for rank, item in enumerate(candidates, 1):
        item["rank"] = rank
    response.update(ranking=candidates, eligible_count=len(candidates), excluded_counts=excluded)
    if not candidates:
        response["status"] = "no_matches"
    return response

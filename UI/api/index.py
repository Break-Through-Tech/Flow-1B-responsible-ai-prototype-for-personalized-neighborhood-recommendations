"""Thin Python backend (Vercel Python function).

Browser -> /api/py/* -> this file -> MCP server in ../src (tools: recommend, area_stats).
It validates input, forwards calls to the MCP server, and renames fields for the UI
(_lib/engine_adapter.py). It contains NO scoring logic: ranking lives in the MCP server.
"""

import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))


def _load_local_env() -> None:
    """Local dev only: read GROQ_API_KEY / GROQ_MODEL from UI/.env.local or the repo's .env
    (both git-ignored) when they aren't already set. On Vercel, set them in Project Settings."""
    ui = Path(__file__).resolve().parents[1]
    for path in (ui / ".env.local", ui.parent / ".env"):
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and key in ("GROQ_API_KEY", "GROQ_MODEL") and value and not os.getenv(key):
                os.environ[key] = value.strip().strip('"').strip("'")


_load_local_env()

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

from _lib import engine_adapter, mcp_client, policy_gate  # noqa: E402
from _lib.chat_agent import extract_preferences, llm_check, model_name, write_reply  # noqa: E402
from _lib.models import (  # noqa: E402
    ChatRequest,
    ChatResponse,
    Meta,
    Preferences,
    RecommendResponse,
    ScoreEntry,
    ZipDetailsRequest,
    ZipResult,
)
from _lib.reasons import personal_reason, template_reason  # noqa: E402

app = FastAPI(title="Miami Zip Recommender API", docs_url="/api/py/docs", openapi_url="/api/py/openapi.json")


class EngineUnavailable(Exception):
    def __init__(self, message: str, status: int):
        self.message, self.status = message, status


@app.exception_handler(RequestValidationError)
async def bad_input(_: Request, exc: RequestValidationError) -> JSONResponse:
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(p) for p in first.get("loc", []) if p != "body")
    return JSONResponse(status_code=400, content={"error": f"{where}: {first.get('msg', 'invalid input')}"})


@app.exception_handler(EngineUnavailable)
async def engine_unavailable(_: Request, exc: EngineUnavailable) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"error": exc.message})


@app.exception_handler(Exception)
async def unexpected(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=500, content={"error": "Something went wrong. Please try again."})


async def _tool(name: str, arguments: dict[str, Any], timeout: float = mcp_client.DEFAULT_TIMEOUT_S) -> Any:
    try:
        return await mcp_client.call_tool(name, arguments, timeout=timeout)
    except mcp_client.McpNotConfigured as exc:
        raise EngineUnavailable("Recommendation engine not connected yet.", 503) from exc
    except mcp_client.McpError as exc:
        raise EngineUnavailable(f"Recommendation engine unavailable: {exc}", 503) from exc


MAX_OTHERS_RANK = 25  # the "Show more options" slider goes up to this rank


async def _score(prefs: Preferences) -> tuple[list[ZipResult], Meta]:
    """Ranking comes from the engine's `recommend` tool, unchanged."""
    args = engine_adapter.to_recommend_args(prefs)
    payload = await _tool(mcp_client.RECOMMEND, args)
    try:
        results, meta = engine_adapter.from_recommendation(payload)
        meta.drivers = engine_adapter.describe_drivers(args)
        items = payload.get("results", [])
        best = items[0] if items else None
        for result, item in zip(results, items):
            # The engine has no explanation tool; build the reason from the values it returned.
            result.reason = personal_reason(item, prefs, best)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise EngineUnavailable("Recommendation engine returned an unexpected response.", 500) from exc
    return results, meta


async def _ranking(prefs: Preferences) -> list[dict[str, Any]]:
    """Every in-budget ZIP in the engine's order (`rank_all`: same scores as `recommend`)."""
    args = engine_adapter.to_recommend_args(prefs)
    args.pop("k", None)
    try:
        payload = await _tool(mcp_client.RANK_ALL, args)
    except EngineUnavailable:
        # An older engine without rank_all: the top results still work, just no extra options.
        return []
    return list(payload.get("ranking") or []) if isinstance(payload, dict) else []


def _ranked_result(item: dict[str, Any], prefs: Preferences, best: dict[str, Any] | None) -> ZipResult:
    result = engine_adapter.from_recommend_item(item)
    result.reason = personal_reason(item, prefs, best)
    return result


@app.get("/api/py/health")
async def health(check_llm: bool = False) -> dict[str, Any]:
    """?check_llm=true makes one tiny Groq call and reports why it fails, if it does."""
    body: dict[str, Any] = {
        "status": "ok",
        "mcpConfigured": mcp_client.is_configured(),
        "llmConfigured": bool(os.getenv("GROQ_API_KEY", "").strip()),
        "llmModel": model_name(),
    }
    if check_llm:
        body["llmCheck"] = await llm_check()
    return body


@app.post("/api/py/recommend", response_model=RecommendResponse)
async def recommend(prefs: Preferences) -> RecommendResponse:
    results, meta = await _score(prefs)
    ranking = await _ranking(prefs)
    best = ranking[0] if ranking else None
    shown = {r.zip for r in results}
    others = [
        _ranked_result(item, prefs, best)
        for item in ranking
        if item["zip"] not in shown and item.get("rank", 0) <= MAX_OTHERS_RANK
    ]
    all_scores = {
        item["zip"]: ScoreEntry(rank=item["rank"], score=round(100 * float(item["score"]), 1)) for item in ranking
    }
    return RecommendResponse(
        results=results,
        appliedFilters=prefs.model_dump(exclude_none=True),
        meta=meta,
        others=others,
        allScores=all_scores,
    )


@app.post("/api/py/match-count")
async def match_count(prefs: Preferences) -> dict[str, int]:
    """How many zips fit these filters right now (shown live while the user adjusts them)."""
    args = engine_adapter.to_recommend_args(prefs)
    args.pop("k", None)
    payload = await _tool(mcp_client.RANK_ALL, args)
    if not isinstance(payload, dict):
        raise EngineUnavailable("Recommendation engine returned an unexpected response.", 500)
    matched = int(payload.get("eligible_count", 0))
    excluded = sum(int(v) for v in (payload.get("excluded_counts") or {}).values())
    return {"matched": matched, "total": matched + excluded}


@app.post("/api/py/zip-details", response_model=ZipResult)
async def zip_details(body: ZipDetailsRequest) -> ZipResult:
    """The ZIP's real rank and score if it is in budget; otherwise its area_stats, marked unscored."""
    ranking = await _ranking(body.preferences)
    best = ranking[0] if ranking else None
    for item in ranking:
        if item["zip"] == body.zip:
            return _ranked_result(item, body.preferences, best)
    if not ranking:  # engine without rank_all: at least the top results keep their rank
        results, _ = await _score(body.preferences)
        for result in results:
            if result.zip == body.zip:
                return result
    payload = await _tool(mcp_client.AREA_STATS, {"zip_code": body.zip})
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        raise EngineUnavailable("No data for this zip in the engine's snapshot.", 404)
    result = engine_adapter.from_area_stats(payload, body.preferences)
    result.reason = template_reason(result, body.preferences)
    return result


@app.post("/api/py/chat", response_model=ChatResponse)
async def chat(body: ChatRequest) -> ChatResponse:
    latest = next((m.content for m in reversed(body.messages) if m.role == "user"), "")
    refusal = policy_gate.check(latest)
    if refusal:
        # Refuse before the engine is called: recommend never sees a prohibited request.
        return ChatResponse(reply=refusal.reply, understoodFilters={}, results=[], meta=Meta())
    prefs, parser = await extract_preferences(body.messages, body.context)
    results, meta = await _score(prefs)
    # The engine ranked; Groq (if configured) only words the reply from those results.
    reply, writer = await write_reply(body.messages, prefs, results, policy_gate.unused_criteria(latest))
    return ChatResponse(
        reply=reply,
        parsedBy=parser,
        writtenBy=writer,
        understoodFilters=prefs.model_dump(exclude_none=True),
        results=results,
        meta=meta,
    )

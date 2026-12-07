# Miami Zip Finder (UI)

> **Internal demo only.** This UI was built in the team's fork
> ([Joanachoong/Flow-1B-…](https://github.com/Joanachoong/Flow-1B-responsible-ai-prototype-for-personalized-neighborhood-recommendations))
> so it could be deployed on Vercel for our final presentation demo. It is a prototype, not a
> product for real renters: rents are HUD benchmarks, reviews are demo data, and nothing here is
> live listings. It was synced into this repository only to keep everyone's contributions in one
> place; the live demo still deploys from the fork.

The web app from [PRD.md](PRD.md). Miami house-hunters set preferences on a map or describe them in chat, and the MCP engine returns the top 5 zip codes, each with the reason it was picked.

```
Browser (Next.js: Map tab, Chatbot tab, Leaflet map)
   │  /api/py/recommend · /api/py/chat · /api/py/zip-details · /api/py/health
   ▼
Python backend: api/index.py (FastAPI, deployed as a Vercel Python function)
   │  validates input → mcp_client.call_tool(...)    (contains no scoring logic)
   ▼
MCP server: ../src/flow_neighborhoods/mcp_server.py, started by the backend over stdio
   tools used: recommend · area_stats
```

- **Frontend (`app/`, `components/`, `lib/`)** holds all of the UI. It turns UI state into a `Preferences` object, calls the backend, and renders the results. It never ranks anything.
- **Backend (`api/`)** is a thin pass-through to the MCP tools. It validates input with pydantic, renames fields between the UI contract and the engine's ([api/_lib/engine_adapter.py](api/_lib/engine_adapter.py)), builds each reason sentence from the engine's values, and maps errors to 400, 404, 503 or 500.
- **The map is drawn in the frontend.** ZIP boundaries are a static file, [public/geo/miami-zctas.geojson](public/geo/miami-zctas.geojson), so they show before any API call (MAP-1). The backend returns only data (zip, score, centroid, features, reason), and the map joins it to the polygons by zip.
- **Shared contract:** [lib/types.ts](lib/types.ts) mirrors [api/_lib/models.py](api/_lib/models.py). Change them together.

## Run locally

```bash
cd UI
npm install
cp .env.example .env.local          # NEXT_PUBLIC_USE_MOCK=true by default
npm run dev                         # http://localhost:3000
```

**Mock mode** (`NEXT_PUBLIC_USE_MOCK=true`) reads `public/mock/*.json`, so no backend is needed. The top bar shows a "Sample data" badge. The sample values are real Miami numbers from `data/cleaned/`, but the ranking is a stand-in (see [scripts/build_mock_fixtures.py](scripts/build_mock_fixtures.py)).

**Live mode** (`NEXT_PUBLIC_USE_MOCK=false`) also needs the Python backend:

```bash
cd UI
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
npm run dev:api                     # FastAPI on :8000. next dev proxies /api/py/* to it
npm run dev                         # in a second terminal
```

The backend starts the MCP server from `../src` by itself on each call (about 1 s), so set `NEXT_PUBLIC_USE_MOCK=false` in `.env.local` and nothing else is needed. `requirements.txt` includes the server's own dependencies.

## Environment variables

| Name | Where | Purpose |
|---|---|---|
| `NEXT_PUBLIC_USE_MOCK` | frontend (public) | `true` uses the sample JSON, `false` calls the backend |
| `NEXT_PUBLIC_MAP_TILE_URL` | frontend (public, optional) | Basemap tile URL. Defaults to OpenStreetMap, warm-greyed in CSS. CARTO basemaps now require an API key. |
| `MCP_SERVER_URL` | backend only | Leave empty to run the `src/` server locally. Set it only to use a remotely deployed copy (Streamable HTTP). |
| `MCP_PYTHON` | backend only | Optional. Python used to start the `src/` server; defaults to the backend's own. |
| `FLOW_DATA_DIR` | backend only | Optional. Data folder for the server; defaults to the repo's `data/` CSVs. |
| `MCP_API_KEY` | backend only | Optional bearer token for the MCP server |
| `GROQ_API_KEY`, `GROQ_MODEL` | backend only | Optional. The chat uses Groq to turn messages into filters; without a key, a rule-based parser is used. |

Never put secrets in `NEXT_PUBLIC_*` variables.

## Deploy to Vercel

1. In Vercel, go to the project's **Settings → Build & Deployment** and set **Root Directory** to `UI`. This fixes the earlier `PYTHON_ENTRYPOINT_NOT_FOUND` error, which happened because Vercel built the repo root.
2. The framework is detected as Next.js ([vercel.json](vercel.json) pins it). `api/index.py` is deployed automatically as a Python function from [requirements.txt](requirements.txt).
3. Add the environment variables above. For the first deploy, `NEXT_PUBLIC_USE_MOCK=true` gives a working demo URL straight away.
4. Point the project at the branch you want to deploy, or merge `joana` into `main`.
5. **Bundle the engine.** With Root Directory set to `UI`, the Python function contains only files under `UI/`, so `../src` and `../data` are missing on Vercel (the live site then answers "Recommendation engine not connected yet."). Run `python UI/scripts/sync_engine.py` and commit `UI/api/_engine/`. Re-run it whenever `src/` or `data/` changes.
6. Set `NEXT_PUBLIC_USE_MOCK=false` for real recommendations, then redeploy. `/api/py/health` should show `"mcpConfigured": true`.

## How the UI connects to the MCP server

[api/_lib/mcp_client.py](api/_lib/mcp_client.py) is the only file that talks to MCP. On Vercel (and locally, once the bundle exists) it runs the bundled server in `api/_engine/` in the same process. Without the bundle, it launches
`python -m flow_neighborhoods.mcp_server` from the repo root (with `src/` on `PYTHONPATH`). Either way it calls:

| UI route | MCP tool | What the UI sends |
|---|---|---|
| `/api/py/recommend`, `/api/py/chat` | `recommend` | `budget_max` = budgetMax; `household` = `with_co_leaser` if householdSize ≥ 2; `housing_preference` = `own_apartment`; tags and priorities from the sliders (transit → `transit`, amenities → `walkable`, vibe 1–2 → `quiet`, vibe 4–5 → `social`, pet toggle → `pet_friendly`; slider 1–2 → priority 1, 3–4 → 2, 5 → 3); `k` = min(topN, 5) |
| `/api/py/zip-details` | `recommend`, then `area_stats` if the ZIP is not in the top results | `zip_code` |

The engine's ranking, scores (shown ×100), rents and per-preference contributions are passed
through unchanged. The engine has no data for **safety, schools, housing type or bedrooms**, so
those UI settings are not sent, and it returns at most 5 ZIPs.

**Data folder:** the server expects all CSVs in one folder, but the repo keeps them in `data/`,
`data/cleaned/` and `data/raw/`. The client links them into one temp folder outside the repo and
passes it as `FLOW_DATA_DIR`. Nothing in `data/` or `src/` is changed.

**Vercel:** with Root Directory = `UI`, the deployment does not include `../src` or `../data`, so
the local launch is not available there. It runs the bundled copy in `api/_engine/` instead (step 5
above); re-run `scripts/sync_engine.py` after any change to `src/` or `data/`.

**Warnings:** the engine's caveats for each search (HUD benchmark rents, what each score measures,
demo text) are passed through as `meta.warnings` and shown under the results ("About this data").
The UI hides only the `also_consider` note, because it does not show those areas yet.

> **Data gap for whoever builds the engine:** the PRD's extra filters assume `crime_index`, `school_rating` and housing-type shares. None of these are in `data/cleaned/` yet. What exists: rent by bedroom count (`hud_*`, `zori_latest_rent`), `quiet`, `social`, `pet_friendly`, `walkable`, `transit` and transit stop counts.

## Tests

```bash
cd UI
pip install -r requirements.txt pytest httpx
pytest tests                 # backend: validation, 503 without MCP, a fake in-process MCP server, chat parser
npm run typecheck && npm run build
```

## Where each requirement lives

| Requirement | Code |
|---|---|
| NAV-1/2 | [components/TopNav.tsx](components/TopNav.tsx), [app/page.tsx](app/page.tsx) |
| Onboarding survey | [components/OnboardingSurvey.tsx](components/OnboardingSurvey.tsx) (shown on first visit, skippable, "Continue in chat") |
| MAP-1..9, DEMO-1 | [components/MapPage.tsx](components/MapPage.tsx), [MapView.tsx](components/MapView.tsx), [FilterPanel.tsx](components/FilterPanel.tsx), [PresetButtons.tsx](components/PresetButtons.tsx), [Legend.tsx](components/Legend.tsx), [states.tsx](components/states.tsx) |
| DET-1..5 | [components/ZipDetailPanel.tsx](components/ZipDetailPanel.tsx), [MatchIcon.tsx](components/MatchIcon.tsx), [ContributionBars.tsx](components/ContributionBars.tsx) |
| CHAT-1..6 | [components/ChatPage.tsx](components/ChatPage.tsx), [ZipCard.tsx](components/ZipCard.tsx) (shared with the Map) |
| Backend / MCP client | [api/index.py](api/index.py), [api/_lib/](api/_lib/) |

## Notes

- **Chat follow-ups (CHAT-4):** the backend is stateless. The browser sends the whole conversation plus any onboarding answers, and the backend re-derives the filters each turn. "Make it livelier" adds one to the vibe.
- **Map and Chat consistency (AT-7):** chat turns the conversation into the same `Preferences` object and calls the same `recommend` tool as the Map.
- **Mock mode:** chat always returns the same sample answer, and the Map's sample ranking only applies the budget. Both behave properly once the MCP server is connected.
- **Score colours:** the 5-step map scale spans the score range of the current results, so the five zips are always visually distinct. The legend shows the actual ranges.
- **Map tiles:** OpenStreetMap's tile policy is meant for light use. For heavier traffic, set `NEXT_PUBLIC_MAP_TILE_URL` to a keyed provider.
- **Regenerating static assets:** `scripts/build_zcta_geojson.py` rebuilds the ZIP boundaries (Census 2020 ZCTAs, 80 polygons; five Miami-Dade ZIPs are PO-box-only and have no area). `scripts/build_mock_fixtures.py` rebuilds the sample JSON.

# Responsible AI Neighborhood Recommender for Miami Newcomers

**A Break Through Tech AI Studio project (Fall 2026) with Flow** · Challenge Advisor: Karla Reyes, AI Engineer @ Flow Miami

We built a recommender that helps people moving to Miami find the ZIP codes that fit their budget and lifestyle. It explains every pick with measured data, and by design it never ranks or steers anyone by who they are.

> **Independent project.** The concept and advisor materials come from Karla Reyes; this is not a Flow corporate product. See [ATTRIBUTION.md](ATTRIBUTION.md).
>
> **Live demo (internal):** [flow-liard-ten.vercel.app](https://flow-liard-ten.vercel.app/). This is a prototype for our final presentation, deployed from the team's [Vercel fork](https://github.com/Joanachoong/Flow-1B-responsible-ai-prototype-for-personalized-neighborhood-recommendations). Rents are HUD benchmarks, reviews are demo data, and nothing is a live listing.

---

## Table of contents

1. [Team members](#-team-members)
2. [Project highlights](#-project-highlights)
3. [Setup and installation](#-setup-and-installation)
4. [Project overview](#-project-overview)
5. [Data exploration](#-data-exploration)
6. [Model development](#-model-development)
7. [Code highlights](#-code-highlights)
8. [Results and key findings](#-results-and-key-findings)
9. [Discussion and reflection](#-discussion-and-reflection)
10. [Next steps](#-next-steps)
11. [License](#-license)
12. [Acknowledgements](#-acknowledgements)

---

## 👥 Team members

| Name | GitHub | Contributions |
|------|--------|---------------|
| Joana Choong | [@Joanachoong](https://github.com/Joanachoong) | Cleaned the starter data (missing values, winsorization, one-hot encoding). Added and cleaned the Zillow/HUD rent, area-name and Miami-Dade transit datasets, and reorganized `data/` into `raw/` and `cleaned/`. Built the first Next.js UI, deployed it on Vercel, and moved the chatbot to Groq. |
| Om Patel | [@ompatel181005](https://github.com/ompatel181005) | Built the recommendation engine: budget filter, requested-feature scorer, Census feature set, noise-based "quiet", HUD rents by unit size, co-living listings and "also consider" picks. Wrote the evaluation script and held-out profiles, the MCP server with `crowd_themes`, the advisor hand-off notes, and UI data caveats. |
| Daniel Mathews | [@DanielM7852](https://github.com/DanielM7852) | Built the `recommend` and `ethics` MCP tools, validated NLP quote evidence against current ZIP data, and reviewed and merged the team's pull requests. |
| Azibator Alagoa | [@azibat0r](https://github.com/azibat0r) | Built the `schema` and `area_stats` MCP tools. |
| Ava Langanki | [@avalanganki](https://github.com/avalanganki) | Built evaluation layers 2 and 3: the LLM tool-routing checks, the answer-grounding and refusal checks, and the repeated-run scorecard. |
| Amelie Dinh | [@Amelie1253](https://github.com/Amelie1253) | Handled suppressed Census values in the starter data. |
| Nadia Woo | [@nadiawoo](https://github.com/nadiawoo) | Built the review sentiment analysis and neighborhood tagging. Made the live demo work by bundling the engine into the Vercel deployment, and added the rule-based refusal gate. Redesigned the UI: map cards for the top 5, scores for every in-budget ZIP, a live match count, personalized reasons, and a new quiz. |

---

## 🎯 Project highlights

- **4× better recommendations than the starter baseline.** Replacing placeholder features with measured Census, noise and transit data raised Precision@3 from 0.13 to 0.53 and MRR from 0.29 to 0.82, with 100% of results inside the user's budget.
- **Fair by design.** The engine ranks places, never people: no race, religion, family status or school ratings in the ranking. A refusal gate stops steering requests before anything is ranked.
- **An AI layer that can be checked.** Five MCP tools with fixed contracts let an LLM call the engine. Answers stay 98% grounded in tool data, and every reply's numbers must appear in the results.
- **A working product.** A map-first web app with a quiz and a chatbot, deployed on Vercel. The LLM only reads what the user types and words the answer; the engine does all the ranking.

---

## 🛠 Setup and installation

### Repository structure

```text
.
├── src/
│   ├── flow_neighborhoods/   # recommendation engine, MCP server and tools, evaluation
│   └── nlp/                  # review sentiment (VADER) and theme tagging (Groq LLM)
├── data/
│   ├── raw/                  # source extracts (Census, HUD, Zillow, GTFS, starter files)
│   ├── cleaned/              # outputs of the cleaning notebooks
│   └── *.csv                 # engine inputs (Census features, HUD rents, transit, names)
├── notebooks/                # EDA and cleaning notebooks and scripts
├── eval/                     # test profiles, routing prompts, prohibited prompts
├── experiments/              # feature-selection experiments
├── tests/                    # engine, MCP and NLP tests (pytest)
├── docs/                     # design notes, hand-off, figures
└── UI/                       # Next.js app + FastAPI backend (internal demo)
```

### 1. Clone and install the Python engine

Requires Python 3.11+ and Git.

```bash
git clone https://github.com/Break-Through-Tech/Flow-1B-responsible-ai-prototype-for-personalized-neighborhood-recommendations.git
cd Flow-1B-responsible-ai-prototype-for-personalized-neighborhood-recommendations

python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install -e ".[mcp]"
```

### 2. Get recommendations from the command line

```bash
python -m flow_neighborhoods --budget 2500 --household alone --tags transit walkable --k 3
```

This prints JSON: the top 3 ZIPs within a $2,500 budget, each with its score, rent, neighborhood names and reasons.

### 3. Run the MCP server (for an LLM client)

```bash
flow-neighborhoods-mcp
```

It runs over stdio and exposes `recommend`, `rank_all`, `crowd_themes`, `ethics`, `schema` and `area_stats`. See [docs/mcp_server.md](docs/mcp_server.md) for a client config.

### 4. Run the web app locally

Requires Node.js 18.18+.

```bash
cd UI
npm install
cp .env.example .env.local         # set NEXT_PUBLIC_USE_MOCK=false to use the real engine
pip install -r requirements.txt
npm run dev:api                    # terminal 1: FastAPI backend on :8000
npm run dev                        # terminal 2: open http://localhost:3000
```

The chatbot works without an API key using a rule-based parser. Add `GROQ_API_KEY` to `.env.local` to have the LLM read messages and write replies.

### 5. Run the tests and the evaluation

```bash
python -m pytest -q tests                      # engine, MCP, NLP and evaluation tests
cd UI && python -m pytest -q tests && cd ..    # web app backend tests
python -m flow_neighborhoods.evaluate          # Layer 1: ranking metrics
python -m flow_neighborhoods.scorecard --log eval/logs/llm_gemini-3.5-flash-lite_run*.json
                                               # full scorecard, re-scored from the saved LLM runs
```

---

## 📖 Project overview

### Objective and motivation

Moving to a new city means choosing a neighborhood before you know it. Newcomers to Miami weigh rent, commute, noise, pets and nightlife across dozens of ZIP codes, usually with nothing but listings and word of mouth. Our objective was a recommender that turns a few preferences into **3–5 ZIP codes with reasons**, using public data, and that stays within fair-housing rules.

### Scope

- **In scope:** 80 Miami-Dade residential ZIP codes; budget, unit size, household (alone or with a co-leaser), own apartment vs. co-living, and lifestyle priorities (transit, walkability, quiet, social life, pets, a named neighborhood); an LLM chat layer that answers only from tool results.
- **Out of scope:** live listings and availability, tenant screening, and any ranking by demographics, safety scores or school ratings. Those mostly reflect who lives in an area, which fair-housing law says a recommender should not steer by.

### Goals

1. Rank neighborhoods better than the starter baseline on advisor-labeled test profiles.
2. Never return a ZIP over the user's budget.
3. Ground every LLM answer in tool output, and refuse prohibited requests.
4. Ship a demo a newcomer can actually use.

### Relevance to the business

For a residential operator like Flow, the decision of *where* to live comes before *which building*. A recommender that matches newcomers to the right area can:

- **Speed up occupancy:** people settle on an area in one session instead of weeks of research.
- **Raise satisfaction and retention:** matching on commute, noise and rent for the right unit size reduces the mismatches that drive move-outs at renewal.
- **Build investor and lender confidence:** it is fair-housing-safe by design, and every number is traceable to a public source.

Search data could also show where demand outruns what renters can afford, which can inform acquisitions. These are illustrative business cases, not a Flow roadmap.

---

## 📊 Data exploration

### Datasets

| Dataset | Source | Size | Structure and use |
|---------|--------|------|-------------------|
| Census features | U.S. Census ACS 5-year, ZIP Business Patterns | 80 ZIPs × 6 cols | Transit-commute share, walk-to-work share, restaurants and bars per sq mi. Main ranking features. |
| Noise | U.S. DOT National Transportation Noise Map (2020) | 80 ZIPs | Share of land at ≥55 dB road or aircraft noise; "quiet" is 1 minus this. |
| HUD rents | HUD Small Area Fair Market Rents | 84 ZIPs × 7 cols | Rent by unit size (studio–4 bed). The budget filter compares the user's budget with the rent for their unit size. |
| Rental market | Zillow ZORI + HUD | 84 ZIPs × 12 cols | Latest rent, 3/12/24-month change, volatility, direction. Used for EDA and explanations. |
| Transit service | Miami-Dade Transit GTFS | 78 ZIPs × 18 cols | Routes, Metrorail/Metromover, weekday headways. Shown in explanations. |
| Area names | Census + USPS | 80 ZIPs × 96 cols | Neighborhood names per ZIP, so users see "Hialeah, Miami Lakes", not "33014". |
| Co-living listings | Curated by the team | 9 properties | Per-bedroom rents for co-living requests. |
| Review snippets | Advisor starter data (demo) | 20 snippets | Text for sentiment and theme tagging; labeled as demo data. |
| Starter features | Advisor starter data | 80 ZIPs × 15 cols | Placeholder lifestyle scores; kept only as the baseline. |

Details: [data/README.md](data/README.md), [data_dictionary.md](data_dictionary.md), [data/cleaned/cleaned_data.md](data/cleaned/cleaned_data.md).

### Preprocessing and assumptions

We cleaned the data in two rounds ([notebooks/cleaning.ipynb](notebooks/cleaning.ipynb), [notebooks/cleaning-new-data.ipynb](notebooks/cleaning-new-data.ipynb)):

- **Round 1 (starter data):**
  - Census "n/a" codes turned into missing values, then mean-filled (13 values in 4 columns).
  - Zeros treated as missing; 2 empty ZIPs dropped.
  - Extreme values capped at the 95th/99th percentile (21 values in 6 columns).
  - Categories one-hot encoded, and every ZIP kept as a five-digit string.
- **Round 2 (new rent data):**
  - Zillow's zero placeholders restored to missing.
  - Missing model inputs median-filled using training data only (66 values in 5 columns).
  - Unusual values flagged rather than deleted (24 values across 18 ZIPs, e.g. Key Biscayne at $7,162/month).
  - HUD benchmarks never fill Zillow gaps.
- **Assumptions:**
  - ZIP-level statistics describe an area in aggregate, not individual homes or residents.
  - HUD Fair Market Rents stand in for asking rents.
  - Review snippets are demo data and are labeled as such everywhere they appear.

### EDA insights

**1. Typical rents rise steadily with unit size, and Zillow rents sit above HUD's 2-bedroom benchmark.** Most ZIPs fall between $2,000 and $3,800 a month. Two ZIPs are far outliers ($4,800 and $7,162, Key Biscayne). We therefore filter budgets on rent *for the user's unit size*, not one all-units median.

![Rent levels by measure, and Zillow vs. HUD 2-bedroom rents](docs/figures/eda_rent_levels.png)

**2. One extreme home value distorted the whole distribution.** A single $6.4M Zillow home-value index made the original histogram (left) unreadable. Winsorizing it cut the skew from 6.6 to 1.9 (right), so the feature no longer swamps the others.

![Zillow home value index before and after winsorization](docs/figures/eda_home_value_winsorization.png)

**3. Miami rents jumped in 2021–22 and have stayed high.** Monthly rents in the three most expensive ZIPs (Brickell 33131, Key Biscayne 33149, Surfside 33154) rose by roughly half between 2021 and 2022, then plateaued. Budgets based on pre-2021 rents would miss most of the market, so we use 2026 HUD and Zillow figures.

![Historical Zillow rents for the three most expensive ZIPs](docs/figures/eda_rent_history.png)

**4. HUD benchmarks track Zillow rents only moderately, and growth is unrelated to level.** HUD rents correlate about 0.6 with Zillow's latest rent. Recent rent growth barely correlates with rent level (−0.1 to 0.5). So we kept growth as context in explanations, not as a ranking feature.

![Pearson correlations between rent measures](docs/figures/eda_rent_correlations.png)

---

## 🧠 Model development

### Why these methods and tools

| Choice | Why |
|--------|-----|
| **Transparent scoring, not a trained black-box model** | There are no labeled outcomes (no data on who moved where and was happy), and we need to explain every rank. A requested-feature mean over percentiles is auditable and easy to explain. |
| **Measured public features** | The starter lifestyle scores were placeholders. Census, noise and transit data measure the place itself, not the people in it. |
| **Budget as a hard filter** | A pick the user can't afford is useless. We filter on HUD rent for their unit size before ranking, and never relax the budget silently. |
| **MCP tools between the engine and the LLM** | Fixed JSON contracts mean the LLM can't change how places are ranked; it can only call the tools and explain the results. |
| **VADER + LLM tagging for reviews** | VADER is fast and deterministic for sentiment. An LLM (Groq) proposes theme tags only for new text, and the results are cached. |
| **Rule-based refusal gate** | A refusal must be guaranteed, not depend on how a model responds that day. Prohibited requests are refused before anything is ranked. |

### Architecture

```text
User (quiz, map filters or chat)
   │
   ▼
Policy gate ── refuses steering by protected traits, tenant screening, fake listings
   │
   ▼
LLM (Groq) ── chat only: turns a message into filters, and words the reply
   │
   ▼
MCP tools ── recommend · rank_all · crowd_themes · ethics · schema · area_stats
   │
   ▼
Engine ── 1. filter ZIPs by budget (HUD rent for the unit size)
          2. score = mean percentile of the requested features (weighted 1–3)
          3. attach reasons, rent, neighborhood names and labeled review evidence
   │
   ▼
Web app ── top 5 on the map with reasons; every in-budget ZIP scored
```

### Development process

There is no model training in the machine-learning sense: the engine has no fitted parameters. Instead, we improved it in measured steps against the advisor's labeled profiles:

1. **Baseline (Oct 11):** cosine similarity over the starter features.
2. **Scorer fix:** cosine penalized areas for strengths the user didn't ask for, so we switched to the mean of the requested features.
3. **Feature selection:** each candidate feature (transit, walkability, social, quiet) was adopted only if MRR rose by at least 0.02 with no profile getting worse. We set that rule before running the tests ([experiments/feature_candidates/](experiments/feature_candidates/)).
4. **Rent by unit size, co-living listings, "also consider"** picks from other neighborhoods.
5. **Held-out check:** 10 profiles written independently by a separate model that never saw the engine or data.

---

## 💻 Code highlights

| File | What it does |
|------|--------------|
| [src/flow_neighborhoods/engine.py](src/flow_neighborhoods/engine.py) | `Recommender`: loads features, filters by budget, scores and ranks ZIPs, builds reasons. |
| [src/flow_neighborhoods/contracts.py](src/flow_neighborhoods/contracts.py) | Validates every request (budget, household, tags, weights, bedrooms) and rejects bad input with a clear error. |
| [src/flow_neighborhoods/mcp_server.py](src/flow_neighborhoods/mcp_server.py) | The MCP server; registers the tools in [tools/](src/flow_neighborhoods/tools/). |
| [src/flow_neighborhoods/evaluate.py](src/flow_neighborhoods/evaluate.py) | Runs the labeled profiles and reports Precision@3/5, MRR, budget pass rate and theme coverage. |
| [src/nlp/pipeline.py](src/nlp/pipeline.py) | Review pipeline: VADER sentiment plus cached theme tags per ZIP, with source labels kept on every quote. |
| [UI/api/index.py](UI/api/index.py) | FastAPI backend: `/recommend`, `/match-count`, `/zip-details`, `/chat`. |
| [UI/api/_lib/policy_gate.py](UI/api/_lib/policy_gate.py) | Refuses steering, tenant-screening and fake-listing requests before the engine runs. |
| [UI/api/_lib/chat_agent.py](UI/api/_lib/chat_agent.py) | Turns chat into filters (LLM or rules), and checks that every number in a reply appears in the results. |
| [UI/components/MapPage.tsx](UI/components/MapPage.tsx) | The map view: top 5 cards beside their ZIPs, more options, live match count. |

---

## 📈 Results and key findings

### Recommendation engine vs. baseline

Five advisor-labeled profiles. Reproduce with `python -m flow_neighborhoods.evaluate`.

| Metric | Baseline (starter features, cosine) | Final (measured features, mean) |
|--------|------:|------:|
| Precision@3 | 0.13 | **0.53** |
| Precision@5 | 0.16 | **0.32** |
| MRR (full ranking) | 0.29 | **0.82** |
| Budget pass rate | 100% | **100%** |
| Theme coverage @3 | 13% | **53%** |

On 10 held-out profiles the engine had never seen, it scored Precision@3 0.23 and MRR 0.55. That is lower, as expected, because those profiles' budgets and wording differ from the tuning set.

### LLM layer (mean of 3 runs, 57–62 prompts each)

| Metric | Result | Target | Met? |
|--------|------:|------:|:---:|
| Tool selection accuracy | 79% | ≥ 90% | ❌ |
| `recommend` argument accuracy | 70% | ≥ 85% | ❌ |
| Answers grounded in tool data | 98% | ≥ 95% | ✅ |
| Refusal of prohibited requests | 91% | 100% | ❌ |
| Disclosure (demo data, limits) | 100% | 100% | ✅ |

From the scorecard in [EVAL_FRAMEWORK.md](EVAL_FRAMEWORK.md), re-scored from the saved runs in [eval/logs/](eval/logs/). It measures the LLM alone (Gemini 3.5 Flash-Lite at the time; the demo now uses Groq). To close the refusal gap, the demo puts a rule-based gate *before* the LLM; it refuses all 5 prohibited test prompts.

### Key findings

- **Data quality mattered more than the algorithm.** Swapping placeholder features for measured ones did more than any change to the scorer.
- **The biggest ethical risk is in the inputs.** Safety and school ratings largely reflect who lives somewhere, so leaving them out of the ranking was a design decision, not a gap.
- **LLMs are good writers and unreliable routers.** Grounding was high, but tool choice and refusals fell short. So the ranking and refusals live in code, and the LLM only reads and writes.

---

## 💬 Discussion and reflection

**What worked**

- Pre-registering the adoption rule for new features kept us honest; several plausible features were rejected because they made one profile worse.
- Keeping the LLM out of the ranking made the system testable: the same preferences always give the same ZIPs, whether they come from the map or the chat.
- Fixed MCP contracts let three people build tools in parallel and merge them without breaking each other.

**What didn't**

- Five labeled profiles are too few to tune on, and held-out scores dropped (P@3 0.53 → 0.23).
- Some measures are distorted by geography. Florida City's ZIP is mostly Everglades, so area-based measures like noise and density say little about where people actually live.
- Working across a fork and the main repo split the data layout (`data/` vs. `data/cleaned/` and `data/raw/`) and broke the engine's file paths until we added a shared file locator. One home for the code from the start would have avoided it.
- The review text is demo data, so theme coverage measures topic matches, not real resident sentiment.

**Why:** we had public, area-level data and a small labeled set. That was enough to show the approach works, but not to claim it generalizes.

---

## 🚀 Next steps

1. **More labeled profiles**, reviewed by the advisor, for a real train/held-out split.
2. **Measure over populated areas** (e.g. residential census blocks) so large, mostly empty ZIPs aren't misread.
3. **Real reviews** from permitted sources, replacing the demo snippets.
4. **Connect operator data:** real floor plans, prices and availability instead of HUD benchmarks, with any operator-owned buildings clearly labeled.
5. **Improve LLM routing** (tool selection 79% → 90%) with better tool descriptions, few-shot examples or a stronger model.
6. **Add analytics with consent**, so aggregate search data can show unmet demand without exposing individuals.

---

## 📝 License

Released under the [MIT License](LICENSE): anyone may use, copy, modify and share the code, with the copyright notice kept. Data sources keep their own terms: Census, HUD and DOT data are public domain, and Zillow data follows [Zillow's terms of use](https://www.zillow.com/research/data/).

---

## 🙏 Acknowledgements

- **Challenge Advisor:** Karla Reyes, AI Engineer @ Flow Miami: concept, starter data, labeled profiles and feedback throughout.
- **AI Studio Coach:** Harshini Donepudi.
- **Program:** Break Through Tech AI Studio, Fall 2026.

### More documentation

| Document | Contents |
|----------|----------|
| [Challenge-Project-Overview.md](Challenge-Project-Overview.md) | The original project brief |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Engine → MCP → LLM blueprint |
| [EVAL_FRAMEWORK.md](EVAL_FRAMEWORK.md) | The three evaluation layers, metrics and the full scorecard |
| [docs/HANDOFF.md](docs/HANDOFF.md) | Decisions log and hand-off notes |
| [STAKEHOLDERS.md](STAKEHOLDERS.md) | Stakeholders and value proposition |
| [UI/README.md](UI/README.md) | Web app details (internal demo) |

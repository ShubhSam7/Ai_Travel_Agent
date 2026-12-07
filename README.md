# AI Travel Agent

An India-first multi-agent travel planner, built only on free tiers: LangGraph agents, MCP tool servers, a FastAPI backend, a fine-tuned small model, and a Next.js page for sharing plans.

## Status
| Phase | What | State |
|---|---|---|
| 1 | Skeleton: uv project, Pydantic contracts, LiteLLM router (Groq → Gemini), FastAPI `/health`, SearXNG compose | ✅ |
| 2 | MCP servers: **weather** ✅ · **geo** ✅ (+ metro) · **stays** ✅ · **rail** ✅ · **research** ✅ (Reddit, Instagram, X, group trips) · flight | in progress |
| 3 | LangGraph agents + supervisor graph | — |
| 4 | API: `/api/plans`, share slugs, SSE progress, `/api/suggest` | ✅ |
| 5 | Next.js web app: trip form, live progress, plan page with map, share link, PDF | ✅ (rule-based planner until phase 3) |
| 6 | Traveller insights: Reddit, Instagram, X, web ✅ · RAG + YouTube transcripts | in progress |
| 7 | Fine-tune Qwen2.5-1.5B (Unsloth, Colab) → HF Space | — |
| 8 | Deploy (Vercel + Render/HF + Neon) | — |

## Quick start
```bash
brew install uv            # once
uv sync                    # Python 3.12 venv + deps
cp .env.example .env       # add GROQ_API_KEY and/or GEMINI_API_KEY (free)
uv run pytest -q
uv run uvicorn backend.app.main:app --reload --port 8791   # GET /health
docker compose up -d searxng                                # free meta-search for phase 6
uv run python scripts/load_rail.py                          # once: ~99 MB open rail data → data/rail.db
```

## Run the app
```bash
uv run uvicorn backend.app.main:app --reload --port 8791   # API
npm --prefix web install                                   # once
npm --prefix web run dev                                   # web → http://localhost:3005
```
Open http://localhost:3005 and press **Try an example**. The first search for a new place can take 20–60 s because the free OpenStreetMap servers are slow. After that it's cached and takes seconds.

Until the LLM agents arrive (phase 3), plans come from the **rule-based planner** in [backend/app/planner.py](backend/app/planner.py). It calls the same code the MCP servers expose. The API and UI won't change when the agents replace it.

### Frontend structure
[web/src](web/src) is organised by feature: `features/trip-form`, `features/plan`, and `shared/` (`api/` client + types, `ui/`, `lib/`). Two scripts enforce the rules:
- `npm --prefix web run check:boundaries` fails if one feature imports another, if `shared/` imports a feature, or if there are barrel `index.ts` files.
- `npm --prefix web run check:bundle` fails if a route goes over its JS budget (brotli, measured after `build`).
- `npm --prefix web run check` runs typecheck, boundaries, build and bundle together.

## Social data and credits
- **Reddit:** uses the official API through PRAW, read-only and free. Create a "script" app at https://www.reddit.com/prefs/apps and set `REDDIT_CLIENT_ID` and `REDDIT_CLIENT_SECRET` in `.env`. Until then, Reddit threads are found through DuckDuckGo (free), and the top thread's comments are read through ScrapeCreators (1 credit).
- **Instagram and X:** go through ScrapeCreators (`SCRAPECREATORS_API_KEY`). It's a hosted API, so no account login and no ban risk. Each call costs about 1 credit.
- **Credit use:** a trip uses about 3 credits per stop, for up to `SOCIAL_MAX_STOPS` stops. Every result is cached for 30 days, so re-planning the same place costs nothing. Below `SOCIAL_MIN_CREDITS` the planner skips social calls and carries on.
- **Checking your balance:** `GET /health` shows the remaining credits.
- **Not used:** instagrapi and twikit need real account logins and break those sites' terms. RailKit's free tier is 50 calls a month through obfuscated code.

## MCP servers
Each server is a standalone process that speaks MCP over stdio. The agents connect to them, and so can Claude Desktop or the MCP Inspector.

```bash
npx @modelcontextprotocol/inspector uv run python -m mcp_servers.weather.server
```

| Server | Tools | Free data |
|---|---|---|
| **weather** | `season_fit`, `weather_forecast`, `best_months` | Open-Meteo plus the curated monsoon rules in [data/seasons.yaml](data/seasons.yaml) |
| **geo** | `locate`, `road_route` (cab and bus INR bands, redBus links), `nearby_attractions` (searched per interest, capped per category), `metro` (systems, lines, stations), `destination_guide` | OSRM, OSM Overpass, Wikipedia geosearch, Wikivoyage, [data/metro.yaml](data/metro.yaml) |
| **stays** | `find_stays` (mix of hotel, hostel, homestay, apartment and camp), `booking_links` (Airbnb, Booking, Google Hotels), `estimate_stay_cost` | OSM Overpass + [data/fares.yaml](data/fares.yaml) |
| **research** | `social_insights` (Reddit, Instagram, X, each with source, author, likes and date), `group_trips` (trips you can join with strangers, with price-from, duration, departure dates, fits-budget), `activity_web` (guides and operators per interest), `web_search` | Reddit official API (PRAW), ScrapeCreators, DuckDuckGo |
| **rail** | `search_stations`, `stations_near`, `trains_between` (all of a city's stations, class-wise fares, `via_railheads` for towns without a station) | datameet/railways (ODbL) |

Place names can carry a state hint (`"Manali, Himachal Pradesh"`). Famous names that are ambiguous, and whole states (`"Goa"`), are resolved through `known_places` and `state_anchors` in the YAML.

All HTTP goes through [mcp_servers/common/http.py](mcp_servers/common/http.py), which adds a SQLite cache (`data/cache.db`), per-host rate limits, retries and mirror fallback.

## Layout
```
backend/app/   models.py (shared contracts) · llm.py (role-based LLM router) · config.py · main.py · graph/
mcp_servers/   one folder per MCP server (logic.py = testable core, server.py = MCP tools)
data/          seasons.yaml (curated India season rules) · raw/ (downloaded open datasets)
finetune/      dataset, Colab notebook, eval, HF Space serving   (phase 7)
web/           Next.js app                                       (phase 5)
```

## Notes
- **The rail timetable is a 2016 snapshot.** Station locations and which cities have direct trains are mostly still right, but train numbers and timings may have changed, and newer trains such as Vande Bharat are missing. Every result says so and links to IRCTC. `RailSource` is the one place to change when you plug in a fresher source.
- **Public Overpass servers are often overloaded.** Some return a 502, and some return a 200 status with an HTML error page. The client fails over across 4 mirrors, so a first lookup can take 15–50 s. Results are cached for 7 days, so repeats take about 0.1 s.
- **MCP 2.x:** a tool that returns a bare list sends one content block per item. Tools here return objects (`{"stays": [...]}`) so that context such as `place` or `data_as_of` travels with the data.
- The MCP Python SDK is **2.x**. Use `from mcp.server.mcpserver import MCPServer`; the old `FastMCP` import no longer works.
- No free, ToS-compliant API exists for Instagram search or Airbnb/Booking listings. Stays come from OpenStreetMap, plus search links that open those sites with the trip details already filled in.

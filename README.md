# AI Travel Agent

**[Try it live](https://tripplanner-sand-six.vercel.app/)**

[![TripPlanner home page](https://raw.githubusercontent.com/ShubhSam7/portfolio/master/public/demo/ai-travel-agent.jpg)](https://tripplanner-sand-six.vercel.app/)

An India-first multi-agent travel planner, built only on free tiers: LangGraph agents, MCP tool servers, a FastAPI backend, and a Next.js page for sharing plans.

Describe a trip in English, Hindi or Hinglish. The planner works out routes, fares, stays and weather, then lets you refine the plan by chatting.

**Design rule:** the tools supply the facts (routes, fares, stays, weather) and the LLM only reasons on top of them.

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

Plans come from the **LangGraph planning graph** in [backend/app/graph](backend/app/graph). The tools supply the facts (routes, fares, stays, weather), and the LLM reasons on top of them. See [AI layer](#ai-layer).

## Finding places
Place names go through one resolver ([geocode.py](mcp_servers/common/geocode.py)): the curated list in
`data/seasons.yaml` (small hill towns the free geocoders confuse, e.g. Jibhi, Shoja, Tirthan Valley) → a cache of
resolved places → **Mappls** when `MAPPLS_API_KEY` is set → Ola Maps → Open-Meteo → Geoapify. Every answer must match
the typed name and any state given. When nothing matches, or a stop lands far from the rest of the trip, an LLM
rewrites the name as "Place, District, State" using the trip's other stops ([places.py](backend/app/places.py)).

## Deploy

The web app and the API deploy separately. The API builds plans in the background after it replies, streams progress, and keeps saved plans in SQLite. Serverless hosts (such as Vercel functions) stop after the reply and don't keep files, so the API needs a host that stays running and has a disk.

**API on a container host** (Render, Railway, Fly.io, a VM). The [Dockerfile](Dockerfile) installs dependencies and builds the offline rail timetable into the image:
```bash
docker build -t travel-api .
docker run -p 8791:8791 --env-file .env -v travel-state:/app/state travel-api
```
- Mount a persistent disk at `/app/state`, which holds saved plans (`app.db`) and the cache (`cache.db`). Without one, shared plan links break after each restart.
- Set your keys from `.env` in the host's settings, plus `CORS_ORIGINS=https://<your-site>.vercel.app`. To allow Vercel preview links too, set `CORS_ORIGIN_REGEX=https://<project>-[\w-]+\.vercel\.app`.
- The host's `PORT` variable is used if set. The default is 8791.

**On Railway** (the setup this project uses). Railway builds the root `Dockerfile` by itself; set the rest in the dashboard:
1. **New Project → Deploy from GitHub repo →** this repo. In the service's **Settings**, pick the branch to deploy.
2. **Add a volume** (right-click the service, or Cmd+K → Volume) with mount path **`/app/state`**. Saved plans, the cache and map tiles live there, so share links survive redeploys.
3. **Variables → Raw Editor:** paste the keys from your `.env` (`GROQ_API_KEY`, `GEMINI_API_KEY`, `RAILRADAR_API_KEY`, `OLA_MAPS_API_KEY`, `GEOAPIFY_API_KEY`, `SERPAPI_API_KEY`, `SCRAPECREATORS_API_KEY`, `YOUTUBE_API_KEY`, and the rest you use), then add `PORT=8791`, plus the two CORS settings above once the Vercel address is known.
4. **Settings → Networking → Generate Domain**, target port **8791**. That `https://….up.railway.app` address is the web app's `NEXT_PUBLIC_API_URL`.
5. **Settings → Deploy → Healthcheck Path** `/health`. The first build takes a few minutes: it installs the Python packages and builds the rail timetable.

**Web app on Vercel.** Import the repo as a single project with root directory `web`; [web/vercel.json](web/vercel.json) sets the build. Add `NEXT_PUBLIC_API_URL=https://<your-api-host>`, then redeploy whenever that address changes, because it's built into the page.

## AI layer
LLMs go through one role-based router, [backend/app/llm.py](backend/app/llm.py): Groq `gpt-oss-120b` first, Gemini Flash as fallback. All prompts live in [backend/app/prompts.py](backend/app/prompts.py). Every agent replies in the user's own style (English, Hindi or Hinglish), and is told to use only facts from the plan or the tools.

| Agent | Where | What it does |
|---|---|---|
| **Intake** | `POST /api/intake` · "✨ Describe your trip" on the home page | Turns free text like *"Delhi se 4 log, 5 din, 40k mein pahad"* into the form. Asks up to 3 follow-up questions, with tap-to-answer options. The server checks required fields and past dates itself, and asks which state when a place name is ambiguous. |
| **Narrator** | last node of the graph | Writes the overview, a note for each day, the best tips (only with source links that are really in the plan), watch-outs, and ways to save if the trip is over budget. |
| **Chat** | `POST /api/plans/{slug}/chat` (SSE) · "✨ Ask about this trip" | Answers questions from a compact plan digest ([backend/app/digest.py](backend/app/digest.py)). It can call tools: plan sections, the forecast, places, stays, trains and web search. Change requests come back as a proposal with an **Apply** button. The history is saved with the plan. |
| **Refine** | `POST /api/plans/{slug}/refine` | Turns "make it cheaper / add Hampi / swap day 3" into a patch and builds a **new version** (new slug, `parent` link), so old shared links never change. Each tool result is keyed by its inputs, so only steps whose inputs changed run again. A budget change reuses almost everything. |

```
destination → prepare ─(Send per research step not reused)→ run_step ─┐
                    └──────────────(all reused)────────────────────────┴→ compose → narrate
```
With no `GROQ_API_KEY`/`GEMINI_API_KEY`, or with `AI_ENABLED=false`, plans still work: you get the deterministic plan without the AI summary, and intake and chat return 503.

### Frontend structure
[web/src](web/src) is organised by feature: `features/trip-form`, `features/plan`, and `shared/` (`api/` client + types, `ui/`, `lib/`). Two scripts enforce the rules:
- `npm --prefix web run check:boundaries` fails if one feature imports another, if `shared/` imports a feature, or if there are barrel `index.ts` files.
- `npm --prefix web run check:bundle` fails if a route goes over its JS budget (brotli, measured after `build`).
- `npm --prefix web run check` runs typecheck, boundaries, build and bundle together.

## Social data and credits
- **Reddit:** needs no Reddit account or key ([mcp_servers/research/reddit.py](mcp_servers/research/reddit.py)). Threads are found with SerpAPI Google search when `SERPAPI_API_KEY` is set (250 free searches a month), or DuckDuckGo otherwise. Each thread is read from Reddit's public `.json`, waiting 1.5 s between threads. Some networks get a 403 from Reddit; there, the thread is read through ScrapeCreators instead (1 credit). Gemini then writes grouped tips, and each tip links to its thread. Try it: `uv run python -m mcp_servers.research.reddit "5 day Kyoto itinerary tips"`.
- **Instagram and X:** go through ScrapeCreators (`SCRAPECREATORS_API_KEY`). It's a hosted API, so no account login and no ban risk. Each call costs about 1 credit.
- **Credit use:** a trip uses about 3 credits per stop, for up to `SOCIAL_MAX_STOPS` stops. Every result is cached for 30 days, so re-planning the same place costs nothing. Below `SOCIAL_MIN_CREDITS` the planner skips social calls and carries on.
- **Checking your balance:** `GET /health` shows the remaining credits.
- **Not used:** instagrapi and twikit need real account logins and break those sites' terms. RailKit's free tier is 50 calls a month through obfuscated code.

## MCP servers
Each server is a standalone process that speaks MCP over stdio. MCP clients such as Claude Desktop or the MCP Inspector can connect to them. The planner's own agents call the same functions directly in Python.

```bash
npx @modelcontextprotocol/inspector uv run python -m mcp_servers.weather.server
```

| Server | Tools | Free data |
|---|---|---|
| **weather** | `season_fit`, `weather_forecast`, `best_months` | Open-Meteo plus the curated monsoon rules in [data/seasons.yaml](data/seasons.yaml) |
| **geo** | `locate`, `road_route` (cab and bus INR bands, redBus links), `nearby_attractions` (searched per interest, capped per category), `metro` (systems, lines, stations), `destination_guide` | OSRM, Geoapify Places (OSM data; Overpass fallback), Wikipedia geosearch, Wikivoyage, [data/metro.yaml](data/metro.yaml) |
| **stays** | `find_stays` (mix of hotel, hostel, homestay, apartment and camp), `booking_links` (Airbnb, Booking, Google Hotels), `estimate_stay_cost` | Geoapify Places (OSM data; Overpass fallback) + [data/fares.yaml](data/fares.yaml) |
| **research** | `reddit_tips` (Gemini tips from Reddit threads, each with its source link), `social_insights` (Reddit, Instagram, X, each with source, author, likes and date), `group_trips` (trips you can join with strangers, with price-from, duration, departure dates, fits-budget), `activity_web` (guides and operators per interest), `web_search` | Reddit public threads, SerpAPI or DuckDuckGo, ScrapeCreators, Gemini |
| **rail** | `search_stations`, `stations_near`, `trains_between` (all of a city's stations, class-wise fares, `via_railheads` for towns without a station) | datameet/railways (ODbL) |

Place names can carry a state hint (`"Manali, Himachal Pradesh"`). Famous names that are ambiguous, and whole states (`"Goa"`), are resolved through `known_places` and `state_anchors` in the YAML.

All HTTP goes through [mcp_servers/common/http.py](mcp_servers/common/http.py), which adds a SQLite cache (`data/cache.db`), per-host rate limits, retries and mirror fallback.

## Status
| Phase | What | State |
|---|---|---|
| 1 | Skeleton: uv project, Pydantic contracts, LiteLLM router (Groq → Gemini), FastAPI `/health`, SearXNG compose | ✅ |
| 2 | MCP servers: **weather** ✅ · **geo** ✅ (+ metro) · **stays** ✅ · **rail** ✅ · **research** ✅ (Reddit, Instagram, X, group trips) · flight | in progress |
| 3 | LangGraph planning graph + LLM agents: Intake (free text → trip), Narrator (AI summary), Chat (Q&A + tools), Refine (versioned re-plans) | ✅ |
| 4 | API: `/api/plans`, share slugs, SSE progress, `/api/suggest` | ✅ |
| 5 | Next.js web app: trip form, live progress, plan page with map, share link, PDF | ✅ |
| 6 | Traveller insights: Reddit, Instagram, X, web ✅ · RAG + YouTube transcripts | in progress |
| 7 | Fine-tune Qwen2.5-1.5B (Unsloth, Colab) → HF Space | planned |
| 8 | Deploy (Vercel + Render/HF + Neon) | — |

## Layout
```
backend/app/   models.py (shared contracts) · llm.py (role-based LLM router) · prompts.py · digest.py · planner.py (deterministic helpers) · main.py · graph/ (LangGraph graph + agents)
mcp_servers/   one folder per MCP server (logic.py = testable core, server.py = MCP tools)
data/          seasons.yaml (curated India season rules) · raw/ (downloaded open datasets)
finetune/      planned: dataset, Colab notebook, eval, HF Space serving   (phase 7)
web/           Next.js app                                       (phase 5)
```

## Notes
- **Trains come from RailRadar's live timetable** when `RAILRADAR_API_KEY` is set ([mcp_servers/rail/railradar.py](mcp_servers/rail/railradar.py)). The planner makes one `trains/between` call per city pair with `byCity` and the travel date, so it only gets trains running that day, including new ones such as Vande Bharat. Results are cached for a day, and a trip uses about 2–4 calls (free plan: 500 a month; calls stop when fewer than 20 are left). RailRadar's between endpoint doesn't list coach classes, so classes are inferred from the train type. Without a key, on a failed call, or past the quota, it uses the free 2016 snapshot (datameet). Trains shown from the snapshot are then checked one by one (`trains/{number}`, cached 7 days) and flagged if discontinued, renumbered, or not running that day. Always book on IRCTC.
- **Places come from Geoapify** when `GEOAPIFY_API_KEY` is set (free: 3,000 credits a day; 1 credit per call of up to 20 places). A stop uses about 8 calls: one per interest, 3 for stays and 1 for metro. Results are cached for 30 days per rounded location ([mcp_servers/common/osm.py](mcp_servers/common/osm.py)), so a first lookup takes about 1 s and a repeat about 5 ms. Geoapify returns the raw OSM tags, so the classification is the same as before. Without a key, or if Geoapify fails, lookups go to the public Overpass servers. Those are often overloaded, so a first lookup there can take 15–50 s.
- **MCP 2.x:** a tool that returns a bare list sends one content block per item. Tools here return objects (`{"stays": [...]}`) so that context such as `place` or `data_as_of` travels with the data.
- The MCP Python SDK is **2.x**. Use `from mcp.server.mcpserver import MCPServer`; the old `FastMCP` import no longer works.
- No free, ToS-compliant API exists for Instagram search or Airbnb/Booking listings. Stays come from OpenStreetMap, plus search links that open those sites with the trip details already filled in.

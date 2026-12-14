# Backend API (FastAPI + planner + MCP logic). The web app deploys separately (Vercel, root dir `web`).
#   docker build -t travel-api .
#   docker run -p 8791:8791 --env-file .env -v travel-state:/app/state travel-api
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"

# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend backend
COPY mcp_servers mcp_servers
COPY scripts scripts
COPY data data

# Offline 2016 rail timetable (data/rail.db is git-ignored): download, build, drop the raw files.
RUN python scripts/load_rail.py && rm -rf data/raw/datameet

# Saved plans and the HTTP cache go to /app/state: mount a persistent disk there,
# or shared plan links stop working after a restart.
ENV APP_DB_PATH=/app/state/app.db CACHE_PATH=/app/state/cache.db PORT=8791
EXPOSE 8791
CMD ["sh", "-c", "uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT}"]

# NotesMCP central server image. One worker, one process: webhook replay, SSE and agent wake-ups
# are in-process state, so do not run several replicas against the same data volume.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
# The postgres extra lets the same image run on NOTESMCP_DATABASE_URL=postgresql://...
RUN uv sync --frozen --no-dev --extra postgres

ENV PATH="/app/.venv/bin:${PATH}" \
    NOTESMCP_WEB_HOST=0.0.0.0 \
    NOTESMCP_SQLITE_PATH=/data/notes.db \
    NOTESMCP_REQUIRE_AUTH=1
VOLUME /data
EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8765/readyz', timeout=4)"

# Refuses to start on a public bind until an API key exists. Mint one first with
#   docker compose run --rm notesmcp notesmcp --mint-key my-laptop
CMD ["notesmcp", "--web"]

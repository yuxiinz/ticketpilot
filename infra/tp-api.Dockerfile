# tp-api (S1 decision API). Built from the repository root with the allowlist in .dockerignore.
FROM python:3.11-slim

COPY --from=ghcr.io/astral-sh/uv:0.8.19 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never

WORKDIR /app
COPY pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
COPY configs ./configs
RUN uv sync --locked --no-dev

RUN useradd --system --uid 10001 tp
USER tp
ENV TP_LABEL_MAPPING=/app/configs/label_mapping.yaml \
    TP_PRIORITY_RULES=/app/configs/priority_rules.yaml
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=6 \
  CMD ["/app/.venv/bin/python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]
CMD ["/app/.venv/bin/uvicorn", "ticketpilot.serving.api:app_from_env", "--factory", "--host", "0.0.0.0", "--port", "8000"]

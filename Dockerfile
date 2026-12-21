# syntax=docker/dockerfile:1
FROM python:3.12-slim-trixie AS build
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY livebox_mcp.py livebox_admin.py livebox_credentials.py livebox_transport.py README.md LICENSE ./
# Non éditable : le projet est installé depuis sa wheel, seul .venv passe dans l’image finale.
RUN uv sync --locked --no-dev --no-editable

FROM python:3.12-slim-trixie
LABEL org.opencontainers.image.source="https://github.com/Romariin/livebox-mcp" \
      org.opencontainers.image.licenses="MIT" \
      io.modelcontextprotocol.server.name="io.github.Romariin/livebox-mcp"
RUN useradd --system --uid 10001 --no-create-home livebox
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER livebox
ENTRYPOINT ["livebox-mcp"]

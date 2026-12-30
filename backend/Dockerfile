FROM node:22-bookworm-slim AS swagger

ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/

WORKDIR /swagger
COPY swagger/package.json swagger/package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts

FROM ghcr.io/astral-sh/uv:0.9.8 AS uv

FROM python:3.12-slim-bookworm
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:${PATH}"
COPY pyproject.toml uv.lock ./
RUN --mount=from=uv,source=/uv,target=/bin/uv uv sync --locked --no-dev --no-install-project --no-cache
COPY gateway ./gateway
COPY migrations ./migrations
COPY --from=swagger /swagger/node_modules ./swagger/node_modules
USER 10001:10001
CMD ["uvicorn", "gateway.main:app", "--host", "0.0.0.0", "--port", "8000", "--limit-concurrency", "64", "--no-access-log", "--no-proxy-headers"]

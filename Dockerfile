# ---- PWA build ----
FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# ---- Python app (api + worker) ----
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY pyproject.toml README.md ./
COPY fanoos/ fanoos/
RUN pip install .
COPY config/ config/
COPY --from=web /web/dist web/dist
RUN useradd --system --uid 10001 fanoos && chown -R fanoos /app
USER fanoos
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8000/api/health')" || exit 1
CMD ["uvicorn", "fanoos.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

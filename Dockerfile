# ---- PWA build ----
# The PWA is the same on every CPU, so build it natively (no QEMU emulation for arm64).
FROM --platform=$BUILDPLATFORM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# ---- Python app (api + worker) ----
FROM python:3.12-slim
LABEL org.opencontainers.image.source="https://github.com/navidkh/Fanoos" \
      org.opencontainers.image.description="Fanoos: news-driven views on a stock and crypto watchlist"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    DATABASE_URL=sqlite:////app/data/fanoos.db
WORKDIR /app
COPY pyproject.toml README.md ./
COPY fanoos/ fanoos/
RUN pip install .
COPY config/watchlist.example.yaml /app/defaults/watchlist.example.yaml
COPY --from=web /web/dist web/dist
COPY docker/entrypoint.py /usr/local/bin/fanoos-entrypoint.py
RUN useradd --system --uid 10001 --user-group fanoos && mkdir -p /app/config /app/data
EXPOSE 8000
ENTRYPOINT ["python", "/usr/local/bin/fanoos-entrypoint.py"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8000/api/health')" || exit 1
CMD ["uvicorn", "fanoos.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

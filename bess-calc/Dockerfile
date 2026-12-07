# Build from the bess-calc directory:
#   docker build -t bess-calc .
#   docker run --rm -p 8000:8000 bess-calc   # then open http://localhost:8000/demo

FROM node:22-slim AS widget
WORKDIR /src/widget
COPY widget/package.json widget/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY widget/ ./
RUN npm run build

FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/engine/src \
    BESSCALC_LEADS_DB=/app/var/leads.db \
    BESSCALC_ANALYTICS_DB=/app/var/analytics.db

WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY engine/src engine/src
COPY api api
COPY data/reference data/reference
COPY widget/embed widget/embed
COPY --from=widget /src/widget/dist/widget.js widget/dist/widget.js

RUN useradd --system --uid 10001 --no-create-home app \
    && mkdir -p /app/var \
    && chown app /app/var
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]

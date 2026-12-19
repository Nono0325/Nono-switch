# ==============================================================================
#  Rack Master OS — Multi-Stage Production Dockerfile (linux/amd64 + linux/arm64)
#  Stage 1: Build Vue 3 + Vite static frontend offline bundle
#  Stage 2: Hardened Python 3.11 runtime (non-root user, zero hardcoded secrets)
# ==============================================================================
FROM node:25-alpine AS frontend-builder

WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY frontend/ ./
RUN mkdir -p /build/master/static && npm run build

FROM python:3.11-slim-bookworm

ARG VERSION=13.0.0
LABEL org.opencontainers.image.title="Rack Master OS" \
      org.opencontainers.image.description="Modular Edge AI, Cloud NAS & Heterogeneous Home Server Rack OS" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="https://github.com/Nono0325/Nono-switch"

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
    git curl iputils-ping openssh-client ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY master/requirements.txt /app/master/requirements.txt
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r /app/master/requirements.txt

COPY VERSION /app/VERSION
COPY master /app/master
COPY agents /app/agents
COPY packaging /app/packaging
COPY --from=frontend-builder /build/master/static /app/master/static

RUN rm -f /app/master/config.yaml \
    && cp /app/master/config.example.yaml /app/master/config.yaml \
    && useradd -m -u 1000 -s /usr/sbin/nologin rackmaster \
    && mkdir -p /app/master/data \
    && chown -R rackmaster:rackmaster /app \
    && chmod 700 /app/master/data

USER rackmaster

VOLUME ["/app/master/data"]
EXPOSE 8080 8090 9102/udp

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=3)" || exit 1

WORKDIR /app/master
CMD ["python", "main.py"]

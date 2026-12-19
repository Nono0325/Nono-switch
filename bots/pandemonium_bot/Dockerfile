# ==============================================================================
#  Femme Soule (Pandemonium Bot) — Standalone Production Dockerfile
#  Supports linux/amd64 and linux/arm64 (Raspberry Pi, Jetson, VPS, PC)
# ==============================================================================
FROM python:3.11-slim-bookworm

LABEL org.opencontainers.image.title="Femme Soule Discord AI Companion" \
      org.opencontainers.image.description="Unofficial fan AI companion Discord bot with multi-guild isolation, 4-stage dynamic tipsiness persona, and hybrid Ollama/Gemini/OpenAI routing" \
      org.opencontainers.image.licenses="MIT"

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r /app/requirements.txt

COPY . /app

RUN useradd -m -u 1000 -s /usr/sbin/nologin botuser \
    && mkdir -p /app/data /app/assets/moods/custom \
    && chown -R botuser:botuser /app

USER botuser
VOLUME ["/app/data", "/app/assets/moods/custom"]

CMD ["python", "-u", "bot.py"]

FROM python:3.11-slim-bookworm

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
    git curl iputils-ping openssh-client ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY master/requirements.txt /app/master/requirements.txt
RUN pip install --no-cache-dir -r /app/master/requirements.txt

COPY VERSION /app/VERSION
COPY master /app/master
COPY agents /app/agents
COPY packaging /app/packaging

RUN rm -f /app/master/config.yaml && cp /app/master/config.example.yaml /app/master/config.yaml

VOLUME ["/app/master/data"]
EXPOSE 8080 9102/udp

WORKDIR /app/master
CMD ["python", "main.py"]

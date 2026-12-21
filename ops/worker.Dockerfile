# Coolify veri çekme çalıştırıcısı (ADR-027). Derleme bağlamı repo kökü:
#   Coolify: base directory "/", Dockerfile "/ops/worker.Dockerfile", port 8080
# Gizli değerler (DATABRICKS_TOKEN, API anahtarları) yalnızca Coolify ortam değişkenlerindedir.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    WORKER_REPO_DIR=/app \
    WORKER_STATE_DIR=/state \
    INGEST_SINK=volume \
    RAW_VOLUME_PATH=/Volumes/finans/bronze/raw \
    TSB_LOCAL_DIR=/state/tsb \
    DATABRICKS_HOST=https://dbc-4bc93b36-5be8.cloud.databricks.com \
    DATABRICKS_CLI_DISABLE_AGENT_FEATURES=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl unzip ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Databricks CLI (bundle deploy için); sürüm sabit, databricks/setup-cli ile aynı kaynak
ARG DATABRICKS_CLI_VERSION=1.32.0
RUN arch="$(dpkg --print-architecture)" \
    && curl -fsSL -o /tmp/cli.zip \
       "https://github.com/databricks/cli/releases/download/v${DATABRICKS_CLI_VERSION}/databricks_cli_${DATABRICKS_CLI_VERSION}_linux_${arch}.zip" \
    && unzip -q /tmp/cli.zip -d /tmp/cli \
    && install -m 0755 /tmp/cli/databricks /usr/local/bin/databricks \
    && rm -rf /tmp/cli /tmp/cli.zip \
    && databricks -v

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install .

# Bundle dosyaları ve zamanlama
COPY databricks.yml ./
COPY resources ./resources
COPY pipelines ./pipelines
COPY dashboards ./dashboards
COPY ops ./ops

RUN mkdir -p /state
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s --start-period=30s \
    CMD curl -fsS http://127.0.0.1:8080/healthz > /dev/null || exit 1
CMD ["python", "-m", "finans_radar.worker"]

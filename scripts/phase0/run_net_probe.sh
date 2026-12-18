#!/usr/bin/env bash
# Faz 0: net_probe.py dosyasını workspace'e yükler, tek seferlik serverless job olarak
# çalıştırır ve çıktısını yazdırır. Önce: databricks auth login (ya da DATABRICKS_* ortam değişkenleri).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ME="$(databricks current-user me -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)["userName"])')"
REMOTE_DIR="/Workspace/Users/${ME}/.finans-radar-phase0"
REMOTE_FILE="${REMOTE_DIR}/net_probe.py"

databricks workspace mkdirs "${REMOTE_DIR}"
databricks workspace import "${REMOTE_FILE}" --file "${HERE}/net_probe.py" --format AUTO --overwrite

PAYLOAD="$(mktemp)"
trap 'rm -f "${PAYLOAD}"' EXIT
cat > "${PAYLOAD}" <<JSON
{
  "run_name": "finans-radar-net-probe",
  "timeout_seconds": 900,
  "tasks": [
    {
      "task_key": "probe",
      "spark_python_task": {"python_file": "${REMOTE_FILE}"},
      "environment_key": "default"
    }
  ],
  "environments": [
    {"environment_key": "default", "spec": {"environment_version": "5"}}
  ]
}
JSON

RUN_JSON="$(databricks jobs submit --json "@${PAYLOAD}" -o json)"
TASK_RUN_ID="$(echo "${RUN_JSON}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["tasks"][0]["run_id"])')"
databricks jobs get-run-output "${TASK_RUN_ID}" -o json \
  | python3 -c 'import json,sys; o=json.load(sys.stdin); print(o.get("logs") or ""); print(o.get("error") or "", file=sys.stderr)'

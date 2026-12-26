#!/usr/bin/env bash
set -euo pipefail

health_url="${MIBPULSE_HEALTH_URL:-}"
timeout_seconds="${MIBPULSE_HEALTH_TIMEOUT_SECONDS:-10}"

if [[ ! "$health_url" =~ ^https://[^/@?#]+/health/ready/?$ ]]; then
  echo "Set MIBPULSE_HEALTH_URL to the HTTPS /health/ready/ URL." >&2
  exit 2
fi

if [[ ! "$timeout_seconds" =~ ^([1-9]|[1-9][0-9]|1[01][0-9]|120)$ ]]; then
  echo "MIBPULSE_HEALTH_TIMEOUT_SECONDS must be between 1 and 120." >&2
  exit 2
fi

if ! status_code="$(
  curl --silent --show-error --output /dev/null --write-out '%{http_code}' \
    --max-time "$timeout_seconds" --proto '=https' -- "$health_url"
)"; then
  echo "The external MibPulse readiness request failed." >&2
  exit 1
fi

if [[ "$status_code" != "200" ]]; then
  echo "MibPulse readiness returned HTTP $status_code, expected 200." >&2
  exit 1
fi

echo "MibPulse readiness check passed."

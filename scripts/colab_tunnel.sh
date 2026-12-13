#!/usr/bin/env bash
# Runs LOCALLY (Linux / macOS / WSL 2) using google-colab-cli.
# Provisions a Colab GPU runtime, bootstraps Laya + MatrAIx + MiroFish,
# and opens ONE multiplexed SSH tunnel (avoiding the HTTP 429 single-tunnel cap).
set -euo pipefail

SESSION_NAME="${COLAB_SESSION:-sim-gpu}"
GPU_TYPE="${COLAB_GPU:-L4}"
COLAB_BIN="$(command -v colab || true)"

if [ -z "$COLAB_BIN" ]; then
  echo "Error: 'colab' not found on PATH. Install with: uv tool install google-colab-cli" >&2
  exit 1
fi

echo "==> Provisioning Colab ${GPU_TYPE} runtime '${SESSION_NAME}' (if not already running)..."
"$COLAB_BIN" new -s "$SESSION_NAME" --gpu "$GPU_TYPE" || true

echo "==> Uploading and running scripts/colab_bootstrap.sh on '${SESSION_NAME}'..."
"$COLAB_BIN" upload -s "$SESSION_NAME" scripts/colab_bootstrap.sh /tmp/colab_bootstrap.sh
"$COLAB_BIN" exec -s "$SESSION_NAME" "import subprocess; subprocess.run(['bash', '/tmp/colab_bootstrap.sh'], check=True)"

echo "==> Opening single multiplexed SSH tunnel (8001=Laya, 8002=MatrAIx, 5001=MiroFish)..."
exec ssh -N   -o ExitOnForwardFailure=yes   -o StrictHostKeyChecking=no   -o UserKnownHostsFile=/dev/null   -o ProxyCommand="${COLAB_BIN} ssh -s ${SESSION_NAME} --proxy-mode"   -L 127.0.0.1:8001:127.0.0.1:8001   -L 127.0.0.1:8002:127.0.0.1:8002   -L 127.0.0.1:5001:127.0.0.1:5001   root@colab-sim

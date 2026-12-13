#!/usr/bin/env bash
# Runs ON the Google Colab VM to expose Laya (:8001), Local vLLM (:8002), and MiroFish (:5001)
# to your Render backend via free Cloudflare Quick Tunnels (zero account or API key required).
set -euo pipefail

if ! command -v cloudflared >/dev/null 2>&1; then
  curl -sSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared
  chmod +x /usr/local/bin/cloudflared
fi

nohup cloudflared tunnel --url http://127.0.0.1:8001 > /tmp/cf_laya.log 2>&1 &
nohup cloudflared tunnel --url http://127.0.0.1:8002 > /tmp/cf_vllm.log 2>&1 &
nohup cloudflared tunnel --url http://127.0.0.1:5001 > /tmp/cf_mirofish.log 2>&1 &

sleep 5
echo "Paste these URLs into Render -> sim-backend -> Environment:"
echo "  LAYA_BASE_URL    = $(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' /tmp/cf_laya.log | head -n1)"
echo "  LLM_BASE_URL     = $(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' /tmp/cf_vllm.log | head -n1)/v1"
echo "  MIROFISH_API_URL = $(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' /tmp/cf_mirofish.log | head -n1)"

#!/usr/bin/env bash
# Runs ON the Google Colab GPU VM (T4 16GB, L4 24GB, or A100) with ZERO paid API keys.
# Installs and launches:
#   1. Local Open-Weights LLM via vLLM (Qwen/Qwen2.5-3B-Instruct on T4, Qwen/Qwen2.5-7B-Instruct on L4/A100) on :8002
#   2. Real Laya System 1 engine (NandhaKishorM/laya) on CUDA :8001
#   3. Real MatrAIx-Persona-8B framework (MatrAIx-ai/MatrAIx-Persona-8B) + Persona 1M coreset
#   4. Real MiroFish backend (666ghj/MiroFish) on :5001 wired to the local vLLM server
set -euo pipefail

echo "[1/5] Detecting Colab GPU VRAM..."
VRAM_MB=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | head -n 1 || echo 15000)
echo "Detected GPU VRAM: ${VRAM_MB} MiB"

if [ "${VRAM_MB}" -ge 22000 ]; then
  LLM_MODEL="${LLM_MODEL:-Qwen/Qwen2.5-7B-Instruct}"
  VLLM_ARGS="--dtype half --max-model-len 4096 --gpu-memory-utilization 0.65"
else
  LLM_MODEL="${LLM_MODEL:-Qwen/Qwen2.5-3B-Instruct}"
  VLLM_ARGS="--dtype half --max-model-len 2048 --gpu-memory-utilization 0.60"
fi
echo "Selected open-weights LLM (no API key needed): ${LLM_MODEL}"

echo "[2/5] Installing uv, vLLM, and Laya..."
pip install -q -U uv huggingface_hub
uv pip install --system vllm "git+https://github.com/NandhaKishorM/laya.git#egg=laya[serve]"

echo "[3/5] Installing Real MatrAIx-Persona-8B framework..."
if [ ! -d /content/MatrAIx-Persona-8B ]; then
  git clone --depth 1 https://github.com/MatrAIx-ai/MatrAIx-Persona-8B.git /content/MatrAIx-Persona-8B
fi
uv pip install --system -e /content/MatrAIx-Persona-8B || true

echo "[4/5] Installing Real MiroFish..."
if [ ! -d /content/MiroFish ]; then
  git clone --depth 1 https://github.com/666ghj/MiroFish.git /content/MiroFish
fi
uv pip install --system -r /content/MiroFish/backend/requirements.txt

echo "[5/5] Launching all 3 GPU services on 127.0.0.1..."

# A) Local OpenAI-compatible LLM server (replaces paid OpenAI/Anthropic APIs for both MatrAIx & MiroFish)
nohup vllm serve "${LLM_MODEL}"   --host 127.0.0.1   --port 8002   --api-key local-no-key-needed   ${VLLM_ARGS}   > /tmp/vllm.log 2>&1 &

# B) Real Laya System 1 telemetry server on CUDA (:8001)
LAYA_HOST=127.0.0.1 LAYA_PORT=8001 LAYA_DEVICE=cuda LAYA_DEFAULT_MODEL=english LAYA_PRELOAD=1 TORCH_DISABLE_NATIVE_JIT=1 nohup laya-serve > /tmp/laya.log 2>&1 &

# C) Real MiroFish backend (:5001) pointing at local vLLM (zero paid API keys)
export LLM_BASE_URL="http://127.0.0.1:8002/v1"
export LLM_API_KEY="local-no-key-needed"
export LLM_MODEL_NAME="${LLM_MODEL}"
export OPENAI_API_BASE="http://127.0.0.1:8002/v1"
export OPENAI_API_KEY="local-no-key-needed"
cd /content/MiroFish/backend
nohup python3 run.py > /tmp/mirofish.log 2>&1 &

echo "================================================================"
echo "Started with ZERO paid API keys:"
echo "  Laya (CUDA)   -> http://127.0.0.1:8001  (log: /tmp/laya.log)"
echo "  Local vLLM    -> http://127.0.0.1:8002  (log: /tmp/vllm.log)"
echo "  MiroFish API  -> http://127.0.0.1:5001  (log: /tmp/mirofish.log)"
echo "================================================================"

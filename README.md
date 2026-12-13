# Behavioral Economics & Game-Theory Simulation Sandbox

Local-first academic and game-theory simulation sandbox using 100% synthetic virtual credits (`SIM_TOKENS`), Provably Fair `HMAC-SHA256` RNG vs. House-Edge Liquidity Simulation, MatrAIx 1,290-D persona cohorts, MiroFish/OASIS social swarm dynamics, and Laya System 1 behavioral telemetry.

## Option A: Hybrid Google Colab GPU Mode (Recommended)

Runs **Laya (`laya-serve`)**, **MatrAIx-Persona-8B (`vllm`)**, and **MiroFish** on a Google Colab L4/A100 GPU via `google-colab-cli`, while keeping **PostgreSQL, Redis, FastAPI, and Next.js** local:

```bash
# 1. Install google-colab-cli (Linux / macOS / WSL 2)
uv tool install google-colab-cli

# 2. Provision Colab GPU, bootstrap Laya + MatrAIx + MiroFish, and open multiplexed SSH tunnel
chmod +x scripts/colab_bootstrap.sh scripts/colab_tunnel.sh
./scripts/colab_tunnel.sh

# 3. In a second terminal, start local Postgres, Redis, FastAPI, and Next.js
cp .env.example .env
docker compose -f docker-compose.yml -f docker-compose.colab.yml up -d --build postgres redis backend frontend

# 4. Initialize the 60-agent MatrAIx cohort
curl -s -X POST "http://127.0.0.1:8000/api/v1/swarm/initialize?cohort_size=60"
```

## Option B: All-in-One Local Docker Mode

```bash
cp .env.example .env
docker compose up -d --build
curl -s -X POST "http://127.0.0.1:8000/api/v1/swarm/initialize?cohort_size=60"
```

Open the Glass-Box Dashboard at `http://127.0.0.1:3000`.

## Independent Verification & 500-Round Study

```bash
# Verify a settled round's SHA-256 commitment and HMAC-SHA256 outcome
python3 scripts/verify_round.py --round 1

# Run the 500-round Martingale vs. Flat-Sizing study (Mode A vs Mode B)
PYTHONPATH=backend python3 scripts/run_500_round_study.py --rounds 500 --agents 100 --rake 0.02
```

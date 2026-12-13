# Deploying to Render.com

This repository includes a complete `render.yaml` Blueprint deploying PostgreSQL, Render Key Value (Redis), FastAPI (`sim-backend`), and Next.js (`sim-frontend`).

## Step 1: Push to GitHub
```bash
unzip behavioral-sim-sandbox.zip
cd behavioral-sim-sandbox
git init
git add .
git commit -m "Initial behavioral economics sandbox"
git branch -M main
git remote add origin https://github.com/<your-username>/behavioral-sim-sandbox.git
git push -u origin main
```

## Step 2: Deploy via Render Blueprint
1. Log in to [Render](https://dashboard.render.com).
2. Click **New +** -> **Blueprint** and connect your GitHub repository.
3. Render automatically reads `render.yaml` and provisions:
   - `sim-postgres` (Managed PostgreSQL)
   - `sim-redis` (Managed Render Key Value)
   - `sim-backend` (FastAPI + RoundEngine + WebSockets)
   - `sim-frontend` (Next.js Glass-Box Dashboard)
4. When prompted for `LAYA_BASE_URL` and `MIROFISH_API_URL`, leave them blank initially (or enter `http://localhost:8001` / `http://localhost:5001`)—the backend automatically runs with its built-in OASIS swarm and transparent fallback telemetry until you attach a Colab GPU.

## Step 3: Verify Service URLs & CORS
Render may append a random suffix if `sim-backend` or `sim-frontend` is already taken (e.g., `sim-backend-abcd.onrender.com`):
1. Copy the exact URL of `sim-backend` (e.g., `https://sim-backend-abcd.onrender.com`).
2. Copy the exact URL of `sim-frontend` (e.g., `https://sim-frontend-xyz.onrender.com`).
3. In **sim-backend → Environment**, set `CORS_ORIGINS` to your exact `sim-frontend` URL and save.
4. In **sim-frontend → Environment**, set:
   - `NEXT_PUBLIC_API_URL=https://sim-backend-abcd.onrender.com`
   - `NEXT_PUBLIC_WS_URL=wss://sim-backend-abcd.onrender.com/ws/telemetry`
   Then click **Manual Deploy → Clear build cache & deploy** on `sim-frontend` so Next.js bakes the exact URLs into the client bundle.

## Step 4: Initialize the Synthetic Cohort
```bash
curl -s -X POST "https://<your-backend-host>.onrender.com/api/v1/swarm/initialize?cohort_size=60"
```
Open `https://<your-frontend-host>.onrender.com` to watch the 60-second rounds, cryptographic seed reveals, and swarm telemetry live.

## Step 5 (Optional): Connect Live Colab GPU (Laya + MatrAIx-8B + MiroFish)
1. Start the GPU services on Colab using `scripts/colab_bootstrap.sh`.
2. On the Colab VM, expose port `8001` (Laya) and `5001` (MiroFish) using Cloudflare Quick Tunnels:
   ```bash
   cloudflared tunnel --url http://127.0.0.1:8001
   cloudflared tunnel --url http://127.0.0.1:5001
   ```
3. Paste the two `https://*.trycloudflare.com` URLs into **sim-backend → Environment** as `LAYA_BASE_URL` and `MIROFISH_API_URL` and save.

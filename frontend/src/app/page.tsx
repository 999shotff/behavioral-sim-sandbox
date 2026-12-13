"use client";

import React, { useCallback, useEffect, useState } from "react";
import { RoundSimulatorPanel } from "@/components/RoundSimulatorPanel";
import { AuditAndSwarmPanel } from "@/components/AuditAndSwarmPanel";
import type {
  ArchetypeBankrollPoint,
  RngMode,
  RoundHistoryItem,
  RoundState,
  SwarmTelemetryBatch,
} from "@/types/simulation";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const WS_URL = process.env.NEXT_PUBLIC_WS_URL ?? "ws://localhost:8000/ws/telemetry";

export default function GlassBoxDashboardPage() {
  const [roundState, setRoundState] = useState<RoundState | null>(null);
  const [history, setHistory] = useState<RoundHistoryItem[]>([]);
  const [telemetry, setTelemetry] = useState<SwarmTelemetryBatch | null>(null);
  const [humanBalance, setHumanBalance] = useState<string>("10000.00");
  const [vipSignalMessage, setVipSignalMessage] = useState<string | null>(null);
  const [bankrollSeries, setBankrollSeries] = useState<ArchetypeBankrollPoint[]>([]);

  const refreshHydratedData = useCallback(async () => {
    const [histRes, acctRes, bankrollRes, telRes] = await Promise.allSettled([
      fetch(`${API_BASE}/api/v1/rounds/history?limit=20`).then((r) => r.json()),
      fetch(`${API_BASE}/api/v1/accounts/HUMAN_RESEARCHER_01`).then((r) => r.json()),
      fetch(`${API_BASE}/api/v1/swarm/bankrolls`).then((r) => r.json()),
      fetch(`${API_BASE}/api/v1/telemetry/latest`).then((r) => r.json()),
    ]);

    let latestRoundNum = 0;
    if (histRes.status === "fulfilled" && Array.isArray(histRes.value)) {
      setHistory(histRes.value);
      latestRoundNum = histRes.value[0]?.round_number ?? 0;
    }
    if (acctRes.status === "fulfilled" && acctRes.value?.balance) {
      setHumanBalance(acctRes.value.balance);
    }
    if (telRes.status === "fulfilled" && telRes.value?.agents) {
      setTelemetry(telRes.value);
    }
    if (bankrollRes.status === "fulfilled" && Array.isArray(bankrollRes.value) && latestRoundNum > 0) {
      const point: ArchetypeBankrollPoint = {
        round: latestRoundNum,
        LOSS_AVERSE_CONSERVATIVE: 10000,
        MARTINGALE_CHASER: 10000,
        FOMO_HERD_FOLLOWER: 10000,
        ANALYTICAL_CONTRARIAN: 10000,
      };
      for (const row of bankrollRes.value) {
        const val = Number(row.avg_balance);
        if (row.archetype === "LOSS_AVERSE_CONSERVATIVE") point.LOSS_AVERSE_CONSERVATIVE = val;
        else if (row.archetype === "MARTINGALE_CHASER") point.MARTINGALE_CHASER = val;
        else if (row.archetype === "FOMO_HERD_FOLLOWER") point.FOMO_HERD_FOLLOWER = val;
        else if (row.archetype === "ANALYTICAL_CONTRARIAN") point.ANALYTICAL_CONTRARIAN = val;
      }
      setBankrollSeries((prev) => {
        if (prev.some((p) => p.round === point.round)) return prev;
        return [...prev.slice(-49), point];
      });
    }
  }, []);

  useEffect(() => {
    fetch(`${API_BASE}/api/v1/state`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => data && setRoundState(data))
      .catch(() => {});

    refreshHydratedData();

    const ws = new WebSocket(WS_URL);
    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      switch (msg.type) {
        case "SNAPSHOT":
        case "PHASE_OPEN":
        case "PHASE_LOCKED":
          setRoundState(msg.data);
          break;
        case "PHASE_SETTLED":
          setRoundState(msg.data);
          refreshHydratedData();
          break;
        case "TICK":
          setRoundState((prev) => (prev ? { ...prev, ...msg.data } : prev));
          break;
        case "CONFIG_UPDATED":
          setRoundState((prev) =>
            prev ? { ...prev, rng_mode: msg.data.rng_mode, rake_rate: msg.data.rake_rate } : prev
          );
          break;
        case "SWARM_SIGNAL_BROADCAST":
          setVipSignalMessage(msg.data.vip_signal_message);
          break;
        case "SWARM_TELEMETRY_BATCH":
          setTelemetry(msg.data);
          break;
      }
    };

    return () => ws.close();
  }, [refreshHydratedData]);

  async function handlePlaceAllocation(selection: string, amount: number, rationale: string) {
    const res = await fetch(`${API_BASE}/api/v1/allocations`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        agent_id: "HUMAN_RESEARCHER_01",
        selection,
        virtual_amount: amount,
        rationale: rationale || undefined,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail ?? "Allocation rejected");
    await refreshHydratedData();
  }

  async function handleToggleRngMode(mode: RngMode) {
    await fetch(`${API_BASE}/api/v1/config/mode`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rng_mode: mode }),
    });
  }

  return (
    <main className="min-h-screen bg-slate-950 p-4 text-slate-100 lg:p-6">
      <header className="mb-5 flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-white">
            Glass-Box Behavioral Economics & Game-Theory Sandbox
          </h1>
          <p className="text-xs text-slate-400">
            100% Local Virtual SIM_TOKENS Simulation • MatrAIx Personas • MiroFish Swarm • Laya System 1 Telemetry
          </p>
        </div>
        <span className="rounded-full border border-emerald-500/40 bg-emerald-500/10 px-3 py-1 font-mono text-xs text-emerald-300">
          OFFLINE RESEARCH MODE • ZERO REAL CURRENCY
        </span>
      </header>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <RoundSimulatorPanel
            state={roundState}
            history={history}
            humanBalance={humanBalance}
            vipSignalMessage={vipSignalMessage}
            onPlaceAllocation={handlePlaceAllocation}
            onToggleRngMode={handleToggleRngMode}
          />
        </div>
        <div className="lg:col-span-7">
          <AuditAndSwarmPanel
            state={roundState}
            latestSettled={history[0] ?? null}
            telemetry={telemetry}
            bankrollSeries={bankrollSeries}
          />
        </div>
      </div>
    </main>
  );
}

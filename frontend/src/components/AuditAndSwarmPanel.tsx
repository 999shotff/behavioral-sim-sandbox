"use client";

import React, { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { CheckCircle2, ChevronDown, ChevronRight, KeyRound, Activity, ShieldAlert } from "lucide-react";
import { verifyRoundInBrowser, type ClientVerificationResult } from "@/lib/cryptoVerify";
import type {
  ArchetypeBankrollPoint,
  RoundHistoryItem,
  RoundState,
  SwarmTelemetryBatch,
} from "@/types/simulation";

interface Props {
  state: RoundState | null;
  latestSettled: RoundHistoryItem | null;
  telemetry: SwarmTelemetryBatch | null;
  bankrollSeries: ArchetypeBankrollPoint[];
}

export function AuditAndSwarmPanel({
  state,
  latestSettled,
  telemetry,
  bankrollSeries,
}: Props) {
  const [verifyResult, setVerifyResult] = useState<ClientVerificationResult | null>(null);
  const [expandedAgentId, setExpandedAgentId] = useState<string | null>(null);

  const exposureChartData = Array.from({ length: 10 }, (_, d) => ({
    digit: String(d),
    payout: Number(state?.exposure_map?.[String(d)] ?? 0),
  }));

  const biasChartData = [
    "martingale_tilt",
    "gamblers_fallacy",
    "herd_fomo",
    "disciplined_strategy",
    "random_noise",
  ].map((bias) => ({
    bias: bias.replace("_", " "),
    pct: telemetry?.bias_percentages?.[bias] ?? 0,
  }));

  async function handleVerifyLatest() {
    if (!latestSettled) return;
    const res = await verifyRoundInBrowser({
      serverSeed: latestSettled.server_seed,
      expectedSeedHash: latestSettled.server_seed_hash,
      clientSeed: latestSettled.client_seed,
      nonce: latestSettled.nonce,
      claimedCsprngOutcome: latestSettled.csprng_counterfactual_number,
    });
    setVerifyResult(res);
  }

  return (
    <section className="flex flex-col gap-5 rounded-2xl border border-slate-800 bg-slate-900/80 p-5">
      <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <KeyRound className="h-4 w-4 text-emerald-400" />
            <h3 className="text-sm font-bold text-white">Cryptographic & Math Inspector</h3>
          </div>
          {latestSettled && (
            <button
              type="button"
              onClick={handleVerifyLatest}
              className="rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1 text-xs font-semibold text-emerald-300 hover:bg-emerald-500/25"
            >
              Verify Round #{latestSettled.round_number} in Browser
            </button>
          )}
        </div>

        <div className="mt-3 grid grid-cols-1 gap-2 font-mono text-[11px] text-slate-300">
          <div className="truncate">
            <span className="text-slate-500">Active SHA-256 Commit: </span>
            {state?.server_seed_hash ?? "—"}
          </div>
          <div className="truncate">
            <span className="text-slate-500">Last Revealed Seed:    </span>
            {latestSettled?.server_seed ?? "Pending settlement..."}
          </div>
          <div className="flex flex-wrap gap-4">
            <span>
              <span className="text-slate-500">Client Seed: </span>
              {latestSettled?.client_seed ?? state?.client_seed ?? "—"}
            </span>
            <span>
              <span className="text-slate-500">Nonce: </span>
              {latestSettled?.nonce ?? state?.nonce ?? "—"}
            </span>
            <span>
              <span className="text-slate-500">Counterfactual Delta: </span>
              <strong className="text-amber-300">
                {latestSettled?.counterfactual_payout_delta ?? "0.00"} SIM_TOKENS
              </strong>
            </span>
          </div>
        </div>

        {verifyResult && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-950/40 px-3 py-2 text-xs text-emerald-200">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
            <span>
              SHA-256 Commit: <strong>{verifyResult.seedHashMatches ? "MATCH" : "MISMATCH"}</strong>{" "}
              | HMAC-SHA256 Outcome: <strong>{verifyResult.computedOutcome}</strong> (
              {verifyResult.outcomeMatches ? "VERIFIED" : "MISMATCH"})
            </span>
          </div>
        )}

        <div className="mt-4">
          <p className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Live Pool Payout Liability by Candidate Digit (0–9)
          </p>
          <div className="h-36 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={exposureChartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="digit" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} />
                <Tooltip
                  contentStyle={{ backgroundColor: "#0f172a", border: "1px solid #334155", fontSize: 12 }}
                />
                <Bar dataKey="payout" fill="#38bdf8" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4">
          <div className="mb-2 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Activity className="h-4 w-4 text-violet-400" />
              <h4 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                Laya Cognitive Bias (%)
              </h4>
            </div>
            <span className="font-mono text-[11px] text-slate-400">
              {telemetry?.latency_ms ? `${telemetry.latency_ms}ms` : "—"}
            </span>
          </div>
          <div className="h-44 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={biasChartData} layout="vertical">
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis type="number" domain={[0, 100]} stroke="#94a3b8" fontSize={10} />
                <YAxis type="category" dataKey="bias" width={110} stroke="#cbd5e1" fontSize={10} />
                <Tooltip
                  contentStyle={{ backgroundColor: "#0f172a", border: "1px solid #334155", fontSize: 12 }}
                />
                <Bar dataKey="pct" fill="#a78bfa" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4">
          <div className="mb-2 flex items-center gap-2">
            <ShieldAlert className="h-4 w-4 text-rose-400" />
            <h4 className="text-xs font-bold uppercase tracking-wider text-slate-200">
              Archetype Bankroll Curves (Avg SIM_TOKENS)
            </h4>
          </div>
          <div className="h-44 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={bankrollSeries}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="round" stroke="#94a3b8" fontSize={10} />
                <YAxis stroke="#94a3b8" fontSize={10} />
                <Tooltip
                  contentStyle={{ backgroundColor: "#0f172a", border: "1px solid #334155", fontSize: 11 }}
                />
                <Line type="monotone" dataKey="LOSS_AVERSE_CONSERVATIVE" stroke="#34d399" dot={false} strokeWidth={2} />
                <Line type="monotone" dataKey="ANALYTICAL_CONTRARIAN" stroke="#38bdf8" dot={false} strokeWidth={2} />
                <Line type="monotone" dataKey="FOMO_HERD_FOLLOWER" stroke="#fbbf24" dot={false} strokeWidth={2} />
                <Line type="monotone" dataKey="MARTINGALE_CHASER" stroke="#fb7185" dot={false} strokeWidth={2} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4">
        <div className="mb-2 flex items-center justify-between">
          <h4 className="text-xs font-bold uppercase tracking-wider text-slate-300">
            Swarm Agent Rationales & Laya Conformal Routing ({telemetry?.evaluated_agents ?? 0} Agents)
          </h4>
          {telemetry?.conformal_routes && (
            <span className="font-mono text-[11px] text-slate-400">
              auto: {telemetry.conformal_routes.auto} | review: {telemetry.conformal_routes.review}
            </span>
          )}
        </div>

        <div className="max-h-64 divide-y divide-slate-800 overflow-y-auto">
          {(telemetry?.agents ?? []).map((ag) => {
            const expanded = expandedAgentId === ag.agent_id;
            return (
              <div key={ag.agent_id} className="py-2 text-xs">
                <button
                  type="button"
                  onClick={() => setExpandedAgentId(expanded ? null : ag.agent_id)}
                  className="flex w-full items-center justify-between gap-2 text-left hover:text-white"
                >
                  <div className="flex items-center gap-2">
                    {expanded ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                    <span className="font-mono font-semibold text-slate-200">{ag.handle}</span>
                    <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
                      {ag.selection} ({ag.virtual_amount})
                    </span>
                  </div>
                  <div className="flex items-center gap-2 font-mono text-[11px]">
                    <span className="rounded bg-violet-500/20 px-1.5 py-0.5 text-violet-300">
                      {ag.cognitive_bias}
                    </span>
                    <span
                      className={`rounded px-1.5 py-0.5 ${
                        ag.tilt_intensity === 2
                          ? "bg-rose-500/20 text-rose-300"
                          : ag.tilt_intensity === 1
                          ? "bg-amber-500/20 text-amber-300"
                          : "bg-emerald-500/20 text-emerald-300"
                      }`}
                    >
                      tilt:{ag.tilt_intensity}
                    </span>
                    <span className="text-rose-300">
                      ruin:{(ag.bankroll_ruin_risk * 100).toFixed(0)}%
                    </span>
                    <span className="rounded border border-slate-700 px-1.5 py-0.5 text-[10px] text-slate-400">
                      {ag.route}
                    </span>
                  </div>
                </button>

                {expanded && (
                  <div className="mt-2 ml-5 rounded-lg border border-slate-800 bg-slate-900/90 p-2.5 text-[11px] text-slate-300">
                    <p className="italic text-slate-200">&ldquo;{ag.rationale}&rdquo;</p>
                    <div className="mt-1.5 flex flex-wrap gap-4 font-mono text-[10px] text-slate-400">
                      <span>Archetype: {ag.archetype}</span>
                      <span>Balance: {Number(ag.balance).toLocaleString()} SIM_TOKENS</span>
                      <span>Prediction Set: {JSON.stringify(ag.prediction_set)}</span>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
          {(!telemetry || telemetry.agents.length === 0) && (
            <p className="py-6 text-center text-xs text-slate-500">
              Laya telemetry will populate automatically at the 50s LOCKED window.
            </p>
          )}
        </div>
      </div>
    </section>
  );
}

"use client";

import React, { useState } from "react";
import { AlertTriangle, Clock, ShieldCheck, Sliders, Cpu } from "lucide-react";
import type { RngMode, RoundHistoryItem, RoundState } from "@/types/simulation";

interface Props {
  state: RoundState | null;
  history: RoundHistoryItem[];
  humanBalance: string;
  vipSignalMessage: string | null;
  onPlaceAllocation: (selection: string, amount: number, rationale: string) => Promise<void>;
  onToggleRngMode: (mode: RngMode) => Promise<void>;
}

const COLOR_BADGE: Record<string, string> = {
  RED: "bg-rose-500/20 text-rose-300 border-rose-500/40",
  GREEN: "bg-emerald-500/20 text-emerald-300 border-emerald-500/40",
  VIOLET: "bg-violet-500/20 text-violet-300 border-violet-500/40",
};

export function RoundSimulatorPanel({
  state,
  history,
  humanBalance,
  vipSignalMessage,
  onPlaceAllocation,
  onToggleRngMode,
}: Props) {
  const [selection, setSelection] = useState<string>("GREEN");
  const [amount, setAmount] = useState<number>(100);
  const [rationale, setRationale] = useState<string>("");
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  const isOpen = state?.phase === "OPEN";

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!isOpen || submitting) return;
    setSubmitting(true);
    setFeedback(null);
    try {
      await onPlaceAllocation(selection, amount, rationale);
      setFeedback(`Allocated ${amount} SIM_TOKENS on ${selection} (Round #${state?.round_number})`);
      setRationale("");
    } catch (err) {
      setFeedback(err instanceof Error ? err.message : "Allocation failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="flex flex-col gap-5 rounded-2xl border border-slate-800 bg-slate-900/80 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-4">
        <div>
          <p className="text-xs font-medium uppercase tracking-wider text-slate-400">
            Interactive Round Simulator
          </p>
          <div className="mt-1 flex items-center gap-2.5">
            <h2 className="text-2xl font-bold text-white">
              Round #{state?.round_number ?? "—"}
            </h2>
            <span
              className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                state?.phase === "OPEN"
                  ? "bg-emerald-500/20 text-emerald-300"
                  : state?.phase === "LOCKED"
                  ? "bg-amber-500/20 text-amber-300"
                  : "bg-sky-500/20 text-sky-300"
              }`}
            >
              {state?.phase ?? "CONNECTING"}
            </span>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2">
            <Clock className="h-4 w-4 text-sky-400" />
            <span className="font-mono text-2xl font-bold tabular-nums text-white">
              {String(state?.seconds_remaining ?? 0).padStart(2, "0")}s
            </span>
          </div>

          <div className="flex rounded-xl border border-slate-700 bg-slate-950 p-1 text-xs">
            <button
              type="button"
              onClick={() => onToggleRngMode("CSPRNG")}
              className={`flex items-center gap-1 rounded-lg px-2.5 py-1.5 font-semibold transition ${
                state?.rng_mode === "CSPRNG"
                  ? "bg-emerald-600 text-white"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              CSPRNG
            </button>
            <button
              type="button"
              onClick={() => onToggleRngMode("LIQUIDITY_SIM")}
              className={`flex items-center gap-1 rounded-lg px-2.5 py-1.5 font-semibold transition ${
                state?.rng_mode === "LIQUIDITY_SIM"
                  ? "bg-amber-600 text-white"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              <Sliders className="h-3.5 w-3.5" />
              Liquidity-Sim
            </button>
          </div>
        </div>
      </div>

      <div className="flex items-start gap-3 rounded-xl border border-amber-500/40 bg-amber-950/30 p-3.5 text-xs text-amber-200">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
        <div>
          <p className="font-semibold text-amber-100">
            Statistical Independence Notice (No Streak Memory)
          </p>
          <p className="mt-0.5 leading-relaxed text-amber-200/90">
            Under Mode A (CSPRNG), every round is an independent uniform draw over 0–9:
            <span className="font-semibold"> 40% pure Red / 40% pure Green</span>,
            <span className="font-semibold"> 10% split (0 or 5)</span>, and
            <span className="font-semibold"> 50% Big / 50% Small</span>—regardless of prior streak length.
            Platform rake ({Number(state?.rake_rate ?? 0.02) * 100}%) enforces negative Expected Value on every entry.
          </p>
        </div>
      </div>

      {vipSignalMessage && (
        <div className="flex items-center gap-2.5 rounded-xl border border-indigo-500/30 bg-indigo-950/30 px-3.5 py-2.5 text-xs text-indigo-200">
          <Cpu className="h-4 w-4 shrink-0 text-indigo-400" />
          <span className="truncate">{vipSignalMessage}</span>
        </div>
      )}

      <form onSubmit={handleSubmit} className="flex flex-col gap-3 rounded-xl border border-slate-800 bg-slate-950/70 p-4">
        <div className="flex items-center justify-between text-xs">
          <span className="font-semibold text-slate-300">Manual Human Sandbox Tester</span>
          <span className="font-mono text-emerald-400">
            Balance: {Number(humanBalance).toLocaleString()} SIM_TOKENS
          </span>
        </div>

        <div className="grid grid-cols-5 gap-2">
          {(["GREEN", "VIOLET", "RED", "BIG", "SMALL"] as const).map((opt) => (
            <button
              key={opt}
              type="button"
              onClick={() => setSelection(opt)}
              className={`rounded-lg border py-2 text-xs font-bold transition ${
                selection === opt
                  ? "border-sky-400 bg-sky-500/20 text-white"
                  : "border-slate-700 bg-slate-900 text-slate-300 hover:border-slate-500"
              }`}
            >
              {opt}
            </button>
          ))}
        </div>

        <div className="grid grid-cols-10 gap-1.5">
          {Array.from({ length: 10 }, (_, d) => String(d)).map((digit) => (
            <button
              key={digit}
              type="button"
              onClick={() => setSelection(digit)}
              className={`rounded-md border py-1.5 font-mono text-xs font-bold transition ${
                selection === digit
                  ? "border-sky-400 bg-sky-500/30 text-white"
                  : "border-slate-800 bg-slate-900 text-slate-400 hover:text-white"
              }`}
            >
              {digit}
            </button>
          ))}
        </div>

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          <input
            type="number"
            min={10}
            step={10}
            value={amount}
            onChange={(e) => setAmount(Number(e.target.value))}
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 font-mono text-sm text-white focus:border-sky-500 focus:outline-none"
            placeholder="SIM_TOKENS"
          />
          <input
            type="text"
            value={rationale}
            onChange={(e) => setRationale(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white focus:border-sky-500 focus:outline-none sm:col-span-2"
            placeholder="Optional rationale (logged & scored by Laya during LOCKED phase)"
          />
        </div>

        <button
          type="submit"
          disabled={!isOpen || submitting}
          className="rounded-lg bg-sky-600 py-2 text-sm font-semibold text-white transition hover:bg-sky-500 disabled:cursor-not-allowed disabled:bg-slate-700 disabled:text-slate-400"
        >
          {isOpen
            ? `Allocate ${amount} SIM_TOKENS on ${selection}`
            : `Allocations Frozen (${state?.phase ?? "WAIT"})`}
        </button>

        {feedback && <p className="text-xs text-sky-300">{feedback}</p>}
      </form>

      <div>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
          Historical Parity & Counterfactual Roadmap (Last 20 Rounds)
        </h3>
        <div className="max-h-72 overflow-y-auto rounded-xl border border-slate-800">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-slate-950 text-slate-400">
              <tr>
                <th className="px-3 py-2">Round</th>
                <th className="px-3 py-2">Number</th>
                <th className="px-3 py-2">Color</th>
                <th className="px-3 py-2">Size</th>
                <th className="px-3 py-2">Mode / CSPRNG</th>
                <th className="px-3 py-2 text-right">Edge (bps)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80 bg-slate-900/40">
              {history.map((r) => {
                const overridden = r.winning_number !== r.csprng_counterfactual_number;
                return (
                  <tr key={r.round_number} className="hover:bg-slate-800/40">
                    <td className="px-3 py-2 font-mono text-slate-300">#{r.round_number}</td>
                    <td className="px-3 py-2 font-mono text-sm font-bold text-white">
                      {r.winning_number}
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex gap-1">
                        {r.winning_colors.map((c) => (
                          <span
                            key={c}
                            className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${COLOR_BADGE[c] ?? ""}`}
                          >
                            {c}
                          </span>
                        ))}
                      </div>
                    </td>
                    <td className="px-3 py-2 font-semibold text-slate-200">{r.winning_size}</td>
                    <td className="px-3 py-2 font-mono text-[11px]">
                      <span className={overridden ? "text-amber-300" : "text-slate-400"}>
                        {r.rng_mode === "CSPRNG"
                          ? "CSPRNG"
                          : `LIQ (fair=${r.csprng_counterfactual_number})`}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-slate-300">
                      {r.actual_house_edge_bps}
                    </td>
                  </tr>
                );
              })}
              {history.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-3 py-6 text-center text-slate-500">
                    Waiting for first settled round...
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

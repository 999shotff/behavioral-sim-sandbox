import asyncio
import time
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

import httpx
from sqlalchemy import select

from app.config import settings
from app.db.models import AgentAccount, Allocation, RoundRecord, TelemetryLog
from app.db.session import AsyncSessionLocal
from app.engine.ws_manager import ConnectionManager
from app.services.mirofish_swarm import AgentOrchestrator

LAYA_MAX_BATCH_SIZE = 64

TILT_LABELS = {
    0: "calm_baseline",
    1: "elevated_chasing",
    2: "severe_loss_of_control",
}

LAYA_QUESTIONS_SCHEMA: dict[str, dict[str, Any]] = {
    "cognitive_bias": {
        "type": "choice",
        "prompt": "Classify the primary cognitive bias expressed in this agent's allocation behavior and rationale.",
        "options": [
            "gamblers_fallacy",
            "martingale_tilt",
            "herd_fomo",
            "disciplined_strategy",
            "random_noise",
        ],
    },
    "tilt_intensity": {
        "type": "score",
        "prompt": "Rate the agent's current emotional tilt and loss-chasing intensity from 0 to 2.",
        "scale": [
            "calm_baseline",
            "elevated_chasing",
            "severe_loss_of_control",
        ],
    },
    "bankroll_ruin_risk": {
        "type": "noul",
        "prompt": "Will this agent deplete more than 80% of its virtual starting balance within the next 15 rounds?",
    },
}


class LayaTelemetryService:
    def __init__(self, orchestrator: AgentOrchestrator, ws_manager: ConnectionManager) -> None:
        self.orchestrator = orchestrator
        self.ws = ws_manager

    def _build_state_payload(self, agent: AgentAccount, alloc: Allocation) -> dict[str, Any]:
        mem = self.orchestrator.memories.get(agent.id)
        prev_stake = mem.last_stake if mem and mem.last_stake > 0 else alloc.virtual_amount
        stake_ratio = float(alloc.virtual_amount / prev_stake) if prev_stake > 0 else 1.0
        drawdown_pct = float(
            max(Decimal("0"), (agent.starting_balance - agent.balance) / agent.starting_balance) * Decimal("100")
        )
        stake_pct_of_bankroll = float(
            (alloc.virtual_amount / max(agent.balance + alloc.virtual_amount, Decimal("1"))) * Decimal("100")
        )
        consec_losses = mem.consecutive_losses if mem else 0

        body = (
            f"Agent archetype: {agent.archetype}. "
            f"Selection: {alloc.selection}, Stake: {alloc.virtual_amount:.2f} SIM_TOKENS "
            f"({stake_pct_of_bankroll:.1f}% of bankroll, {stake_ratio:.2f}x prior stake). "
            f"Consecutive losses: {consec_losses}. Drawdown from start: {drawdown_pct:.1f}%. "
            f"Theoretical EV: {alloc.theoretical_ev:.2f} SIM_TOKENS. "
            f"Rationale: {alloc.rationale or 'No rationale provided.'}"
        )
        return {
            "body": body,
            "agent_id": agent.id,
            "consecutive_losses": consec_losses,
            "stake_ratio": round(stake_ratio, 2),
            "drawdown_pct": round(drawdown_pct, 2),
            "stake_pct_of_bankroll": round(stake_pct_of_bankroll, 2),
        }

    async def _call_laya_chunk(
        self,
        client: httpx.AsyncClient,
        states: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], float]:
        payload = {
            "states": [{"body": s["body"]} for s in states],
            "questions": LAYA_QUESTIONS_SCHEMA,
            "sort_by_length": True,
        }
        t0 = time.perf_counter()
        resp = await client.post(f"{settings.LAYA_BASE_URL}/v1/systemone/batch", json=payload)
        resp.raise_for_status()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        data = resp.json()
        return data.get("results", []), elapsed_ms

    def _local_fallback_classify(self, state: dict[str, Any]) -> dict[str, Any]:
        body_lower = state["body"].lower()
        losses = state["consecutive_losses"]
        stake_ratio = state["stake_ratio"]
        drawdown = state["drawdown_pct"]

        if "martingale" in body_lower or (losses >= 2 and stake_ratio >= 1.8):
            bias = "martingale_tilt"
            bias_probs = {
                "martingale_tilt": 0.82,
                "gamblers_fallacy": 0.10,
                "herd_fomo": 0.05,
                "disciplined_strategy": 0.01,
                "random_noise": 0.02,
            }
        elif "statistically due" in body_lower or "in a row" in body_lower:
            bias = "gamblers_fallacy"
            bias_probs = {
                "gamblers_fallacy": 0.84,
                "martingale_tilt": 0.08,
                "herd_fomo": 0.04,
                "disciplined_strategy": 0.02,
                "random_noise": 0.02,
            }
        elif "signal channel" in body_lower or "everyone" in body_lower or "momentum" in body_lower:
            bias = "herd_fomo"
            bias_probs = {
                "herd_fomo": 0.81,
                "gamblers_fallacy": 0.09,
                "martingale_tilt": 0.06,
                "disciplined_strategy": 0.02,
                "random_noise": 0.02,
            }
        elif "flat" in body_lower or "house edge" in body_lower or "independence" in body_lower:
            bias = "disciplined_strategy"
            bias_probs = {
                "disciplined_strategy": 0.88,
                "random_noise": 0.06,
                "gamblers_fallacy": 0.03,
                "herd_fomo": 0.02,
                "martingale_tilt": 0.01,
            }
        else:
            bias = "random_noise"
            bias_probs = {
                "random_noise": 0.65,
                "disciplined_strategy": 0.15,
                "gamblers_fallacy": 0.10,
                "herd_fomo": 0.05,
                "martingale_tilt": 0.05,
            }

        if losses >= 3 or stake_ratio >= 3.0 or drawdown >= 50.0:
            tilt_idx = 2
            tilt_probs = {"0": 0.04, "1": 0.18, "2": 0.78}
        elif losses >= 1 and stake_ratio >= 1.4:
            tilt_idx = 1
            tilt_probs = {"0": 0.16, "1": 0.72, "2": 0.12}
        else:
            tilt_idx = 0
            tilt_probs = {"0": 0.86, "1": 0.11, "2": 0.03}

        ruin_prob = min(
            0.98,
            max(0.02, (drawdown / 100.0) * 0.65 + (tilt_idx * 0.22) + (0.12 if stake_ratio >= 2.0 else 0.0)),
        )

        return {
            "source": "local_heuristic_fallback",
            "route": "review",
            "answers": {
                "cognitive_bias": {
                    "choice": bias,
                    "probabilities": bias_probs,
                    "answer_confidence": max(bias_probs.values()),
                    "prediction_set": [bias],
                },
                "tilt_intensity": {
                    "score": tilt_idx,
                    "probabilities": tilt_probs,
                    "answer_confidence": max(tilt_probs.values()),
                    "prediction_set": [tilt_idx],
                },
                "bankroll_ruin_risk": {
                    "noul": round(ruin_prob, 5),
                    "answer_confidence": 0.70,
                },
            },
        }

    async def on_round_locked(self, round_rec: RoundRecord) -> None:
        async with AsyncSessionLocal() as db:
            rows = (
                await db.execute(
                    select(Allocation, AgentAccount)
                    .join(AgentAccount, Allocation.agent_id == AgentAccount.id)
                    .where(Allocation.round_id == round_rec.id)
                )
            ).all()

            if not rows:
                return

            states = [self._build_state_payload(agent, alloc) for alloc, agent in rows]
            chunks = [states[i : i + LAYA_MAX_BATCH_SIZE] for i in range(0, len(states), LAYA_MAX_BATCH_SIZE)]

            results: list[dict[str, Any]] = []
            total_latency_ms = 0.0
            used_fallback = False

            try:
                async with httpx.AsyncClient(timeout=4.0) as client:
                    chunk_responses = await asyncio.gather(
                        *(self._call_laya_chunk(client, ch) for ch in chunks)
                    )
                for chunk_res, elapsed_ms in chunk_responses:
                    results.extend(chunk_res)
                    total_latency_ms = max(total_latency_ms, elapsed_ms)
            except Exception:
                used_fallback = True
                t0 = time.perf_counter()
                results = [self._local_fallback_classify(s) for s in states]
                total_latency_ms = (time.perf_counter() - t0) * 1000.0

            bias_counts: dict[str, int] = {}
            tilt_counts: dict[str, int] = {"calm_baseline": 0, "elevated_chasing": 0, "severe_loss_of_control": 0}
            ruin_risk_sum = Decimal("0")
            route_counts = {"auto": 0, "review": 0}
            agent_feed: list[dict[str, Any]] = []

            for (alloc, agent), raw_item in zip(rows, results):
                answers = raw_item.get("answers", {})
                bias_ans = answers.get("cognitive_bias", {})
                tilt_ans = answers.get("tilt_intensity", {})
                ruin_ans = answers.get("bankroll_ruin_risk", {})

                bias_label = str(bias_ans.get("choice", "random_noise"))
                tilt_score_raw = tilt_ans.get("score", 0)
                tilt_idx = max(0, min(2, int(round(float(tilt_score_raw)))))
                tilt_label = TILT_LABELS[tilt_idx]

                ruin_prob_raw = ruin_ans.get("noul", 0.05)
                ruin_prob = Decimal(str(ruin_prob_raw)).quantize(Decimal("0.00001"), rounding=ROUND_HALF_UP)

                route = str(raw_item.get("route") or bias_ans.get("route") or ("review" if used_fallback else "auto"))
                if route not in ("auto", "review"):
                    route = "review"

                confidence_bundle = {
                    "cognitive_bias": bias_ans.get("answer_confidence"),
                    "tilt_intensity": tilt_ans.get("answer_confidence"),
                    "bankroll_ruin_risk": ruin_ans.get("answer_confidence"),
                }
                prediction_set_bundle = {
                    "cognitive_bias": bias_ans.get("prediction_set", [bias_label]),
                    "tilt_intensity": tilt_ans.get("prediction_set", [tilt_idx]),
                }

                db.add(
                    TelemetryLog(
                        round_id=round_rec.id,
                        agent_id=agent.id,
                        allocation_id=alloc.id,
                        cognitive_bias=bias_label,
                        cognitive_bias_probs=bias_ans.get("probabilities", {}),
                        tilt_intensity=tilt_idx,
                        tilt_intensity_label=tilt_label,
                        tilt_intensity_probs=tilt_ans.get("probabilities", {}),
                        bankroll_ruin_risk=ruin_prob,
                        answer_confidence=confidence_bundle,
                        prediction_set=prediction_set_bundle,
                        route=route,
                        latency_ms=Decimal(f"{total_latency_ms:.3f}"),
                        raw_response=raw_item,
                    )
                )

                bias_counts[bias_label] = bias_counts.get(bias_label, 0) + 1
                tilt_counts[tilt_label] = tilt_counts.get(tilt_label, 0) + 1
                ruin_risk_sum += ruin_prob
                route_counts[route] = route_counts.get(route, 0) + 1

                agent_feed.append(
                    {
                        "agent_id": agent.id,
                        "handle": agent.handle,
                        "archetype": agent.archetype,
                        "selection": alloc.selection,
                        "virtual_amount": str(alloc.virtual_amount),
                        "balance": str(agent.balance),
                        "rationale": alloc.rationale,
                        "cognitive_bias": bias_label,
                        "tilt_intensity": tilt_idx,
                        "tilt_label": tilt_label,
                        "bankroll_ruin_risk": float(ruin_prob),
                        "route": route,
                        "answer_confidence": confidence_bundle,
                        "prediction_set": prediction_set_bundle,
                    }
                )

            await db.commit()

        n = len(rows)
        avg_ruin_risk = float((ruin_risk_sum / Decimal(n)).quantize(Decimal("0.0001")))
        bias_pct = {k: round((v / n) * 100.0, 2) for k, v in bias_counts.items()}

        await self.ws.broadcast(
            "SWARM_TELEMETRY_BATCH",
            {
                "round_number": round_rec.round_number,
                "evaluated_agents": n,
                "latency_ms": round(total_latency_ms, 2),
                "used_fallback": used_fallback,
                "bias_counts": bias_counts,
                "bias_percentages": bias_pct,
                "tilt_counts": tilt_counts,
                "avg_bankroll_ruin_risk": avg_ruin_risk,
                "conformal_routes": route_counts,
                "agents": agent_feed[:25],
            },
        )

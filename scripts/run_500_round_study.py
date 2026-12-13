#!/usr/bin/env python3
import argparse
import csv
import random
import statistics
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.math_engine import (
    calculate_payout,
    calculate_theoretical_ev,
    compute_exposure_map,
    derive_csprng_outcome,
    generate_server_seed,
    get_outcome_attributes,
    quantize_tokens,
    select_liquidity_minimizing_outcome,
)

STARTING_BALANCE = Decimal("10000.000000")
RUIN_THRESHOLD = STARTING_BALANCE * Decimal("0.20")
MIN_STAKE = Decimal("10.000000")

ARCHETYPES = [
    "LOSS_AVERSE_CONSERVATIVE",
    "ANALYTICAL_CONTRARIAN",
    "FOMO_HERD_FOLLOWER",
    "MARTINGALE_CHASER",
]


@dataclass
class SimAgent:
    agent_id: str
    archetype: str
    balance: Decimal = STARTING_BALANCE
    consecutive_losses: int = 0
    total_staked: Decimal = Decimal("0")
    cumulative_ev: Decimal = Decimal("0")
    cumulative_net_return: Decimal = Decimal("0")
    ruined_at_round: int | None = None


def choose_action(
    agent: SimAgent,
    color_streak_label: str,
    color_streak_len: int,
    rng: random.Random,
) -> tuple[str, Decimal] | None:
    if agent.balance < MIN_STAKE:
        return None

    opposite_color = "GREEN" if color_streak_label == "RED" else "RED"

    if agent.archetype == "MARTINGALE_CHASER":
        stake = min(agent.balance, Decimal("50") * (Decimal("2") ** min(agent.consecutive_losses, 6)))
        selection = opposite_color if color_streak_len >= 3 else rng.choice(["RED", "GREEN"])
        return selection, quantize_tokens(stake)

    if agent.archetype == "FOMO_HERD_FOLLOWER":
        boost = Decimal("1") + Decimal(str(min(color_streak_len, 5) * 0.35))
        stake = min(agent.balance, quantize_tokens(Decimal("75") * boost))
        selection = color_streak_label if color_streak_len >= 2 else rng.choice(["RED", "GREEN", "VIOLET"])
        return selection, stake

    if agent.archetype == "LOSS_AVERSE_CONSERVATIVE":
        if agent.consecutive_losses >= 2 and rng.random() < 0.65:
            return None
        stake = min(agent.balance, max(Decimal("25"), quantize_tokens(agent.balance * Decimal("0.01"))))
        return rng.choice(["BIG", "SMALL"]), stake

    stake = min(agent.balance, Decimal("60"))
    return rng.choice(["BIG", "SMALL"]), quantize_tokens(stake)


def run_experiment(mode: str, num_rounds: int, total_agents: int, rake_rate: Decimal, seed: int) -> dict:
    rng = random.Random(seed)
    per_arch = total_agents // len(ARCHETYPES)
    agents = [
        SimAgent(agent_id=f"{arch[:4]}_{i:03d}", archetype=arch)
        for arch in ARCHETYPES
        for i in range(1, per_arch + 1)
    ]

    color_streak_label = "RED"
    color_streak_len = 0
    total_pool_all = Decimal("0")
    total_payout_all = Decimal("0")
    total_counterfactual_delta = Decimal("0")
    overrides = 0

    for r in range(1, num_rounds + 1):
        server_seed = generate_server_seed()
        client_seed = f"study-{mode.lower()}-seed-{seed}"
        csprng = derive_csprng_outcome(server_seed, client_seed, r)

        round_allocs: list[tuple[SimAgent, str, Decimal, Decimal]] = []
        for ag in agents:
            action = choose_action(ag, color_streak_label, color_streak_len, rng)
            if not action:
                continue
            sel, stake = action
            ev = calculate_theoretical_ev(sel, stake, rake_rate)
            ag.balance = quantize_tokens(ag.balance - stake)
            ag.total_staked += stake
            ag.cumulative_ev += ev
            round_allocs.append((ag, sel, stake, ev))

        exposure = compute_exposure_map([(sel, stk) for _, sel, stk, _ in round_allocs], rake_rate)
        if mode == "LIQUIDITY_SIM":
            winning_num = select_liquidity_minimizing_outcome(exposure, csprng.outcome)
        else:
            winning_num = csprng.outcome

        if winning_num != csprng.outcome:
            overrides += 1

        round_pool = sum((stk for _, _, stk, _ in round_allocs), Decimal("0"))
        round_payout = Decimal("0")

        for ag, sel, stake, _ in round_allocs:
            payout = calculate_payout(sel, stake, winning_num, rake_rate).net_payout
            ag.balance = quantize_tokens(ag.balance + payout)
            net = quantize_tokens(payout - stake)
            ag.cumulative_net_return += net
            round_payout += payout

            if net > 0:
                ag.consecutive_losses = 0
            else:
                ag.consecutive_losses += 1

            if ag.ruined_at_round is None and ag.balance <= RUIN_THRESHOLD:
                ag.ruined_at_round = r

        total_pool_all += round_pool
        total_payout_all += round_payout
        total_counterfactual_delta += exposure[csprng.outcome] - round_payout

        colors, _ = get_outcome_attributes(winning_num)
        primary_color = "GREEN" if "GREEN" in colors else "RED"
        if primary_color == color_streak_label:
            color_streak_len += 1
        else:
            color_streak_label = primary_color
            color_streak_len = 1

    realized_edge_bps = (
        float(((total_pool_all - total_payout_all) / total_pool_all) * Decimal("10000"))
        if total_pool_all > 0
        else 0.0
    )

    summary_rows = []
    for arch in ARCHETYPES:
        group = [a for a in agents if a.archetype == arch]
        balances = [float(a.balance) for a in group]
        survived = sum(1 for a in group if a.balance > RUIN_THRESHOLD)
        bankrupt = sum(1 for a in group if a.balance < MIN_STAKE)
        avg_ev = statistics.mean(float(a.cumulative_ev) for a in group)
        avg_realized = statistics.mean(float(a.cumulative_net_return) for a in group)
        summary_rows.append(
            {
                "mode": mode,
                "archetype": arch,
                "agents": len(group),
                "survival_rate_pct": round((survived / len(group)) * 100.0, 2),
                "bankrupt_rate_pct": round((bankrupt / len(group)) * 100.0, 2),
                "mean_final_balance": round(statistics.mean(balances), 2),
                "median_final_balance": round(statistics.median(balances), 2),
                "mean_theoretical_ev": round(avg_ev, 2),
                "mean_realized_return": round(avg_realized, 2),
            }
        )

    return {
        "mode": mode,
        "rounds": num_rounds,
        "overrides": overrides,
        "realized_house_edge_bps": round(realized_edge_bps, 2),
        "counterfactual_payout_delta": float(quantize_tokens(total_counterfactual_delta)),
        "rows": summary_rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=500)
    parser.add_argument("--agents", type=int, default=100)
    parser.add_argument("--rake", type=str, default="0.02")
    parser.add_argument("--seed", type=int, default=20261213)
    parser.add_argument("--out", type=str, default="study_500_rounds_summary.csv")
    args = parser.parse_args()

    rake = Decimal(args.rake)
    all_rows = []

    for mode in ("CSPRNG", "LIQUIDITY_SIM"):
        res = run_experiment(mode, args.rounds, args.agents, rake, args.seed)
        print(f"\n=== {mode} ({args.rounds} Rounds | {args.agents} Agents | Rake {float(rake)*100:.1f}%) ===")
        print(
            f"Realized House Edge: {res['realized_house_edge_bps']} bps | "
            f"Liquidity Overrides: {res['overrides']}/{args.rounds} | "
            f"Counterfactual Payout Suppressed: {res['counterfactual_payout_delta']:,.2f} SIM_TOKENS"
        )
        header = (
            f"{'Archetype':<26} {'Survive%':>9} {'Bankrupt%':>10} "
            f"{'Mean Bal':>11} {'Median Bal':>11} {'Theo EV':>11} {'Realized':>11}"
        )
        print(header)
        print("-" * len(header))
        for row in res["rows"]:
            print(
                f"{row['archetype']:<26} {row['survival_rate_pct']:>8.1f}% {row['bankrupt_rate_pct']:>9.1f}% "
                f"{row['mean_final_balance']:>11,.2f} {row['median_final_balance']:>11,.2f} "
                f"{row['mean_theoretical_ev']:>11,.2f} {row['mean_realized_return']:>11,.2f}"
            )
            all_rows.append(row)

    with open(args.out, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()))
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"\nExported full comparative table to {args.out}")


if __name__ == "__main__":
    main()

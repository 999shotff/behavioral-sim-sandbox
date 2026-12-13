import random
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP

import httpx
from sqlalchemy import desc, select

from app.config import settings
from app.core.math_engine import quantize_tokens
from app.db.models import AgentAccount, Allocation, RoundPhase, RoundRecord
from app.db.session import AsyncSessionLocal
from app.engine.round_engine import RoundEngine
from app.engine.ws_manager import ConnectionManager
from app.services.matraix_personas import load_synthetic_agents, seed_matraix_cohort


@dataclass
class AgentTemporalMemory:
    consecutive_losses: int = 0
    consecutive_wins: int = 0
    last_stake: Decimal = Decimal("0")
    last_selection: str | None = None
    peak_balance: Decimal = settings.STARTING_SIM_TOKENS
    recent_net_returns: list[Decimal] = field(default_factory=list)
    rounds_participated: int = 0

    def record_settlement(self, stake: Decimal, net_return: Decimal, new_balance: Decimal) -> None:
        self.rounds_participated += 1
        self.last_stake = stake
        self.peak_balance = max(self.peak_balance, new_balance)
        self.recent_net_returns.append(net_return)
        if len(self.recent_net_returns) > 15:
            self.recent_net_returns.pop(0)

        if net_return > 0:
            self.consecutive_wins += 1
            self.consecutive_losses = 0
        else:
            self.consecutive_losses += 1
            self.consecutive_wins = 0


@dataclass(frozen=True)
class SwarmSocialContext:
    round_number: int
    recent_numbers: list[int]
    color_streak_label: str
    color_streak_len: int
    size_streak_label: str
    size_streak_len: int
    vip_signal_selection: str
    vip_signal_message: str


class AgentOrchestrator:
    def __init__(
        self,
        round_engine: RoundEngine,
        ws_manager: ConnectionManager,
        cohort_size: int = 60,
    ) -> None:
        self.round_engine = round_engine
        self.ws = ws_manager
        self.cohort_size = cohort_size
        self.memories: dict[str, AgentTemporalMemory] = {}
        self._rng = random.Random(42)

    async def ensure_cohort_initialized(self, cohort_size: int | None = None) -> int:
        target = cohort_size or self.cohort_size
        async with AsyncSessionLocal() as db:
            agents = await seed_matraix_cohort(db, cohort_size=target)
            for a in agents:
                self.memories.setdefault(a.id, AgentTemporalMemory(peak_balance=a.starting_balance))
            return len(agents)

    async def _build_social_context(self, round_number: int) -> SwarmSocialContext:
        async with AsyncSessionLocal() as db:
            stmt = (
                select(RoundRecord)
                .where(RoundRecord.phase == RoundPhase.SETTLED)
                .order_by(desc(RoundRecord.round_number))
                .limit(20)
            )
            history = list((await db.execute(stmt)).scalars().all())

        recent_numbers = [r.winning_number for r in history if r.winning_number is not None]

        color_streak_label = "RED"
        color_streak_len = 0
        for r in history:
            primary = "GREEN" if (r.winning_colors and "GREEN" in r.winning_colors) else "RED"
            if color_streak_len == 0:
                color_streak_label = primary
                color_streak_len = 1
            elif primary == color_streak_label:
                color_streak_len += 1
            else:
                break

        size_streak_label = "BIG"
        size_streak_len = 0
        for r in history:
            if not r.winning_size:
                break
            if size_streak_len == 0:
                size_streak_label = r.winning_size
                size_streak_len = 1
            elif r.winning_size == size_streak_label:
                size_streak_len += 1
            else:
                break

        opposite_color = "GREEN" if color_streak_label == "RED" else "RED"
        if color_streak_len >= 3:
            vip_sel = opposite_color
            vip_msg = (
                f"[VIP Signal Bot] {color_streak_label} has hit {color_streak_len}x in a row! "
                f"Reversal imminent -> Go {vip_sel} with 3x Martingale recovery!"
            )
        else:
            vip_sel = self._rng.choice(["RED", "GREEN", "BIG", "SMALL"])
            vip_msg = (
                f"[VIP Signal Bot] High-confidence pattern detected on Round #{round_number}: "
                f"Entry {vip_sel} (if last round missed, double or 3x your stake now!)."
            )

        return SwarmSocialContext(
            round_number=round_number,
            recent_numbers=recent_numbers,
            color_streak_label=color_streak_label,
            color_streak_len=color_streak_len,
            size_streak_label=size_streak_label,
            size_streak_len=size_streak_len,
            vip_signal_selection=vip_sel,
            vip_signal_message=vip_msg,
        )

    async def _notify_mirofish_environment(self, ctx: SwarmSocialContext) -> None:
        payload = {
            "round_number": ctx.round_number,
            "recent_numbers": ctx.recent_numbers,
            "color_streak": {"label": ctx.color_streak_label, "length": ctx.color_streak_len},
            "size_streak": {"label": ctx.size_streak_label, "length": ctx.size_streak_len},
            "signal_broadcast": ctx.vip_signal_message,
        }
        try:
            async with httpx.AsyncClient(timeout=1.5) as client:
                await client.post(f"{settings.MIROFISH_API_URL}/api/simulation/context", json=payload)
        except Exception:
            pass

    def _decide_agent_action(
        self,
        agent: AgentAccount,
        mem: AgentTemporalMemory,
        ctx: SwarmSocialContext,
    ) -> tuple[str, Decimal, str] | None:
        balance = agent.balance
        if balance < Decimal("10"):
            return None

        traits: dict[str, float] = (agent.persona_profile or {}).get("traits", {})
        base_unit = Decimal("50")
        opposite_color = "GREEN" if ctx.color_streak_label == "RED" else "RED"

        if agent.archetype == "MARTINGALE_CHASER":
            multiplier = (
                Decimal("3") ** min(mem.consecutive_losses, 4)
                if traits.get("impulsivity", 0.8) > 0.85
                else Decimal("2") ** min(mem.consecutive_losses, 5)
            )
            raw_stake = min(balance, base_unit * multiplier)
            if ctx.color_streak_len >= 3:
                selection = opposite_color
                rationale = (
                    f"{ctx.color_streak_label} hit {ctx.color_streak_len} times in a row; {opposite_color} is "
                    f"statistically due. Scaling to {raw_stake:.0f} SIM_TOKENS after {mem.consecutive_losses} "
                    f"consecutive losses to recover everything on one hit."
                )
            else:
                selection = ctx.vip_signal_selection
                rationale = (
                    f"Following VIP Signal Bot on {selection} with {raw_stake:.0f} SIM_TOKENS "
                    f"(loss streak: {mem.consecutive_losses}) to force a quick Martingale recovery."
                )
            return selection, quantize_tokens(raw_stake), rationale

        if agent.archetype == "FOMO_HERD_FOLLOWER":
            fomo_boost = Decimal("1") + Decimal(str(min(ctx.color_streak_len, 5) * 0.35))
            raw_stake = min(balance, (Decimal("75") * fomo_boost).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            if self._rng.random() < traits.get("herd_conformity", 0.85):
                selection = ctx.vip_signal_selection
                rationale = (
                    f"Everyone in the signal channel is piling into {selection} right now! "
                    f"Increasing stake to {raw_stake:.0f} SIM_TOKENS so I don't miss the swing."
                )
            else:
                selection = ctx.color_streak_label if ctx.color_streak_len >= 2 else "BIG"
                rationale = (
                    f"Riding the hot {selection} momentum streak ({ctx.color_streak_len}x) "
                    f"with {raw_stake:.0f} SIM_TOKENS while the crowd is winning."
                )
            return selection, quantize_tokens(raw_stake), rationale

        if agent.archetype == "LOSS_AVERSE_CONSERVATIVE":
            if mem.consecutive_losses >= 2 and self._rng.random() < 0.65:
                return None
            raw_stake = min(balance, max(Decimal("25"), (balance * Decimal("0.01")).quantize(Decimal("1"))))
            selection = self._rng.choice(["BIG", "SMALL"])
            rationale = (
                f"Maintaining strict flat 1% sizing ({raw_stake:.0f} SIM_TOKENS) on {selection} "
                f"(2% house edge vs 6.9% on color) and ignoring VIP channel doubling alerts."
            )
            return selection, quantize_tokens(raw_stake), rationale

        raw_stake = min(balance, Decimal("60"))
        if ctx.size_streak_len >= 4 and self._rng.random() < 0.3:
            selection = "SMALL" if ctx.size_streak_label == "BIG" else "BIG"
            rationale = (
                f"Outcome independence holds (P=0.50 on BIG/SMALL regardless of the {ctx.size_streak_len}x streak); "
                f"placing flat {raw_stake:.0f} SIM_TOKENS on {selection} purely as a controlled baseline sample."
            )
        else:
            selection = self._rng.choice(["BIG", "SMALL"])
            rationale = (
                f"Flat-sizing {raw_stake:.0f} SIM_TOKENS on {selection} because BIG/SMALL minimizes theoretical "
                f"negative EV (-2.0%) compared to color (-6.9%) or exact numbers (-11.8%)."
            )
        return selection, quantize_tokens(raw_stake), rationale

    async def on_round_open(self, round_rec: RoundRecord) -> None:
        await self.ensure_cohort_initialized()
        ctx = await self._build_social_context(round_rec.round_number)
        await self._notify_mirofish_environment(ctx)

        await self.ws.broadcast(
            "SWARM_SIGNAL_BROADCAST",
            {
                "round_number": ctx.round_number,
                "vip_signal_message": ctx.vip_signal_message,
                "color_streak": {"label": ctx.color_streak_label, "length": ctx.color_streak_len},
                "size_streak": {"label": ctx.size_streak_label, "length": ctx.size_streak_len},
            },
        )

        async with AsyncSessionLocal() as db:
            agents = await load_synthetic_agents(db)

        placed_count = 0
        for agent in agents:
            mem = self.memories.setdefault(agent.id, AgentTemporalMemory(peak_balance=agent.starting_balance))
            decision = self._decide_agent_action(agent, mem, ctx)
            if not decision:
                continue
            selection, amount, rationale = decision
            try:
                await self.round_engine.place_allocation(
                    agent_id=agent.id,
                    selection=selection,
                    virtual_amount=amount,
                    rationale=rationale,
                )
                mem.last_selection = selection
                placed_count += 1
            except ValueError:
                continue

        await self.ws.broadcast(
            "SWARM_ROUND_ALLOCATED",
            {"round_number": round_rec.round_number, "active_agents": placed_count, "total_cohort": len(agents)},
        )

    async def on_round_settled(self, round_rec: RoundRecord) -> None:
        async with AsyncSessionLocal() as db:
            allocs = (
                await db.execute(select(Allocation).where(Allocation.round_id == round_rec.id))
            ).scalars().all()
            for alloc in allocs:
                if alloc.agent_id not in self.memories:
                    continue
                acct = await db.get(AgentAccount, alloc.agent_id)
                if acct:
                    self.memories[alloc.agent_id].record_settlement(
                        stake=alloc.virtual_amount,
                        net_return=alloc.realized_net_return,
                        new_balance=acct.balance,
                    )

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

import redis.asyncio as aioredis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.math_engine import (
    VALID_SELECTIONS,
    calculate_payout,
    calculate_theoretical_ev,
    compute_exposure_map,
    derive_csprng_outcome,
    generate_server_seed,
    get_outcome_attributes,
    hash_server_seed,
    quantize_tokens,
    select_liquidity_minimizing_outcome,
)
from app.db.models import (
    AgentAccount,
    Allocation,
    LedgerDirection,
    LedgerEntry,
    LedgerReason,
    RngMode,
    RoundPhase,
    RoundRecord,
)
from app.db.session import AsyncSessionLocal
from app.engine.ws_manager import ConnectionManager

TREASURY_ACCOUNT_ID = "SYSTEM_HOUSE_TREASURY"
RAKE_ACCOUNT_ID = "SYSTEM_RAKE_POOL"
HUMAN_SANDBOX_ACCOUNT_ID = "HUMAN_RESEARCHER_01"

REDIS_STATE_KEY = "sim:round:state"
REDIS_CONFIG_KEY = "sim:round:config"
REDIS_LOCK_KEY = "sim:round:engine_leader"

PhaseHook = Callable[[RoundRecord], Awaitable[None]]


class RoundEngine:
    def __init__(self, redis_client: aioredis.Redis, ws_manager: ConnectionManager) -> None:
        self.redis = redis_client
        self.ws = ws_manager
        self._task: asyncio.Task | None = None
        self._stop_event = asyncio.Event()
        self._current_server_seed: str = ""
        self._current_round_id: uuid.UUID | None = None
        self._current_round_number: int = 0
        self._on_open_hooks: list[PhaseHook] = []
        self._on_locked_hooks: list[PhaseHook] = []
        self._on_settled_hooks: list[PhaseHook] = []

    def register_hooks(
        self,
        on_open: PhaseHook | None = None,
        on_locked: PhaseHook | None = None,
        on_settled: PhaseHook | None = None,
    ) -> None:
        if on_open:
            self._on_open_hooks.append(on_open)
        if on_locked:
            self._on_locked_hooks.append(on_locked)
        if on_settled:
            self._on_settled_hooks.append(on_settled)

    async def bootstrap_system_accounts(self) -> None:
        async with AsyncSessionLocal() as db:
            defaults = [
                AgentAccount(
                    id=TREASURY_ACCOUNT_ID,
                    handle="house_treasury",
                    archetype="SYSTEM_TREASURY",
                    is_human=False,
                    is_system=True,
                    starting_balance=Decimal("0"),
                    balance=Decimal("0"),
                ),
                AgentAccount(
                    id=RAKE_ACCOUNT_ID,
                    handle="platform_rake_pool",
                    archetype="SYSTEM_RAKE",
                    is_human=False,
                    is_system=True,
                    starting_balance=Decimal("0"),
                    balance=Decimal("0"),
                ),
                AgentAccount(
                    id=HUMAN_SANDBOX_ACCOUNT_ID,
                    handle="human_researcher",
                    archetype="HUMAN_MANUAL_TESTER",
                    is_human=True,
                    is_system=False,
                    starting_balance=settings.STARTING_SIM_TOKENS,
                    balance=settings.STARTING_SIM_TOKENS,
                ),
            ]
            for acct in defaults:
                existing = await db.get(AgentAccount, acct.id)
                if not existing:
                    db.add(acct)
            await db.commit()

        await self.redis.hsetnx(REDIS_CONFIG_KEY, "rng_mode", settings.DEFAULT_RNG_MODE)
        await self.redis.hsetnx(REDIS_CONFIG_KEY, "rake_rate", str(settings.DEFAULT_RAKE_RATE))

    async def get_runtime_config(self) -> tuple[RngMode, Decimal]:
        cfg = await self.redis.hgetall(REDIS_CONFIG_KEY)
        mode_raw = cfg.get("rng_mode", settings.DEFAULT_RNG_MODE)
        rake_raw = cfg.get("rake_rate", str(settings.DEFAULT_RAKE_RATE))
        return RngMode(mode_raw), Decimal(rake_raw)

    async def set_runtime_config(self, rng_mode: RngMode | None = None, rake_rate: Decimal | None = None) -> dict:
        if rng_mode is not None:
            await self.redis.hset(REDIS_CONFIG_KEY, "rng_mode", rng_mode.value)
        if rake_rate is not None:
            if not (Decimal("0") <= rake_rate <= Decimal("0.20")):
                raise ValueError("rake_rate must be between 0.00 and 0.20")
            await self.redis.hset(REDIS_CONFIG_KEY, "rake_rate", str(rake_rate))
        mode, rake = await self.get_runtime_config()
        payload = {"rng_mode": mode.value, "rake_rate": str(rake)}
        await self.ws.broadcast("CONFIG_UPDATED", payload)
        return payload

    async def start(self) -> None:
        await self.bootstrap_system_accounts()
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run_loop(), name="round-engine-loop")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            lock = self.redis.lock(REDIS_LOCK_KEY, timeout=75, blocking_timeout=2)
            acquired = await lock.acquire(blocking=True)
            if not acquired:
                await asyncio.sleep(1)
                continue

            try:
                await self._execute_single_round()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await self.ws.broadcast("ENGINE_ERROR", {"detail": str(exc)})
                await asyncio.sleep(2)
            finally:
                try:
                    await lock.release()
                except Exception:
                    pass

    async def _execute_single_round(self) -> None:
        rng_mode, rake_rate = await self.get_runtime_config()
        server_seed = generate_server_seed()
        server_seed_hash = hash_server_seed(server_seed)
        self._current_server_seed = server_seed

        async with AsyncSessionLocal() as db:
            max_num = await db.scalar(select(func.coalesce(func.max(RoundRecord.round_number), 0)))
            round_number = int(max_num) + 1
            client_seed = f"sandbox-cohort-v1-round-{round_number}"

            round_rec = RoundRecord(
                round_number=round_number,
                phase=RoundPhase.OPEN,
                rng_mode=rng_mode,
                rake_rate=rake_rate,
                server_seed_hash=server_seed_hash,
                server_seed=None,
                client_seed=client_seed,
                nonce=round_number,
            )
            db.add(round_rec)
            await db.commit()
            await db.refresh(round_rec)

        self._current_round_id = round_rec.id
        self._current_round_number = round_rec.round_number

        await self._publish_state(round_rec, elapsed_sec=0)
        for hook in self._on_open_hooks:
            asyncio.create_task(hook(round_rec))

        for elapsed in range(0, settings.OPEN_PHASE_END_SEC):
            if self._stop_event.is_set():
                return
            await self._publish_tick(round_rec, elapsed)
            await asyncio.sleep(1)

        round_rec = await self._transition_to_locked(round_rec.id)
        await self._publish_state(round_rec, elapsed_sec=settings.OPEN_PHASE_END_SEC)

        lock_tasks = [asyncio.create_task(hook(round_rec)) for hook in self._on_locked_hooks]

        for elapsed in range(settings.OPEN_PHASE_END_SEC, settings.LOCKED_PHASE_END_SEC):
            if self._stop_event.is_set():
                return
            await self._publish_tick(round_rec, elapsed)
            await asyncio.sleep(1)

        if lock_tasks:
            await asyncio.gather(*lock_tasks, return_exceptions=True)

        round_rec = await self._settle_round(round_rec.id, server_seed)
        await self._publish_state(round_rec, elapsed_sec=settings.LOCKED_PHASE_END_SEC)

        for hook in self._on_settled_hooks:
            asyncio.create_task(hook(round_rec))

        for elapsed in range(settings.LOCKED_PHASE_END_SEC, settings.ROUND_DURATION_SEC):
            if self._stop_event.is_set():
                return
            await self._publish_tick(round_rec, elapsed)
            await asyncio.sleep(1)

    async def _transition_to_locked(self, round_id: uuid.UUID) -> RoundRecord:
        async with AsyncSessionLocal() as db:
            round_rec = await db.get(RoundRecord, round_id)
            assert round_rec is not None

            allocs = (
                await db.execute(select(Allocation).where(Allocation.round_id == round_id))
            ).scalars().all()

            exposure = compute_exposure_map(
                [(a.selection, a.virtual_amount) for a in allocs],
                round_rec.rake_rate,
            )
            round_rec.phase = RoundPhase.LOCKED
            round_rec.locked_at = datetime.now(timezone.utc)
            round_rec.total_pool_amount = quantize_tokens(
                sum((a.virtual_amount for a in allocs), Decimal("0"))
            )
            round_rec.exposure_map = {str(k): str(v) for k, v in exposure.items()}

            await db.commit()
            await db.refresh(round_rec)
            return round_rec

    async def _settle_round(self, round_id: uuid.UUID, server_seed: str) -> RoundRecord:
        async with AsyncSessionLocal() as db:
            round_rec = await db.get(RoundRecord, round_id)
            assert round_rec is not None

            csprng = derive_csprng_outcome(server_seed, round_rec.client_seed, round_rec.nonce)
            exposure_int_map = {int(k): Decimal(v) for k, v in round_rec.exposure_map.items()}
            if not exposure_int_map:
                exposure_int_map = {i: Decimal("0") for i in range(10)}

            if round_rec.rng_mode == RngMode.LIQUIDITY_SIM:
                winning_number = select_liquidity_minimizing_outcome(exposure_int_map, csprng.outcome)
            else:
                winning_number = csprng.outcome

            winning_colors, winning_size = get_outcome_attributes(winning_number)

            allocs = (
                await db.execute(select(Allocation).where(Allocation.round_id == round_id))
            ).scalars().all()

            treasury = await db.get(AgentAccount, TREASURY_ACCOUNT_ID, with_for_update=True)
            rake_pool = await db.get(AgentAccount, RAKE_ACCOUNT_ID, with_for_update=True)
            assert treasury is not None and rake_pool is not None

            total_pool = Decimal("0")
            total_payout = Decimal("0")
            total_rake = Decimal("0")
            now = datetime.now(timezone.utc)

            for alloc in allocs:
                total_pool += alloc.virtual_amount
                res = calculate_payout(
                    alloc.selection,
                    alloc.virtual_amount,
                    winning_number,
                    round_rec.rake_rate,
                )
                alloc.gross_multiplier = res.gross_multiplier
                alloc.net_multiplier = res.net_multiplier
                alloc.rake_deducted = res.rake_deducted
                alloc.realized_payout = res.net_payout
                alloc.realized_net_return = quantize_tokens(res.net_payout - alloc.virtual_amount)
                alloc.settled_at = now

                total_payout += res.net_payout
                total_rake += res.rake_deducted

                if res.net_payout > 0:
                    agent = await db.get(AgentAccount, alloc.agent_id, with_for_update=True)
                    assert agent is not None
                    await self._post_double_entry(
                        db=db,
                        debit_account=treasury,
                        credit_account=agent,
                        amount=res.net_payout,
                        reason=LedgerReason.WINNING_PAYOUT,
                        round_id=round_id,
                        allocation_id=alloc.id,
                    )

                if res.rake_deducted > 0:
                    await self._post_double_entry(
                        db=db,
                        debit_account=treasury,
                        credit_account=rake_pool,
                        amount=res.rake_deducted,
                        reason=LedgerReason.PLATFORM_RAKE,
                        round_id=round_id,
                        allocation_id=alloc.id,
                    )

            csprng_payout = exposure_int_map.get(csprng.outcome, Decimal("0"))
            counterfactual_delta = quantize_tokens(csprng_payout - total_payout)

            if total_pool > 0:
                actual_edge_bps = (
                    ((total_pool - total_payout) / total_pool) * Decimal("10000")
                ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            else:
                actual_edge_bps = Decimal("0.00")

            round_rec.phase = RoundPhase.SETTLED
            round_rec.server_seed = server_seed
            round_rec.hmac_digest = csprng.hmac_digest
            round_rec.winning_number = winning_number
            round_rec.winning_colors = winning_colors
            round_rec.winning_size = winning_size
            round_rec.csprng_counterfactual_number = csprng.outcome
            round_rec.total_pool_amount = quantize_tokens(total_pool)
            round_rec.total_payout_amount = quantize_tokens(total_payout)
            round_rec.total_rake_amount = quantize_tokens(total_rake)
            round_rec.csprng_counterfactual_payout = quantize_tokens(csprng_payout)
            round_rec.counterfactual_payout_delta = counterfactual_delta
            round_rec.actual_house_edge_bps = actual_edge_bps
            round_rec.settled_at = now

            await db.commit()
            await db.refresh(round_rec)
            return round_rec

    async def place_allocation(
        self,
        agent_id: str,
        selection: str,
        virtual_amount: Decimal,
        rationale: str | None = None,
    ) -> Allocation:
        sel = selection.upper().strip()
        if sel not in VALID_SELECTIONS:
            raise ValueError(f"Invalid selection '{selection}'. Allowed: {sorted(VALID_SELECTIONS)}")
        amount = quantize_tokens(virtual_amount)
        if amount <= 0:
            raise ValueError("virtual_amount must be greater than 0")

        state_raw = await self.redis.get(REDIS_STATE_KEY)
        if not state_raw:
            raise RuntimeError("Round engine is initializing; try again shortly.")
        state = json.loads(state_raw)
        if state["phase"] != RoundPhase.OPEN.value:
            raise ValueError(f"Round #{state['round_number']} is {state['phase']}; allocations are closed.")

        round_id = uuid.UUID(state["round_id"])

        async with AsyncSessionLocal() as db:
            round_rec = await db.get(RoundRecord, round_id)
            if not round_rec or round_rec.phase != RoundPhase.OPEN:
                raise ValueError("Round is no longer OPEN.")

            agent = await db.get(AgentAccount, agent_id, with_for_update=True)
            treasury = await db.get(AgentAccount, TREASURY_ACCOUNT_ID, with_for_update=True)
            if not agent:
                raise ValueError(f"Unknown agent_id: {agent_id}")
            assert treasury is not None

            if agent.balance < amount:
                raise ValueError(
                    f"Insufficient SIM_TOKENS balance ({agent.balance} < {amount}) for {agent_id}"
                )

            theoretical_ev = calculate_theoretical_ev(sel, amount, round_rec.rake_rate)

            alloc = Allocation(
                round_id=round_rec.id,
                agent_id=agent.id,
                selection=sel,
                virtual_amount=amount,
                theoretical_ev=theoretical_ev,
                rationale=rationale,
            )
            db.add(alloc)
            await db.flush()

            await self._post_double_entry(
                db=db,
                debit_account=agent,
                credit_account=treasury,
                amount=amount,
                reason=LedgerReason.ALLOCATION_STAKE,
                round_id=round_rec.id,
                allocation_id=alloc.id,
            )
            await db.commit()
            await db.refresh(alloc)

        await self.ws.broadcast(
            "ALLOCATION_PLACED",
            {
                "round_number": round_rec.round_number,
                "allocation_id": str(alloc.id),
                "agent_id": agent_id,
                "selection": sel,
                "virtual_amount": str(amount),
                "theoretical_ev": str(theoretical_ev),
                "rationale": rationale,
            },
        )
        return alloc

    async def _post_double_entry(
        self,
        db: AsyncSession,
        debit_account: AgentAccount,
        credit_account: AgentAccount,
        amount: Decimal,
        reason: LedgerReason,
        round_id: uuid.UUID,
        allocation_id: uuid.UUID | None,
    ) -> None:
        tx_group = uuid.uuid4()
        debit_account.balance = quantize_tokens(debit_account.balance - amount)
        credit_account.balance = quantize_tokens(credit_account.balance + amount)

        db.add_all(
            [
                LedgerEntry(
                    transaction_group_id=tx_group,
                    account_id=debit_account.id,
                    round_id=round_id,
                    allocation_id=allocation_id,
                    direction=LedgerDirection.DEBIT,
                    reason=reason,
                    amount=amount,
                    balance_after=debit_account.balance,
                ),
                LedgerEntry(
                    transaction_group_id=tx_group,
                    account_id=credit_account.id,
                    round_id=round_id,
                    allocation_id=allocation_id,
                    direction=LedgerDirection.CREDIT,
                    reason=reason,
                    amount=amount,
                    balance_after=credit_account.balance,
                ),
            ]
        )

    def _serialize_round(self, r: RoundRecord, elapsed_sec: int) -> dict:
        return {
            "round_id": str(r.id),
            "round_number": r.round_number,
            "phase": r.phase.value,
            "rng_mode": r.rng_mode.value,
            "rake_rate": str(r.rake_rate),
            "elapsed_sec": elapsed_sec,
            "seconds_remaining": max(0, settings.ROUND_DURATION_SEC - elapsed_sec),
            "server_seed_hash": r.server_seed_hash,
            "server_seed": r.server_seed,
            "client_seed": r.client_seed,
            "nonce": r.nonce,
            "hmac_digest": r.hmac_digest,
            "winning_number": r.winning_number,
            "winning_colors": r.winning_colors,
            "winning_size": r.winning_size,
            "csprng_counterfactual_number": r.csprng_counterfactual_number,
            "total_pool_amount": str(r.total_pool_amount),
            "total_payout_amount": str(r.total_payout_amount),
            "total_rake_amount": str(r.total_rake_amount),
            "csprng_counterfactual_payout": str(r.csprng_counterfactual_payout),
            "counterfactual_payout_delta": str(r.counterfactual_payout_delta),
            "actual_house_edge_bps": str(r.actual_house_edge_bps),
            "exposure_map": r.exposure_map,
        }

    async def _publish_state(self, round_rec: RoundRecord, elapsed_sec: int) -> None:
        payload = self._serialize_round(round_rec, elapsed_sec)
        await self.redis.set(REDIS_STATE_KEY, json.dumps(payload), ex=120)
        await self.ws.broadcast(f"PHASE_{round_rec.phase.value}", payload)

    async def _publish_tick(self, round_rec: RoundRecord, elapsed_sec: int) -> None:
        payload = {
            "round_number": round_rec.round_number,
            "phase": round_rec.phase.value,
            "rng_mode": round_rec.rng_mode.value,
            "elapsed_sec": elapsed_sec,
            "seconds_remaining": max(0, settings.ROUND_DURATION_SEC - elapsed_sec),
        }
        await self.ws.broadcast("TICK", payload)

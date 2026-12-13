import json
from contextlib import asynccontextmanager
from decimal import Decimal

import redis.asyncio as aioredis
from fastapi import Depends, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.math_engine import verify_csprng_round
from app.db.models import AgentAccount, Allocation, RngMode, RoundPhase, RoundRecord, TelemetryLog
from app.db.session import Base, engine, get_db
from app.engine.round_engine import (
    HUMAN_SANDBOX_ACCOUNT_ID,
    REDIS_STATE_KEY,
    RoundEngine,
)
from app.engine.ws_manager import ConnectionManager
from app.services.laya_telemetry import LayaTelemetryService
from app.services.mirofish_swarm import AgentOrchestrator

redis_client = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
ws_manager = ConnectionManager()
round_engine = RoundEngine(redis_client=redis_client, ws_manager=ws_manager)
agent_orchestrator = AgentOrchestrator(round_engine=round_engine, ws_manager=ws_manager, cohort_size=60)
laya_telemetry = LayaTelemetryService(orchestrator=agent_orchestrator, ws_manager=ws_manager)

round_engine.register_hooks(
    on_open=agent_orchestrator.on_round_open,
    on_locked=laya_telemetry.on_round_locked,
    on_settled=agent_orchestrator.on_round_settled,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await round_engine.start()
    yield
    await round_engine.stop()
    await redis_client.aclose()


app = FastAPI(
    title="Behavioral Economics & Game-Theory Simulation Sandbox",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AllocationRequest(BaseModel):
    agent_id: str = Field(default=HUMAN_SANDBOX_ACCOUNT_ID)
    selection: str = Field(..., examples=["RED", "GREEN", "VIOLET", "BIG", "SMALL", "7"])
    virtual_amount: Decimal = Field(..., gt=0, le=Decimal("100000"))
    rationale: str | None = Field(default=None, max_length=500)


class ConfigUpdateRequest(BaseModel):
    rng_mode: RngMode | None = None
    rake_rate: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("0.20"))


@app.get("/api/v1/health")
async def health_check():
    return {"status": "ok"}


@app.get("/api/v1/state")
async def get_current_state():
    raw = await redis_client.get(REDIS_STATE_KEY)
    if not raw:
        raise HTTPException(status_code=503, detail="Round engine warming up")
    return json.loads(raw)


@app.post("/api/v1/allocations")
async def create_allocation(req: AllocationRequest):
    try:
        alloc = await round_engine.place_allocation(
            agent_id=req.agent_id,
            selection=req.selection,
            virtual_amount=req.virtual_amount,
            rationale=req.rationale,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "allocation_id": str(alloc.id),
        "round_id": str(alloc.round_id),
        "agent_id": alloc.agent_id,
        "selection": alloc.selection,
        "virtual_amount": str(alloc.virtual_amount),
        "theoretical_ev": str(alloc.theoretical_ev),
    }


@app.post("/api/v1/config/mode")
async def update_simulation_mode(req: ConfigUpdateRequest):
    try:
        return await round_engine.set_runtime_config(
            rng_mode=req.rng_mode,
            rake_rate=req.rake_rate,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/swarm/initialize")
async def initialize_swarm(cohort_size: int = 60):
    count = await agent_orchestrator.ensure_cohort_initialized(cohort_size=cohort_size)
    return {"status": "initialized", "synthetic_agents": count}


@app.get("/api/v1/accounts/{agent_id}")
async def get_account(agent_id: str, db: AsyncSession = Depends(get_db)):
    acct = await db.get(AgentAccount, agent_id)
    if not acct:
        raise HTTPException(status_code=404, detail="Account not found")
    return {
        "agent_id": acct.id,
        "handle": acct.handle,
        "archetype": acct.archetype,
        "starting_balance": str(acct.starting_balance),
        "balance": str(acct.balance),
    }


@app.get("/api/v1/rounds/history")
async def get_round_history(limit: int = 20, db: AsyncSession = Depends(get_db)):
    stmt = (
        select(RoundRecord)
        .where(RoundRecord.phase == RoundPhase.SETTLED)
        .order_by(desc(RoundRecord.round_number))
        .limit(min(limit, 100))
    )
    rounds = (await db.execute(stmt)).scalars().all()
    return [
        {
            "round_number": r.round_number,
            "rng_mode": r.rng_mode.value,
            "winning_number": r.winning_number,
            "winning_colors": r.winning_colors,
            "winning_size": r.winning_size,
            "csprng_counterfactual_number": r.csprng_counterfactual_number,
            "server_seed_hash": r.server_seed_hash,
            "server_seed": r.server_seed,
            "client_seed": r.client_seed,
            "nonce": r.nonce,
            "hmac_digest": r.hmac_digest,
            "total_pool_amount": str(r.total_pool_amount),
            "total_payout_amount": str(r.total_payout_amount),
            "counterfactual_payout_delta": str(r.counterfactual_payout_delta),
            "actual_house_edge_bps": str(r.actual_house_edge_bps),
            "settled_at": r.settled_at.isoformat() if r.settled_at else None,
        }
        for r in rounds
    ]


@app.get("/api/v1/verify/{round_number}")
async def verify_round(round_number: int, db: AsyncSession = Depends(get_db)):
    rec = await db.scalar(select(RoundRecord).where(RoundRecord.round_number == round_number))
    if not rec or rec.phase != RoundPhase.SETTLED or not rec.server_seed:
        raise HTTPException(status_code=404, detail="Settled round not found")

    verification = verify_csprng_round(
        server_seed=rec.server_seed,
        expected_server_seed_hash=rec.server_seed_hash,
        client_seed=rec.client_seed,
        nonce=rec.nonce,
        claimed_outcome=rec.csprng_counterfactual_number,
    )
    return {
        "round_number": rec.round_number,
        "rng_mode": rec.rng_mode.value,
        "realized_outcome": rec.winning_number,
        "csprng_outcome": rec.csprng_counterfactual_number,
        "liquidity_override_occurred": rec.winning_number != rec.csprng_counterfactual_number,
        "counterfactual_payout_delta": str(rec.counterfactual_payout_delta),
        "cryptographic_verification": verification,
    }


@app.get("/api/v1/telemetry/latest")
async def get_latest_telemetry(db: AsyncSession = Depends(get_db)):
    latest_round = await db.scalar(select(RoundRecord).order_by(desc(RoundRecord.round_number)).limit(1))
    if not latest_round:
        return {"round_number": None, "agents": [], "bias_percentages": {}}

    rows = (
        await db.execute(
            select(TelemetryLog, AgentAccount, Allocation)
            .join(AgentAccount, TelemetryLog.agent_id == AgentAccount.id)
            .outerjoin(Allocation, TelemetryLog.allocation_id == Allocation.id)
            .where(TelemetryLog.round_id == latest_round.id)
        )
    ).all()

    total = len(rows)
    bias_counts: dict[str, int] = {}
    tilt_counts = {"calm_baseline": 0, "elevated_chasing": 0, "severe_loss_of_control": 0}
    agents_out = []

    for log, agent, alloc in rows:
        bias_counts[log.cognitive_bias] = bias_counts.get(log.cognitive_bias, 0) + 1
        tilt_counts[log.tilt_intensity_label] = tilt_counts.get(log.tilt_intensity_label, 0) + 1
        agents_out.append(
            {
                "agent_id": agent.id,
                "handle": agent.handle,
                "archetype": agent.archetype,
                "balance": str(agent.balance),
                "selection": alloc.selection if alloc else None,
                "virtual_amount": str(alloc.virtual_amount) if alloc else None,
                "rationale": alloc.rationale if alloc else None,
                "cognitive_bias": log.cognitive_bias,
                "cognitive_bias_probs": log.cognitive_bias_probs,
                "tilt_intensity": log.tilt_intensity,
                "tilt_label": log.tilt_intensity_label,
                "bankroll_ruin_risk": float(log.bankroll_ruin_risk),
                "answer_confidence": log.answer_confidence,
                "prediction_set": log.prediction_set,
                "route": log.route,
                "latency_ms": float(log.latency_ms),
            }
        )

    return {
        "round_number": latest_round.round_number,
        "evaluated_agents": total,
        "bias_counts": bias_counts,
        "bias_percentages": {k: round((v / total) * 100.0, 2) for k, v in bias_counts.items()} if total else {},
        "tilt_counts": tilt_counts,
        "agents": agents_out,
    }


@app.get("/api/v1/swarm/bankrolls")
async def get_swarm_bankrolls(db: AsyncSession = Depends(get_db)):
    stmt = (
        select(
            AgentAccount.archetype,
            func.count(AgentAccount.id).label("cohort_count"),
            func.avg(AgentAccount.balance).label("avg_balance"),
            func.min(AgentAccount.balance).label("min_balance"),
            func.max(AgentAccount.balance).label("max_balance"),
        )
        .where(AgentAccount.is_human.is_(False), AgentAccount.is_system.is_(False))
        .group_by(AgentAccount.archetype)
    )
    rows = (await db.execute(stmt)).all()
    return [
        {
            "archetype": r.archetype,
            "cohort_count": r.cohort_count,
            "avg_balance": str(Decimal(r.avg_balance).quantize(Decimal("0.01"))),
            "min_balance": str(Decimal(r.min_balance).quantize(Decimal("0.01"))),
            "max_balance": str(Decimal(r.max_balance).quantize(Decimal("0.01"))),
        }
        for r in rows
    ]


@app.websocket("/ws/telemetry")
async def websocket_telemetry(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        raw = await redis_client.get(REDIS_STATE_KEY)
        if raw:
            await websocket.send_json({"type": "SNAPSHOT", "data": json.loads(raw)})
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        await ws_manager.disconnect(websocket)

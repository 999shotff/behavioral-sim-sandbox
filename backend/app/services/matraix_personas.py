import hashlib
import math
import random
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.models import AgentAccount

MATRAIX_DIMENSIONS = 1290

SUBSPACE_SLICES: dict[str, tuple[int, int]] = {
    "risk_tolerance": (0, 160),
    "loss_aversion": (160, 320),
    "impulsivity": (320, 480),
    "gamblers_fallacy_bias": (480, 640),
    "herd_conformity": (640, 800),
    "martingale_propensity": (800, 960),
    "numerical_literacy": (960, 1125),
    "emotional_reactivity": (1125, 1290),
}

ARCHETYPE_PRIORS: dict[str, dict[str, tuple[float, float]]] = {
    "LOSS_AVERSE_CONSERVATIVE": {
        "risk_tolerance": (0.20, 0.08),
        "loss_aversion": (0.88, 0.06),
        "impulsivity": (0.18, 0.07),
        "gamblers_fallacy_bias": (0.25, 0.10),
        "herd_conformity": (0.22, 0.08),
        "martingale_propensity": (0.08, 0.05),
        "numerical_literacy": (0.72, 0.10),
        "emotional_reactivity": (0.25, 0.08),
    },
    "MARTINGALE_CHASER": {
        "risk_tolerance": (0.82, 0.09),
        "loss_aversion": (0.35, 0.10),
        "impulsivity": (0.85, 0.08),
        "gamblers_fallacy_bias": (0.76, 0.10),
        "herd_conformity": (0.58, 0.12),
        "martingale_propensity": (0.92, 0.05),
        "numerical_literacy": (0.38, 0.12),
        "emotional_reactivity": (0.84, 0.08),
    },
    "FOMO_HERD_FOLLOWER": {
        "risk_tolerance": (0.64, 0.11),
        "loss_aversion": (0.48, 0.10),
        "impulsivity": (0.74, 0.09),
        "gamblers_fallacy_bias": (0.70, 0.11),
        "herd_conformity": (0.91, 0.05),
        "martingale_propensity": (0.52, 0.14),
        "numerical_literacy": (0.40, 0.11),
        "emotional_reactivity": (0.76, 0.09),
    },
    "ANALYTICAL_CONTRARIAN": {
        "risk_tolerance": (0.45, 0.10),
        "loss_aversion": (0.62, 0.09),
        "impulsivity": (0.15, 0.06),
        "gamblers_fallacy_bias": (0.18, 0.08),
        "herd_conformity": (0.12, 0.06),
        "martingale_propensity": (0.05, 0.04),
        "numerical_literacy": (0.92, 0.05),
        "emotional_reactivity": (0.16, 0.06),
    },
}

DEFAULT_COHORT_MIX: list[tuple[str, float]] = [
    ("LOSS_AVERSE_CONSERVATIVE", 0.25),
    ("MARTINGALE_CHASER", 0.30),
    ("FOMO_HERD_FOLLOWER", 0.25),
    ("ANALYTICAL_CONTRARIAN", 0.20),
]


@dataclass(frozen=True)
class MatrAIxPersona:
    agent_id: str
    handle: str
    archetype: str
    trait_scores: dict[str, float]
    vector_sha256: str
    dimensions: int = MATRAIX_DIMENSIONS

    def to_profile_dict(self) -> dict[str, Any]:
        return {
            "schema": "MatrAIx-Persona-8B-1290D",
            "dimensions": self.dimensions,
            "vector_sha256": self.vector_sha256,
            "traits": self.trait_scores,
        }


def _clamp01(val: float) -> float:
    return max(0.01, min(0.99, val))


def generate_matraix_persona(index: int, archetype: str, rng: random.Random) -> MatrAIxPersona:
    priors = ARCHETYPE_PRIORS[archetype]
    vector = [0.0] * MATRAIX_DIMENSIONS
    trait_scores: dict[str, float] = {}

    for trait, (start, end) in SUBSPACE_SLICES.items():
        mean, std = priors[trait]
        subspace_vals = [_clamp01(rng.gauss(mean, std)) for _ in range(end - start)]
        vector[start:end] = subspace_vals
        trait_scores[trait] = round(sum(subspace_vals) / len(subspace_vals), 4)

    quantized_repr = ",".join(f"{v:.4f}" for v in vector).encode("utf-8")
    vec_hash = hashlib.sha256(quantized_repr).hexdigest()

    short_tag = archetype.split("_")[0].lower()
    agent_id = f"AGENT_{index:03d}_{short_tag.upper()}"
    handle = f"{short_tag}_agent_{index:03d}"

    return MatrAIxPersona(
        agent_id=agent_id,
        handle=handle,
        archetype=archetype,
        trait_scores=trait_scores,
        vector_sha256=vec_hash,
    )


async def seed_matraix_cohort(
    db: AsyncSession,
    cohort_size: int = 60,
    seed: int = 20261213,
) -> list[AgentAccount]:
    cohort_size = max(10, min(cohort_size, 100))
    rng = random.Random(seed)

    archetype_plan: list[str] = []
    for archetype, weight in DEFAULT_COHORT_MIX:
        count = int(math.floor(cohort_size * weight))
        archetype_plan.extend([archetype] * count)
    while len(archetype_plan) < cohort_size:
        archetype_plan.append("MARTINGALE_CHASER")

    created_or_loaded: list[AgentAccount] = []
    for idx, archetype in enumerate(archetype_plan, start=1):
        persona = generate_matraix_persona(idx, archetype, rng)
        existing = await db.get(AgentAccount, persona.agent_id)
        if existing:
            created_or_loaded.append(existing)
            continue

        acct = AgentAccount(
            id=persona.agent_id,
            handle=persona.handle,
            archetype=persona.archetype,
            is_human=False,
            is_system=False,
            persona_profile=persona.to_profile_dict(),
            starting_balance=settings.STARTING_SIM_TOKENS,
            balance=settings.STARTING_SIM_TOKENS,
        )
        db.add(acct)
        created_or_loaded.append(acct)

    await db.commit()
    return created_or_loaded


async def load_synthetic_agents(db: AsyncSession) -> list[AgentAccount]:
    stmt = (
        select(AgentAccount)
        .where(AgentAccount.is_human.is_(False), AgentAccount.is_system.is_(False))
        .order_by(AgentAccount.id)
    )
    return list((await db.execute(stmt)).scalars().all())

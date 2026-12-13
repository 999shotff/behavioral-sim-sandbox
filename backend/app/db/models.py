import enum
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class RoundPhase(str, enum.Enum):
    OPEN = "OPEN"
    LOCKED = "LOCKED"
    SETTLED = "SETTLED"


class RngMode(str, enum.Enum):
    CSPRNG = "CSPRNG"
    LIQUIDITY_SIM = "LIQUIDITY_SIM"


class LedgerDirection(str, enum.Enum):
    DEBIT = "DEBIT"
    CREDIT = "CREDIT"


class LedgerReason(str, enum.Enum):
    INITIAL_GRANT = "INITIAL_GRANT"
    ALLOCATION_STAKE = "ALLOCATION_STAKE"
    WINNING_PAYOUT = "WINNING_PAYOUT"
    PLATFORM_RAKE = "PLATFORM_RAKE"


class AgentAccount(Base):
    __tablename__ = "agent_accounts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    handle: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    archetype: Mapped[str] = mapped_column(String(64), nullable=False)
    is_human: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    persona_profile: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)

    starting_balance: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), default=Decimal("10000.000000"), nullable=False
    )
    balance: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), default=Decimal("10000.000000"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    allocations: Mapped[list["Allocation"]] = relationship(back_populates="agent")

    __table_args__ = (
        CheckConstraint("balance >= 0 OR is_system = true", name="ck_non_negative_agent_balance"),
    )


class RoundRecord(Base):
    __tablename__ = "round_records"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    round_number: Mapped[int] = mapped_column(Integer, unique=True, index=True, nullable=False)
    phase: Mapped[RoundPhase] = mapped_column(Enum(RoundPhase), default=RoundPhase.OPEN, nullable=False)
    rng_mode: Mapped[RngMode] = mapped_column(Enum(RngMode), default=RngMode.CSPRNG, nullable=False)
    rake_rate: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("0.0200"), nullable=False)

    server_seed_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    server_seed: Mapped[str | None] = mapped_column(String(64), nullable=True)
    client_seed: Mapped[str] = mapped_column(String(128), nullable=False)
    nonce: Mapped[int] = mapped_column(Integer, nullable=False)
    hmac_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)

    winning_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    winning_colors: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    winning_size: Mapped[str | None] = mapped_column(String(16), nullable=True)

    csprng_counterfactual_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_pool_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"), nullable=False)
    total_payout_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"), nullable=False)
    total_rake_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"), nullable=False)
    csprng_counterfactual_payout: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), default=Decimal("0"), nullable=False
    )
    counterfactual_payout_delta: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), default=Decimal("0"), nullable=False
    )
    actual_house_edge_bps: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), default=Decimal("0"), nullable=False
    )
    exposure_map: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)

    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    allocations: Mapped[list["Allocation"]] = relationship(back_populates="round_record")


class Allocation(Base):
    __tablename__ = "allocations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    round_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("round_records.id"), index=True, nullable=False)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agent_accounts.id"), index=True, nullable=False)

    selection: Mapped[str] = mapped_column(String(16), nullable=False)
    virtual_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    rake_deducted: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"), nullable=False)
    gross_multiplier: Mapped[Decimal] = mapped_column(Numeric(8, 4), default=Decimal("0"), nullable=False)
    net_multiplier: Mapped[Decimal] = mapped_column(Numeric(8, 4), default=Decimal("0"), nullable=False)

    theoretical_ev: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    realized_payout: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"), nullable=False)
    realized_net_return: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("0"), nullable=False)

    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    round_record: Mapped["RoundRecord"] = relationship(back_populates="allocations")
    agent: Mapped["AgentAccount"] = relationship(back_populates="allocations")

    __table_args__ = (
        CheckConstraint("virtual_amount > 0", name="ck_positive_virtual_amount"),
    )


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    transaction_group_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True, nullable=False)
    account_id: Mapped[str] = mapped_column(ForeignKey("agent_accounts.id"), index=True, nullable=False)
    round_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("round_records.id"), index=True, nullable=True)
    allocation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("allocations.id"), nullable=True)

    direction: Mapped[LedgerDirection] = mapped_column(Enum(LedgerDirection), nullable=False)
    reason: Mapped[LedgerReason] = mapped_column(Enum(LedgerReason), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_positive_ledger_amount"),
        Index("ix_ledger_account_created", "account_id", "created_at"),
    )


class TelemetryLog(Base):
    __tablename__ = "telemetry_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    round_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("round_records.id"), index=True, nullable=False)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agent_accounts.id"), index=True, nullable=False)
    allocation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("allocations.id"), nullable=True)

    cognitive_bias: Mapped[str] = mapped_column(String(64), nullable=False)
    cognitive_bias_probs: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)

    tilt_intensity: Mapped[int] = mapped_column(Integer, nullable=False)
    tilt_intensity_label: Mapped[str] = mapped_column(String(64), nullable=False)
    tilt_intensity_probs: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)

    bankroll_ruin_risk: Mapped[Decimal] = mapped_column(Numeric(6, 5), nullable=False)

    answer_confidence: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    prediction_set: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    route: Mapped[str] = mapped_column(String(16), nullable=False)
    latency_ms: Mapped[Decimal] = mapped_column(Numeric(10, 3), default=Decimal("0"), nullable=False)
    raw_response: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

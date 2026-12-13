import hashlib
import hmac
import secrets
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable

QUANT = Decimal("0.000001")
VALID_SELECTIONS = frozenset(
    {"RED", "GREEN", "VIOLET", "BIG", "SMALL", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9"}
)

OUTCOME_TABLE: dict[int, tuple[tuple[str, ...], str]] = {
    0: (("RED", "VIOLET"), "SMALL"),
    1: (("GREEN",), "SMALL"),
    2: (("RED",), "SMALL"),
    3: (("GREEN",), "SMALL"),
    4: (("RED",), "SMALL"),
    5: (("GREEN", "VIOLET"), "BIG"),
    6: (("RED",), "BIG"),
    7: (("GREEN",), "BIG"),
    8: (("RED",), "BIG"),
    9: (("GREEN",), "BIG"),
}

_MAX_UNBIASED_UINT32 = (2**32 // 10) * 10


@dataclass(frozen=True)
class CsprngResult:
    outcome: int
    hmac_digest: str
    sampled_hex_slice: str
    sampled_uint32: int


@dataclass(frozen=True)
class PayoutResult:
    gross_multiplier: Decimal
    net_multiplier: Decimal
    gross_payout: Decimal
    rake_deducted: Decimal
    net_payout: Decimal


def quantize_tokens(value: Decimal) -> Decimal:
    return value.quantize(QUANT, rounding=ROUND_HALF_UP)


def generate_server_seed() -> str:
    return secrets.token_hex(32)


def hash_server_seed(server_seed: str) -> str:
    return hashlib.sha256(server_seed.encode("utf-8")).hexdigest()


def derive_csprng_outcome(server_seed: str, client_seed: str, nonce: int) -> CsprngResult:
    message = f"{client_seed}:{nonce}".encode("utf-8")
    digest = hmac.new(server_seed.encode("utf-8"), message, hashlib.sha256).hexdigest()

    current_digest = digest
    while True:
        for offset in range(0, 64, 8):
            hex_slice = current_digest[offset : offset + 8]
            val = int(hex_slice, 16)
            if val < _MAX_UNBIASED_UINT32:
                return CsprngResult(
                    outcome=val % 10,
                    hmac_digest=digest,
                    sampled_hex_slice=hex_slice,
                    sampled_uint32=val,
                )
        current_digest = hashlib.sha256(current_digest.encode("utf-8")).hexdigest()


def verify_csprng_round(
    server_seed: str,
    expected_server_seed_hash: str,
    client_seed: str,
    nonce: int,
    claimed_outcome: int,
) -> dict:
    computed_hash = hash_server_seed(server_seed)
    derived = derive_csprng_outcome(server_seed, client_seed, nonce)
    return {
        "seed_hash_matches": hmac.compare_digest(computed_hash, expected_server_seed_hash),
        "outcome_matches": derived.outcome == claimed_outcome,
        "computed_server_seed_hash": computed_hash,
        "computed_hmac_digest": derived.hmac_digest,
        "computed_outcome": derived.outcome,
        "sampled_hex_slice": derived.sampled_hex_slice,
        "sampled_uint32": derived.sampled_uint32,
    }


def get_outcome_attributes(number: int) -> tuple[list[str], str]:
    colors, size = OUTCOME_TABLE[number]
    return list(colors), size


def calculate_theoretical_ev(
    selection: str,
    virtual_amount: Decimal,
    rake_rate: Decimal,
) -> Decimal:
    sel = selection.upper()
    if sel in ("RED", "GREEN"):
        expected_gross_factor = Decimal("0.95")
    elif sel == "VIOLET":
        expected_gross_factor = Decimal("0.90")
    elif sel in ("BIG", "SMALL"):
        expected_gross_factor = Decimal("1.00")
    elif sel.isdigit() and 0 <= int(sel) <= 9:
        expected_gross_factor = Decimal("0.90")
    else:
        raise ValueError(f"Unsupported selection: {selection}")

    expected_net_factor = expected_gross_factor * (Decimal("1") - rake_rate)
    return quantize_tokens(virtual_amount * (expected_net_factor - Decimal("1")))


def calculate_payout(
    selection: str,
    virtual_amount: Decimal,
    winning_number: int,
    rake_rate: Decimal,
) -> PayoutResult:
    sel = selection.upper()
    _colors, size = OUTCOME_TABLE[winning_number]
    gross_mult = Decimal("0")

    if sel == "GREEN":
        if winning_number in (1, 3, 7, 9):
            gross_mult = Decimal("2.0")
        elif winning_number == 5:
            gross_mult = Decimal("1.5")
    elif sel == "RED":
        if winning_number in (2, 4, 6, 8):
            gross_mult = Decimal("2.0")
        elif winning_number == 0:
            gross_mult = Decimal("1.5")
    elif sel == "VIOLET":
        if winning_number in (0, 5):
            gross_mult = Decimal("4.5")
    elif sel == "BIG" and size == "BIG":
        gross_mult = Decimal("2.0")
    elif sel == "SMALL" and size == "SMALL":
        gross_mult = Decimal("2.0")
    elif sel.isdigit() and int(sel) == winning_number:
        gross_mult = Decimal("9.0")

    if gross_mult == Decimal("0"):
        return PayoutResult(
            gross_multiplier=Decimal("0"),
            net_multiplier=Decimal("0"),
            gross_payout=Decimal("0"),
            rake_deducted=Decimal("0"),
            net_payout=Decimal("0"),
        )

    net_mult = (gross_mult * (Decimal("1") - rake_rate)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    gross_payout = quantize_tokens(virtual_amount * gross_mult)
    net_payout = quantize_tokens(virtual_amount * net_mult)
    rake_deducted = quantize_tokens(gross_payout - net_payout)

    return PayoutResult(
        gross_multiplier=gross_mult,
        net_multiplier=net_mult,
        gross_payout=gross_payout,
        rake_deducted=rake_deducted,
        net_payout=net_payout,
    )


def compute_exposure_map(
    allocations: Iterable[tuple[str, Decimal]],
    rake_rate: Decimal,
) -> dict[int, Decimal]:
    alloc_list = list(allocations)
    exposure: dict[int, Decimal] = {}
    for candidate in range(10):
        total = Decimal("0")
        for selection, amount in alloc_list:
            total += calculate_payout(selection, amount, candidate, rake_rate).net_payout
        exposure[candidate] = quantize_tokens(total)
    return exposure


def select_liquidity_minimizing_outcome(
    exposure_map: dict[int, Decimal],
    csprng_tiebreaker: int,
) -> int:
    min_payout = min(exposure_map.values())
    tied_candidates = [num for num, val in exposure_map.items() if val == min_payout]
    if csprng_tiebreaker in tied_candidates:
        return csprng_tiebreaker
    return min(tied_candidates, key=lambda n: (n - csprng_tiebreaker) % 10)

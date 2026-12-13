#!/usr/bin/env python3
import argparse
import hashlib
import hmac
import json
import sys
import urllib.request

MAX_UNBIASED_UINT32 = (2**32 // 10) * 10


def derive_outcome(server_seed: str, client_seed: str, nonce: int) -> tuple[int, str, str, int]:
    msg = f"{client_seed}:{nonce}".encode("utf-8")
    digest = hmac.new(server_seed.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    current = digest
    while True:
        for offset in range(0, 64, 8):
            hex_slice = current[offset : offset + 8]
            val = int(hex_slice, 16)
            if val < MAX_UNBIASED_UINT32:
                return val % 10, digest, hex_slice, val
        current = hashlib.sha256(current.encode("utf-8")).hexdigest()


def verify(server_seed: str, expected_hash: str, client_seed: str, nonce: int, claimed: int) -> bool:
    actual_hash = hashlib.sha256(server_seed.encode("utf-8")).hexdigest()
    outcome, digest, hex_slice, uint32_val = derive_outcome(server_seed, client_seed, nonce)

    hash_ok = hmac.compare_digest(actual_hash, expected_hash)
    outcome_ok = outcome == claimed

    print(f"Server Seed SHA-256 : {actual_hash}")
    print(f"Expected Seed Hash  : {expected_hash} -> {'PASS' if hash_ok else 'FAIL'}")
    print(f"HMAC-SHA256 Digest  : {digest}")
    print(f"Sampled 32-bit Slice: 0x{hex_slice} ({uint32_val}) % 10 = {outcome}")
    print(f"Claimed CSPRNG Digit: {claimed} -> {'PASS' if outcome_ok else 'FAIL'}")
    return hash_ok and outcome_ok


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify a Provably Fair CSPRNG round independently.")
    parser.add_argument("--api", default="http://127.0.0.1:8000", help="Backend API base URL")
    parser.add_argument("--round", type=int, help="Settled round number to fetch and verify")
    parser.add_argument("--server-seed", type=str)
    parser.add_argument("--seed-hash", type=str)
    parser.add_argument("--client-seed", type=str)
    parser.add_argument("--nonce", type=int)
    parser.add_argument("--outcome", type=int)
    args = parser.parse_args()

    if args.round is not None:
        url = f"{args.api}/api/v1/rounds/history?limit=100"
        with urllib.request.urlopen(url, timeout=5) as resp:
            rounds = json.loads(resp.read().decode("utf-8"))
        match = next((r for r in rounds if r["round_number"] == args.round), None)
        if not match:
            print(f"Round #{args.round} not found in recent settled history.", file=sys.stderr)
            sys.exit(1)

        print(f"=== Verifying Round #{args.round} (Mode: {match['rng_mode']}) ===")
        if match["winning_number"] != match["csprng_counterfactual_number"]:
            print(
                f"[Mode B Override Detected] Realized={match['winning_number']} vs "
                f"Fair CSPRNG={match['csprng_counterfactual_number']} | "
                f"Counterfactual Delta={match['counterfactual_payout_delta']} SIM_TOKENS"
            )
        ok = verify(
            server_seed=match["server_seed"],
            expected_hash=match["server_seed_hash"],
            client_seed=match["client_seed"],
            nonce=match["nonce"],
            claimed=match["csprng_counterfactual_number"],
        )
        sys.exit(0 if ok else 1)

    required = [args.server_seed, args.seed_hash, args.client_seed, args.nonce, args.outcome]
    if any(v is None for v in required):
        parser.error("Provide either --round N or all manual cryptographic parameters.")

    ok = verify(args.server_seed, args.seed_hash, args.client_seed, args.nonce, args.outcome)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
risk_aware_swap.py
Pre-swap risk gate for autonomous trading agents on Base.
Calls Fia Signals /token-safety/batch before routing to a swap.

DEFAULT: dry-run (probes 402 challenge, does not pay).
To enable payment: set WALLET_PRIVATE_KEY env + pass --allow-spend flag.

Usage:
    python risk_aware_swap.py --chain base --tokens 0x...,0x...
    WALLET_PRIVATE_KEY=0x... python risk_aware_swap.py --chain base \\
        --tokens 0x... --allow-spend
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ── pinned constants ─────────────────────────────────────────────────────────
BASE_URL = "https://x402.fiasignals.com"
BATCH_ENDPOINT = f"{BASE_URL}/token-safety/batch"
BATCH_PRICE_RAW = 100_000          # 0.10 USDC
NETWORK = "eip155:8453"
PAY_TO = "0x8D32c6a3EE3fB8a8b4c5378F7C5a26CC320a853F"
USDC_ADDRESS = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
LOG_PATH = Path(__file__).parent.parent / "run.jsonl"
# ─────────────────────────────────────────────────────────────────────────────


def load_dotenv() -> None:
    env_path = Path(__file__).parent.parent / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"'")
        if key and key not in os.environ:
            os.environ[key] = value


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Pre-swap risk gate via Fia Signals x402")
    p.add_argument("--chain", default=os.environ.get("CHAIN", "base"))
    p.add_argument("--tokens", default=os.environ.get("TOKEN_ADDRESSES", ""))
    p.add_argument("--allow-spend", action="store_true",
                   help="Enable USDC payment (requires WALLET_PRIVATE_KEY env var)")
    return p.parse_args()


def decode_challenge(header: str | None) -> dict[str, Any] | None:
    if not header:
        return None
    try:
        return json.loads(base64.b64decode(header).decode())
    except Exception:
        return None


def write_log(entry: dict[str, Any]) -> None:
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception:
        pass


def make_x402_payment_header(challenge: dict[str, Any], private_key: str) -> str:
    """
    Sign an x402 EIP-3009 transferWithAuthorization for the matching Base USDC accept.
    Returns the base64-encoded X-PAYMENT header value.
    """
    from eth_account import Account
    from eth_account.messages import encode_typed_data

    accepts = challenge.get("accepts", [])
    accept = next(
        (a for a in accepts
         if a.get("network") == NETWORK
         and a.get("payTo", "").lower() == PAY_TO.lower()),
        None,
    )
    if accept is None:
        raise ValueError(f"No matching Base USDC accept in challenge: {accepts}")

    amount = int(accept["amount"])
    if amount > BATCH_PRICE_RAW:
        raise ValueError(f"Challenge amount {amount} exceeds cap {BATCH_PRICE_RAW}")

    acct = Account.from_key(private_key)

    # EIP-712 domain for USDC on Base (version "2")
    domain = {
        "name": "USD Coin",
        "version": "2",
        "chainId": 8453,
        "verifyingContract": USDC_ADDRESS,
    }

    # EIP-3009 TransferWithAuthorization
    valid_after = 0
    valid_before = int(time.time()) + 300  # 5 min window
    nonce_bytes = os.urandom(32)
    nonce_hex = "0x" + nonce_bytes.hex()

    message = {
        "from": acct.address,
        "to": PAY_TO,
        "value": amount,
        "validAfter": valid_after,
        "validBefore": valid_before,
        "nonce": nonce_hex,
    }

    typed_data = {
        "types": {
            "EIP712Domain": [
                {"name": "name", "type": "string"},
                {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"},
                {"name": "verifyingContract", "type": "address"},
            ],
            "TransferWithAuthorization": [
                {"name": "from", "type": "address"},
                {"name": "to", "type": "address"},
                {"name": "value", "type": "uint256"},
                {"name": "validAfter", "type": "uint256"},
                {"name": "validBefore", "type": "uint256"},
                {"name": "nonce", "type": "bytes32"},
            ],
        },
        "primaryType": "TransferWithAuthorization",
        "domain": domain,
        "message": message,
    }

    signed = Account.sign_typed_data(
        private_key,
        full_message=typed_data,
    )

    payload = {
        "x402Version": 1,
        "scheme": "exact",
        "network": NETWORK,
        "payload": {
            "signature": signed.signature.hex(),
            "authorization": {
                "from": acct.address,
                "to": PAY_TO,
                "value": hex(amount),
                "validAfter": hex(valid_after),
                "validBefore": hex(valid_before),
                "nonce": nonce_hex,
            },
        },
    }
    return base64.b64encode(json.dumps(payload).encode()).decode()


def swap_stub(chain: str, tokens: list[str]) -> None:
    # ── MOCK SWAP STUB ───────────────────────────────────────────
    # Does NOT submit any on-chain transaction.
    # Replace with your actual router call (Uniswap, Aerodrome, 0x, etc.)
    print("[MOCK SWAP] Would route the following swap:")
    print(json.dumps({"chain": chain, "tokens": tokens}, indent=2))
    print("[MOCK SWAP] No transaction submitted — replace this stub with your router.")


def run_dry_run(url: str) -> None:
    import httpx

    print("[DRY-RUN] No WALLET_PRIVATE_KEY set or --allow-spend not passed.")
    print("[DRY-RUN] Probing 402 challenge only — no payment will be made.\n")

    resp = httpx.get(url, follow_redirects=True, timeout=15)
    print(f"GET {url}")
    print(f"HTTP {resp.status_code}\n")

    raw_header = resp.headers.get("payment-required") or resp.headers.get("x-payment-required")
    challenge = decode_challenge(raw_header)

    if resp.status_code == 402 and challenge:
        print("402 Challenge received:")
        print(json.dumps(challenge, indent=2))
        accepts = challenge.get("accepts", [])
        match = next(
            (a for a in accepts
             if a.get("network") == NETWORK
             and a.get("payTo", "").lower() == PAY_TO.lower()),
            None,
        )
        if match:
            amount = int(match["amount"])
            print(f"\nBase USDC accept found:")
            print(f"  network : {match['network']}")
            print(f"  payTo   : {match['payTo']}")
            print(f"  amount  : {amount} raw ({amount / 1e6:.2f} USDC)")
            print(f"\nTo run with payment: set WALLET_PRIVATE_KEY in your .env and pass --allow-spend")
        else:
            print("\nNo matching Base USDC accept found in challenge.")
    else:
        print("Response body:", resp.text[:500])


def run_with_payment(url: str, private_key: str, chain: str, tokens: list[str]) -> dict[str, Any]:
    import httpx
    from eth_account import Account

    acct = Account.from_key(private_key)
    print(f"Wallet: {acct.address}")

    probe = httpx.get(url, follow_redirects=True, timeout=15)
    if probe.status_code != 402:
        raise RuntimeError(f"Expected 402, got {probe.status_code}: {probe.text[:200]}")

    raw_header = probe.headers.get("payment-required") or probe.headers.get("x-payment-required")
    challenge = decode_challenge(raw_header)
    if not challenge:
        raise RuntimeError("No decodable payment-required header in 402")

    payment_header = make_x402_payment_header(challenge, private_key)

    paid = httpx.get(
        url,
        headers={"X-PAYMENT": payment_header},
        follow_redirects=True,
        timeout=30,
    )

    if paid.status_code != 200:
        raise RuntimeError(f"Paid response {paid.status_code}: {paid.text[:300]}")

    return {
        "result": paid.json(),
        "http_status": paid.status_code,
        "x_request_id": paid.headers.get("x-request-id"),
        "payment_present": "x-payment" in paid.headers or "x-payment-receipt" in paid.headers,
    }


def main() -> None:
    args = parse_args()

    tokens = [t.strip() for t in args.tokens.split(",") if t.strip()]
    if not tokens:
        print("Usage: risk_aware_swap.py --chain base --tokens 0x...,0x...", file=sys.stderr)
        sys.exit(1)

    url = f"{BATCH_ENDPOINT}?chain={args.chain}&token_addresses={','.join(tokens)}"
    private_key = os.environ.get("WALLET_PRIVATE_KEY")
    spend_enabled = bool(private_key) and args.allow_spend

    log: dict[str, Any] = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "chain": args.chain,
        "tokens": tokens,
        "verdict": "DRY_RUN",
        "http_status": None,
        "payment_present": False,
        "settle_status": None,
        "x_request_id": None,
    }

    try:
        if not spend_enabled:
            run_dry_run(url)
            log["settle_status"] = "dry_run"
            write_log(log)
            return

        print(f"Screening {len(tokens)} token(s) on {args.chain} — 0.10 USDC will be charged...\n")
        paid = run_with_payment(url, private_key, args.chain, tokens)

        result: dict[str, Any] = paid["result"]
        log["http_status"] = paid["http_status"]
        log["x_request_id"] = paid["x_request_id"]
        log["payment_present"] = paid["payment_present"]
        log["settle_status"] = "settled"

        summary = result["summary"]
        results = result["results"]
        log["summary"] = summary

        print(f"\nScreened {result['count']} token(s):")
        print(f"  safe={summary['safe']}  risky={summary['risky']}  blocked={summary['blocked']}  error={summary['error']}\n")

        blocked = [r for r in results if r["verdict"] == "blocked"]
        risky = [r for r in results if r["verdict"] == "risky"]

        if summary["blocked"] > 0 or blocked:
            print("REJECT — one or more tokens blocked:")
            for t in blocked:
                print(f"  {t['token_address']}: score={t['safety_score']} reasons={'; '.join(t['reasons'])}")
            log["verdict"] = "REJECT"
            write_log(log)
            sys.exit(1)

        if summary["risky"] > 0 or risky:
            print("CAUTION — one or more tokens flagged:")
            for t in risky:
                print(f"  {t['token_address']}: score={t['safety_score']} warnings={'; '.join(t['warnings'])}")
            log["verdict"] = "CAUTION"
            write_log(log)
            sys.exit(2)

        print(f"PROCEED → would now call swap router with [{', '.join(tokens)}]")
        swap_stub(args.chain, tokens)
        log["verdict"] = "PROCEED"
        write_log(log)

    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        log["verdict"] = "ERROR"
        log["error"] = str(exc)
        log["settle_status"] = "failed"
        write_log(log)
        sys.exit(1)


if __name__ == "__main__":
    load_dotenv()
    main()

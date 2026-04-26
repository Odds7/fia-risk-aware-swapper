# Wallet Setup

This tool requires **your own funded wallet on Base mainnet** to make paid calls.
No wallet is bundled. You pay per call from your own USDC balance.

## What you need

| Item | Requirement |
|---|---|
| Network | Base mainnet (`eip155:8453`) |
| Asset | USDC (`0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`) |
| Balance | ≥ 0.10 USDC per batch call (+ small ETH for gas if using a direct-transfer path) |
| Private key | A hex-encoded EOA private key (`0x...`) |

The x402 payment mechanism (`ExactEvmScheme` in TypeScript, EIP-3009 in Python) signs a
USDC transfer authorisation. The Fia Signals facilitator broadcasts the on-chain transfer
before delivering the response. No gas is required from the caller — the facilitator covers
broadcast costs.

## Getting a funded wallet

1. **Create a new EOA** using any wallet tool (e.g. `cast wallet new` with Foundry, or MetaMask).
2. **Bridge USDC to Base** via the [Coinbase Bridge](https://bridge.base.org) or a CEX withdrawal to your Base address.
3. **Verify balance**: use `cast balance <address> --erc20 0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913 --rpc-url https://mainnet.base.org`

## Configuring this tool

1. Copy `examples/example.env` to `.env` in the repo root.
2. Set `WALLET_PRIVATE_KEY=0x<your-key>`.
3. Run with `--allow-spend` to enable payment:

```bash
# TypeScript
node --experimental-strip-types ts/risk-aware-swap.ts \
  --chain base \
  --tokens 0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913,0x4200000000000000000000000000000000000006 \
  --allow-spend

# Python
python py/risk_aware_swap.py \
  --chain base \
  --tokens 0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913,0x4200000000000000000000000000000000000006 \
  --allow-spend
```

## Dry-run (no payment)

Omit `WALLET_PRIVATE_KEY` or omit `--allow-spend` to probe the 402 challenge without spending:

```bash
node --experimental-strip-types ts/risk-aware-swap.ts \
  --chain base --tokens 0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913
```

## Security notes

- Never commit your `.env` file. It is listed in `.gitignore`.
- Use a dedicated burner wallet for testing; top it up with small amounts.
- Verify `PAY_TO` matches `0x8D32c6a3EE3fB8a8b4c5378F7C5a26CC320a853F` before enabling spend.

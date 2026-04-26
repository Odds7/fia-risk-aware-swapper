#!/usr/bin/env node
// risk-aware-swap.ts
// Pre-swap risk gate for autonomous trading agents on Base.
// Calls Fia Signals /token-safety/batch before routing to a swap.
//
// DEFAULT: dry-run (probes 402 challenge, does not pay).
// To enable payment: set WALLET_PRIVATE_KEY env + pass --allow-spend flag.

import { appendFileSync, existsSync, mkdirSync, readFileSync } from "fs";
import { resolve } from "path";
import type { BatchResult, RunLog } from "./types.ts";
import { executeSwap } from "./swap-stub.ts";

// ── pinned constants ──────────────────────────────────────────
const BASE_URL = "https://x402.fiasignals.com";
const BATCH_ENDPOINT = `${BASE_URL}/token-safety/batch`;
const BATCH_PRICE_RAW = 100000n; // 0.10 USDC
const NETWORK = "eip155:8453";
const PAY_TO = "0x8D32c6a3EE3fB8a8b4c5378F7C5a26CC320a853F";
const USDC_ADDRESS = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913";
const LOG_PATH = resolve(import.meta.dirname, "../run.jsonl");
// ─────────────────────────────────────────────────────────────

function loadDotEnv(): void {
  const envPath = resolve(import.meta.dirname, "../.env");
  if (!existsSync(envPath)) return;
  for (const line of readFileSync(envPath, "utf8").split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#") || !trimmed.includes("=")) continue;
    const idx = trimmed.indexOf("=");
    const key = trimmed.slice(0, idx).trim();
    const value = trimmed.slice(idx + 1).trim().replace(/^["']|["']$/g, "");
    if (key && process.env[key] === undefined) process.env[key] = value;
  }
}

function parseArgs(): { chain: string; tokens: string[]; allowSpend: boolean } {
  const args = process.argv.slice(2);
  let chain = process.env.CHAIN ?? "base";
  let tokens: string[] = process.env.TOKEN_ADDRESSES?.split(",").filter(Boolean) ?? [];
  let allowSpend = false;

  for (let i = 0; i < args.length; i++) {
    if (args[i] === "--chain" && args[i + 1]) chain = args[++i];
    else if (args[i] === "--tokens" && args[i + 1]) tokens = args[++i].split(",").filter(Boolean);
    else if (args[i] === "--allow-spend") allowSpend = true;
  }
  return { chain, tokens, allowSpend };
}

function decodeChallenge(header: string | null): unknown {
  if (!header) return null;
  try {
    return JSON.parse(Buffer.from(header, "base64").toString("utf8"));
  } catch {
    return null;
  }
}

function writeLog(entry: RunLog): void {
  try {
    mkdirSync(resolve(import.meta.dirname, ".."), { recursive: true });
    appendFileSync(LOG_PATH, JSON.stringify(entry) + "\n");
  } catch {
    // logging must never crash the gate
  }
}

async function runDryRun(url: string): Promise<void> {
  console.log("[DRY-RUN] No WALLET_PRIVATE_KEY set or --allow-spend not passed.");
  console.log("[DRY-RUN] Probing 402 challenge only — no payment will be made.\n");

  const res = await fetch(url);
  console.log(`GET ${url}`);
  console.log(`HTTP ${res.status} ${res.statusText}`);

  const rawHeader = res.headers.get("payment-required") ?? res.headers.get("x-payment-required");
  const challenge = decodeChallenge(rawHeader);

  if (res.status === 402 && challenge) {
    console.log("\n402 Challenge received:");
    console.log(JSON.stringify(challenge, null, 2));
    const accepts = (challenge as { accepts?: { network: string; amount: string; payTo: string }[] }).accepts ?? [];
    const match = accepts.find(a => a.network === NETWORK && a.payTo?.toLowerCase() === PAY_TO.toLowerCase());
    if (match) {
      console.log(`\nBase USDC accept found:`);
      console.log(`  network : ${match.network}`);
      console.log(`  payTo   : ${match.payTo}`);
      console.log(`  amount  : ${match.amount} raw (${Number(match.amount) / 1e6} USDC)`);
      console.log(`\nTo run with payment: set WALLET_PRIVATE_KEY in your .env and pass --allow-spend`);
    } else {
      console.log("\nNo matching Base USDC accept found in challenge.");
    }
  } else {
    const body = await res.text();
    console.log("Response body:", body.slice(0, 500));
  }
}

async function runWithPayment(
  url: string,
  chain: string,
  tokens: string[],
): Promise<{ result: BatchResult; httpStatus: number; xRequestId: string | null; paymentPresent: boolean }> {
  // Lazy-import payment libs only when spend is actually enabled
  const [{ wrapFetchWithPaymentFromConfig }, { ExactEvmScheme }, { privateKeyToAccount }] = await Promise.all([
    import("@x402/fetch"),
    import("@x402/evm"),
    import("viem/accounts"),
  ]);

  const rawKey = process.env.WALLET_PRIVATE_KEY!;
  const pk = (rawKey.startsWith("0x") ? rawKey : `0x${rawKey}`) as `0x${string}`;
  const account = privateKeyToAccount(pk);
  console.log(`Wallet: ${account.address}`);

  const fetchWithPayment = wrapFetchWithPaymentFromConfig(fetch, {
    schemes: [{ network: NETWORK, client: new ExactEvmScheme(account) }],
  });

  const res = await fetchWithPayment(url);
  const xRequestId = res.headers.get("x-request-id");
  const paymentPresent = res.headers.has("x-payment") || res.headers.has("x-payment-receipt");

  if (res.status !== 200) {
    const body = await res.text();
    throw new Error(`Unexpected status ${res.status}: ${body.slice(0, 300)}`);
  }

  const result: BatchResult = await res.json();
  return { result, httpStatus: res.status, xRequestId, paymentPresent };
}

async function main(): Promise<void> {
  const { chain, tokens, allowSpend } = parseArgs();

  if (tokens.length === 0) {
    console.error("Usage: risk-aware-swap --chain base --tokens 0x...,0x...");
    console.error("       (or set TOKEN_ADDRESSES env var)");
    process.exit(1);
  }

  const url = `${BATCH_ENDPOINT}?chain=${chain}&token_addresses=${tokens.join(",")}`;
  const hasWallet = Boolean(process.env.WALLET_PRIVATE_KEY);
  const spendEnabled = hasWallet && allowSpend;

  const log: RunLog = {
    ts: new Date().toISOString(),
    chain,
    tokens,
    verdict: "DRY_RUN",
    http_status: null,
    payment_present: false,
    settle_status: null,
    x_request_id: null,
  };

  try {
    if (!spendEnabled) {
      await runDryRun(url);
      log.verdict = "DRY_RUN";
      log.settle_status = "dry_run";
      writeLog(log);
      return;
    }

    console.log(`Screening ${tokens.length} token(s) on ${chain} — 0.10 USDC will be charged...\n`);
    const { result, httpStatus, xRequestId, paymentPresent } = await runWithPayment(url, chain, tokens);

    log.http_status = httpStatus;
    log.x_request_id = xRequestId;
    log.payment_present = paymentPresent;
    log.summary = result.summary;
    log.settle_status = "settled";

    const { summary, results } = result;
    console.log(`\nScreened ${result.count} token(s):`);
    console.log(`  safe=${summary.safe}  risky=${summary.risky}  blocked=${summary.blocked}  error=${summary.error}\n`);

    const blocked = results.filter(r => r.verdict === "blocked");
    const risky = results.filter(r => r.verdict === "risky");

    if (summary.blocked > 0 || blocked.length > 0) {
      console.log("REJECT — one or more tokens blocked:");
      for (const t of blocked) {
        console.log(`  ${t.token_address}: score=${t.safety_score} reasons=${t.reasons.join("; ")}`);
      }
      log.verdict = "REJECT";
      writeLog(log);
      process.exit(1);
    }

    if (summary.risky > 0 || risky.length > 0) {
      console.log("CAUTION — one or more tokens flagged:");
      for (const t of risky) {
        console.log(`  ${t.token_address}: score=${t.safety_score} warnings=${t.warnings.join("; ")}`);
      }
      log.verdict = "CAUTION";
      writeLog(log);
      process.exit(2);
    }

    console.log(`PROCEED → would now call swap router with [${tokens.join(", ")}]`);
    await executeSwap({ chain, tokens });
    log.verdict = "PROCEED";
    writeLog(log);
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    console.error("Error:", msg);
    log.verdict = "ERROR";
    log.error = msg;
    log.settle_status = "failed";
    writeLog(log);
    process.exit(1);
  }
}

loadDotEnv();
main();

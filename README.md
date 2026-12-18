# Polyester Testnet Spot Trader

Recurring Testnet spot trader, HYPE + BONK + SOL USDT pairs (since 2026-12-18, while ETH/USDT settlement is stuck). Testnet only, no withdrawals.

## Strategy

- Buys every 3 minutes on **HYPE-USDT, BONK-USDT and SOL-USDT only**; other pairs are monitor-only.
- Buy budget **150 USDT per pair**; 450 USDT per cycle.
- Sell rule (Mars, 2026-12-18): take profit at **+2% above recorded cost basis** (`TAKE_PROFIT_MULTIPLIER=1.02`, checked every 30s monitor tick); the USDT-recycle sell (available USDT below one 450 USDT cycle) only fires **at or above cost — never at a loss**. Underwater positions are held (buys average cost down while USDT remains; if USDT runs out underwater, volume pauses until recovery). Cost basis is tracked in-memory from filled buys; holdings at startup are seeded at current value. If USDT is below the threshold but a pair holds nothing sellable, it buys instead, so capital keeps rotating.
- Volume maximum: 1,000,000 USDT of total trade volume (buys + sells) per 24 hours; each run pauses new buys if its pro-rata share of the daily volume maximum is reached (`MAX_DAILY_VOLUME_USDT`, default 1000000).
- Market IOC buys with a 1% maximum slippage guard; skips pairs that are disabled, missing books, overly wide spreads (>100 bps), or below exchange minimums.

## Schedule

- `testnet-bot.yml` runs every 5 hours (minute 7 UTC) and can be started manually; each run trades for about 5.5 hours, and the concurrency group prevents overlapping runs.
- `faucet-claim.yml` claims the daily Testnet reward at 08:00 WIB (01:00 UTC) and can be started manually; the claim script checks status first, so it never double-claims.

## Required GitHub Actions secrets

In Settings → Secrets and variables → Actions, add:

- `POLYESTER_API_KEY_ID` — key ID starting with `ak_`
- `POLYESTER_API_PRIVATE_KEY` — 64-character hex private key
- `POLYESTER_SUBACCOUNT_ID` — optional; set only if the API key is bound to a dedicated Subaccount

The API key must have Spot Trading order-placement permission and Balances permission. Fund its Unified Trading Account with test USDT. Never commit the private key or paste it into chat.

## Docs

- https://testnet.polyester.com/docs/developer-docs/getting-started/quickstart
- https://testnet.polyester.com/docs/developer-docs/getting-started/build-a-trading-bot
- https://testnet.polyester.com/docs/developer-docs/shared-concepts/triggers/attached-tp-sl

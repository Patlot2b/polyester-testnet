# Polyester Testnet Spot Trader

Recurring Testnet spot trader, all 18 pairs active. Testnet only, no withdrawals.

## Strategy

- Buys every 3 minutes on **all 18 pairs** (no daily rotation).
- Buy budgets vary per pair, **minimum 30 USDT** (not 30 everywhere); 2,140 USDT per cycle:
  - BTC/XRP/BCH 500, ETH 100, SOL/BNB/DOGE/LTC/AVAX/ETC 50, HYPE/BONK/ZEC/ARB/POL/TRX/WLD/SHIB 30.
- No sell target: positions are sold only **after the USDT is spent** — when the available USDT balance falls below one full buy cycle (2,140 USDT, `USDT_LOW_SELL_THRESHOLD_USDT`), positions are market-sold to recycle USDT instead of buying that cycle. If USDT is below the threshold but a pair holds nothing sellable, it buys instead, so capital below 2,140 USDT keeps rotating instead of stalling.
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

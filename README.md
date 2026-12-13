# Polyester Testnet Spot Trader

Recurring Testnet spot trader with daily pair rotation. Testnet only, no withdrawals.

## Strategy

- Buys every 30 minutes on the day's active pair group; the group changes every 24 hours at 00:00 UTC (07:00 WIB), aligned with the daily faucet reset.
- Rotation groups (anchor: group 0 active on 2026-12-13, then advancing one group per UTC day):
  - Group 0: BTC, SOL, HYPE, BONK, BNB, ETH (all `-USDT`)
  - Group 1: DOGE, XRP, LTC, ZEC, AVAX, ARB
  - Group 2: BCH, ETC, POL, TRX, WLD, SHIB
- All 18 pool pairs are monitored for the sell target every day: when a token's available position value reaches 300 USDT, the bot market-sells the available balance. Rotated-out pairs are checked every 5 minutes so positions are not stranded.
- Buy budgets per cycle: BTC 15, SOL 10, HYPE 25, BONK 20, BNB 15, ETH 21 USDT; other pool pairs 15 USDT (`ROTATION_QUOTE_PER_TRADE`).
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

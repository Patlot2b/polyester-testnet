# Polyester Testnet Spot Trader

Recurring Testnet spot trader with daily pair rotation. Testnet only, no withdrawals.

## Strategy

- Buys every 3 minutes on the day's **six active pairs**; the group changes every 24 hours at 00:00 UTC (07:00 WIB), aligned with the daily faucet reset.
- Rotation groups (anchor: group 0 active on 2026-12-13, then advancing one group per UTC day):
  - Group 0: BTC, SOL, HYPE, BONK, BNB, ETH (all `-USDT`)
  - Group 1: DOGE, XRP, LTC, ZEC, AVAX, ARB
  - Group 2: BCH, ETC, POL, TRX, WLD, SHIB
- Buy budgets **100-150 USDT per pair** (minimum 100), except each group's **lead pair at 500 USDT** per buy (BTC/XRP/BCH); 1,000-1,050 USDT per cycle:
  - Group 0: BTC 500, ETH 150, SOL 100, BNB 100, HYPE 100, BONK 100 (1,050/cycle)
  - Group 1: XRP 500, DOGE 100, AVAX 100, LTC 100, ARB 100, ZEC 100 (1,000/cycle)
  - Group 2: BCH 500, ETC 100, POL 100, TRX 100, WLD 100, SHIB 100 (1,000/cycle)
  - At 480 cycles per day that is about 480,000-504,000 USDT/day of buys before skips, fees, and downtime (the 1,000,000 USDT/day volume cap pauses buys once a run's pro-rata share is used).
- Volume target/maximum: about 1,000,000 USDT of total trade volume (buys + sells) per 24 hours, with sells recycling a similar amount to buys. Each run pauses new buys if its pro-rata share of the daily volume maximum is reached (`MAX_DAILY_VOLUME_USDT`, default 1000000).
- Sell target: when a token's available position value reaches 300 USDT (**lead pair BTC/XRP/BCH: 1,500 USDT**), the bot market-sells the available balance. All 18 pool pairs are monitored every day, so positions are not stranded after rotation.
- USDT-low backup: if the available USDT balance falls below one full buy cycle (1,050 USDT, `USDT_LOW_SELL_THRESHOLD_USDT`), active positions are sold to recycle USDT instead of buying that cycle.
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

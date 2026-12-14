# Polyester Testnet Spot Trader

Recurring Testnet spot trader trading all 18 pool pairs. Testnet only, no withdrawals.

## Strategy

- Buys every 15 minutes on **all 18 USDT pool pairs** every cycle (no daily rotation): BTC, SOL, HYPE, BONK, BNB, ETH, DOGE, XRP, LTC, ZEC, AVAX, ARB, BCH, ETC, POL, TRX, WLD, SHIB.
- Buy budgets tiered 50-120 USDT per pair per cycle (minimum 50): BTC/ETH/SOL/BNB 120, HYPE/XRP/DOGE/AVAX/LTC/ARB 100, BCH/ETC/POL/TRX/ZEC 85, BONK/WLD/SHIB 50. Total 1,655 USDT per cycle; at 96 cycles per day that is about 158,880 USDT/day of buys before skips, fees, and downtime.
- Volume target/maximum: about 320,000 USDT of total trade volume (buys + sells) per 24 hours, with sells recycling a similar amount to buys. Each run pauses new buys if its pro-rata share of the daily volume maximum is reached (`MAX_DAILY_VOLUME_USDT`, default 320000).
- Sell target: when a token's available position value reaches 150 USDT, the bot market-sells the available balance. Maximum locked position value is 18 x 150 = 2,700 USDT, within the account balance.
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

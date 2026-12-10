# Polyester Testnet Spot Trader

One-shot Testnet spot entry runner for BTC, SOL, HYPE, BONK, BNB and ETH.

## Strategy

- Target budgets: approximately 6 USDT each for BTC, SOL, HYPE and BONK; at least 15 USDT for BNB and at least 21 USDT for ETH. Quantity-step rounding can make BNB/ETH slightly higher.

- One BUY limit order per configured pair per manual workflow run.
- BTC, SOL, HYPE and BONK target approximately 6 USDT each. BNB targets at least 15 USDT. ETH uses a $21 market-buy quote budget, then the bot waits one hour after confirming a fill and submits a market sell for the exact filled quantity.
- Entry limit: current best ask. BNB/ETH budgets may be slightly above their targets due to quantity-step rounding.
- Native attached take-profit: market exit when the last price reaches 2% above the entry limit for non-ETH pairs. ETH instead exits by market sell one hour after its confirmed market buy.
- Skips pairs not enabled, missing books, overly wide spreads, or orders below exchange minimums.
- Testnet only. No withdrawals.

A buy limit may fill at the limit or lower, so the take-profit trigger is at least 2% above the actual fill price. The market exit may execute below the trigger due to slippage; fees also affect realized P&L.

## Important: one-shot workflow

Run **Actions → Polyester Testnet Spot Trader → Run workflow** manually. Do not add a schedule: each run can open a new position in every pair. Existing positions and repeat runs must be checked before running again.

## Required GitHub Actions secrets

In Settings → Secrets and variables → Actions, add:
- `POLYESTER_API_KEY_ID` — key ID starting with `ak_`
- `POLYESTER_API_PRIVATE_KEY` — 64-character hex private key
- `POLYESTER_SUBACCOUNT_ID` — optional; set only if the API key is bound to a dedicated Subaccount

The API key must have Spot Trading order-placement permission for all six pairs and Balances permission. Fund its Unified Trading Account with test USDT. Never commit the private key or paste it into chat.

## Docs

- https://testnet.polyester.com/docs/developer-docs/getting-started/quickstart
- https://testnet.polyester.com/docs/developer-docs/getting-started/build-a-trading-bot
- https://testnet.polyester.com/docs/developer-docs/shared-concepts/triggers/attached-tp-sl

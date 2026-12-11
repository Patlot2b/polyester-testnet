# Polyester Testnet Spot Trader

One-shot Testnet spot entry runner for BTC, SOL, HYPE, BONK, BNB and ETH.

## Strategy

- Target budgets: approximately 6 USDT each for BTC, SOL, HYPE and BONK; at least 15 USDT for BNB; ETH market-buy has a hard maximum quote debit of 21 USDT.

- One entry per configured pair per manual workflow run.
- BTC, SOL, HYPE and BONK target approximately 6 USDT each. BNB targets at least 15 USDT. ETH uses a $21 market-buy quote budget, then the bot waits one hour after confirming a fill and submits a market sell for the exact filled quantity.
- Non-ETH entry limits use the current best ask. BNB quantity-step rounding may put its notional slightly above 15 USDT.
- Native attached take-profit: market exit when the last price reaches 2% above the entry limit for non-ETH pairs. ETH instead exits by market sell one hour after its confirmed market buy.
- Skips pairs not enabled, missing books, overly wide spreads, or orders below exchange minimums.
- Testnet only. No withdrawals.

A buy limit may fill at the limit or lower, so its take-profit trigger is at least 2% above the actual fill price. ETH's market buy and timed market sell each use a 1% maximum slippage guard; an IOC order may partially fill or not fill if liquidity is insufficient. Fees and slippage affect realized P&L.

## Automatic schedule and repeat trades

The GitHub Actions workflow is scheduled with `*/30 * * * *` (every 30 minutes, UTC) and can also be started manually from **Actions → Polyester Testnet Spot Trader → Run workflow**. Every run can submit new entries for all configured pairs; it does not check whether an earlier position is still open. ETH holds a confirmed fill for one hour before its market sell, so multiple scheduled runs can be active at the same time. Review open positions and testnet balances regularly.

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

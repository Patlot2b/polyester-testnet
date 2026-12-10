# Polyester Testnet Agent

A GitHub Actions starter for Polyester Testnet.

## Current behavior

- Runs manually or every 5 minutes.
- Connects only to `POLYESTER_TESTNET_ENVIRONMENT`.
- Reads pair rules and the public order book for `BTC-USDT`.
- Prints best bid, best ask, midpoint and spread.
- **Does not submit orders.** `LIVE_TRADING=false` is intentionally enforced.

## Run

GitHub → Actions → Polyester Testnet Bot → Run workflow.

## Before enabling automated orders

This starter is intentionally read-only until the trading strategy and risk limits are configured and tested. Polyester's official bot guide recommends a dedicated Subaccount, a key bound to that Subaccount with only the required `TRADE_SPOT` permissions, and test assets in that Subaccount.

Never commit API private keys. Add them only as GitHub Actions secrets after the live-order implementation is reviewed. Do not share private keys in chat.

Official docs:
- https://testnet.polyester.com/docs/developer-docs/getting-started/build-a-trading-bot
- https://testnet.polyester.com/docs/sdk/python/get-started/quickstart

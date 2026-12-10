"""Polyester Testnet bot starter. Safe mode: reads market data only."""
import asyncio
import os
from decimal import Decimal

from polyester import AsyncPolyester, POLYESTER_TESTNET_ENVIRONMENT

SYMBOL = os.getenv("BOT_SYMBOL", "BTC-USDT")
LIVE_TRADING = os.getenv("LIVE_TRADING", "false").lower() == "true"

async def main():
    # Public market-data client. No API key is needed for this safe starter.
    async with AsyncPolyester(environment=POLYESTER_TESTNET_ENVIRONMENT) as client:
        await client.wait_for_catalogs()
        config = await client.market_data.get_spot_config()
        pair = next((p for p in config.raw["pairs"] if p["symbol"] == SYMBOL), None)
        if pair is None:
            raise SystemExit(f"Pair {SYMBOL} is not listed on Polyester Testnet")
        print(f"PAIR={SYMBOL} STATUS={pair['status']} TICK={pair['tickSize']} STEP={pair['stepSize']}")
        book = await client.orderbook.get(symbol=SYMBOL, depth=5)
        if not book.available or not book.bids or not book.asks:
            print("No complete order book yet; no action taken.")
            return
        bid = book.bids[0].price.as_decimal()
        ask = book.asks[0].price.as_decimal()
        mid = (bid + ask) / Decimal("2")
        spread_bps = ((ask - bid) / mid) * Decimal("10000") if mid else Decimal("0")
        print(f"BEST_BID={bid} BEST_ASK={ask} MID={mid} SPREAD_BPS={spread_bps:.2f}")
        print("SAFE_MODE: market data only; no orders submitted.")
        if LIVE_TRADING:
            raise SystemExit("Live order execution is not enabled in this starter. Keep LIVE_TRADING=false.")

if __name__ == "__main__":
    asyncio.run(main())

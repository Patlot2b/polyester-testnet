"""Read-only market monitor for Polyester Testnet; never submits orders."""
import asyncio
import os
from decimal import Decimal

from polyester import AsyncPolyester, POLYESTER_TESTNET_ENVIRONMENT

SYMBOLS = [s.strip().upper() for s in os.getenv(
    "BOT_SYMBOLS", "BTC-USDT,SOL-USDT,HYPE-USDT,BONK-USDT,ETH-USDT"
).split(",") if s.strip()]

async def main():
    async with AsyncPolyester(environment=POLYESTER_TESTNET_ENVIRONMENT) as client:
        await client.wait_for_catalogs()
        config = await client.market_data.get_spot_config()
        available_pairs = {p["symbol"]: p for p in config.raw["pairs"]}

        for symbol in SYMBOLS:
            pair = available_pairs.get(symbol)
            if pair is None:
                print(f"PAIR={symbol} NOT_LISTED_ON_TESTNET")
                continue

            print(
                f"PAIR={symbol} STATUS={pair.get('status')} "
                f"TICK={pair.get('tickSize')} STEP={pair.get('stepSize')}"
            )
            book = await client.orderbook.get(symbol=symbol, depth=5)
            if not book.available or not book.bids or not book.asks:
                print(f"PAIR={symbol} ORDER_BOOK_UNAVAILABLE")
                continue

            bid = book.bids[0].price.as_decimal()
            ask = book.asks[0].price.as_decimal()
            mid = (bid + ask) / Decimal("2")
            spread_bps = ((ask - bid) / mid) * Decimal("10000") if mid else Decimal("0")
            print(
                f"PAIR={symbol} BEST_BID={bid} BEST_ASK={ask} "
                f"MID={mid} SPREAD_BPS={spread_bps:.2f}"
            )

        print("SAFE_MODE: market data only; no orders submitted.")

if __name__ == "__main__":
    asyncio.run(main())

"""Sell-only emergency exit for Polyester Testnet spot balances.

This script NEVER submits buy orders. It reads available balances, maps each
configured market's base asset, submits market IOC sells within exchange
limits, confirms each order before retrying, and re-reads balances.
"""
import asyncio
import os
import uuid
from decimal import Decimal, ROUND_FLOOR

from polyester import AsyncPolyester, POLYESTER_TESTNET_ENVIRONMENT
from polyester.models import OrderId

SYMBOLS = [s.strip().upper() for s in os.getenv(
    "BOT_SYMBOLS", "BTC-USDT,SOL-USDT,HYPE-USDT,BONK-USDT,BNB-USDT,ETH-USDT"
).split(",") if s.strip()]
MAX_SLIPPAGE_BPS = int(os.getenv("MAX_SLIPPAGE_BPS", "100"))
MAX_SELL_PASSES = int(os.getenv("MAX_SELL_PASSES", "7"))
POLL_ATTEMPTS = int(os.getenv("POLL_ATTEMPTS", "30"))


def dec(value):
    return Decimal(str(value or "0"))


async def retry_read(label, operation, attempts=6):
    last = None
    for attempt in range(1, attempts + 1):
        try:
            return await operation()
        except Exception as exc:
            last = exc
            print(f"READ_RETRY {label} {attempt}/{attempts}: {type(exc).__name__}: {exc}", flush=True)
            if attempt < attempts:
                await asyncio.sleep(min(2 * attempt, 10))
    raise last


async def sell_market(client, symbol, pair, asset_id):
    step = dec(pair["stepSize"])
    min_qty = dec(pair.get("minQtyBase"))
    min_notional = dec(pair.get("minNotionalQuote"))
    max_qty = dec(pair.get("maxMarketQtyBase"))
    max_notional = dec(pair.get("maxMarketNotionalQuote"))

    for attempt in range(1, MAX_SELL_PASSES + 1):
        snapshot = await retry_read(
            f"balances {symbol}", lambda: client.balances.list()
        )
        row = next(
            (b for b in snapshot.balances if int(b.asset_id) == asset_id), None
        )
        if row is None:
            print(f"NO_BALANCE_ROW {symbol}; nothing available to sell", flush=True)
            return
        # Polyester ledger balance values are integer base units at 18 decimals.
        available = Decimal(int(row.available or "0")) / (Decimal(10) ** 18)
        if available <= 0:
            print(f"ZERO_AVAILABLE {symbol}", flush=True)
            return

        book = await retry_read(
            f"orderbook {symbol}",
            lambda: client.orderbook.get(symbol=symbol, depth=5),
        )
        if not book.available or not book.bids:
            print(f"SELL_SKIPPED {symbol}: no bid book", flush=True)
            return
        bid = book.bids[0].price.as_decimal()
        qty = (available / step).to_integral_value(rounding=ROUND_FLOOR) * step
        if max_qty > 0:
            qty = min(qty, (max_qty / step).to_integral_value(rounding=ROUND_FLOOR) * step)
        if max_notional > 0 and bid > 0:
            cap = (max_notional / bid / step).to_integral_value(rounding=ROUND_FLOOR) * step
            qty = min(qty, cap)

        if qty <= 0 or qty < min_qty or qty * bid < min_notional:
            print(
                f"DUST_OR_MINIMUM_REMAINS {symbol} available={available} "
                f"sellable_qty={qty} min_qty={min_qty} min_notional={min_notional}",
                flush=True,
            )
            return

        client_id = f"sellall-{symbol.lower()}-{uuid.uuid4().hex[:12]}"
        order = await client.orders.create(
            symbol=symbol,
            side="sell",
            order_type="market",
            tif="ioc",
            qty=format(qty, "f"),
            max_slippage_bps=MAX_SLIPPAGE_BPS,
            client_order_id=client_id,
        )
        print(
            f"SELL_ACCEPTED {symbol} order_id={order.order_id} "
            f"client_order_id={client_id} qty={qty} available_before={available}",
            flush=True,
        )

        details = None
        try:
            for _ in range(POLL_ATTEMPTS):
                result = await retry_read(
                    f"sell status {symbol} {order.order_id}",
                    lambda: client.orders.get(key=OrderId(order.order_id)),
                    attempts=3,
                )
                details = result.order
                if details and details.status in ("filled", "canceled", "rejected"):
                    break
                await asyncio.sleep(2)
        except Exception as exc:
            print(
                f"SELL_STATUS_UNKNOWN {symbol} order_id={order.order_id}: {exc}. "
                "STOPPING to prevent duplicate sell; reconcile this order first.",
                flush=True,
            )
            return

        if not details or details.status not in ("filled", "canceled", "rejected"):
            print(
                f"SELL_NOT_CONFIRMED {symbol} order_id={order.order_id}; "
                "STOPPING to prevent duplicate sell.",
                flush=True,
            )
            return
        filled = details.cum_qty.as_decimal()
        print(
            f"SELL_CONFIRMED {symbol} status={details.status} filled_qty={filled}",
            flush=True,
        )
        if filled <= 0:
            return
        await asyncio.sleep(2)

    print(f"SELL_PASS_LIMIT {symbol}: recheck remaining balance manually", flush=True)


async def main():
    key_id = os.environ["POLYESTER_API_KEY_ID"]
    private_key = os.environ["POLYESTER_API_PRIVATE_KEY"]
    subaccount = os.getenv("POLYESTER_SUBACCOUNT_ID")
    args = {
        "environment": POLYESTER_TESTNET_ENVIRONMENT,
        "api_key_id": key_id,
        "api_private_key": private_key,
    }
    if subaccount:
        args["default_sub_account_id"] = subaccount

    async with AsyncPolyester(**args) as client:
        for attempt in range(1, 7):
            try:
                await client.wait_for_catalogs()
                break
            except Exception as exc:
                if attempt == 6:
                    raise
                delay = min(10 * attempt, 60)
                print(f"CATALOG_RETRY {attempt}/6: {exc}; wait={delay}s", flush=True)
                await asyncio.sleep(delay)

        config = await client.market_data.get_spot_config()
        pairs = {p["symbol"]: p for p in config.raw["pairs"]}
        assets = {a["asset"]: int(a["ledgerId"]) for a in config.raw.get("assets", [])}
        for symbol in SYMBOLS:
            pair = pairs.get(symbol)
            if not pair:
                print(f"SKIP {symbol}: pair not listed", flush=True)
                continue
            if pair.get("status") != "PAIR_STATUS_ENABLED":
                print(f"SKIP {symbol}: market status={pair.get('status')}", flush=True)
                continue
            base = pair["baseAsset"]
            if base not in assets:
                print(f"SKIP {symbol}: missing ledger metadata for {base}", flush=True)
                continue
            try:
                await sell_market(client, symbol, pair, assets[base])
            except Exception as exc:
                print(f"SELL_FAILED {symbol}: {type(exc).__name__}: {exc}", flush=True)
        final = await retry_read("final balances", lambda: client.balances.list())
        print("FINAL_NONZERO_BALANCES_BEGIN", flush=True)
        for balance in final.balances:
            if int(balance.available or "0") > 0:
                print(
                    f"ASSET_REMAINS asset_id={balance.asset_id} "
                    f"available_raw={balance.available}",
                    flush=True,
                )
        print("FINAL_NONZERO_BALANCES_END", flush=True)


if __name__ == "__main__":
    asyncio.run(main())

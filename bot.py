"""Recurring Polyester Testnet trader.

Each workflow invocation buys every enabled configured pair, confirms the actual
filled quantity, holds that position for 60 minutes, then submits a market sell.
The GitHub Actions schedule starts a new invocation every 10 minutes.
"""
import asyncio
import os
import uuid
from decimal import Decimal

from polyester import AsyncPolyester, POLYESTER_TESTNET_ENVIRONMENT
from polyester.models import OrderId

SYMBOLS = [s.strip().upper() for s in os.getenv(
    "BOT_SYMBOLS", "BTC-USDT,SOL-USDT,HYPE-USDT,BONK-USDT,BNB-USDT,ETH-USDT"
).split(",") if s.strip()]
QUOTE_PER_TRADE = Decimal(os.getenv("QUOTE_PER_TRADE", "6"))
PAIR_BUDGETS = {
    "BNB-USDT": Decimal(os.getenv("BNB_QUOTE_PER_TRADE", "15")),
    "ETH-USDT": Decimal(os.getenv("ETH_QUOTE_PER_TRADE", "21")),
}
HOLD_SECONDS = int(os.getenv("HOLD_SECONDS", "3600"))
MAX_SPREAD_BPS = Decimal(os.getenv("MAX_SPREAD_BPS", "100"))
MAX_SLIPPAGE_BPS = int(os.getenv("MAX_SLIPPAGE_BPS", "100"))


def dec(value) -> Decimal:
    return Decimal(str(value))


async def trade_one(client, symbol, pairs):
    pair = pairs.get(symbol)
    if pair is None:
        print(f"SKIP {symbol}: pair not listed", flush=True)
        return
    if pair.get("status") != "PAIR_STATUS_ENABLED":
        print(f"SKIP {symbol}: market status is {pair.get('status')}", flush=True)
        return

    budget = PAIR_BUDGETS.get(symbol, QUOTE_PER_TRADE)
    min_notional = dec(pair.get("minNotionalQuote") or "0")
    if budget < min_notional:
        print(
            f"SKIP {symbol}: budget {budget} is below market minimum {min_notional}",
            flush=True,
        )
        return

    book = await client.orderbook.get(symbol=symbol, depth=5)
    if not book.available or not book.bids or not book.asks:
        print(f"SKIP {symbol}: order book unavailable", flush=True)
        return

    bid = book.bids[0].price.as_decimal()
    ask = book.asks[0].price.as_decimal()
    if ask <= bid or ask <= 0:
        print(f"SKIP {symbol}: invalid order book", flush=True)
        return
    spread_bps = ((ask - bid) / ((ask + bid) / 2)) * Decimal("10000")
    if spread_bps > MAX_SPREAD_BPS:
        print(
            f"SKIP {symbol}: spread {spread_bps:.2f} bps exceeds limit {MAX_SPREAD_BPS}",
            flush=True,
        )
        return

    try:
        buy = await client.orders.create(
            symbol=symbol,
            side="buy",
            order_type="market",
            tif="ioc",
            max_quote_debit=format(budget, "f"),
            max_slippage_bps=MAX_SLIPPAGE_BPS,
            client_order_id=f"mbuy-{symbol.lower()}-{uuid.uuid4().hex[:12]}",
        )
        print(
            f"MARKET_BUY_ACCEPTED {symbol} order_id={buy.order_id} "
            f"budget={budget}",
            flush=True,
        )

        order = None
        for _ in range(30):
            details = await client.orders.get(key=OrderId(buy.order_id))
            order = details.order
            if order and order.status in ("filled", "canceled", "rejected"):
                break
            await asyncio.sleep(2)

        if not order or order.status not in ("filled", "canceled", "rejected"):
            print(
                f"BUY_NOT_CONFIRMED {symbol}: refusing timed sell; "
                f"status={getattr(order, 'status', 'unknown')}",
                flush=True,
            )
            return

        filled_qty = order.cum_qty.as_decimal()
        if filled_qty <= 0:
            print(f"BUY_NO_FILL {symbol}: status={order.status}", flush=True)
            return

        print(
            f"BUY_CONFIRMED {symbol} status={order.status} "
            f"filled_qty={filled_qty}; holding {HOLD_SECONDS} seconds",
            flush=True,
        )
        await asyncio.sleep(HOLD_SECONDS)

        # Exit the entire quantity bought by this cycle. Market orders are IOC,
        # so reconcile each sell and retry any remaining step-sized quantity.
        remaining_qty = filled_qty
        for sell_attempt in range(1, 6):
            sell_qty = client.catalogs.floor_quantity_for_symbol(symbol, remaining_qty)
            sell_qty_decimal = sell_qty.as_decimal()
            if sell_qty_decimal <= 0:
                print(
                    f"SELL_DUST_REMAINS {symbol} remaining={remaining_qty}; "
                    "below one tradable quantity step",
                    flush=True,
                )
                break

            sell = await client.orders.create(
                symbol=symbol,
                side="sell",
                order_type="market",
                tif="ioc",
                qty=sell_qty,
                max_slippage_bps=MAX_SLIPPAGE_BPS,
                client_order_id=(
                    f"msell-{symbol.lower()}-{uuid.uuid4().hex[:12]}"
                ),
            )
            print(
                f"MARKET_SELL_ACCEPTED {symbol} attempt={sell_attempt} "
                f"order_id={sell.order_id} qty={sell_qty_decimal}",
                flush=True,
            )

            sell_order = None
            for _ in range(30):
                sell_details = await client.orders.get(key=OrderId(sell.order_id))
                sell_order = sell_details.order
                if sell_order and sell_order.status in ("filled", "canceled", "rejected"):
                    break
                await asyncio.sleep(2)

            if not sell_order or sell_order.status not in ("filled", "canceled", "rejected"):
                print(
                    f"SELL_NOT_CONFIRMED {symbol}: cannot safely retry; "
                    f"order_id={sell.order_id}",
                    flush=True,
                )
                break

            sold_qty = sell_order.cum_qty.as_decimal()
            remaining_qty = max(Decimal("0"), remaining_qty - sold_qty)
            print(
                f"SELL_RECONCILED {symbol} status={sell_order.status} "
                f"sold={sold_qty} remaining={remaining_qty}",
                flush=True,
            )
            if remaining_qty <= 0:
                print(f"POSITION_CLOSED {symbol}: all purchased quantity sold", flush=True)
                break
            if sell_attempt == 5:
                print(
                    f"SELL_REMAINDER_UNSOLD {symbol} remaining={remaining_qty}; "
                    "manual review may be needed",
                    flush=True,
                )
            else:
                await asyncio.sleep(3)
    except Exception as exc:
        print(f"TRADE_FAILED {symbol}: {type(exc).__name__}: {exc}", flush=True)


async def main():
    key_id = os.environ["POLYESTER_API_KEY_ID"]
    private_key = os.environ["POLYESTER_API_PRIVATE_KEY"]
    subaccount = os.getenv("POLYESTER_SUBACCOUNT_ID")
    client_args = {
        "environment": POLYESTER_TESTNET_ENVIRONMENT,
        "api_key_id": key_id,
        "api_private_key": private_key,
    }
    if subaccount:
        client_args["default_sub_account_id"] = subaccount

    async with AsyncPolyester(**client_args) as client:
        for attempt in range(1, 7):
            try:
                await client.wait_for_catalogs()
                break
            except Exception as exc:
                if attempt == 6:
                    raise
                delay = min(10 * attempt, 60)
                print(
                    f"CATALOG_NOT_READY attempt={attempt}/6 "
                    f"error={type(exc).__name__}: {exc}; retrying in {delay}s",
                    flush=True,
                )
                await asyncio.sleep(delay)

        config = await client.market_data.get_spot_config()
        pairs = {p["symbol"]: p for p in config.raw["pairs"]}
        await asyncio.gather(*(trade_one(client, symbol, pairs) for symbol in SYMBOLS))


if __name__ == "__main__":
    asyncio.run(main())

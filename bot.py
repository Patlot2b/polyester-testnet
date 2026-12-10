"""One-shot Polyester Testnet trader.

BTC/SOL/HYPE/BONK/BNB use limit entries with attached take-profit. ETH uses a
$21 market-buy budget and a market sell one hour after a confirmed fill. Run
manually; each run can open new positions.
"""
import asyncio
import os
import uuid
from decimal import Decimal, ROUND_FLOOR, ROUND_CEILING

from polyester import AsyncPolyester, POLYESTER_TESTNET_ENVIRONMENT
from polyester.models import OrderId

SYMBOLS = [s.strip().upper() for s in os.getenv(
    "BOT_SYMBOLS", "BTC-USDT,SOL-USDT,HYPE-USDT,BONK-USDT,BNB-USDT,ETH-USDT"
).split(",") if s.strip()]
QUOTE_PER_TRADE = Decimal(os.getenv("QUOTE_PER_TRADE", "6"))
PAIR_MIN_BUDGETS = {
    "BNB-USDT": Decimal(os.getenv("BNB_QUOTE_PER_TRADE", "15")),
    "ETH-USDT": Decimal(os.getenv("ETH_QUOTE_PER_TRADE", "21")),
}
TAKE_PROFIT_PCT = Decimal(os.getenv("TAKE_PROFIT_PCT", "5"))
MAX_SPREAD_BPS = Decimal(os.getenv("MAX_SPREAD_BPS", "100"))
PREFIX = "p5tp"

def floor_step(value: Decimal, step: Decimal) -> Decimal:
    return (value / step).to_integral_value(rounding=ROUND_FLOOR) * step

def ceil_tick(value: Decimal, tick: Decimal) -> Decimal:
    return (value / tick).to_integral_value(rounding=ROUND_CEILING) * tick

def ceil_step(value: Decimal, step: Decimal) -> Decimal:
    return (value / step).to_integral_value(rounding=ROUND_CEILING) * step

def dec(value) -> Decimal:
    return Decimal(str(value))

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
        # Polyester Testnet can briefly return UNAVAILABLE while services start.
        # Retry catalog hydration with bounded backoff before any order logic runs.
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

        for symbol in SYMBOLS:
            pair = pairs.get(symbol)
            if pair is None:
                print(f"SKIP {symbol}: pair not listed")
                continue
            if pair.get("status") != "PAIR_STATUS_ENABLED":
                print(f"SKIP {symbol}: market status is {pair.get('status')}")
                continue

            tick = dec(pair["tickSize"])
            step = dec(pair["stepSize"])
            min_qty = dec(pair.get("minQtyBase") or "0")
            min_notional = dec(pair.get("minNotionalQuote") or "0")
            book = await client.orderbook.get(symbol=symbol, depth=5)
            if not book.available or not book.bids or not book.asks:
                print(f"SKIP {symbol}: order book unavailable")
                continue

            bid = book.bids[0].price.as_decimal()
            ask = book.asks[0].price.as_decimal()
            if ask <= bid or ask <= 0:
                print(f"SKIP {symbol}: invalid order book")
                continue
            spread_bps = ((ask - bid) / ((ask + bid) / 2)) * Decimal("10000")
            if spread_bps > MAX_SPREAD_BPS:
                print(f"SKIP {symbol}: spread {spread_bps:.2f} bps exceeds limit")
                continue

            # ETH strategy: market-buy using the $21 quote budget, wait until
            # the IOC order is terminal, hold the actual filled quantity for
            # one hour, then market-sell that exact filled quantity.
            if symbol == "ETH-USDT":
                try:
                    buy = await client.orders.create(
                        symbol=symbol,
                        side="buy",
                        order_type="market",
                        tif="ioc",
                        max_quote_debit=format(PAIR_MIN_BUDGETS[symbol], "f"),
                        max_slippage_bps=100,
                        client_order_id=f"eth-mbuy-{uuid.uuid4().hex[:12]}",
                    )
                    print(
                        f"ETH_MARKET_BUY_ACCEPTED order_id={buy.order_id} "
                        f"budget={PAIR_MIN_BUDGETS[symbol]} max_slippage_bps=100",
                        flush=True,
                    )

                    # An admission acknowledgement is not proof of a fill.
                    # Reconcile the order until its IOC lifecycle is terminal.
                    eth_order = None
                    for poll in range(30):
                        details = await client.orders.get(key=OrderId(buy.order_id))
                        eth_order = details.order
                        if eth_order and eth_order.status in ("filled", "canceled", "rejected"):
                            break
                        await asyncio.sleep(2)

                    if not eth_order:
                        print("ETH_BUY_UNCONFIRMED: no order details; refusing timed sell")
                        continue
                    if eth_order.status not in ("filled", "canceled", "rejected"):
                        print(
                            f"ETH_BUY_NOT_TERMINAL status={eth_order.status}; "
                            "refusing timed sell because the buy may still be active"
                        )
                        continue

                    filled_qty = eth_order.cum_qty.as_decimal()
                    if filled_qty <= 0:
                        print(
                            f"ETH_BUY_NO_FILL status={eth_order.status}; "
                            "no sell will be submitted"
                        )
                        continue

                    print(
                        f"ETH_BUY_CONFIRMED status={eth_order.status} "
                        f"filled_qty={filled_qty}; holding for 3600 seconds",
                        flush=True,
                    )
                    await asyncio.sleep(3600)

                    sell = await client.orders.create(
                        symbol=symbol,
                        side="sell",
                        order_type="market",
                        tif="ioc",
                        qty=format(filled_qty, "f"),
                        max_slippage_bps=100,
                        client_order_id=f"eth-msell-{uuid.uuid4().hex[:12]}",
                    )
                    print(
                        f"ETH_MARKET_SELL_ACCEPTED order_id={sell.order_id} "
                        f"qty={filled_qty} max_slippage_bps=100",
                        flush=True,
                    )
                except Exception as exc:
                    print(f"ETH_ONE_HOUR_TRADE_FAILED: {type(exc).__name__}: {exc}")
                continue

            # BNB and ETH use their own minimum budgets. Round their quantity
            # upward so step-size rounding does not put the order below $15/$21.
            # Other pairs retain the existing capped-budget behavior.
            quote_budget = PAIR_MIN_BUDGETS.get(symbol, QUOTE_PER_TRADE)
            if symbol in PAIR_MIN_BUDGETS:
                qty = ceil_step(quote_budget / ask, step)
            else:
                qty = floor_step(quote_budget / ask, step)
            notional = qty * ask
            required_notional = max(
                min_notional,
                quote_budget if symbol in PAIR_MIN_BUDGETS else min_notional,
            )
            if qty < min_qty or notional < required_notional:
                print(
                    f"SKIP {symbol}: order below pair minimum "
                    f"(qty={qty}, notional={notional}, required={required_notional})"
                )
                continue

            # Limit entry at best ask; TP is TAKE_PROFIT_PCT above that limit.
            # Since a buy limit can fill at ask or lower, the trigger is at least
            # TAKE_PROFIT_PCT above the actual entry price if the order fills.
            target = ceil_tick(ask * (Decimal("1") + TAKE_PROFIT_PCT / 100), tick)
            client_order_id = f"{PREFIX}-{symbol.lower()}-{uuid.uuid4().hex[:12]}"

            try:
                created = await client.orders.create(
                    symbol=symbol,
                    side="buy",
                    order_type="limit",
                    tif="gtc",
                    qty=format(qty, "f"),
                    price=format(ask, "f"),
                    post_only=False,
                    client_order_id=client_order_id,
                    attached_risk={
                        "take_profit": {
                            "trigger_price": format(target, "f"),
                            "order_type": "market",
                        }
                    },
                )
                print(
                    f"BUY_SUBMITTED {symbol} qty={qty} limit={ask} "
                    f"take_profit={target} (+{TAKE_PROFIT_PCT}%) "
                    f"order_id={created.order_id}"
                )
            except Exception as exc:
                print(f"ORDER_FAILED {symbol}: {type(exc).__name__}: {exc}")

if __name__ == "__main__":
    asyncio.run(main())

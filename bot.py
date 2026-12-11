"""Recurring Polyester Testnet trader.

Each scheduled invocation buys configured pairs, waits five minutes from
acceptance, then sells the full available trading balance for each base asset.
Order-status reads are best-effort: a read timeout must not strand a position.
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
HOLD_SECONDS = int(os.getenv("HOLD_SECONDS", "300"))
MAX_SPREAD_BPS = Decimal(os.getenv("MAX_SPREAD_BPS", "100"))
MAX_SLIPPAGE_BPS = int(os.getenv("MAX_SLIPPAGE_BPS", "100"))


def dec(value) -> Decimal:
    return Decimal(str(value))


async def retry_read(label, operation, attempts=6):
    """Retry read-only API calls after transient transport timeouts."""
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            return await operation()
        except Exception as exc:
            last_error = exc
            delay = min(2 * attempt, 10)
            print(
                f"API_READ_RETRY {label} attempt={attempt}/{attempts} "
                f"error={type(exc).__name__}: {exc}",
                flush=True,
            )
            if attempt < attempts:
                await asyncio.sleep(delay)
    raise last_error


async def trade_one(client, symbol, pairs, config_assets):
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

    book = await retry_read(
        f"initial order book {symbol}",
        lambda: client.orderbook.get(symbol=symbol, depth=5),
    )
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
        client_order_id = f"mbuy-{symbol.lower()}-{uuid.uuid4().hex[:12]}"
        accepted_at = asyncio.get_running_loop().time()
        buy = await client.orders.create(
            symbol=symbol,
            side="buy",
            order_type="market",
            tif="ioc",
            max_quote_debit=format(budget, "f"),
            max_slippage_bps=MAX_SLIPPAGE_BPS,
            client_order_id=client_order_id,
        )
        print(
            f"MARKET_BUY_ACCEPTED {symbol} order_id={buy.order_id} "
            f"client_order_id={client_order_id} budget={budget}",
            flush=True,
        )

        # Status reads are diagnostic, not a gate to the exit. The old code
        # aborted here after repeated read timeouts, leaving accepted buys
        # without ever reaching the sell stage.
        order = None
        try:
            for _ in range(10):
                details = await retry_read(
                    f"buy order {symbol} {buy.order_id}",
                    lambda: client.orders.get(key=OrderId(buy.order_id)),
                    attempts=2,
                )
                order = details.order
                if order and order.status in ("filled", "canceled", "rejected"):
                    break
                await asyncio.sleep(2)
        except Exception as read_exc:
            print(
                f"BUY_STATUS_READ_FAILED {symbol} order_id={buy.order_id} "
                f"error={type(read_exc).__name__}: {read_exc}; "
                "will check actual available balance before selling",
                flush=True,
            )

        elapsed = asyncio.get_running_loop().time() - accepted_at
        remaining_hold = max(0, HOLD_SECONDS - int(elapsed))
        if remaining_hold:
            print(
                f"HOLD_TIMER {symbol} remaining_seconds={remaining_hold}",
                flush=True,
            )
            await asyncio.sleep(remaining_hold)

        if order and order.status in ("canceled", "rejected"):
            print(
                f"BUY_TERMINAL {symbol} status={order.status}; "
                "checking actual balance and applying sell-all policy",
                flush=True,
            )
        elif order and order.status == "filled":
            print(
                f"BUY_CONFIRMED {symbol} filled_qty={order.cum_qty.as_decimal()}",
                flush=True,
            )
        else:
            print(
                f"BUY_STATUS_UNKNOWN {symbol}; sell stage will use only "
                "the exchange-reported available balance",
                flush=True,
            )

        # After the hold, sell the FULL available trading balance of this
        # pair's base asset, including leftover inventory from earlier trades.
        base_asset = pair["baseAsset"]
        asset_rows = config_assets
        asset_meta = next((a for a in asset_rows if a.get("asset") == base_asset), None)
        if not asset_meta:
            print(f"SELL_SKIPPED {symbol}: base asset metadata missing for {base_asset}", flush=True)
            return
        base_asset_id = int(asset_meta["ledgerId"])

        for sell_attempt in range(1, 8):
            snapshot = await retry_read(
                f"available balances {symbol}",
                lambda: client.balances.list(),
            )
            balance = next(
                (b for b in snapshot.balances if int(b.asset_id) == base_asset_id),
                None,
            )
            if balance is None:
                print(f"POSITION_CLOSED {symbol}: no trading balance row", flush=True)
                break

            # Ledger balances use a fixed 18-decimal scale. Order quantities
            # must instead follow the pair's base stepSize.
            available_raw = int(balance.available or "0")
            available_qty = Decimal(available_raw) / (Decimal(10) ** 18)
            step = dec(pair["stepSize"])
            min_qty = dec(pair.get("minQtyBase") or "0")
            min_notional = dec(pair.get("minNotionalQuote") or "0")
            book_now = await retry_read(
                f"sell order book {symbol}",
                lambda: client.orderbook.get(symbol=symbol, depth=5),
            )
            if not book_now.available or not book_now.bids:
                print(f"SELL_RETRY_LATER {symbol}: bid unavailable", flush=True)
                break
            bid_now = book_now.bids[0].price.as_decimal()
            tradable_qty = (available_qty / step).to_integral_value(
                rounding="ROUND_FLOOR"
            ) * step
            max_market_qty = dec(pair.get("maxMarketQtyBase") or "0")
            max_market_notional = dec(pair.get("maxMarketNotionalQuote") or "0")
            if max_market_qty > 0:
                tradable_qty = min(
                    tradable_qty,
                    (max_market_qty / step).to_integral_value(rounding="ROUND_FLOOR") * step,
                )
            if max_market_notional > 0 and bid_now > 0:
                notional_cap_qty = (
                    (max_market_notional / bid_now / step).to_integral_value(
                        rounding="ROUND_FLOOR"
                    ) * step
                )
                tradable_qty = min(tradable_qty, notional_cap_qty)
            if tradable_qty <= 0 or tradable_qty < min_qty:
                print(
                    f"SELL_DUST_REMAINS {symbol} available={available_qty}; "
                    "below minimum tradable quantity",
                    flush=True,
                )
                break
            if tradable_qty * bid_now < min_notional:
                print(
                    f"SELL_DUST_REMAINS {symbol} available={available_qty}; "
                    f"value below minimum notional {min_notional}",
                    flush=True,
                )
                break

            sell = await client.orders.create(
                symbol=symbol,
                side="sell",
                order_type="market",
                tif="ioc",
                qty=format(tradable_qty, "f"),
                max_slippage_bps=MAX_SLIPPAGE_BPS,
                client_order_id=f"msell-{symbol.lower()}-{uuid.uuid4().hex[:12]}",
            )
            print(
                f"MARKET_SELL_ALL_ACCEPTED {symbol} attempt={sell_attempt} "
                f"order_id={sell.order_id} qty={tradable_qty} "
                f"available_before={available_qty}",
                flush=True,
            )

            sell_order = None
            sell_read_failed = False
            try:
                for _ in range(60):
                    sell_details = await retry_read(
                        f"sell order {symbol} {sell.order_id}",
                        lambda: client.orders.get(key=OrderId(sell.order_id)),
                    )
                    sell_order = sell_details.order
                    if sell_order and sell_order.status in ("filled", "canceled", "rejected"):
                        break
                    await asyncio.sleep(2)
            except Exception as read_exc:
                sell_read_failed = True
                print(
                    f"SELL_STATUS_UNKNOWN {symbol} order_id={sell.order_id} "
                    f"error={type(read_exc).__name__}: {read_exc}; "
                    "no duplicate sell will be submitted",
                    flush=True,
                )

            if sell_read_failed or not sell_order or sell_order.status not in ("filled", "canceled", "rejected"):
                print(
                    f"SELL_NOT_CONFIRMED {symbol}: no duplicate sell; "
                    f"reconcile order_id={sell.order_id} before retrying",
                    flush=True,
                )
                break

            sold_qty = sell_order.cum_qty.as_decimal()
            print(
                f"SELL_RECONCILED {symbol} status={sell_order.status} "
                f"sold={sold_qty}",
                flush=True,
            )
            if sold_qty <= 0:
                print(f"SELL_NO_FILL {symbol}: status={sell_order.status}", flush=True)
                break

            # Re-read available balance on the next pass; this also captures
            # partial fills and any inventory that was already in the account.
            await asyncio.sleep(2)
        else:
            print(
                f"SELL_REMAINDER_CHECK_LIMIT {symbol}: balance may remain; "
                "inspect the latest balance snapshot",
                flush=True,
            )
    except Exception as exc:
        print(f"TRADE_FAILED {symbol}: {type(exc).__name__}: {exc}", flush=True)
        raise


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
        await asyncio.gather(*(trade_one(client, symbol, pairs, config.raw.get("assets", [])) for symbol in SYMBOLS))


if __name__ == "__main__":
    asyncio.run(main())

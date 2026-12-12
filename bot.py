"""Recurring Polyester testnet trader: buy every 30 minutes; liquidate a token when its position reaches $300 USDT."""
import asyncio
import os
import uuid
from decimal import Decimal, ROUND_FLOOR

from polyester import AsyncPolyester, POLYESTER_TESTNET_ENVIRONMENT
from polyester.models import OrderId

SYMBOLS = [s.strip().upper() for s in os.getenv("BOT_SYMBOLS", "BTC-USDT,SOL-USDT,HYPE-USDT,BONK-USDT,BNB-USDT,ETH-USDT").split(",") if s.strip()]
QUOTE_PER_TRADE = Decimal(os.getenv("QUOTE_PER_TRADE", "6"))
PAIR_BUDGETS = {
    "BTC-USDT": Decimal(os.getenv("BTC_QUOTE_PER_TRADE", "15")),
    "SOL-USDT": Decimal(os.getenv("SOL_QUOTE_PER_TRADE", "10")),
    "HYPE-USDT": Decimal(os.getenv("HYPE_QUOTE_PER_TRADE", "25")),
    "BONK-USDT": Decimal(os.getenv("BONK_QUOTE_PER_TRADE", "20")),
    "BNB-USDT": Decimal(os.getenv("BNB_QUOTE_PER_TRADE", "15")),
    "ETH-USDT": Decimal(os.getenv("ETH_QUOTE_PER_TRADE", "21")),
}
BUY_INTERVAL_SECONDS = int(os.getenv("BUY_INTERVAL_SECONDS", "1800"))
RUN_WINDOW_SECONDS = int(os.getenv("RUN_WINDOW_SECONDS", "19800"))
SELL_TARGET_USDT = Decimal(os.getenv("SELL_TARGET_USDT", "300"))
MONITOR_INTERVAL_SECONDS = int(os.getenv("MONITOR_INTERVAL_SECONDS", "30"))
MAX_SPREAD_BPS = Decimal(os.getenv("MAX_SPREAD_BPS", "100"))
MAX_SLIPPAGE_BPS = int(os.getenv("MAX_SLIPPAGE_BPS", "100"))


def dec(value):
    return Decimal(str(value))


async def retry_read(label, operation, attempts=6):
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            return await operation()
        except Exception as exc:
            last_error = exc
            delay = min(2 * attempt, 10)
            print(f"API_READ_RETRY {label} attempt={attempt}/{attempts} error={type(exc).__name__}: {exc}", flush=True)
            if attempt < attempts:
                await asyncio.sleep(delay)
    raise last_error


async def get_available_qty(client, base_asset_id):
    snapshot = await retry_read("balances", lambda: client.balances.list())
    balance = next((b for b in snapshot.balances if int(b.asset_id) == base_asset_id), None)
    if balance is None:
        return Decimal("0")
    return Decimal(int(balance.available or "0")) / (Decimal(10) ** 18)


async def buy_one(client, symbol, pair):
    budget = PAIR_BUDGETS.get(symbol, QUOTE_PER_TRADE)
    min_notional = dec(pair.get("minNotionalQuote") or "0")
    if budget < min_notional:
        print(f"SKIP_BUY {symbol}: budget={budget} below_min_notional={min_notional}", flush=True)
        return
    book = await retry_read(f"buy book {symbol}", lambda: client.orderbook.get(symbol=symbol, depth=5))
    if not book.available or not book.bids or not book.asks:
        print(f"SKIP_BUY {symbol}: order book unavailable", flush=True)
        return
    bid, ask = book.bids[0].price.as_decimal(), book.asks[0].price.as_decimal()
    if bid <= 0 or ask <= bid:
        print(f"SKIP_BUY {symbol}: invalid order book", flush=True)
        return
    spread = ((ask - bid) / ((ask + bid) / 2)) * Decimal("10000")
    if spread > MAX_SPREAD_BPS:
        print(f"SKIP_BUY {symbol}: spread_bps={spread:.2f}", flush=True)
        return
    client_order_id = f"mbuy-{symbol.lower()}-{uuid.uuid4().hex[:12]}"
    result = await client.orders.create(
        symbol=symbol, side="buy", order_type="market", tif="ioc",
        max_quote_debit=format(budget, "f"), max_slippage_bps=MAX_SLIPPAGE_BPS,
        client_order_id=client_order_id,
    )
    print(f"MARKET_BUY_ACCEPTED {symbol} order_id={result.order_id} budget_usdt={budget}", flush=True)
    try:
        for _ in range(30):
            details = await retry_read(f"buy status {symbol}", lambda: client.orders.get(key=OrderId(result.order_id)), attempts=2)
            order = details.order
            if order and order.status in ("filled", "canceled", "rejected"):
                print(f"BUY_RECONCILED {symbol} status={order.status} filled_qty={order.cum_qty.as_decimal()}", flush=True)
                return
            await asyncio.sleep(2)
    except Exception as exc:
        print(f"BUY_STATUS_UNKNOWN {symbol} order_id={result.order_id}: {exc}; no duplicate buy submitted", flush=True)


async def sell_all(client, symbol, pair, base_asset_id):
    step = dec(pair["stepSize"])
    min_qty = dec(pair.get("minQtyBase") or "0")
    min_notional = dec(pair.get("minNotionalQuote") or "0")
    for attempt in range(1, 21):
        available_qty = await get_available_qty(client, base_asset_id)
        book = await retry_read(f"sell book {symbol}", lambda: client.orderbook.get(symbol=symbol, depth=5))
        if not book.available or not book.bids:
            print(f"SELL_RETRY_LATER {symbol}: bid unavailable", flush=True)
            return
        bid = book.bids[0].price.as_decimal()
        tradable = (available_qty / step).to_integral_value(rounding=ROUND_FLOOR) * step
        max_qty = dec(pair.get("maxMarketQtyBase") or "0")
        max_notional = dec(pair.get("maxMarketNotionalQuote") or "0")
        if max_qty > 0:
            tradable = min(tradable, (max_qty / step).to_integral_value(rounding=ROUND_FLOOR) * step)
        if max_notional > 0 and bid > 0:
            cap = ((max_notional / bid / step).to_integral_value(rounding=ROUND_FLOOR) * step)
            tradable = min(tradable, cap)
        if tradable <= 0 or tradable < min_qty or tradable * bid < min_notional:
            print(f"SELL_REMAINDER {symbol} available={available_qty}; below market minimum or no tradable balance", flush=True)
            return
        result = await client.orders.create(
            symbol=symbol, side="sell", order_type="market", tif="ioc",
            qty=format(tradable, "f"), max_slippage_bps=MAX_SLIPPAGE_BPS,
            client_order_id=f"msell-{symbol.lower()}-{uuid.uuid4().hex[:12]}",
        )
        print(f"MARKET_SELL_ALL_ACCEPTED {symbol} attempt={attempt} order_id={result.order_id} qty={tradable}", flush=True)
        try:
            terminal = None
            for _ in range(60):
                details = await retry_read(f"sell status {symbol}", lambda: client.orders.get(key=OrderId(result.order_id)))
                terminal = details.order
                if terminal and terminal.status in ("filled", "canceled", "rejected"):
                    break
                await asyncio.sleep(2)
        except Exception as exc:
            print(f"SELL_STATUS_UNKNOWN {symbol} order_id={result.order_id}: {exc}; stopping to avoid duplicate sell", flush=True)
            return
        if not terminal or terminal.status not in ("filled", "canceled", "rejected"):
            print(f"SELL_NOT_CONFIRMED {symbol} order_id={result.order_id}; no duplicate sell", flush=True)
            return
        sold = terminal.cum_qty.as_decimal()
        print(f"SELL_RECONCILED {symbol} status={terminal.status} sold_qty={sold}", flush=True)
        if sold <= 0:
            return
        await asyncio.sleep(2)
    print(f"SELL_REMAINDER_CHECK_LIMIT {symbol}", flush=True)


async def run_symbol(client, symbol, pair, config_assets, stop_at):
    if pair is None or pair.get("status") != "PAIR_STATUS_ENABLED":
        print(f"SKIP {symbol}: pair missing or disabled", flush=True)
        return
    base_asset = pair["baseAsset"]
    meta = next((a for a in config_assets if a.get("asset") == base_asset), None)
    if not meta:
        print(f"SKIP {symbol}: base asset metadata missing for {base_asset}", flush=True)
        return
    asset_id = int(meta["ledgerId"])
    next_buy = asyncio.get_running_loop().time()
    while asyncio.get_running_loop().time() < stop_at:
        now = asyncio.get_running_loop().time()
        if now >= next_buy:
            print(f"BUY_CYCLE {symbol} interval_seconds={BUY_INTERVAL_SECONDS}", flush=True)
            try:
                await buy_one(client, symbol, pair)
            except Exception as exc:
                print(f"BUY_FAILED {symbol}: {type(exc).__name__}: {exc}", flush=True)
            next_buy = max(next_buy + BUY_INTERVAL_SECONDS, asyncio.get_running_loop().time())
        try:
            available = await get_available_qty(client, asset_id)
            book = await retry_read(f"monitor book {symbol}", lambda: client.orderbook.get(symbol=symbol, depth=1))
            if book.available and book.bids:
                bid = book.bids[0].price.as_decimal()
                value = available * bid
                print(f"POSITION_VALUE {symbol} available_qty={available} bid={bid} value_usdt={value:.4f} target_usdt={SELL_TARGET_USDT}", flush=True)
                if value >= SELL_TARGET_USDT:
                    print(f"SELL_TARGET_REACHED {symbol} value_usdt={value:.4f}; liquidating available balance", flush=True)
                    await sell_all(client, symbol, pair, asset_id)
        except Exception as exc:
            print(f"MONITOR_FAILED {symbol}: {type(exc).__name__}: {exc}", flush=True)
        await asyncio.sleep(min(MONITOR_INTERVAL_SECONDS, max(1, next_buy - asyncio.get_running_loop().time())))


async def main():
    key_id = os.environ["POLYESTER_API_KEY_ID"]
    private_key = os.environ["POLYESTER_API_PRIVATE_KEY"]
    subaccount = os.getenv("POLYESTER_SUBACCOUNT_ID")
    args = {"environment": POLYESTER_TESTNET_ENVIRONMENT, "api_key_id": key_id, "api_private_key": private_key}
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
                print(f"CATALOG_NOT_READY attempt={attempt}/6 error={type(exc).__name__}: {exc}; retrying in {delay}s", flush=True)
                await asyncio.sleep(delay)
        config = await client.market_data.get_spot_config()
        pairs = {p["symbol"]: p for p in config.raw["pairs"]}
        stop_at = asyncio.get_running_loop().time() + RUN_WINDOW_SECONDS
        print(f"BOT_START symbols={','.join(SYMBOLS)} buy_interval_seconds={BUY_INTERVAL_SECONDS} sell_target_usdt={SELL_TARGET_USDT} run_window_seconds={RUN_WINDOW_SECONDS}", flush=True)
        await asyncio.gather(*(run_symbol(client, symbol, pairs.get(symbol), config.raw.get("assets", []), stop_at) for symbol in SYMBOLS))
        print("RUN_WINDOW_FINISHED", flush=True)


if __name__ == "__main__":
    asyncio.run(main())

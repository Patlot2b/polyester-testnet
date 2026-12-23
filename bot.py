"""Recurring Polyester testnet trader, HYPE + SOL, USDT pairs only.

Mars paused all-pair trading on 2026-12-17 while the ETH/USDT
settlement issue stranded reserved balances, then resumed with just
two USDT pairs on 2026-12-21 after Deployment 4 reset balances/VIP:
HYPE-USDT and SOL-USDT, $150 buy each every 3 minutes ($300 per cycle; Mars lowered volume 2026-12-18 after fees ate ~$500 at $500/pair 1m pace). Sell rule (Mars, 2026-12-18: "naik dua persen sell. Jangan ada
rugi"): a position is sold when its value is at least +2% above its
recorded cost basis (take profit, checked every monitor tick), and
the USDT-recycle sell (available USDT below one $300 cycle) only
fires at or above cost -- never at a loss. Underwater positions are
held (buying may average the cost down while USDT remains); if USDT
runs out while underwater, the bot holds and waits for recovery, so
volume pauses rather than realizing a loss. Cost basis is tracked
in-memory from filled buys; positions already held at startup are
seeded at their current value, so +2% is measured from startup for
those. If USDT is below the threshold but a pair holds nothing
sellable, it buys instead of selling nothing forever. Other pairs are monitor-only.
A pro-rata cap per run window pauses new buys if this run's volume
would exceed the $1,000,000 daily maximum.
"""
import asyncio
import os
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_FLOOR

from polyester import AsyncPolyester, POLYESTER_TESTNET_ENVIRONMENT
from polyester.models import OrderId

# Three groups of six USDT pairs, rotated daily. Group 0 was the active
# set on the anchor date; each following UTC day advances one group.
ROTATION_GROUPS = [
    ["BTC-USDT", "SOL-USDT", "HYPE-USDT", "BONK-USDT", "BNB-USDT", "ETH-USDT"],
    ["DOGE-USDT", "XRP-USDT", "LTC-USDT", "ZEC-USDT", "AVAX-USDT", "ARB-USDT"],
    ["BCH-USDT", "ETC-USDT", "POL-USDT", "TRX-USDT", "WLD-USDT", "SHIB-USDT"],
]
ROTATION_ANCHOR = date(2026, 12, 13)
SYMBOLS = [symbol for group in ROTATION_GROUPS for symbol in group]


def active_group_index(today=None):
    today = today or datetime.now(timezone.utc).date()
    return (today - ROTATION_ANCHOR).days % len(ROTATION_GROUPS)


def active_symbols(today=None):
    # Old mode restored (Mars, 2026-12-21): HYPE + BONK + SOL.
    # Other pairs stay monitor-only.
    return ["HYPE-USDT", "BONK-USDT", "SOL-USDT"]


MIN_BUY_USDT = Decimal("30")
QUOTE_PER_TRADE = max(Decimal(os.getenv("ROTATION_QUOTE_PER_TRADE", "30")), MIN_BUY_USDT)
# Per-pair buy budgets, minimum $30 but varied (not $30 everywhere):
# lead pairs BTC/XRP/BCH $500, ETH $100, six pairs $50, eight pairs
# $30. All 18 pairs together total $2,140 per buy cycle.
PAIR_BUDGETS = {
    # Group 0
    "BTC-USDT": Decimal(os.getenv("BTC_QUOTE_PER_TRADE", "500")),
    "ETH-USDT": Decimal(os.getenv("ETH_QUOTE_PER_TRADE", "100")),
    "SOL-USDT": Decimal(os.getenv("SOL_QUOTE_PER_TRADE", "150")),
    "BNB-USDT": Decimal(os.getenv("BNB_QUOTE_PER_TRADE", "50")),
    "HYPE-USDT": Decimal(os.getenv("HYPE_QUOTE_PER_TRADE", "150")),
    "BONK-USDT": Decimal(os.getenv("BONK_QUOTE_PER_TRADE", "150")),
    # Group 1
    "XRP-USDT": Decimal(os.getenv("XRP_QUOTE_PER_TRADE", "500")),
    "DOGE-USDT": Decimal("50"),
    "AVAX-USDT": Decimal("50"),
    "LTC-USDT": Decimal("50"),
    "ARB-USDT": Decimal("30"),
    "ZEC-USDT": Decimal("30"),
    # Group 2
    "BCH-USDT": Decimal(os.getenv("BCH_QUOTE_PER_TRADE", "500")),
    "ETC-USDT": Decimal("50"),
    "POL-USDT": Decimal("30"),
    "TRX-USDT": Decimal("30"),
    "WLD-USDT": Decimal("30"),
    "SHIB-USDT": Decimal("30"),
}
# Enforce the $30 minimum buy even if an env override is lower.
PAIR_BUDGETS = {symbol: max(budget, MIN_BUY_USDT) for symbol, budget in PAIR_BUDGETS.items()}
BUY_INTERVAL_SECONDS = int(os.getenv("BUY_INTERVAL_SECONDS", "180"))
RUN_WINDOW_SECONDS = int(os.getenv("RUN_WINDOW_SECONDS", "19800"))
MAX_DAILY_VOLUME_USDT = Decimal(os.getenv("MAX_DAILY_VOLUME_USDT", "1000000"))
# Each run may use its pro-rata share of the daily volume maximum, so
# back-to-back runs together stay within the 24-hour cap.
RUN_VOLUME_CAP_USDT = Decimal(os.getenv("RUN_VOLUME_CAP_USDT", "0")) or (MAX_DAILY_VOLUME_USDT * Decimal(RUN_WINDOW_SECONDS) / Decimal(86400))

_run_volume_usdt = Decimal("0")


def record_volume(notional_usdt, label):
    global _run_volume_usdt
    _run_volume_usdt += Decimal(notional_usdt)
    print(
        f"VOLUME_RUN {label} run_volume_usdt={_run_volume_usdt:.2f} "
        f"run_cap_usdt={RUN_VOLUME_CAP_USDT:.2f} max_daily_usdt={MAX_DAILY_VOLUME_USDT}",
        flush=True,
    )
    return _run_volume_usdt
# No sell target: positions sell only after the USDT is spent, i.e.
# when the available USDT balance cannot cover one full all-pair buy
# cycle ($2,140 in total). The sale recycles USDT for the next rounds.
USDT_LOW_SELL_THRESHOLD_USDT = Decimal(os.getenv("USDT_LOW_SELL_THRESHOLD_USDT", "300"))


def should_sell_for_usdt(usdt_available, threshold=USDT_LOW_SELL_THRESHOLD_USDT):
    return usdt_available is not None and threshold > 0 and usdt_available < threshold


def cycle_action(usdt_available, has_sellable_position, threshold=USDT_LOW_SELL_THRESHOLD_USDT):
    """Decide this cycle's action: "sell" or "buy".

    Sell only when USDT is spent (below one full buy cycle) AND this
    pair actually holds a sellable position. If USDT is below the
    threshold but there is nothing to sell (e.g. total capital has
    drifted below the $2,140 threshold over weeks of spread/fees),
    buy instead -- otherwise the bot would choose "sell" forever with
    nothing to sell and never trade again.
    """
    if should_sell_for_usdt(usdt_available, threshold) and has_sellable_position:
        return "sell"
    return "buy"
TAKE_PROFIT_MULTIPLIER = Decimal(os.getenv("TAKE_PROFIT_MULTIPLIER", "1.02"))
# Churn mode (Mars, 2026-12-21: "Buy sell buy sell"): alternate buy/sell
# every cycle for volume, accepting spread/fee drag. Supersedes the
# +2% TP / never-below-cost rule while enabled.
CHURN_MODE = os.getenv("CHURN_MODE", "0") == "1"
CHURN_PARALLEL = os.getenv("CHURN_PARALLEL", "0") == "1"


def decide_churn(has_sellable_position, position_value, budget):
    """Churn: sell the position next cycle, otherwise buy.

    A position worth at least half a buy budget is sold in full;
    dust below that (or nothing held) buys again, so the pair
    alternates buy -> sell -> buy every interval.
    """
    if has_sellable_position and position_value is not None and position_value >= budget / 2:
        return "churn_sell"
    return "buy"
# In-memory cost basis per symbol: total USDT spent and base qty held
# from filled buys this run (seeded at startup value for old holdings).
_cost_usdt = {}
_cost_qty = {}


def seed_cost(symbol, qty, value_usdt):
    if symbol not in _cost_usdt and qty > 0 and value_usdt > 0:
        _cost_usdt[symbol] = value_usdt
        _cost_qty[symbol] = qty
        print(f"COST_SEED {symbol} qty={qty} cost_usdt={value_usdt:.2f} (startup value; +2% measured from here)", flush=True)


def record_buy_cost(symbol, spent_usdt, filled_qty):
    if filled_qty and filled_qty > 0:
        _cost_usdt[symbol] = _cost_usdt.get(symbol, Decimal("0")) + spent_usdt
        _cost_qty[symbol] = _cost_qty.get(symbol, Decimal("0")) + filled_qty
        print(f"COST_BASIS {symbol} cost_usdt={_cost_usdt[symbol]:.2f} qty={_cost_qty[symbol]} avg={_cost_usdt[symbol]/_cost_qty[symbol]}", flush=True)


def record_sell_cost(symbol, sold_qty):
    if symbol in _cost_qty and _cost_qty[symbol] > 0 and sold_qty > 0:
        frac = min(Decimal("1"), sold_qty / _cost_qty[symbol])
        _cost_usdt[symbol] *= (Decimal("1") - frac)
        _cost_qty[symbol] -= sold_qty
        if _cost_qty[symbol] <= 0 or _cost_usdt[symbol] <= 0:
            _cost_usdt.pop(symbol, None)
            _cost_qty.pop(symbol, None)


def decide_action(usdt_available, has_sellable_position, position_value, cost_usdt, budget):
    """tp_sell / recycle_sell / hold / buy. Never sell below cost."""
    if has_sellable_position and cost_usdt and cost_usdt > 0 and position_value is not None:
        if position_value >= cost_usdt * TAKE_PROFIT_MULTIPLIER:
            return "tp_sell"
    if should_sell_for_usdt(usdt_available) and has_sellable_position:
        if not cost_usdt or position_value is None or position_value >= cost_usdt:
            return "recycle_sell"
        # Underwater: never realize a loss. Average down while a full
        # buy is still affordable, otherwise hold and wait.
        if usdt_available is not None and usdt_available >= budget:
            return "buy"
        return "hold"
    return "buy"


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


async def has_sellable_position(client, symbol, pair, base_asset_id):
    """True if the available balance can actually be market-sold.

    Mirrors sell_all's minimum checks (step size, min qty, min
    notional). On any read error, return True so the caller keeps the
    conservative sell path and sell_all reports the problem.
    """
    try:
        available_qty = await get_available_qty(client, base_asset_id)
        if available_qty <= 0:
            return False
        step = dec(pair["stepSize"])
        tradable = (available_qty / step).to_integral_value(rounding=ROUND_FLOOR) * step
        if tradable <= 0 or tradable < dec(pair.get("minQtyBase") or "0"):
            return False
        min_notional = dec(pair.get("minNotionalQuote") or "0")
        if min_notional > 0:
            book = await retry_read(f"sellable book {symbol}", lambda: client.orderbook.get(symbol=symbol, depth=1))
            if not book.available or not book.bids:
                return True
            if tradable * book.bids[0].price.as_decimal() < min_notional:
                return False
        return True
    except Exception as exc:
        print(f"SELLABLE_CHECK_FAILED {symbol}: {type(exc).__name__}: {exc}; assuming sellable", flush=True)
        return True


async def buy_one(client, symbol, pair, budget_override=None):
    if _run_volume_usdt >= RUN_VOLUME_CAP_USDT:
        print(f"VOLUME_CAP_REACHED {symbol}: run_volume_usdt={_run_volume_usdt:.2f} run_cap_usdt={RUN_VOLUME_CAP_USDT:.2f}; skipping buy", flush=True)
        return
    budget = budget_override if budget_override is not None else PAIR_BUDGETS.get(symbol, QUOTE_PER_TRADE)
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
                if order.status == "filled":
                    # Approximate buy notional with the quote budget spent.
                    record_volume(budget, f"buy {symbol}")
                    record_buy_cost(symbol, budget, order.cum_qty.as_decimal())
                    return order.cum_qty.as_decimal()
                return Decimal("0")
            await asyncio.sleep(2)
    except Exception as exc:
        print(f"BUY_STATUS_UNKNOWN {symbol} order_id={result.order_id}: {exc}; no duplicate buy submitted", flush=True)
    return Decimal("0")


_churn_pnl_usdt = Decimal("0")
_churn_cycles = 0
_churn_lock = None  # created in main loop context


def churn_budget(budget, usdt_available):
    """Full budget while affordable; scale down gracefully, stop under $12."""
    if usdt_available is None:
        return budget
    if usdt_available >= budget:
        return budget
    reduced = (usdt_available / 2).quantize(Decimal("0.01"))
    return reduced if reduced >= Decimal("12") else Decimal("0")


async def sell_exact_qty(client, symbol, pair, qty):
    """Market-sell exactly qty (step-floored); returns (sold_qty, est_proceeds)."""
    step = dec(pair["stepSize"])
    tradable = (qty / step).to_integral_value(rounding=ROUND_FLOOR) * step
    if tradable <= 0:
        return Decimal("0"), Decimal("0")
    book = await retry_read(f"churn sell book {symbol}", lambda: client.orderbook.get(symbol=symbol, depth=5))
    if not book.available or not book.bids or not book.asks:
        print(f"CHURN_SELL_SKIP {symbol}: order book unavailable", flush=True)
        return Decimal("0"), Decimal("0")
    bid, ask = book.bids[0].price.as_decimal(), book.asks[0].price.as_decimal()
    spread = ((ask - bid) / ((ask + bid) / 2)) * Decimal("10000") if ask > bid > 0 else Decimal("99999")
    if spread > MAX_SPREAD_BPS:
        print(f"CHURN_SELL_SKIP {symbol}: spread_bps={spread:.2f}", flush=True)
        return Decimal("0"), Decimal("0")
    result = None
    for attempt in range(1, 7):
        try:
            result = await client.orders.create(
                symbol=symbol, side="sell", order_type="market", tif="ioc",
                qty=format(tradable, "f"), max_slippage_bps=MAX_SLIPPAGE_BPS,
                client_order_id=f"churnsell-{symbol.lower()}-{uuid.uuid4().hex[:12]}",
            )
            break
        except Exception as exc:
            # Parallel churn 2026-12-23: sell right after buy can hit
            # "Insufficient funds" while the fill settles; retry instead of
            # stranding the position and locking the capital.
            if "insufficient" not in str(exc).lower() or attempt == 6:
                raise
            print(f"CHURN_SELL_RETRY {symbol} attempt={attempt}: {exc}", flush=True)
            await asyncio.sleep(2)
    print(f"CHURN_SELL_ACCEPTED {symbol} order_id={result.order_id} qty={tradable} bid={bid}", flush=True)
    for _ in range(30):
        details = await retry_read(f"churn sell status {symbol}", lambda: client.orders.get(key=OrderId(result.order_id)), attempts=2)
        order = details.order
        if order and order.status in ("filled", "canceled", "rejected"):
            sold = order.cum_qty.as_decimal()
            proceeds = sold * bid
            print(f"CHURN_SELL_RECONCILED {symbol} status={order.status} sold_qty={sold} est_proceeds_usdt={proceeds:.2f}", flush=True)
            if sold > 0:
                record_volume(proceeds, f"churn sell {symbol}")
                record_sell_cost(symbol, sold)
            return sold, proceeds
        await asyncio.sleep(2)
    print(f"CHURN_SELL_STATUS_UNKNOWN {symbol} order_id={result.order_id}", flush=True)
    return Decimal("0"), Decimal("0")


async def churn_cycle(client, symbol, pair, usdt_asset_id=None):
    """Buy budget, immediately sell the filled qty (only what was bought).

    Serialized across pairs so orders never stack/overlap and the USDT
    check cannot race. No loss breaker (Mars: "Tidak apa coba saja gass");
    natural stops only: 1h window ends or USDT runs too low.
    """
    global _churn_pnl_usdt, _churn_cycles, _churn_lock
    if CHURN_PARALLEL:
        # Mars 2026-12-23: parallel pairs for fast volume (500k in ~6 min).
        # Each pair task is sequential within itself; budget check may race
        # across pairs, churn_budget scales down gracefully on low USDT.
        await _churn_cycle_locked(client, symbol, pair, usdt_asset_id)
        return
    if _churn_lock is None:
        _churn_lock = asyncio.Lock()
    async with _churn_lock:
        await _churn_cycle_locked(client, symbol, pair, usdt_asset_id)


async def _churn_cycle_locked(client, symbol, pair, usdt_asset_id=None):
    global _churn_pnl_usdt, _churn_cycles
    budget = PAIR_BUDGETS.get(symbol, QUOTE_PER_TRADE)
    if usdt_asset_id is not None:
        try:
            usdt_available = await get_available_qty(client, usdt_asset_id)
        except Exception:
            usdt_available = None
        budget = churn_budget(budget, usdt_available)
        if budget <= 0:
            print(f"CHURN_STOP_LOW_USDT {symbol} usdt_available={usdt_available}; below minimum, skipping cycle", flush=True)
            return
        if budget < PAIR_BUDGETS.get(symbol, QUOTE_PER_TRADE):
            print(f"CHURN_REDUCED {symbol} budget_usdt={budget} usdt_available={usdt_available}", flush=True)
    filled = await buy_one(client, symbol, pair, budget_override=budget) or Decimal("0")
    if filled <= 0:
        print(f"CHURN_CYCLE {symbol} buy_filled=0; no sell", flush=True)
        return
    sold, proceeds = await sell_exact_qty(client, symbol, pair, filled)
    pnl = proceeds - budget
    _churn_pnl_usdt += pnl
    _churn_cycles += 1
    print(
        f"CHURN_CYCLE {symbol} cycle={_churn_cycles} buy_usdt={budget} filled_qty={filled} "
        f"sold_qty={sold} est_sell_usdt={proceeds:.2f} est_pnl_usdt={pnl:.2f} "
        f"cum_est_pnl_usdt={_churn_pnl_usdt:.2f} run_volume_usdt={_run_volume_usdt:.2f}",
        flush=True,
    )


async def sell_all(client, symbol, pair, base_asset_id):
    total_sold = Decimal("0")
    step = dec(pair["stepSize"])
    min_qty = dec(pair.get("minQtyBase") or "0")
    min_notional = dec(pair.get("minNotionalQuote") or "0")
    for attempt in range(1, 21):
        available_qty = await get_available_qty(client, base_asset_id)
        book = await retry_read(f"sell book {symbol}", lambda: client.orderbook.get(symbol=symbol, depth=5))
        if not book.available or not book.bids:
            print(f"SELL_RETRY_LATER {symbol}: bid unavailable", flush=True)
            return total_sold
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
            return total_sold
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
            return total_sold
        if not terminal or terminal.status not in ("filled", "canceled", "rejected"):
            print(f"SELL_NOT_CONFIRMED {symbol} order_id={result.order_id}; no duplicate sell", flush=True)
            return total_sold
        sold = terminal.cum_qty.as_decimal()
        print(f"SELL_RECONCILED {symbol} status={terminal.status} sold_qty={sold}", flush=True)
        if sold <= 0:
            return total_sold
        total_sold += sold
        record_volume(sold * bid, f"sell {symbol}")
        await asyncio.sleep(2)
    print(f"SELL_REMAINDER_CHECK_LIMIT {symbol}", flush=True)
    return total_sold


async def run_symbol(client, symbol, pair, config_assets, stop_at, usdt_asset_id=None):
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
    was_active = None
    while asyncio.get_running_loop().time() < stop_at:
        now = asyncio.get_running_loop().time()
        is_active = symbol in active_symbols()
        if is_active != was_active:
            print(f"PAIR_ROTATION {symbol} active={is_active} group={active_group_index()}", flush=True)
            was_active = is_active
            if is_active:
                next_buy = now
        pair_status = (pair or {}).get("status")
        if pair_status not in (None, "PAIR_STATUS_ENABLED"):
            if was_active != f"disabled:{pair_status}":
                print(f"PAIR_DISABLED {symbol} status={pair_status}; skipping cycles while not enabled", flush=True)
                was_active = f"disabled:{pair_status}"
            await asyncio.sleep(min(MONITOR_INTERVAL_SECONDS, max(1, stop_at - asyncio.get_running_loop().time())))
            continue
        if is_active and now >= next_buy:
            print(f"BUY_CYCLE {symbol} interval_seconds={BUY_INTERVAL_SECONDS}", flush=True)
            usdt_available = None
            if usdt_asset_id is not None:
                try:
                    usdt_available = await get_available_qty(client, usdt_asset_id)
                except Exception as exc:
                    print(f"USDT_CHECK_FAILED {symbol}: {type(exc).__name__}: {exc}; proceeding with buy", flush=True)
            # Position value + cost basis for the +2% / no-loss rule.
            position_value = None
            try:
                qty_now = await get_available_qty(client, asset_id)
                book_now = await retry_read(f"cycle book {symbol}", lambda: client.orderbook.get(symbol=symbol, depth=1))
                if book_now.available and book_now.bids:
                    position_value = qty_now * book_now.bids[0].price.as_decimal()
                    seed_cost(symbol, qty_now, position_value)
            except Exception as exc:
                print(f"POSITION_CHECK_FAILED {symbol}: {type(exc).__name__}: {exc}", flush=True)
            sellable = True
            cost_now = _cost_usdt.get(symbol)
            if CHURN_MODE or should_sell_for_usdt(usdt_available) or (position_value and cost_now and position_value >= cost_now * TAKE_PROFIT_MULTIPLIER):
                sellable = await has_sellable_position(client, symbol, pair, asset_id)
            budget = PAIR_BUDGETS.get(symbol, QUOTE_PER_TRADE)
            if CHURN_MODE:
                try:
                    await churn_cycle(client, symbol, pair, usdt_asset_id)
                except Exception as exc:
                    print(f"CHURN_FAILED {symbol}: {type(exc).__name__}: {exc}", flush=True)
                next_buy = asyncio.get_running_loop().time() + BUY_INTERVAL_SECONDS
                continue
            action = decide_action(usdt_available, sellable, position_value, cost_now, budget)
            if action in ("tp_sell", "recycle_sell", "churn_sell"):
                print(f"{action.upper()} {symbol} value_usdt={position_value} cost_usdt={cost_now} usdt_available={usdt_available}; selling{' (churn, regardless of price)' if action == 'churn_sell' else ' (never below cost)'}", flush=True)
                try:
                    sold = await sell_all(client, symbol, pair, asset_id)
                    record_sell_cost(symbol, sold or Decimal("0"))
                except Exception as exc:
                    print(f"SELL_FAILED {symbol}: {type(exc).__name__}: {exc}", flush=True)
            elif action == "hold":
                print(f"HOLD_NO_LOSS {symbol} value_usdt={position_value} cost_usdt={cost_now} usdt_available={usdt_available}; underwater, holding instead of selling at a loss", flush=True)
            else:
                if should_sell_for_usdt(usdt_available) and not sellable:
                    print(f"USDT_LOW_NO_POSITION_BUY {symbol} usdt_available={usdt_available:.2f} threshold_usdt={USDT_LOW_SELL_THRESHOLD_USDT}; nothing sellable, buying to keep capital rotating", flush=True)
                try:
                    await buy_one(client, symbol, pair)
                except Exception as exc:
                    print(f"BUY_FAILED {symbol}: {type(exc).__name__}: {exc}", flush=True)
            next_buy = asyncio.get_running_loop().time() + BUY_INTERVAL_SECONDS
        try:
            available = await get_available_qty(client, asset_id)
            book = await retry_read(f"monitor book {symbol}", lambda: client.orderbook.get(symbol=symbol, depth=1))
            if book.available and book.bids:
                bid = book.bids[0].price.as_decimal()
                value = available * bid
                print(f"POSITION_VALUE {symbol} available_qty={available} bid={bid} value_usdt={value:.4f} cost_usdt={_cost_usdt.get(symbol)}", flush=True)
                if is_active:
                    seed_cost(symbol, available, value)
                    cost = _cost_usdt.get(symbol)
                    if not CHURN_MODE and cost and value >= cost * TAKE_PROFIT_MULTIPLIER and await has_sellable_position(client, symbol, pair, asset_id):
                        print(f"TP_SELL {symbol} value_usdt={value:.2f} cost_usdt={cost:.2f} gain_pct={(value/cost-1)*100:.2f}; selling at +2% target", flush=True)
                        sold = await sell_all(client, symbol, pair, asset_id)
                        record_sell_cost(symbol, sold or Decimal("0"))
        except Exception as exc:
            print(f"MONITOR_FAILED {symbol}: {type(exc).__name__}: {exc}", flush=True)
        interval = MONITOR_INTERVAL_SECONDS
        await asyncio.sleep(min(interval, max(1, stop_at - asyncio.get_running_loop().time())))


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
        assets = config.raw.get("assets", [])
        usdt_meta = next((a for a in assets if a.get("asset") == "USDT"), None)
        usdt_asset_id = int(usdt_meta["ledgerId"]) if usdt_meta else None
        if usdt_asset_id is None:
            print("USDT_ASSET_NOT_FOUND: USDT-low sell backup disabled", flush=True)
        print(f"BOT_START pool={','.join(SYMBOLS)} active_symbols={','.join(active_symbols())} buy_interval_seconds={BUY_INTERVAL_SECONDS} min_buy_usdt={MIN_BUY_USDT} cycle_total_usdt={sum(PAIR_BUDGETS[s] for s in active_symbols())} sell_rule={'churn_buy_sell' if CHURN_MODE else 'tp_plus2pct_never_below_cost'} usdt_low_sell_threshold_usdt={USDT_LOW_SELL_THRESHOLD_USDT} run_window_seconds={RUN_WINDOW_SECONDS}", flush=True)
        await asyncio.gather(*(run_symbol(client, symbol, pairs.get(symbol), assets, stop_at, usdt_asset_id) for symbol in SYMBOLS))
        print("RUN_WINDOW_FINISHED", flush=True)


if __name__ == "__main__":
    asyncio.run(main())

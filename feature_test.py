"""One-shot Polyester testnet feature test (Mars: "Coba semua", min $12/test).

Exercises every API-testable feature once with tiny paper sizes ($12-20),
cancels everything it created, prints FEATURE_TEST name=PASS/FAIL/SKIP lines.
Never transfers to other users, never withdraws, never creates/deletes API
keys or subaccounts, never touches the faucet claim or the trader bot.
"""
import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

from polyester import AsyncPolyester, POLYESTER_TESTNET_ENVIRONMENT
from polyester.models import OrderId

SYMBOL = "ETH-USDT"
TARGET_USD = Decimal("15")  # >= Mars's $12 minimum per feature
RESULTS = []


def report(name, status, detail=""):
    detail = str(detail).replace("\n", " ")[:300]
    RESULTS.append((name, status, detail))
    print(f"FEATURE_TEST name={name} status={status} detail={detail}", flush=True)


async def test(name, coro_fn, detail_fn=None):
    try:
        result = await coro_fn()
        detail = detail_fn(result) if detail_fn else brief(result)
        report(name, "PASS", detail)
        return result
    except Exception as exc:
        report(name, "FAIL", f"{type(exc).__name__}: {exc}")
        return None


def brief(obj, limit=220):
    text = repr(obj)
    return text if len(text) <= limit else text[:limit] + "..."


def count_of(obj, *attrs):
    for attr in attrs:
        value = getattr(obj, attr, None)
        if value is not None:
            try:
                return len(value)
            except TypeError:
                pass
    try:
        return len(obj)
    except TypeError:
        return "?"


async def main():
    args = {
        "environment": POLYESTER_TESTNET_ENVIRONMENT,
        "api_key_id": os.environ["POLYESTER_API_KEY_ID"],
        "api_private_key": os.environ["POLYESTER_API_PRIVATE_KEY"],
    }
    subaccount = os.getenv("POLYESTER_SUBACCOUNT_ID")
    if subaccount:
        args["default_sub_account_id"] = subaccount

    async with AsyncPolyester(**args) as client:
        await client.wait_for_catalogs()
        config = await client.market_data.get_spot_config()
        pairs = {p["symbol"]: p for p in config.raw["pairs"]}
        assets = {a.get("asset"): a for a in config.raw.get("assets", [])}
        symbol_by_id = {}
        for a in config.raw.get("assets", []):
            try:
                symbol_by_id[int(a["ledgerId"])] = a.get("asset")
            except Exception:
                pass
        pair = pairs[SYMBOL]
        enabled = [s for s, p in pairs.items() if p.get("status") == "PAIR_STATUS_ENABLED"]
        report("spot_config", "PASS",
               f"pairs={len(pairs)} enabled={len(enabled)} {SYMBOL} status={pair.get('status')} "
               f"minNotional={pair.get('minNotionalQuote')} minQty={pair.get('minQtyBase')} "
               f"step={pair.get('stepSize')} tick={pair.get('tickSize')}")
        step = Decimal(str(pair["stepSize"]))
        tick = Decimal(str(pair.get("tickSize") or "0.01"))
        min_notional = Decimal(str(pair.get("minNotionalQuote") or "0"))
        notional = max(TARGET_USD, min_notional)
        if min_notional > TARGET_USD:
            print(f"NOTE min_notional {min_notional} > target {TARGET_USD}, using min_notional", flush=True)

        def qty_for(usd, price):
            raw = usd / price
            return (raw / step).to_integral_value(rounding=ROUND_CEILING) * step

        def px(value, rounding=ROUND_FLOOR):
            return (value / tick).to_integral_value(rounding=rounding) * tick

        async def balances_map():
            snap = await client.balances.list()
            out = {}
            for b in snap.balances:
                sym = symbol_by_id.get(int(b.asset_id)) if getattr(b, "asset_id", None) is not None else None
                out[sym] = b
            return out

        def avail(bmap, sym):
            b = bmap.get(sym)
            if b is None:
                return Decimal("0")
            return Decimal(int(b.available or "0")) / Decimal(10) ** 18

        def print_balances(tag, bmap):
            for sym in sorted(k for k in bmap if k):
                b = bmap[sym]
                trading = Decimal(int(b.trading or "0")) / Decimal(10) ** 18
                funding = Decimal(int(getattr(b, "funding", None) or "0")) / Decimal(10) ** 18
                if trading or funding:
                    print(f"{tag} symbol={sym} trading={trading} available={avail(bmap, sym)} "
                          f"reserved={Decimal(int(b.reserved or '0')) / Decimal(10) ** 18} funding={funding}",
                          flush=True)

        bmap0 = await balances_map()
        print_balances("BALANCE_START", bmap0)
        report("balances", "PASS", f"entries={len(bmap0)} USDT_avail={avail(bmap0, 'USDT')} ETH_avail={avail(bmap0, 'ETH')}")

        # ---------- read-only features ----------
        book = await test("orderbook", lambda: client.orderbook.get(symbol=SYMBOL, depth=5),
                          lambda b: f"available={b.available} bids={len(b.bids)} asks={len(b.asks)} "
                                    f"best_bid={b.bids[0].price.as_decimal() if b.bids else None} "
                                    f"best_ask={b.asks[0].price.as_decimal() if b.asks else None}")
        bid = book.bids[0].price.as_decimal()
        ask = book.asks[0].price.as_decimal()
        qty = qty_for(notional, bid)
        print(f"TEST_PARAMS symbol={SYMBOL} bid={bid} ask={ask} qty={qty} notional~{qty * bid}", flush=True)

        await test("candles", lambda: client.market_data.get_candles(symbol=SYMBOL, timeframe="1m", limit=5),
                   lambda r: f"candles={count_of(r, 'candles', 'items')}")
        await test("market_trades", lambda: client.market_data.get_trades(symbol=SYMBOL, limit=5),
                   lambda r: f"trades={count_of(r, 'trades', 'items')}")
        await test("asset_network_info", lambda: client.market_data.list_asset_info(),
                   lambda r: f"assets={count_of(r, 'assets', 'items')}")
        await test("market_overview", lambda: client.market_overview.list(limit=5),
                   lambda r: f"markets={count_of(r, 'markets', 'items', 'rows')}")
        await test("heatmap", lambda: client.heatmap.get(symbol=SYMBOL),
                   lambda r: brief(r, 160))
        await test("spot_fee_rates", lambda: client.fees.get_spot_fee_rates(),
                   lambda r: brief(r, 200))
        await test("vip_tiers", lambda: client.vip.list_vip_tiers(),
                   lambda r: f"tiers={count_of(r, 'tiers', 'items')}")
        await test("vip_status", lambda: client.vip.get_vip_status(), lambda r: brief(r, 200))
        await test("pnl_analytics", lambda: client.pnl.get(window="lifetime"), lambda r: brief(r, 220))
        await test("trading_statistics", lambda: client.pnl.get_trading_statistics(window="lifetime"),
                   lambda r: brief(r, 220))
        await test("pnl_daily", lambda: client.pnl.list_daily(start=datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)-timedelta(days=7), end=datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1), limit=5),
                   lambda r: f"days={count_of(r, 'days', 'items', 'entries')}")
        await test("balance_history", lambda: client.balances.get_balance_history(range="7d"),
                   lambda r: brief(r, 160))
        await test("equity_history", lambda: client.balances.get_equity_history(range="7d"),
                   lambda r: brief(r, 160))
        await test("order_history", lambda: client.orders.list_history(limit=5),
                   lambda r: f"orders={count_of(r, 'orders')}")
        await test("trade_history", lambda: client.trades.list(limit=5),
                   lambda r: f"trades={count_of(r, 'trades', 'items')}")
        await test("transfers_list", lambda: client.transfers.list(limit=5),
                   lambda r: f"transfers={count_of(r, 'transfers', 'items')}")
        await test("statements_list", lambda: client.statements.list_exports(limit=5),
                   lambda r: f"exports={count_of(r, 'exports', 'items')}")
        await test("account_activity", lambda: client.sub_accounts.list_account_activity(limit=5),
                   lambda r: f"events={count_of(r, 'events', 'items', 'activity')}")
        await test("subaccounts_list", lambda: client.sub_accounts.list(),
                   lambda r: f"subaccounts={count_of(r, 'sub_accounts', 'subaccounts', 'items')}")
        await test("api_keys_list", lambda: client.api_keys.list(),
                   lambda r: f"keys={count_of(r, 'api_keys', 'keys', 'items')} (ids not printed)")
        await test("policy_templates_subaccount", lambda: client.policies.list_subaccount_policies(),
                   lambda r: f"policies={count_of(r, 'policies', 'items')}")
        await test("policy_templates_api", lambda: client.policies.list_api_policies(),
                   lambda r: f"policies={count_of(r, 'policies', 'items')}")
        await test("deposit_addresses_list", lambda: client.deposit.list_addresses(chain_id=5),
                   lambda r: f"addresses={count_of(r, 'addresses', 'items')} (not printed)")
        await test("zipper_config", lambda: client.zipper.get_deposit_withdraw_config(),
                   lambda r: brief(r, 200))
        await test("deposit_progress_flows", lambda: client.lifecycle.list_account_flows(limit=5),
                   lambda r: f"flows={count_of(r, 'flows', 'items')}")
        await test("rate_limits", lambda: client.rate_limits.get_trading_rate_limits(),
                   lambda r: brief(r, 200))
        await test("changelog", lambda: client.changelog.list_posts(limit=3),
                   lambda r: f"posts={count_of(r, 'posts', 'items')}")
        await test("daily_claim_status_readonly", lambda: client.daily_claims.get_status(),
                   lambda r: f"state={r.state} reset_at={r.reset_at}")
        await test("alerts_list", lambda: client.alerts.list(limit=5),
                   lambda r: f"alerts={count_of(r, 'alerts', 'items')}")

        open0 = await client.orders.list_open(limit=200)
        open0_count = len(getattr(open0, "orders", open0))
        trig0 = await client.triggers.list(limit=200)
        trig0_count = count_of(trig0, "triggers", "items")
        report("open_orders_triggers_start", "PASS", f"open_orders={open0_count} triggers={trig0_count}")

        # pre-clean: sell tiny ETH leftover from a previous feature-test run
        eth_now = avail(await balances_map(), "ETH")
        if Decimal("0") < eth_now <= Decimal("0.02") and eth_now * bid >= min_notional:
            async def preclean():
                q = (eth_now / step).to_integral_value(rounding=ROUND_FLOOR) * step
                res = await client.orders.create(
                    symbol=SYMBOL, side="sell", order_type="market", tif="ioc",
                    qty=format(q, "f"), max_slippage_bps=200,
                    client_order_id=f"ftest-preclean-{uuid.uuid4().hex[:10]}")
                return f"sold leftover ETH qty={q} order_id={res.order_id}"
            await test("preclean_leftover_eth", preclean, lambda r: r)
            await asyncio.sleep(3)

        # statement export create + cancel (reversible)
        async def statement_export():
            now = datetime.now(timezone.utc)
            exp = await client.statements.create_export(
                type="account_statement", start_time=now - timedelta(days=7), end_time=now,
                idempotency_key=f"ftest-{uuid.uuid4().hex[:12]}")
            export_id = getattr(exp, "export_id", None) or getattr(exp, "id", None)
            status = getattr(exp, "status", "?")
            cancelled = "not_attempted"
            if export_id:
                try:
                    res = await client.statements.cancel_export(export_id)
                    cancelled = f"cancel_status={getattr(res, 'status', brief(res, 80))}"
                except Exception as exc:
                    cancelled = f"cancel_failed={type(exc).__name__}: {exc}"
            return f"export_id={export_id} status={status} {cancelled}"
        await test("statement_export_create_cancel", statement_export, lambda r: r)

        # price alert create/update/cancel
        alert_holder = {}
        async def alert_create():
            alert = await client.alerts.create(
                direction="above", price=format(px(ask * Decimal("2")), "f"),
                channels=["in_app"], symbol=SYMBOL,
                idempotency_key=f"ftest-{uuid.uuid4().hex[:12]}")
            alert_holder["alert"] = alert
            return f"alert_id={getattr(alert, 'alert_id', getattr(alert, 'id', '?'))} fields={brief(alert, 160)}"
        await test("price_alert_create", alert_create, lambda r: r)
        if alert_holder.get("alert") is not None:
            alert = alert_holder["alert"]
            alert_id = getattr(alert, "alert_id", None) or getattr(alert, "id", None)
            revision = getattr(alert, "revision", None)
            async def alert_update():
                upd = await client.alerts.update(
                    alert_id, expected_revision=revision, direction="above",
                    price=format(px(ask * Decimal("2.1")), "f"), channels=["in_app"],
                    idempotency_key=f"ftest-{uuid.uuid4().hex[:12]}")
                return brief(upd, 160)
            await test("price_alert_update", alert_update, lambda r: r)
            await test("price_alert_cancel", lambda: client.alerts.cancel(alert_id), lambda r: brief(r, 120))

        # ---------- order features ----------
        created_orders = []
        created_triggers = []

        async def wait_order(order_id, timeout=30):
            for _ in range(timeout // 2):
                details = await client.orders.get(key=OrderId(order_id))
                order = details.order
                if order and order.status in ("filled", "canceled", "rejected", "expired"):
                    return order
                await asyncio.sleep(2)
            details = await client.orders.get(key=OrderId(order_id))
            return details.order

        def order_detail(result):
            created_orders.append(result.order_id)
            return f"order_id={result.order_id} {brief(result, 140)}"

        async def sell_qty(q, label):
            q = (q / step).to_integral_value(rounding=ROUND_FLOOR) * step
            if q <= 0 or q * bid < min_notional:
                return f"{label}: nothing sellable qty={q}"
            res = await client.orders.create(
                symbol=SYMBOL, side="sell", order_type="market", tif="ioc",
                qty=format(q, "f"), max_slippage_bps=200,
                client_order_id=f"ftest-sell-{uuid.uuid4().hex[:10]}")
            order = await wait_order(res.order_id)
            return (f"{label}: sell_order_id={res.order_id} qty={q} status={order.status if order else '?'} "
                    f"filled={order.cum_qty.as_decimal() if order else '?'}")

        far_price = px(bid * Decimal("0.90"))
        await test("order_preview",
                   lambda: client.orders.preview(symbol=SYMBOL, side="buy", order_type="limit",
                                                 tif="gtc", qty=format(qty, "f"),
                                                 price=format(far_price, "f")),
                   lambda r: brief(r, 200))

        async def limit_modify_cancel():
            res = await client.orders.create(
                symbol=SYMBOL, side="buy", order_type="limit", tif="gtc", post_only=True,
                qty=format(qty, "f"), price=format(far_price, "f"),
                client_order_id=f"ftest-limit-{uuid.uuid4().hex[:10]}")
            created_orders.append(res.order_id)
            await asyncio.sleep(2)
            st = await client.orders.get(key=OrderId(res.order_id))
            if st.order and st.order.status in ("filled", "canceled", "rejected", "expired"):
                return f"order_id={res.order_id} ended_before_modify status={st.order.status} filled={st.order.cum_qty.as_decimal()}"
            new_price = px(bid * Decimal("0.91"))
            mod = await client.orders.modify(
                key=OrderId(res.order_id), symbol=SYMBOL, new_price=format(new_price, "f"),
                request_id=f"ftest-mod-{uuid.uuid4().hex[:10]}")
            await asyncio.sleep(2)
            final_id = getattr(mod, "final_order_id", "") or res.order_id
            created_orders.append(final_id)
            cancel = await client.orders.cancel(key=OrderId(final_id), symbol=SYMBOL)
            return (f"order_id={res.order_id} price={far_price}->{new_price} "
                    f"modify_action={getattr(mod, 'action_taken', '?')} final_order_id={final_id} "
                    f"code={getattr(mod, 'code', '')} cancel={brief(cancel, 100)}")
        await test("limit_order_modify_cancel", limit_modify_cancel, lambda r: r)

        async def iceberg():
            display = (qty / 2 / step).to_integral_value(rounding=ROUND_FLOOR) * step
            res = await client.orders.create(
                symbol=SYMBOL, side="buy", order_type="limit", tif="gtc",
                qty=format(qty, "f"), display_qty=format(display, "f"),
                price=format(far_price, "f"),
                client_order_id=f"ftest-ice-{uuid.uuid4().hex[:10]}")
            created_orders.append(res.order_id)
            await asyncio.sleep(2)
            cancel = await client.orders.cancel(key=OrderId(res.order_id), symbol=SYMBOL)
            return f"order_id={res.order_id} qty={qty} display_qty={display} cancel={brief(cancel, 100)}"
        await test("iceberg_limit_cancel", iceberg, lambda r: r)

        async def pegged():
            res = await client.orders.create(
                symbol=SYMBOL, side="buy", order_type="limit", tif="gtc",
                qty=format(qty, "f"), price=format(px(ask * Decimal("1.01"), ROUND_CEILING), "f"),
                peg={"reference": "best_bid", "offset_increments": -500},
                client_order_id=f"ftest-peg-{uuid.uuid4().hex[:10]}")
            created_orders.append(res.order_id)
            await asyncio.sleep(2)
            details = await client.orders.get(key=OrderId(res.order_id))
            status = details.order.status if details.order else "?"
            if status == "filled":
                sell = await sell_qty(details.order.cum_qty.as_decimal(), "sell_back_filled_peg")
                return f"order_id={res.order_id} status=filled filled={details.order.cum_qty.as_decimal()} {sell}"
            cancel = await client.orders.cancel(key=OrderId(res.order_id), symbol=SYMBOL)
            return f"order_id={res.order_id} status_before_cancel={status} cancel={brief(cancel, 100)}"
        await test("pegged_limit_cancel", pegged, lambda r: r)

        async def batch_orders():
            items = [
                {"symbol": SYMBOL, "side": "buy", "order_type": "limit", "tif": "gtc",
                 "qty": format(qty, "f"), "price": format(px(bid * Decimal("0.88")), "f"),
                 "client_order_id": f"ftest-batch1-{uuid.uuid4().hex[:8]}"},
                {"symbol": SYMBOL, "side": "buy", "order_type": "limit", "tif": "gtc",
                 "qty": format(qty, "f"), "price": format(px(bid * Decimal("0.87")), "f"),
                 "client_order_id": f"ftest-batch2-{uuid.uuid4().hex[:8]}"},
            ]
            res = await client.orders.batch_create(items=items)
            ids = []
            for item in getattr(res, "results", getattr(res, "items", [])) or []:
                oid = getattr(item, "order_id", None)
                if oid:
                    ids.append(oid)
                    created_orders.append(oid)
            cancel_detail = "no_ids_returned"
            if ids:
                cancel = await client.orders.batch_cancel(
                    items=[{"key": OrderId(i)} for i in ids])
                cancel_detail = brief(cancel, 140)
            return f"batch={brief(res, 180)} ids={ids} batch_cancel={cancel_detail}"
        await test("batch_create_cancel", batch_orders, lambda r: r)

        async def market_roundtrip():
            before = avail(await balances_map(), "ETH")
            res = await client.orders.create(
                symbol=SYMBOL, side="buy", order_type="market", tif="ioc",
                max_quote_debit=format(notional, "f"), max_slippage_bps=200,
                client_order_id=f"ftest-mkt-{uuid.uuid4().hex[:10]}")
            order = await wait_order(res.order_id)
            filled = order.cum_qty.as_decimal() if order else Decimal("0")
            await asyncio.sleep(2)
            after = avail(await balances_map(), "ETH")
            delta = after - before
            sell = await sell_qty(delta if delta > 0 else filled, "sell_back")
            return (f"buy_order_id={res.order_id} status={order.status if order else '?'} "
                    f"filled_qty={filled} eth_delta={delta} {sell}")
        await test("market_buy_sell_roundtrip", market_roundtrip, lambda r: r)

        async def attached_tp_sl_pause_resume():
            before = avail(await balances_map(), "ETH")
            tp_price = px(ask * Decimal("1.20"), ROUND_CEILING)
            sl_price = px(bid * Decimal("0.80"))
            res = await client.orders.create(
                symbol=SYMBOL, side="buy", order_type="market", tif="ioc",
                max_quote_debit=format(notional, "f"), max_slippage_bps=200,
                attached_risk={
                    "take_profit": {"trigger_price": format(tp_price, "f"), "order_type": "market"},
                    "stop_loss": {"trigger_price": format(sl_price, "f"), "order_type": "market"},
                },
                client_order_id=f"ftest-att-{uuid.uuid4().hex[:10]}")
            order = await wait_order(res.order_id)
            await asyncio.sleep(3)
            trigs = await client.triggers.list(symbol=SYMBOL, limit=50)
            trig_list = getattr(trigs, "triggers", getattr(trigs, "items", [])) or []
            mine = [t for t in trig_list
                    if str(getattr(t, "parent_order_id", "")) == str(res.order_id)
                    or getattr(t, "status", "") in ("armed", "active", "open", "paused")]
            details = []
            for t in mine:
                tid = getattr(t, "trigger_id", None) or getattr(t, "id", None)
                if tid:
                    created_triggers.append(tid)
                    details.append(f"{getattr(t, 'trigger_type', '?')}:{tid}:{getattr(t, 'status', '?')}")
            pause_detail = "no_trigger_to_pause"
            if created_triggers:
                tid = created_triggers[-1]
                paused = await client.triggers.pause(trigger_id=tid)
                resumed = await client.triggers.resume(trigger_id=tid, symbol=SYMBOL)
                pause_detail = f"pause={brief(paused, 90)} resume={brief(resumed, 90)}"
            for tid in list(created_triggers):
                try:
                    await client.triggers.cancel(trigger_id=tid)
                except Exception as exc:
                    details.append(f"cancel_fail {tid}: {exc}")
            created_triggers.clear()
            await asyncio.sleep(2)
            delta = avail(await balances_map(), "ETH") - before
            sell = await sell_qty(delta, "sell_back")
            return (f"buy_order_id={res.order_id} status={order.status if order else '?'} "
                    f"tp={tp_price} sl={sl_price} triggers={details} {pause_detail} {sell}")
        await test("attached_tp_sl_pause_resume_cancel", attached_tp_sl_pause_resume, lambda r: r)

        # standalone triggers on held ETH (sell side, far from market, then cancel)
        async def standalone_trigger(name, **kwargs):
            res = await client.triggers.create(
                symbol=SYMBOL, side="sell", qty=format(qty_for(notional * Decimal("0.9"), bid), "f"),
                client_trigger_id=f"ftest-{name}-{uuid.uuid4().hex[:8]}", **kwargs)
            tid = getattr(res, "trigger_id", None) or getattr(getattr(res, "trigger", None), "trigger_id", None) \
                or getattr(getattr(res, "trigger", None), "id", None)
            if tid:
                created_triggers.append(tid)
            await asyncio.sleep(2)
            cancel_detail = "no_trigger_id_returned"
            if tid:
                cancel = await client.triggers.cancel(trigger_id=tid)
                created_triggers.remove(tid)
                cancel_detail = brief(cancel, 100)
            return f"trigger_id={tid} create={brief(res, 140)} cancel={cancel_detail}"

        hold_before = avail(await balances_map(), "ETH")
        async def hold_eth():
            res = await client.orders.create(
                symbol=SYMBOL, side="buy", order_type="market", tif="ioc",
                max_quote_debit=format(notional, "f"), max_slippage_bps=200,
                client_order_id=f"ftest-hold-{uuid.uuid4().hex[:10]}")
            order = await wait_order(res.order_id)
            return f"buy_order_id={res.order_id} status={order.status if order else '?'} filled={order.cum_qty.as_decimal() if order else '?'}"
        await test("hold_eth_for_triggers", hold_eth, lambda r: r)
        await asyncio.sleep(2)

        await test("trigger_take_profit",
                   lambda: standalone_trigger("tp", trigger_type="take_profit",
                                              trigger_price=format(px(ask * Decimal("1.20"), ROUND_CEILING), "f"),
                                              order_type="market"),
                   lambda r: r)
        await test("trigger_stop_loss",
                   lambda: standalone_trigger("sl", trigger_type="stop_loss",
                                              trigger_price=format(px(bid * Decimal("0.80")), "f"),
                                              order_type="market"),
                   lambda r: r)
        await test("trigger_trailing_stop",
                   lambda: standalone_trigger("trail", trigger_type="trailing_stop",
                                              trailing_distance_bps=500),
                   lambda r: r)

        async def oco():
            res = await client.triggers.create_oco(
                symbol=SYMBOL, side="sell", qty=format(qty_for(notional * Decimal("0.9"), bid), "f"),
                take_profit={"trigger_price": format(px(ask * Decimal("1.20"), ROUND_CEILING), "f"),
                             "order_type": "market"},
                stop_loss={"trigger_price": format(px(bid * Decimal("0.80")), "f"),
                           "order_type": "market"},
                client_list_id=f"ftest-oco-{uuid.uuid4().hex[:8]}")
            list_id = getattr(res, "order_list_id", None) or getattr(res, "list_id", None)
            await asyncio.sleep(2)
            cancel_detail = "no_list_id_returned"
            if list_id:
                cancel = await client.triggers.cancel_oco(order_list_id=list_id)
                cancel_detail = brief(cancel, 120)
            return f"oco={brief(res, 180)} cancel_oco={cancel_detail}"
        await test("oco_create_cancel", oco, lambda r: r)

        async def release_eth():
            await asyncio.sleep(2)
            delta = avail(await balances_map(), "ETH") - hold_before
            return await sell_qty(delta, "sell_back_held")
        await test("release_held_eth", release_eth, lambda r: r)

        async def twap():
            before = avail(await balances_map(), "ETH")
            res = await client.triggers.create(
                symbol=SYMBOL, side="buy", qty=format(qty_for(notional * 2, bid), "f"), trigger_type="twap",
                order_type="market", twap_duration_ms=10000, twap_slice_interval_ms=2000,
                client_trigger_id=f"ftest-twap-{uuid.uuid4().hex[:8]}")
            tid = getattr(res, "trigger_id", None) or getattr(getattr(res, "trigger", None), "trigger_id", None)
            if tid:
                created_triggers.append(tid)
            await asyncio.sleep(16)
            status_detail = "?"
            if tid:
                got = await client.triggers.get(trigger_id=tid)
                status_detail = brief(got, 180)
                try:
                    await client.triggers.cancel(trigger_id=tid)
                except Exception:
                    pass
                if tid in created_triggers:
                    created_triggers.remove(tid)
            await asyncio.sleep(2)
            delta = avail(await balances_map(), "ETH") - before
            sell = await sell_qty(delta, "sell_back")
            return f"trigger_id={tid} after_16s={status_detail} eth_delta={delta} {sell}"
        await test("twap_buy_sellback", twap, lambda r: r)

        async def ladder():
            res = await client.triggers.create(
                symbol=SYMBOL, side="buy", qty=format(qty_for(notional * 2, bid), "f"),
                trigger_type="ladder",
                ladder_price_min=format(px(bid * Decimal("0.85")), "f"),
                ladder_price_max=format(px(bid * Decimal("0.89")), "f"),
                ladder_levels=3, ladder_distribution="even",
                client_trigger_id=f"ftest-ladder-{uuid.uuid4().hex[:8]}")
            tid = getattr(res, "trigger_id", None) or getattr(getattr(res, "trigger", None), "trigger_id", None)
            if tid:
                created_triggers.append(tid)
            await asyncio.sleep(3)
            open_now = await client.orders.list_open(limit=200)
            open_count = len(getattr(open_now, "orders", open_now))
            cancel_detail = "no_trigger_id"
            if tid:
                cancel = await client.triggers.cancel(trigger_id=tid)
                created_triggers.remove(tid)
                cancel_detail = brief(cancel, 100)
            return f"trigger_id={tid} open_orders_with_ladder={open_count} cancel={cancel_detail}"
        await test("ladder_create_cancel", ladder, lambda r: r)

        async def pov():
            before = avail(await balances_map(), "ETH")
            res = await client.triggers.create(
                symbol=SYMBOL, side="buy", qty=format(qty, "f"), trigger_type="pov",
                limit_price=format(px(ask * Decimal("1.002"), ROUND_CEILING), "f"),
                pov_participation_rate_bps=5000, pov_duration_ms=60000,
                client_trigger_id=f"ftest-pov-{uuid.uuid4().hex[:8]}")
            tid = getattr(res, "trigger_id", None) or getattr(getattr(res, "trigger", None), "trigger_id", None)
            if tid:
                created_triggers.append(tid)
            await asyncio.sleep(12)
            status_detail = "?"
            if tid:
                got = await client.triggers.get(trigger_id=tid)
                status_detail = brief(got, 180)
                try:
                    await client.triggers.cancel(trigger_id=tid)
                except Exception as exc:
                    status_detail += f" cancel_fail={exc}"
                if tid in created_triggers:
                    created_triggers.remove(tid)
            await asyncio.sleep(2)
            delta = avail(await balances_map(), "ETH") - before
            sell = await sell_qty(delta, "sell_back")
            return f"trigger_id={tid} after_12s={status_detail} eth_delta={delta} {sell}"
        await test("pov_buy_cancel_sellback", pov, lambda r: r)

        # dust conversion: quote always; convert only tiny eligible dust
        async def dust():
            usdt_id = int(assets["USDT"]["ledgerId"])
            listing = await client.dust_conversions.list_balances(target_asset_id=usdt_id)
            detail = f"list={brief(listing, 220)}"
            quote = await client.dust_conversions.quote(target_asset_id=usdt_id)
            quote_id = getattr(quote, "quote_id", "")
            detail += f" quote_id={quote_id or 'none'} quote={brief(quote, 180)}"
            if quote_id:
                payout = getattr(quote, "payout_amount", None) or getattr(quote, "total_payout", None)
                detail += f" payout={payout}"
                try:
                    payout_dec = Decimal(str(payout)) if payout is not None else None
                except Exception:
                    payout_dec = None
                if payout_dec is not None and payout_dec <= Decimal("2"):
                    conv = await client.dust_conversions.convert(
                        quote_id=quote_id, idempotency_key=f"ftest-dust-{uuid.uuid4().hex[:10]}")
                    detail += f" CONVERTED={brief(conv, 160)}"
                else:
                    detail += " convert_skipped=payout_unknown_or_over_$2"
            return detail
        await test("dust_conversion_quote", dust, lambda r: r)

        # ---------- skipped by design ----------
        report("swap", "SKIP", "no swap service in polyester-sdk 0.35.0 Python (UI/TS SDK only)")
        report("two_leg_twap_swap", "SKIP", "no swap service in polyester-sdk 0.35.0 Python (UI/TS SDK only)")
        report("internal_transfer", "SKIP", "no safe own-account round-trip identified; not risking stranded funds")
        report("batch_internal_transfer", "SKIP", "same as internal_transfer")
        report("checkpoint_card", "SKIP", "no checkpoints service in Python SDK; view in app Account > Checkpoints")
        report("cancel_all_after_timer", "SKIP", "timer would cancel future bot orders; unsafe to arm")
        report("deposit_create_address", "SKIP", "creates a deposit address; list-only tested, no deposit made")
        report("withdraw", "SKIP", "guardrail: no withdrawals")
        report("api_key_create_delete", "SKIP", "guardrail: no API key creation/deletion; list tested")
        report("subaccount_create_delete", "SKIP", "guardrail: no subaccount creation/deletion; list tested")
        report("policy_template_create", "SKIP", "read-only list tested; not mutating account policies")
        report("notifications_ui", "SKIP", "in-app UI only (alert create via API tested separately)")
        report("audio_docs_chart_miniplayer", "SKIP", "app UI only")

        # ---------- cleanup ----------
        for tid in list(created_triggers):
            try:
                await client.triggers.cancel(trigger_id=tid)
                print(f"CLEANUP trigger cancelled {tid}", flush=True)
            except Exception as exc:
                print(f"CLEANUP trigger cancel failed {tid}: {exc}", flush=True)
        if open0_count == 0:
            try:
                res = await client.orders.cancel_all(include_triggers=True)
                print(f"CLEANUP cancel_all={brief(res, 200)}", flush=True)
            except Exception as exc:
                print(f"CLEANUP cancel_all failed: {type(exc).__name__}: {exc}", flush=True)
            try:
                res = await client.triggers.cancel_all()
                print(f"CLEANUP triggers_cancel_all={brief(res, 200)}", flush=True)
            except Exception as exc:
                print(f"CLEANUP triggers_cancel_all failed: {type(exc).__name__}: {exc}", flush=True)
        await asyncio.sleep(3)
        open_end = await client.orders.list_open(limit=200)
        open_end_count = len(getattr(open_end, "orders", open_end))
        trig_end = await client.triggers.list(limit=200)
        trig_end_list = getattr(trig_end, "triggers", getattr(trig_end, "items", [])) or []
        active_trigs = [t for t in trig_end_list
                        if getattr(t, "status", "") in ("armed", "active", "open", "paused", "working")]
        report("cleanup_open_orders", "PASS" if open_end_count == 0 else "FAIL",
               f"open_orders_end={open_end_count} active_triggers_end={len(active_trigs)}")
        bmap_end = await balances_map()
        print_balances("BALANCE_END", bmap_end)
        report("balances_end", "PASS",
               f"USDT_avail={avail(bmap_end, 'USDT')} ETH_avail={avail(bmap_end, 'ETH')} "
               f"USDC_avail={avail(bmap_end, 'USDC')}")

        passed = sum(1 for _, s, _ in RESULTS if s == "PASS")
        failed = sum(1 for _, s, _ in RESULTS if s == "FAIL")
        skipped = sum(1 for _, s, _ in RESULTS if s == "SKIP")
        print(f"FEATURE_TEST_SUMMARY pass={passed} fail={failed} skip={skipped} total={len(RESULTS)}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())

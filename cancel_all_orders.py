"""Cancel every open order, then print balances. Approved by Mars 2026-12-17
to release stale reserved USDT/ETH. Places no new orders."""
import asyncio
import os
from decimal import Decimal

from polyester import AsyncPolyester, POLYESTER_TESTNET_ENVIRONMENT


async def retry(label, operation, attempts=8):
    for attempt in range(1, attempts + 1):
        try:
            return await operation()
        except Exception as exc:
            print(f"RETRY {label} attempt={attempt}/{attempts} error={type(exc).__name__}: {exc}", flush=True)
            if attempt == attempts:
                raise
            await asyncio.sleep(min(5 * attempt, 30))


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
        await retry("catalogs", client.wait_for_catalogs)
        result = await retry("cancel_all", lambda: client.orders.cancel_all())
        print(f"CANCEL_ALL_RESULT {result}", flush=True)
        try:
            stop = await retry("stop_all_trading", lambda: client.orders.stop_all_trading())
            print(f"STOP_ALL_RESULT {stop}", flush=True)
        except Exception as exc:
            print(f"STOP_ALL_FAILED {type(exc).__name__}: {exc}", flush=True)
        await asyncio.sleep(5)
        open_orders = await retry("open_orders", lambda: client.orders.list_open(limit=200))
        print(f"OPEN_ORDERS_AFTER {len(getattr(open_orders, 'orders', open_orders))}", flush=True)
        config = await retry("spot_config", client.market_data.get_spot_config)
        symbol_by_id = {int(a["ledgerId"]): a.get("asset") for a in config.raw.get("assets", []) if a.get("ledgerId") is not None}
        snapshot = await retry("balances", client.balances.list)
        for b in snapshot.balances:
            trading = Decimal(int(b.trading or "0")) / Decimal(10) ** 18
            if trading == 0:
                continue
            available = Decimal(int(b.available or "0")) / Decimal(10) ** 18
            reserved = Decimal(int(b.reserved or "0")) / Decimal(10) ** 18
            print(f"BALANCE_AFTER symbol={symbol_by_id.get(int(b.asset_id))} trading={trading} available={available} reserved={reserved}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())

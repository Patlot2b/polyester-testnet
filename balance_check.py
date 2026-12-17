"""Read-only diagnostic: print every balance entry the bot API sees.

Shows asset id, symbol (from spot config), and all balance fields so we
can tell total vs available vs locked, and whether an asset appears in
multiple entries. Never places orders. Never prints credentials.
"""
import asyncio
import os

from polyester import AsyncPolyester, POLYESTER_TESTNET_ENVIRONMENT


async def main():
    args = {
        "environment": POLYESTER_TESTNET_ENVIRONMENT,
        "api_key_id": os.environ["POLYESTER_API_KEY_ID"],
        "api_private_key": os.environ["POLYESTER_API_PRIVATE_KEY"],
    }
    subaccount = os.getenv("POLYESTER_SUBACCOUNT_ID")
    if subaccount:
        args["default_sub_account_id"] = subaccount
    async def retry(label, operation, attempts=8):
        for attempt in range(1, attempts + 1):
            try:
                return await operation()
            except Exception as exc:
                print(f"RETRY {label} attempt={attempt}/{attempts} error={type(exc).__name__}: {exc}", flush=True)
                if attempt == attempts:
                    raise
                await asyncio.sleep(min(5 * attempt, 30))

    async with AsyncPolyester(**args) as client:
        await retry("catalogs", client.wait_for_catalogs)
        config = await retry("spot_config", client.market_data.get_spot_config)
        assets = config.raw.get("assets", [])
        symbol_by_id = {}
        for a in assets:
            try:
                symbol_by_id[int(a["ledgerId"])] = a.get("asset")
            except Exception:
                pass
        for pair in config.raw["pairs"]:
            print(f"PAIR_STATUS {pair['symbol']} status={pair.get('status')}", flush=True)
        try:
            open_orders = await retry("open_orders", lambda: client.orders.list_open(limit=200))
            orders = getattr(open_orders, "orders", open_orders)
            print(f"OPEN_ORDERS {len(orders)}", flush=True)
            for o in orders:
                fields = {}
                for name in dir(o):
                    if name.startswith("_"):
                        continue
                    try:
                        value = getattr(o, name)
                    except Exception:
                        continue
                    if not callable(value):
                        fields[name] = value
                print(f"OPEN_ORDER fields={fields}", flush=True)
        except Exception as exc:
            print(f"OPEN_ORDERS_FAILED {type(exc).__name__}: {exc}", flush=True)
        for label, operation in [
            ("triggers", lambda: client.triggers.list()),
            ("vip_status", client.vip.get_vip_status),
        ]:
            try:
                result = await retry(label, operation)
                print(f"{label.upper()} {result}", flush=True)
            except Exception as exc:
                print(f"{label.upper()}_FAILED {type(exc).__name__}: {exc}", flush=True)
        snapshot = await retry("balances", client.balances.list)
        print(f"BALANCE_ENTRIES {len(snapshot.balances)}", flush=True)
        for b in snapshot.balances:
            fields = {}
            for name in dir(b):
                if name.startswith("_"):
                    continue
                try:
                    value = getattr(b, name)
                except Exception:
                    continue
                if callable(value):
                    continue
                fields[name] = value
            symbol = symbol_by_id.get(int(b.asset_id)) if getattr(b, "asset_id", None) is not None else None
            print(f"BALANCE symbol={symbol} fields={fields}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())

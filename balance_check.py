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
        eth_pair = next((p for p in config.raw["pairs"] if p["symbol"] == "ETH-USDT"), None)
        print(f"ETH_PAIR_META {eth_pair}", flush=True)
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

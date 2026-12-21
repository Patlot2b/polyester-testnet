"""Read-only: print the full Polyester VIP tier catalog + own VIP status."""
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
    async with AsyncPolyester(**args) as client:
        await client.wait_for_catalogs()
        tiers = await client.vip.list_vip_tiers()
        print(f"VIP_TIERS_RAW {tiers!r}", flush=True)
        for tier in getattr(tiers, "tiers", getattr(tiers, "items", [])) or []:
            fields = {}
            for name in dir(tier):
                if name.startswith("_"):
                    continue
                try:
                    value = getattr(tier, name)
                except Exception:
                    continue
                if not callable(value):
                    fields[name] = value
            print(f"VIP_TIER fields={fields}", flush=True)
        try:
            status = await client.vip.get_vip_status()
            print(f"VIP_STATUS {status!r}", flush=True)
        except Exception as exc:
            print(f"VIP_STATUS_FAILED {type(exc).__name__}: {exc}", flush=True)
        try:
            fees = await client.fees.get_spot_fee_rates()
            print(f"FEE_RATES_RAW {fees!r}", flush=True)
        except Exception as exc:
            print(f"FEE_RATES_FAILED {type(exc).__name__}: {exc}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())

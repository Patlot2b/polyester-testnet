"""Read-only reconciliation for the six previously accepted market buys.

This script NEVER submits, cancels, or modifies orders.
"""
import asyncio
import os
from decimal import Decimal

from polyester import AsyncPolyester, POLYESTER_TESTNET_ENVIRONMENT
from polyester.models import OrderId

OLD_ORDERS = {
    "SOL-USDT": "PCzbEgXwb8N",
    "BTC-USDT": "5VNyLi2xdT6",
    "HYPE-USDT": "V8EJ8XuwTs1",
    "ETH-USDT": "7LjJrRfbVgd",
    "BONK-USDT": "6YFuJX5Fgbm",
    "BNB-USDT": "C5YNdtZ2BLM",
}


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
        assets = {a["ledgerId"]: a["symbol"] for a in config.raw.get("assets", [])}
        print("=== READ-ONLY ORDER RECONCILIATION ===", flush=True)
        for symbol, order_id in OLD_ORDERS.items():
            try:
                result = await client.orders.get(key=OrderId(order_id))
                order = result.order
                if order is None:
                    print(f"ORDER {symbol} {order_id}: NOT_FOUND", flush=True)
                else:
                    print(
                        f"ORDER {symbol} {order_id}: status={order.status} "
                        f"filled={order.cum_qty} leaves={order.leaves_qty}",
                        flush=True,
                    )
            except Exception as exc:
                print(
                    f"ORDER {symbol} {order_id}: READ_ERROR "
                    f"{type(exc).__name__}: {exc}",
                    flush=True,
                )

        snapshot = await client.balances.list()
        print("=== AVAILABLE TRADING BALANCES ===", flush=True)
        for balance in snapshot.balances:
            amount = Decimal(int(balance.available or "0")) / (Decimal(10) ** 18)
            if amount != Decimal("0"):
                print(
                    f"BALANCE {assets.get(int(balance.asset_id), balance.asset_id)} "
                    f"available={amount}",
                    flush=True,
                )
        print("RECONCILIATION_COMPLETE: no orders were submitted or changed", flush=True)


if __name__ == "__main__":
    asyncio.run(main())

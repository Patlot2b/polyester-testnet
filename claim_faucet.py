"""Check and claim Polyester's UTC-daily Testnet reward.

This job may run every six hours, but Polyester only grants one reward per
root account per UTC calendar day. The status check prevents unnecessary
claim requests after today's reward has already been claimed.
"""
import asyncio
import os

from polyester import (
    AsyncPolyester,
    POLYESTER_TESTNET_ENVIRONMENT,
    PolyesterError,
)


async def main() -> None:
    async with AsyncPolyester(
        environment=POLYESTER_TESTNET_ENVIRONMENT,
        api_key_id=os.environ["POLYESTER_API_KEY_ID"],
        api_private_key=os.environ["POLYESTER_API_PRIVATE_KEY"],
    ) as client:
        status = await client.daily_claims.get_status()
        print(
            "DAILY_CLAIM_STATUS",
            f"state={status.state}",
            f"claim_id={status.claim_id or 'none'}",
            f"reset_at={status.reset_at}",
        )

        if status.state != "available":
            print("NO_CLAIM_NEEDED: reward is not currently available")
            return

        try:
            claim = await client.daily_claims.claim()
        except PolyesterError as exc:
            # Reconcile first: a timeout may have happened after the server
            # accepted the claim. Never blindly retry a claim on a new UTC day.
            latest = await client.daily_claims.get_status()
            print(
                "CLAIM_REQUEST_ERROR",
                f"error={type(exc).__name__}: {exc}",
                f"state_after_error={latest.state}",
                f"claim_id={latest.claim_id or 'none'}",
                f"reset_at={latest.reset_at}",
            )
            if latest.state in ("claimed", "processing", "payout_delayed"):
                return
            raise

        rewards = [
            f"{reward.asset_code}:{reward.amount}"
            for reward in claim.rewards
        ]
        transfers = [transfer.transfer_id for transfer in claim.transfers]
        print(
            "CLAIM_RESULT",
            f"state={claim.state}",
            f"claim_id={claim.claim_id}",
            f"rewards={','.join(rewards) or 'none'}",
            f"transfer_ids={','.join(transfers) or 'pending'}",
            f"reset_at={claim.reset_at}",
        )


if __name__ == "__main__":
    asyncio.run(main())

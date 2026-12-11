import asyncio
import json
import logging
from typing import Any, Dict
from psycopg import AsyncConnection

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("uhppote.async_listener")


async def listen_and_sync(db_config: str, provider: Any) -> None:
    """
    Listens for PostgreSQL LISTEN/NOTIFY events on channel 'uhppote_card_sync'
    and triggers instant processing of pending jobs from uhppoted.card_sync_queue.
    """
    logger.info("Connecting to PostgreSQL for LISTEN/NOTIFY daemon...")
    async with await AsyncConnection.connect(db_config, autocommit=True) as conn:
        await conn.execute("LISTEN uhppote_card_sync;")
        logger.info("Connected. Listening on channel 'uhppote_card_sync'...")

        # Process any pending jobs from before listener startup
        await process_outbox_queue(conn, provider)

        async for notify in conn.notifies():
            try:
                payload: Dict[str, Any] = json.loads(notify.payload)
                fob_id = payload.get("fob_id")
                action = payload.get("action", "UPSERT")
                logger.info(f"Received pg_notify event: Fob {fob_id} ({action})")
            except Exception as e:
                logger.warning(f"Error parsing pg_notify payload '{notify.payload}': {e}")

            # Process pending outbox jobs
            await process_outbox_queue(conn, provider)


async def process_outbox_queue(conn: AsyncConnection, provider: Any) -> None:
    """
    Fetches PENDING or FAILED jobs from uhppoted.card_sync_queue using
    FOR UPDATE SKIP LOCKED to prevent worker collisions in multi-threaded/multi-node deployments.
    """
    async with conn.cursor() as cur:
        await cur.execute("""
            SELECT queue_id, controller_id, fob_id, action 
            FROM uhppoted.card_sync_queue
            WHERE status IN ('PENDING', 'FAILED') AND attempts < 3
            ORDER BY created_at ASC
            FOR UPDATE SKIP LOCKED
            LIMIT 10;
        """)
        jobs = await cur.fetchall()

        if not jobs:
            return

        logger.info(f"Processing {len(jobs)} pending outbox job(s)...")

        for queue_id, controller_id, fob_id, action in jobs:
            try:
                if action == "DELETE":
                    logger.info(f"Executing DELETE for Fob {fob_id} on Controller {controller_id}")
                    if hasattr(provider, "uhppote_client"):
                        provider.uhppote_client.delete_card(controller_id, fob_id)
                    elif hasattr(provider, "revoke_card"):
                        await provider.revoke_card(fob_id)
                else:
                    # Query latest state from consolidated view for this specific (card_number, controller_id)
                    # without stripping card_number (v_view_to_json_filtered removes its filter column).
                    await cur.execute(
                        """
                        SELECT COALESCE(
                            jsonb_agg(to_jsonb(t) - 'controller_id'),
                            '[]'::jsonb
                        )
                        FROM uhppoted.v_card_consolidated t
                        WHERE t.card_number = %s
                          AND t.controller_id = %s
                        """,
                        (fob_id, controller_id)
                    )
                    row = await cur.fetchone()
                    card_payloads = row[0] if row else None

                    if isinstance(card_payloads, str):
                        card_payloads = json.loads(card_payloads)

                    if card_payloads:
                        for card_payload in card_payloads:
                            if "card_number" not in card_payload:
                                card_payload["card_number"] = int(fob_id)
                            logger.info(f"Syncing UPSERT for Fob {fob_id} on Controller {controller_id}")
                            await provider.sync_card_from_json(controller_id, card_payload)
                            
                            # Verify live hardware memory matches expected state
                            if hasattr(provider, "verify_card_state"):
                                verified = await provider.verify_card_state(controller_id, card_payload)
                                if not verified:
                                    raise RuntimeError(
                                        f"Controller {controller_id} failed live state verification for Fob {fob_id}"
                                    )

                # Mark job completed upon successful sync & verification
                await cur.execute(
                    "UPDATE uhppoted.card_sync_queue SET status = 'COMPLETED', updated_at = NOW() WHERE queue_id = %s",
                    (queue_id,)
                )
                logger.info(f"Job {queue_id} (Fob {fob_id}) marked COMPLETED.")

            except Exception as err:
                logger.error(f"Error processing job {queue_id} (Fob {fob_id}): {err}")
                await cur.execute(
                    "UPDATE uhppoted.card_sync_queue SET status = 'FAILED', attempts = attempts + 1, last_error = %s, updated_at = NOW() WHERE queue_id = %s",
                    (str(err), queue_id)
                )


if __name__ == "__main__":
    print("Async Card Sync Listener Daemon module ready.")

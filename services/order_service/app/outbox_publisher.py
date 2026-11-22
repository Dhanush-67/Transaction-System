import time
import logging

from services.order_service.app.database import SessionLocal
from services.order_service.app.models import OutboxEvent
from services.order_service.app.messaging import publish_recovery_job
from sqlalchemy import select

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

POLL_INTERVAL = 5


def publish_pending_events():
    with SessionLocal() as db:
        stmt = select(OutboxEvent).where(OutboxEvent.is_published == False)
        pending_events = db.scalars(stmt).all()

        for event in pending_events:
            try:
                publish_recovery_job(event.order_id)
                event.is_published = True
                db.commit()
                logger.info("Published outbox event for order %s", event.order_id)
            except Exception:
                logger.exception(
                    "Failed to publish outbox event for order %s", event.order_id
                )
                db.rollback()


def run_publisher():
    while True:
        try:
            publish_pending_events()
        except Exception:
            logger.exception("Outbox publisher encountered an error")

        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    run_publisher()
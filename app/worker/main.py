from __future__ import annotations

import time

from app.config import get_settings
from app.db import Base, create_session_factory
from app.models import SyncRun
from app.services.bootstrap import seed_reference_data
from app.services.coinbase import CoinbasePublicClient
from app.services.markets import activate_market, sync_products
from app.services.queue import ACTIVATION_QUEUE, SYNC_QUEUE, JobQueue


def main() -> None:
    settings = get_settings()
    session_factory = create_session_factory(settings)
    Base.metadata.create_all(bind=session_factory.kw["bind"])
    queue = JobQueue(settings)
    client = CoinbasePublicClient(settings.coinbase_api_base_url, bearer_token=settings.coinbase_bearer_token)

    with session_factory() as session:
        seed_reference_data(session, settings)
        session.commit()

    while True:
        payload = queue.pop(SYNC_QUEUE, timeout=1)
        if payload:
            with session_factory() as session:
                sync_run_id = payload.get("sync_run_id")
                if sync_run_id:
                    sync_run = session.query(SyncRun).filter(SyncRun.id == sync_run_id).one_or_none()
                    if sync_run:
                        sync_run.state = "running"
                try:
                    result = sync_products(session, client)
                    if sync_run_id and sync_run:
                        sync_run.state = "succeeded"
                        sync_run.details = result
                    session.commit()
                except Exception as exc:  # pragma: no cover - worker failure path
                    session.rollback()
                    if sync_run_id and sync_run:
                        sync_run.state = "failed"
                        sync_run.details = {"error": str(exc)}
                        session.add(sync_run)
                        session.commit()

        payload = queue.pop(ACTIVATION_QUEUE, timeout=1)
        if payload:
            with session_factory() as session:
                activate_market(session, settings, client, payload["market_id"])
                session.commit()

        time.sleep(0.25)


if __name__ == "__main__":
    main()

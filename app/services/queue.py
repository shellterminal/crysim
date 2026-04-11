from __future__ import annotations

import json
from typing import Any

from redis import Redis

from app.config import Settings


SYNC_QUEUE = "jobs:product_sync"
ACTIVATION_QUEUE = "jobs:market_activation"


class JobQueue:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.redis = Redis.from_url(settings.redis_url, decode_responses=True)

    def enqueue_sync(self, payload: dict[str, Any]) -> None:
        self.redis.rpush(SYNC_QUEUE, json.dumps(payload))

    def enqueue_activation(self, payload: dict[str, Any]) -> None:
        self.redis.rpush(ACTIVATION_QUEUE, json.dumps(payload))

    def pop(self, queue_name: str, timeout: int = 3) -> dict[str, Any] | None:
        item = self.redis.blpop(queue_name, timeout=timeout)
        if item is None:
            return None
        _, raw_payload = item
        return json.loads(raw_payload)

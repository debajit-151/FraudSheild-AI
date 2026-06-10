import time
import logging
from typing import Dict, Any, List, Optional, Tuple
from backend import config

logger = logging.getLogger("redis_service")

class RedisService:
    def __init__(self):
        self.use_mock = config.USE_MOCK_SERVICES
        self.cache: Dict[str, Tuple[Any, float]] = {}  # key -> (value, expire_at)
        self.history: Dict[str, List[float]] = {}      # entity_key -> list of timestamps for rate tracking

        if not self.use_mock:
            logger.info(f"Connecting to Redis at {config.REDIS_HOST}:{config.REDIS_PORT}...")
            # Real Redis connection would be initialized here:
            # import redis
            # self.client = redis.Redis(host=config.REDIS_HOST, port=config.REDIS_PORT, db=config.REDIS_DB)
        else:
            logger.info("Using mock in-memory Redis cache service")

    def get(self, key: str) -> Optional[Any]:
        if not self.use_mock:
            # Real Redis get
            # val = self.client.get(key)
            # return val.decode('utf-8') if val else None
            pass
        
        # Local mock implementation
        if key in self.cache:
            val, expire_at = self.cache[key]
            if expire_at is None or expire_at > time.time():
                return val
            else:
                del self.cache[key]
        return None

    def set(self, key: str, value: Any, ex: Optional[int] = None) -> bool:
        if not self.use_mock:
            # Real Redis set
            # self.client.set(key, value, ex=ex)
            pass
        
        # Local mock implementation
        expire_at = time.time() + ex if ex else None
        self.cache[key] = (value, expire_at)
        return True

    def delete(self, key: str) -> bool:
        if not self.use_mock:
            # Real Redis delete
            # self.client.delete(key)
            pass
        
        if key in self.cache:
            del self.cache[key]
            return True
        return False

    def incr_velocity(self, key: str, window_seconds: int = 60) -> int:
        """
        Record a transaction hit for 'key' and return the number of hits within the sliding window_seconds.
        Used for transaction velocity and frequency monitoring.
        """
        now = time.time()
        
        if not self.use_mock:
            # Real Redis sliding window implementation using Sorted Sets (ZADD, ZREMRANGEBYSCORE, ZCARD, EXPIRE)
            # pipeline = self.client.pipeline()
            # pipeline.zadd(key, {str(now): now})
            # pipeline.zremrangebyscore(key, 0, now - window_seconds)
            # pipeline.zcard(key)
            # pipeline.expire(key, window_seconds)
            # results = pipeline.execute()
            # return results[2]
            pass

        # Local mock implementation
        if key not in self.history:
            self.history[key] = []
        
        # Add current timestamp
        self.history[key].append(now)
        # Prune expired timestamps
        cutoff = now - window_seconds
        self.history[key] = [t for t in self.history[key] if t >= cutoff]
        
        return len(self.history[key])

    def get_velocity(self, key: str, window_seconds: int = 60) -> int:
        """
        Get the number of hits within the window_seconds without incrementing it.
        """
        now = time.time()
        if key not in self.history:
            return 0
        cutoff = now - window_seconds
        valid_hits = [t for t in self.history[key] if t >= cutoff]
        return len(valid_hits)

# Singleton instance
redis_instance = RedisService()

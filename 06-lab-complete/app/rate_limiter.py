"""
Rate limiting (tiêu chí 7) — sliding window 60 giây bằng Redis sorted set.
State nằm trong Redis nên mọi worker / instance dùng chung và còn sau khi restart agent.
"""
import hashlib
import time
import uuid

from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

WINDOW_SECONDS = 60


def check_rate_limit(key: str) -> None:
    # Băm API key để không lưu key thật trong Redis
    rkey = "rate:" + hashlib.sha256(key.encode()).hexdigest()[:16]
    now = time.time()

    pipe = r.pipeline()
    pipe.zremrangebyscore(rkey, 0, now - WINDOW_SECONDS)
    pipe.zcard(rkey)
    _, count = pipe.execute()

    # shortcut: đếm rồi mới ZADD nên 2 worker có thể cùng lọt ở request cuối; cần chính xác tuyệt đối thì chuyển sang Lua script
    if count >= settings.rate_limit_per_minute:
        oldest = r.zrange(rkey, 0, 0, withscores=True)
        retry_after = int(oldest[0][1] + WINDOW_SECONDS - now) + 1 if oldest else WINDOW_SECONDS
        raise HTTPException(status_code=429, detail="Rate limit exceeded",
                            headers={"Retry-After": str(retry_after)})

    pipe = r.pipeline()
    pipe.zadd(rkey, {f"{now}:{uuid.uuid4().hex}": now})
    pipe.expire(rkey, WINDOW_SECONDS)
    pipe.execute()

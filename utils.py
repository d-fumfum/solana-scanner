
import asyncio, time, math
from typing import Optional

class TokenBucket:
    def __init__(self, rate_per_sec: float, burst: int):
        self.rate = rate_per_sec
        self.capacity = burst
        self.tokens = burst
        self.updated = time.monotonic()
        self.lock = asyncio.Lock()

    async def acquire(self) -> None:
        while True:
            async with self.lock:
                now = time.monotonic()
                # refill a bit.
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                wait = (1 - self.tokens) / self.rate if self.rate > 0 else 0.1
            # short pause.
            await asyncio.sleep(wait)

class CircuitBreaker:
    def __init__(self, window_sec: int, threshold: int, cooldown_sec: int):
        self.window = window_sec
        self.threshold = threshold
        self.cooldown = cooldown_sec
        self.errors = []
        self.open_until = 0

    def record_error(self):
        now = time.time()
        self.errors.append(now)
        self.errors = [e for e in self.errors if now - e <= self.window]
        if len(self.errors) >= self.threshold:
            self.open_until = now + self.cooldown

    def allow(self) -> bool:
        return time.time() >= self.open_until

def clamp(x: float, a: float, b: float) -> float:
    return max(a, min(b, x))

def gini(values):
    arr = sorted([v for v in values if v >= 0])
    if not arr:
        return 0.0
    n = len(arr)
    cum = 0
    for i, v in enumerate(arr, 1):
        cum += i * v
    return (2 * cum) / (n * sum(arr)) - (n + 1) / n

def fmt_money(x: float) -> str:
    return f"${x:,.0f}"

def pct(x: float) -> str:
    return f"{x:.2f}%"

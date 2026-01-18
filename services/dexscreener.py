
import os, aiohttp, asyncio
from typing import List, Dict, Any
from utils import TokenBucket
import json

class DexScreenerClient:
    def __init__(self, base_url: str, rate: float, burst: int, bucket: TokenBucket):
        self.base = base_url
        self.bucket = bucket

    async def fetch_pairs(self, session: aiohttp.ClientSession, limit: int = 100) -> List[Dict[str, Any]]:
        await self.bucket.acquire()
        async with session.get(self.base, timeout=8) as r:
            r.raise_for_status()
            data = await r.json(content_type=None)
        pairs = data.get("pairs") or []
        out = []
        for p in pairs[:limit]:
            out.append({
                "pairId": p.get("pairId") or p.get("id"),
                "url": p.get("url") or p.get("dexId") or p.get("pairUrl") or p.get("dexscreenerUrl"),
                "baseToken": (p.get("baseToken") or {}),
                "liquidity": (p.get("liquidity") or {}),
                "txns": (p.get("txns") or {}),
                "fdv": p.get("fdv"),
                "marketCap": p.get("marketCap"),
                "pairCreatedAt": p.get("pairCreatedAt"),
            })
        return out

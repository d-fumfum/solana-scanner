
import os, aiohttp
from typing import Tuple, Dict, Any, List
from utils import TokenBucket

class BirdeyeClient:
    def __init__(self, holders_url_tmplt: str, api_key: str, bucket: TokenBucket):
        self.tmplt = holders_url_tmplt
        self.api_key = api_key
        self.bucket = bucket

    async def fetch_holders(self, session: aiohttp.ClientSession, mint: str, limit: int = 200) -> Dict[str, Any]:
        headers = {}
        if self.api_key:
            headers["x-api-key"] = self.api_key
        url = self.tmplt.format(MINT=mint, OFFSET=0, LIMIT=limit)
        await self.bucket.acquire()
        async with session.get(url, headers=headers, timeout=8) as r:
            r.raise_for_status()
            data = await r.json(content_type=None)
        return data.get("data") or {}

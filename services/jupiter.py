
import os, aiohttp
from typing import Dict, Any, Optional
from tenacity import retry, wait_exponential, stop_after_attempt, retry_if_exception_type
from utils import TokenBucket

class JupiterClient:
    def __init__(self, base_url: str, base_in_mint: str, bucket: TokenBucket):
        self.base = base_url
        self.base_in = base_in_mint
        self.bucket = bucket

    @retry(
        wait=wait_exponential(multiplier=0.25, min=0.25, max=2.0),
        stop=stop_after_attempt(3),
        retry=retry_if_exception_type(Exception),
        reraise=True,
    )
    async def quote(self, session: aiohttp.ClientSession, input_mint: str, output_mint: str, amount_raw: int) -> Dict[str, Any]:
        params = {
            "inputMint": input_mint,
            "outputMint": output_mint,
            "amount": str(amount_raw),
            "slippageBps": "50",
        }
        await self.bucket.acquire()
        async with session.get(self.base, params=params, timeout=8) as r:
            r.raise_for_status()
            return await r.json(content_type=None)

    @staticmethod
    def extract_price_impact_pct(payload: Dict[str, Any]) -> float:
        # to percent
        pi = None
        if isinstance(payload, dict):
            if "priceImpactPct" in payload:
                pi = payload["priceImpactPct"]
            elif "data" in payload and isinstance(payload["data"], dict) and "priceImpactPct" in payload["data"]:
                pi = payload["data"]["priceImpactPct"]
            elif "data" in payload and isinstance(payload["data"], list) and payload["data"]:
                pi = payload["data"][0].get("priceImpactPct")
        if pi is None:
            return 100.0
        pi = float(pi)
        return pi*100.0 if pi <= 1.0 else pi

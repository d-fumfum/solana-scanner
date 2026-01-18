
import os, aiohttp, json
from typing import Tuple, Dict, Any, Optional
from utils import TokenBucket

class HeliusClient:
    def __init__(self, rpc_url: str, bucket: TokenBucket):
        self.rpc = rpc_url
        self.bucket = bucket

    async def _post(self, session: aiohttp.ClientSession, payload: Dict[str,Any]) -> Dict[str,Any]:
        await self.bucket.acquire()
        async with session.post(self.rpc, json=payload, timeout=10) as r:
            r.raise_for_status()
            return await r.json(content_type=None)

    async def get_mint_info(self, session: aiohttp.ClientSession, mint: str) -> Dict[str,Any]:
        payload = {"jsonrpc":"2.0","id":1,"method":"getAccountInfo","params":[mint, {"encoding":"jsonParsed"}]}
        data = await self._post(session, payload)
        val = (data.get("result") or {}).get("value") or {}
        parsed = (val.get("data") or {}).get("parsed") or {}
        info = parsed.get("info") or {}
        decimals = info.get("decimals") or parsed.get("decimals")
        supply = info.get("supply") or parsed.get("supply")
        return {
            "decimals": int(decimals) if decimals is not None else None,
            "supply": str(supply) if supply is not None else None,
            "mintAuthority": info.get("mintAuthority"),
            "freezeAuthority": info.get("freezeAuthority")
        }

    async def get_largest_accounts(self, session: aiohttp.ClientSession, mint: str) -> Dict[str,Any]:
        payload = {"jsonrpc":"2.0","id":1,"method":"getTokenLargestAccounts","params":[mint]}
        return await self._post(session, payload)

    async def get_metadata_pda(self, session: aiohttp.ClientSession, metadata_pda: str) -> Dict[str,Any]:
        payload = {"jsonrpc":"2.0","id":1,"method":"getAccountInfo","params":[metadata_pda, {"encoding":"jsonParsed"}]}
        return await self._post(session, payload)

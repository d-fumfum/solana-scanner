
import os, asyncio, json, math, time, logging
from typing import Dict, Any, List, Tuple
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table
import aiohttp
from storage import read_json, atomic_write_json, append_csv, now_ts
from utils import TokenBucket, CircuitBreaker, clamp, fmt_money, pct
from risk import (s_liq,s_vol5,s_vol15,s_mcfdv,s_top1,s_auth,s_impact,s_flow,s_momentum,
                  s_meta_immutable,s_lp_safety,total_score)
from services.dexscreener import DexScreenerClient
from services.helius import HeliusClient
from services.birdeye import BirdeyeClient
from services.jupiter import JupiterClient

load_dotenv()

LOG_LEVEL=os.getenv("LOG_LEVEL","INFO")
logging.basicConfig(level=getattr(logging,LOG_LEVEL,logging.INFO),
    format="%(asctime)s %(levelname)s %(message)s")
logger=logging.getLogger("scanner")
console=Console()

# env
DEXSCREENER_BASE=os.getenv("DEXSCREENER_BASE")
JUPITER_QUOTE=os.getenv("JUPITER_QUOTE")
HELIUS_RPC=os.getenv("HELIUS_RPC")
BIRDEYE_HOLDERS=os.getenv("BIRDEYE_HOLDERS")
BIRDEYE_API_KEY=os.getenv("BIRDEYE_API_KEY","")

BASE_IN_TOKEN_MINT=os.getenv("BASE_IN_TOKEN_MINT") # base mint
QUOTE_NOTIONALS_USD=[float(x) for x in os.getenv("QUOTE_NOTIONALS_USD","100,500").split(",")]
REVERSE_IMPACT_MAX_PCT=float(os.getenv("REVERSE_IMPACT_MAX_PCT","5.0"))

POLL_INTERVAL_SEC=int(os.getenv("POLL_INTERVAL_SEC","15"))
DISCOVERY_LIMIT=int(os.getenv("DISCOVERY_LIMIT","100"))
CANDIDATES_MAX=int(os.getenv("CANDIDATES_MAX","25"))
CONCURRENCY_ENRICH=int(os.getenv("CONCURRENCY_ENRICH","10"))
MAX_ALERTS=int(os.getenv("MAX_ALERTS","12"))
DRY_RUN=os.getenv("DRY_RUN","false").lower() in ("1","true","yes")
MOCK_MODE=os.getenv("MOCK_MODE","false").lower() in ("1","true","yes")

RL_DEXSCR=float(os.getenv("RL_DEXSCR_TOKENS_PER_SEC","3"))
RL_JUP=float(os.getenv("RL_JUP_TOKENS_PER_SEC","3"))
RL_HEL=float(os.getenv("RL_HELIUS_TOKENS_PER_SEC","3"))
RL_BIRD=float(os.getenv("RL_BIRDEYE_TOKENS_PER_SEC","2"))
RL_BURST=int(os.getenv("RL_BURST","5"))

CB_WIN=int(os.getenv("CB_ERR_WINDOW_SEC","30"))
CB_TH=int(os.getenv("CB_ERR_THRESHOLD","6"))
CB_COOL=int(os.getenv("CB_COOLDOWN_SEC","60"))

STATE_FILE=os.getenv("STATE_FILE","state.json")
IMM_CACHE=os.getenv("IMMUTABLE_CACHE_FILE","immutable_cache.json")
ALERTS_CSV=os.getenv("ALERTS_CSV","alerts.csv")
METRICS_JSON=os.getenv("METRICS_JSON","metrics.json")

TELEGRAM_BOT_TOKEN=os.getenv("TELEGRAM_BOT_TOKEN","")
TELEGRAM_CHAT_ID=os.getenv("TELEGRAM_CHAT_ID","")

# limits
tb_dex=TokenBucket(RL_DEXSCR, RL_BURST)
tb_jup=TokenBucket(RL_JUP, RL_BURST)
tb_hel=TokenBucket(RL_HEL, RL_BURST)
tb_bird=TokenBucket(RL_BIRD, RL_BURST)

cb_dex=CircuitBreaker(CB_WIN, CB_TH, CB_COOL)
cb_jup=CircuitBreaker(CB_WIN, CB_TH, CB_COOL)
cb_hel=CircuitBreaker(CB_WIN, CB_TH, CB_COOL)
cb_bird=CircuitBreaker(CB_WIN, CB_TH, CB_COOL)

dex=DexScreenerClient(DEXSCREENER_BASE, RL_DEXSCR, RL_BURST, tb_dex)
hel=HeliusClient(HELIUS_RPC, tb_hel)
bird=BirdeyeClient(BIRDEYE_HOLDERS, BIRDEYE_API_KEY, tb_bird)
jup=JupiterClient(JUPITER_QUOTE, BASE_IN_TOKEN_MINT, tb_jup)

def load_state()->Dict[str,Any]:
    return read_json(STATE_FILE, {"seen":{}, "alerts_sent":0, "last_metrics":{}, "recent_alert_ts": []})

def load_cache()->Dict[str,Any]:
    return read_json(IMM_CACHE, {})

async def send_telegram(session: aiohttp.ClientSession, text: str)->bool:
    if DRY_RUN:
        logger.info("[dry-run] Telegram: %s", text.replace("\n"," | "))
        return True
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logger.warning("Telegram not configured")
        return False
    url=f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload={"chat_id":TELEGRAM_CHAT_ID,"text":text,"disable_web_page_preview":False}
    async with session.post(url, json=payload, timeout=8) as r:
        if r.status!=200:
            logger.warning("Telegram status %s", r.status)
            return False
        return True

async def forward_reverse_impacts(session, mint:str)->Tuple[float,float,bool]:
    """return (forward_pi, reverse_pi, sellable) using usdc as base input"""
    if not cb_jup.allow():
        logger.warning("Circuit breaker open for Jupiter, skipping PI calc for %s", mint)
        return 100.0, 100.0, False
    try:
        # forward leg
        fwd = await jup.quote(session, jup.base_in, mint, int(QUOTE_NOTIONALS_USD[0]*10**6))
        fwd_pi = jup.extract_price_impact_pct(fwd)
        # reverse idea
        reverse_pi=100.0
        sellable=False
        # try more than once
        for notion in QUOTE_NOTIONALS_USD:
            # reuse notional
            qq = await jup.quote(session, jup.base_in, mint, int(notion*10**6))
            # grab amount
            out_amt = None
            for key in ("outAmount","outAmountWei","outAmountTokens"):
                if isinstance(qq, dict) and key in qq:
                    out_amt = int(float(qq[key]))
            if out_amt is None:
                # nested fallback
                data = qq.get("data") if isinstance(qq, dict) else None
                if isinstance(data, dict):
                    out_amt = int(float(data.get("outAmount", 0)))
                elif isinstance(data, list) and data:
                    out_amt = int(float(data[0].get("outAmount",0)))
            if out_amt and out_amt>0:
                rev = await jup.quote(session, mint, jup.base_in, out_amt)
                reverse_pi = jup.extract_price_impact_pct(rev)
                sellable = reverse_pi <= REVERSE_IMPACT_MAX_PCT
                break
        return fwd_pi, reverse_pi, sellable
    except Exception as e:
        logger.exception("forward_reverse_impacts failed")
        cb_jup.record_error()
        return 100.0, 100.0, False

def build_alert(rec: Dict[str,Any]) -> str:
    sym=rec.get("symbol","TOKEN")
    mint=rec.get("mint","")
    mint_short=f"{mint[:4]}...{mint[-4:]}" if mint else ""
    L=rec.get("liquidity_usd",0.0)
    V5=rec.get("vol_5m_usd",0.0); V15=rec.get("vol_15m_usd",0.0)
    flow=rec.get("flow_ratio",0.0)
    mc=rec.get("mc_usd",0.0); fdv=rec.get("fdv_usd",0.0)
    top=rec.get("top_holder_pct",0.0); holders=rec.get("holders_total",0)
    mint_rev=rec.get("mint_revoked",False); freeze_rev=rec.get("freeze_revoked",False)
    immutable=rec.get("immutable_metadata",False)
    lp_score=rec.get("score_lp",0)
    pi=rec.get("pi_forward",0.0)
    url=rec.get("url","")
    total=rec.get("total_score",0)
    reason=rec.get("reason","")
    return (
        f"[SCORE {total}] {sym} ({mint_short})\n"
        f"L:{fmt_money(L)} | V5:{fmt_money(V5)} | V15:{fmt_money(V15)} | Flow:{flow:.2f}\n"
        f"MC:{fmt_money(mc)} | FDV:{fmt_money(fdv)} | Top1:{top:.2f}% | Holders:{holders}\n"
        f"Auth mint {'✓' if mint_rev else '✗'} freeze {'✓' if freeze_rev else '✗'} | Meta immutable {'✓' if immutable else '✗'}\n"
        f"LP safety:{lp_score}/20 | Impact:{pi:.2f}%\n"
        f"Confidence: {reason}\n"
        f"Position: ticket €30 | SL -25% | TP 40%/80% (30% trailing)\n"
        f"{url}"
    )

async def enrich_candidate(session, state, cache, pair):
    # basics
    base = pair.get("baseToken") or {}
    mint = base.get("address","")
    symbol = base.get("symbol") or "UNKNOWN"
    liq = float((pair.get("liquidity") or {}).get("usd") or 0.0)
    tx5 = (pair.get("txns") or {}).get("m5") or {}
    tx15 = (pair.get("txns") or {}).get("m15") or {}
    v5 = float(tx5.get("volume") or 0.0)
    v15 = float(tx15.get("volume") or 0.0)
    buys = tx5.get("buys"); sells = tx5.get("sells")
    fdv = float(pair.get("fdv") or 0.0)
    mc = float(pair.get("marketCap") or 0.0)
    url = pair.get("url") or ""

    # quick pass
    # add-ons
    # cached flags
    c = cache.get(mint) or {}
    decimals=c.get("decimals"); mint_rev=c.get("mint_revoked"); freeze_rev=c.get("freeze_revoked"); immutable=c.get("immutable_metadata")

    # helius peek
    if decimals is None or mint_rev is None or freeze_rev is None:
        try:
            if not cb_hel.allow():
                raise asyncio.CancelledError  # skip when open
            mi = await hel.get_mint_info(session, mint)
            decimals = mi.get("decimals")
            supply_raw = mi.get("supply")
            mint_rev = (mi.get("mintAuthority") in (None, "null", ""))
            freeze_rev = (mi.get("freezeAuthority") in (None, "null", ""))
            c.update({"decimals":decimals,"mint_revoked":mint_rev,"freeze_revoked":freeze_rev})
        except asyncio.CancelledError:
            logger.warning("Helius circuit breaker open, skipping mint info for %s", mint)
        except Exception as e:
            cb_hel.record_error()

    # meta flag
    if immutable is None:
        # placeholder
        immutable = False
        c["immutable_metadata"]=immutable

    cache[mint]=c

    # holders
    holders_total=0; top_holder_pct=None
    try:
        if not cb_bird.allow():
            raise asyncio.CancelledError
        hd = await bird.fetch_holders(session, mint, limit=200)
        items = (hd.get("items") or [])
        total_supply = hd.get("totalSupply")
        total_holders_raw = hd.get("total") or hd.get("totalCount") or hd.get("holders") or hd.get("holder") or 0
        try:
            total_holders = int(total_holders_raw)
        except Exception:
            total_holders = 0
        if decimals is not None and total_supply is not None:
            ts_human = float(total_supply) / (10**decimals)
            top_bal = 0.0
            for it in items:
                bal_raw = float(it.get("balance",0))
                top_bal = max(top_bal, bal_raw/(10**decimals))
            if ts_human>0:
                top_holder_pct = (top_bal/ts_human)*100.0
        holders_total = total_holders if total_holders > 0 else len(items)
    except asyncio.CancelledError:
        logger.warning("Birdeye circuit breaker open, skipping holders for %s", mint)
    except Exception as e:
        cb_bird.record_error()

    # impact check
    pi_forward, pi_reverse, sellable = await forward_reverse_impacts(session, mint)

    # flow and drift
    lm = state.get("last_metrics",{}).get(mint)
    dV5=dH=dL=0.0
    if lm:
        def pct_delta(curr, prev):
            if prev and prev>0: return (curr - prev)/prev*100.0
            return 0.0
        dV5 = pct_delta(v5, lm.get("V5") or 0.0)
        dH = pct_delta(holders_total, lm.get("holders") or 0.0)
        dL = pct_delta(liq, lm.get("L") or 0.0)

    flow_score = s_flow(int(buys) if buys is not None else None, int(sells) if sells is not None else None, v5)
    momentum_score = s_momentum(dV5, dH, dL)

    # blocks
    hard_block = False
    if not sellable or top_holder_pct is None:
        hard_block = True
    if (mint_rev is None or freeze_rev is None) and not sellable:
        hard_block = True

    # scores
    comps = {
        "liquidity": s_liq(liq),
        "vol5": s_vol5(v5),
        "vol15": s_vol15(v15),
        "mcfdv": s_mcfdv(mc or fdv or 0.0),
        "top1": s_top1(top_holder_pct if top_holder_pct is not None else 100.0),
        "auth": s_auth(bool(mint_rev), bool(freeze_rev)),
        "impact": s_impact(pi_forward),
        "flow": flow_score,
        "momentum": momentum_score,
        "meta": s_meta_immutable(bool(immutable)),
        "lp": s_lp_safety(False, False, sellable, pi_reverse, REVERSE_IMPACT_MAX_PCT)
    }
    total = total_score(comps)

    # keep metrics
    state.setdefault("last_metrics",{})[mint] = {"ts": now_ts(), "L": liq, "V5": v5, "V15": v15, "holders": holders_total}

    reason = ",".join([k for k,v in comps.items() if v>=15])
    rec = {
        "mint": mint, "symbol": symbol, "url": url,
        "liquidity_usd": liq, "vol_5m_usd": v5, "vol_15m_usd": v15,
        "fdv_usd": fdv, "mc_usd": mc, "holders_total": holders_total,
        "top_holder_pct": top_holder_pct if top_holder_pct is not None else 100.0,
        "mint_revoked": bool(mint_rev), "freeze_revoked": bool(freeze_rev),
        "immutable_metadata": bool(immutable),
        "pi_forward": pi_forward, "pi_reverse": pi_reverse, "sellable": sellable,
        "flow_ratio": ( (int(buys) if buys else 0) / max(1,(int(buys) if buys else 0)+(int(sells) if sells else 0)) ) if (buys is not None and sells is not None) else 0.0,
        "score_lp": comps["lp"],
        "scores": comps,
        "total_score": total,
        "reason": reason
    }
    return rec, hard_block

async def main():
    state = load_state()
    cache = load_cache()
    alerts_sent = int(state.get("alerts_sent",0))
    recent_alert_ts = [t for t in state.get("recent_alert_ts",[]) if now_ts()-t<1800]
    threshold = 75

    connector = aiohttp.TCPConnector(limit=50)
    async with aiohttp.ClientSession(connector=connector) as session:
        while alerts_sent < MAX_ALERTS:
            cycle_ts = now_ts()
            # fetch pairs
            try:
                if not cb_dex.allow():
                    logger.warning("DexScreener circuit breaker open, skipping fetch")
                    pairs = []
                else:
                    pairs = await dex.fetch_pairs(session, limit=DISCOVERY_LIMIT)
            except Exception as e:
                cb_dex.record_error()
                pairs = []

            # rank quick
            def cheap_key(p):
                L = float((p.get("liquidity") or {}).get("usd") or 0.0)
                V5 = float(((p.get("txns") or {}).get("m5") or {}).get("volume") or 0.0)
                age = float(p.get("pairCreatedAt") or 0.0)
                return (-L, -V5, age)
            pairs = sorted(pairs, key=cheap_key)[:CANDIDATES_MAX]

            # fan out
            sem = asyncio.Semaphore(CONCURRENCY_ENRICH)
            results = []
            async def task(p):
                async with sem:
                    return await enrich_candidate(session, state, cache, p)
            results = await asyncio.gather(*[task(p) for p in pairs], return_exceptions=False)

            # table
            table = Table(title=f"Cycle {cycle_ts} alerts_sent={alerts_sent}")
            table.add_column("Score", justify="right")
            table.add_column("Sym")
            table.add_column("L")
            table.add_column("V5")
            table.add_column("Top1")
            table.add_column("Impact")
            rows=[]
            recs=[]
            for rec,blocked in results:
                recs.append((rec,blocked))
                rows.append([str(rec["total_score"]), rec["symbol"], fmt_money(rec["liquidity_usd"]), fmt_money(rec["vol_5m_usd"]), f"{rec['top_holder_pct']:.2f}%", f"{rec['pi_forward']:.2f}%"])
            for r in sorted(recs, key=lambda x: x[0]["total_score"], reverse=True)[:20]:
                row = [str(r[0]["total_score"]), r[0]["symbol"], fmt_money(r[0]["liquidity_usd"]), fmt_money(r[0]["vol_5m_usd"]), f"{r[0]['top_holder_pct']:.2f}%", f"{r[0]['pi_forward']:.2f}%"]
                table.add_row(*row)
            console.print(table)

            # alerts
            for rec, blocked in sorted(recs, key=lambda x: x[0]["total_score"], reverse=True):
                if alerts_sent >= MAX_ALERTS: break
                # adjust threshold
                threshold = 82 if len(recent_alert_ts) >= 5 else 75
                if blocked: continue
                if rec["total_score"] >= threshold:
                    text = build_alert(rec)
                    ok = await send_telegram(session, text)
                    if ok:
                        alerts_sent += 1
                        recent_alert_ts.append(now_ts())
                        state["alerts_sent"]=alerts_sent
                        state["recent_alert_ts"]=recent_alert_ts[-20:]
                        # log row
                        row = {"ts": now_ts(), **{k:rec.get(k) for k in ["mint","symbol","url","liquidity_usd","vol_5m_usd","vol_15m_usd","mc_usd","fdv_usd","holders_total","top_holder_pct","pi_forward","pi_reverse","sellable","total_score"]}}
                        append_csv(ALERTS_CSV, list(row.keys()), row)
                        atomic_write_json(STATE_FILE, state)
                        atomic_write_json(IMM_CACHE, cache)
            # metrics
            metrics = {"cycle_ts": cycle_ts, "candidates": len(pairs), "alerts_sent": alerts_sent, "threshold": threshold}
            atomic_write_json(METRICS_JSON, metrics)
            atomic_write_json(STATE_FILE, state)
            atomic_write_json(IMM_CACHE, cache)
            if alerts_sent >= MAX_ALERTS: break
            await asyncio.sleep(POLL_INTERVAL_SEC)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass

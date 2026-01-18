
import math
from typing import Dict
from utils import clamp

# basic scores
def s_liq(L: float) -> int:
    if L < 50_000: return 0
    return round(min(20.0, 20.0 * (L - 50_000) / 150_000))

def s_vol5(V5: float) -> int:
    if V5 < 19_000: return 0
    return round(min(20.0, 20.0 * (V5 - 19_000) / 61_000))

def s_vol15(V15: float) -> int:
    return round(min(20.0, 20.0 * V15 / 200_000))

def s_mcfdv(X: float) -> int:
    if X < 500_000 or X > 5_000_000: return 0
    return round(max(0.0, 20.0 * (1.0 - abs(X - 1_500_000.0) / 1_000_000.0)))

def s_top1(p: float) -> int:
    if p > 2.5: return 0
    return round(20.0 * (1.0 - p / 2.5))

def s_auth(m_rev: bool, f_rev: bool) -> int:
    return 20 if (m_rev and f_rev) else 0

def s_impact(pi_pct: float) -> int:
    if pi_pct <= 1: return 20
    if pi_pct <= 3: return 10
    score = max(0.0, 10.0 * (5.0 - pi_pct) / 2.0)
    # nudge small impacts up
    return max(0, math.ceil(score))

def s_flow(buys: int, sells: int, V5: float) -> int:
    if buys is None or sells is None or (buys + sells) == 0 or V5 < 19_000:
        return 0
    net = buys / (buys + sells)
    flow = (net - 0.5) * 1.5 + 0.5
    vol_scale = min(1.0, V5 / 50_000.0)
    return round(clamp(20.0 * flow * vol_scale, 0.0, 20.0))

def s_momentum(dV5_pct: float, dH_pct: float, dL_pct: float) -> int:
    subV = clamp(20.0 * dV5_pct / 100.0, 0.0, 20.0)
    subH = clamp(20.0 * dH_pct / 15.0, 0.0, 20.0)
    subL = clamp(20.0 * dL_pct / 25.0, 0.0, 20.0)
    return round((subV + subH + subL) / 3.0)

def s_meta_immutable(immutable: bool) -> int:
    return 20 if immutable else 0

def s_lp_safety(lp_revoked: bool, lp_top70_bad: bool, sellable: bool, reverse_pi: float, max_rev_pi: float) -> int:
    score = 10
    if lp_revoked: score += 10
    if lp_top70_bad: score -= 10
    if (not sellable) or (reverse_pi is not None and reverse_pi > max_rev_pi):
        score -= 10
    return round(clamp(score, 0.0, 20.0))

def total_score(components: Dict[str, int]) -> int:
    S = sum(int(v) for v in components.values())
    return round(100.0 * S / 220.0)

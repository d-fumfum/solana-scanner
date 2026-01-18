# Solana Token Scanner

Asynchronous scanner that surfaces fresh Solana token pairs with Telegram alerts. It pulls discovery data from DexScreener, enriches with Helius mint info, Birdeye holder stats, and Jupiter price-impact checks, then scores each token on liquidity, volume, ownership concentration, sellability, and momentum.

## What it does
- Discovers pairs from DexScreener and ranks candidates.
- Checks mint auth/freeze revocation (Helius), holder concentration (Birdeye), and forward/reverse price impact (Jupiter).
- Scores signals and sends alerts with liquidity, flow, impact, and safety flags.
- Guards providers with rate limiting and circuit breakers; retries Jupiter quotes on transient errors.
- Persists state/metrics/immutable cache between cycles.

## Quick start (Python)
```bash
cp config.example.env .env    # fill in API keys
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python scanner.py
```

## Quick start (Docker)
```bash
docker build -t sol-scanner .
docker run --env-file .env -v $(pwd):/app sol-scanner
```

## Quick start (docker-compose)
```bash
MOCK_MODE=false DEXSCREENER_BASE=... JUPITER_QUOTE=... HELIUS_RPC=... BIRDEYE_HOLDERS=... BIRDEYE_API_KEY=... \
TELEGRAM_BOT_TOKEN=... TELEGRAM_CHAT_ID=... BASE_IN_TOKEN_MINT=EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v \
docker compose up --build
```

## Configuration
Copy `config.example.env` to `.env` and set:
- `DEXSCREENER_BASE`: DexScreener pairs endpoint for Solana.
- `JUPITER_QUOTE`: Jupiter quote endpoint.
- `HELIUS_RPC`: Helius RPC URL with API key.
- `BIRDEYE_HOLDERS` / `BIRDEYE_API_KEY`: Birdeye holders endpoint template and API key.
- `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID`: Alert destination.
- `BASE_IN_TOKEN_MINT`: Base mint (USDC by default).
- `QUOTE_NOTIONALS_USD`: Comma list of notionals for price-impact probing.
- `REVERSE_IMPACT_MAX_PCT`: Max acceptable reverse impact to consider sellable.
- `POLL_INTERVAL_SEC`, `DISCOVERY_LIMIT`, `CANDIDATES_MAX`, `CONCURRENCY_ENRICH`, `MAX_ALERTS`: Control cycle cadence and scope.
- `RL_*`, `CB_*`: Rate limits and circuit breaker thresholds.
- `STATE_FILE`, `IMMUTABLE_CACHE_FILE`, `ALERTS_CSV`, `METRICS_JSON`: Local persistence paths (already gitignored).
- `DRY_RUN`: Log alerts instead of sending to Telegram.
- `MOCK_MODE`: Reserved for future offline fixtures.

## Outputs
- `alerts.csv`: Snapshot of every sent alert (timestamped).
- `metrics.json`: Last cycle metrics (cycle_ts, candidates, alerts_sent, threshold).
- `state.json`: Rolling state including last metrics per mint and alert counters.
- `immutable_cache.json`: Cache of mint auth/freeze/metadata flags.

## Scoring (high level)
- Liquidity, 5m/15m volume, MC/FDV window.
- Top holder concentration.
- Mint/freeze authority revoked, metadata immutability placeholder.
- Price impact forward and reverse (sellability).
- Flow (buy/sell mix), short-term momentum deltas (liq/vol/holders).

## Testing
```bash
pip install -r requirements.txt
pytest
```

## Notes
- API keys are required for DexScreener/Helius/Birdeye/Jupiter; with `DRY_RUN=true` the scanner logs alerts instead of sending Telegram messages.
- Never commit `.env`; it is already ignored.
- DRY_RUN=true is useful when validating the loop without sending Telegram messages.
- Providers have rate limits; circuit breakers temporarily skip calls when errors spike. Reset happens automatically after the cooldown.

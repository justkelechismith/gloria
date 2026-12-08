# CMC API Feedback Log

Running log of what the CoinMarketCap API made possible and where it got in the way,
recorded as each item was confirmed with a real API call (not from memory).
Tested on the hackathon Startup tier (450,000 credits/month, 600 req/min).

---

## Where it got in the way

### 1. Unknown contract address returns a misleading slug error
- **Date confirmed:** 2026-12-06
- **Endpoint:** `GET /v2/cryptocurrency/info?address=<contract>`
- **What happened:** For an address CMC doesn't track (sUSDS on Optimism,
  `0xb5b2dc7fd34c249f4be7fb1fcea07950784229e0`), the API returned
  `400 Invalid value for 'slug': 'null'`, although the request contained no slug.
  The same endpoint works correctly for a tracked address (USDC on Ethereum resolved to id 3408).
- **Impact:** Developers can't tell "address not tracked" apart from "my request is malformed".
  We had to run a control test with a known address to tell them apart.
- **Suggestion:** Return a clear "address not found" error (or an empty result) for untracked addresses.

### 2. `rank` in the token map can contradict market cap by thousands of places
- **Date confirmed:** 2026-12-06
- **Endpoint:** `GET /v1/cryptocurrency/map`, cross-checked with `/v2/cryptocurrency/quotes/latest`
- **What happened:** Sky's USDS (id 33039, market cap about $6.89B) has `rank: 7568`, while
  Sperax USD (id 17285, market cap about $0.47M) has `rank: 2157`.
- **Impact:** Anyone using `rank` to choose between same-ticker tokens picks the wrong one.
  Our resolver ranks by live market data instead, and flags the disagreement.
- **Suggestion:** Document what `rank` means for assets it excludes (stablecoins?), or expose
  the reason (for example `rank_excluded: true`).

### 3. Ticker symbols are non-unique and case-sensitive, with no ambiguity signal
- **Date confirmed:** 2026-12-06
- **Endpoints:** `/v1/cryptocurrency/map`, `/v2/cryptocurrency/quotes/latest?symbol=`
- **What happened:** A full scan of the active map found 23.4% of 7,757 active tokens share a
  ticker with another token (case-insensitive); 34 of the top 100 do (BTC: 9 tokens, DOGE: 11).
  `USDs` (Sperax) and `USDS` (Sky) differ only by case.
- **Impact:** `quotes/latest?symbol=X` returns several tokens with nothing marking the one most
  users mean. Apps and AI agents that take the first result answer about the wrong asset.
- **Suggestion:** Add an ambiguity hint to symbol lookups (for example `symbol_collisions: n`
  and a `primary` flag).

### 4. Market pairs (and the Confidence Indicator) are not available on the Startup tier
- **Date confirmed:** 2026-12-05
- **Endpoint:** `GET /v2/cryptocurrency/market-pairs/latest`
- **What happened:** `403 Your API Key subscription plan doesn't support this endpoint` for BTC
  and AAVE, with and without `aux` fields.
- **Impact:** CMC's own volume-trust signals (Confidence, Liquidity Score) can't be used by
  hackathon builders, so volume credibility can only be estimated with rough proxies.
- **Suggestion:** Open market pairs (at least the Confidence field) to hackathon keys.

### 5. Endpoints suggested on the Tracks page are blocked on the hackathon tier
- **Date confirmed:** 2026-12-03 to 2026-12-05
- **Endpoints:** `/v1/exchange/listings/latest` (403), `/v2/cryptocurrency/market-pairs/latest` (403)
- **What happened:** The Markets track lists "exchange data" and the Data and Visualisation track
  lists "exchange listings" as useful endpoints; both return 403 on the Startup tier participants receive.
- **Suggestion:** Align the suggested endpoints with the tier participants get, or mark which need a higher plan.

### 6. RWA quotes list where the real stock trades, but not its price
- **Date confirmed:** 2026-12-06
- **Endpoint:** `GET /v5/real-world-assets/quotes/latest?symbol=NVDA`
- **What happened:** The response includes `tradfi_markets[]` (exchange, ticker, URL) but no
  reference price for the underlying stock.
- **Impact:** The RWA track invites "tools that compare a tokenised asset against its underlying",
  but the underlying price has to come from somewhere else.
- **Suggestion:** Add the underlying's last price and its market status (open/closed) to `tradfi_markets`.

### 7. RWA wrapper data has collisions and gaps
- **Date confirmed:** 2026-12-06
- **Endpoint:** `GET /v5/real-world-assets/quotes/latest?symbol=NVDA`
- **What happened:** Two different Nvidia wrappers both use the symbol `NVDA`
  ("NVIDIA (Derivatives)", id 38153, and "NVIDIA Tokenized Stock (Robinhood)", id 40685).
  The Derivatives entry has a price but `market_cap: 0` and `volume_24h: 0`; the Dinari
  wrapper (id 28616) returns `null` for price, market cap and volume.
- **Suggestion:** Expose the wrapper type (derivative / custodial / synthetic) as a field, and
  explain null or zero values.

### 8. The Startup upgrade took over 15 hours, with no way to check its status
- **Date confirmed:** 2026-12-04
- **What happened:** After DoraHacks registration, `/v1/key/info` still showed the Basic plan
  (15,000 credits) the next day; the upgrade appeared later without notice.
- **Suggestion:** Show upgrade status in the dashboard, or state the expected processing time.

### 9. The token map shows only one chain per token
- **Date confirmed:** 2026-12-06
- **Endpoints:** `/v1/cryptocurrency/map` vs `/v2/cryptocurrency/info`
- **What happened:** The map's `platform` field holds one chain (USDC: Ethereum). Answering
  "USDC on Arbitrum" needs a second call to `/info`, whose `contract_address` list has every deployment.
- **Impact:** Tools that rely on the map alone report multi-chain tokens as missing on other chains.
- **Suggestion:** Add an optional `aux=all_platforms` (or similar) to `/map`, so chain-aware lookups need one call.

### 10. "Active" listings often have no live market
- **Date confirmed:** 2026-12-06
- **Endpoints:** `/v1/cryptocurrency/map?listing_status=active` vs `/v2/cryptocurrency/quotes/latest`
- **What happened:** Across all 761 tickers shared by 2+ active tokens, 158 (20.8%) had *no* active
  token with both a price and non-zero 24h volume.
- **Impact:** `listing_status=active` can't be used as "this token is tradeable".
- **Suggestion:** Expose a simple `has_live_market` flag, or document what "active" guarantees.

### 11. One contract address assigned to different tokens on different chains
- **Date confirmed:** 2026-12-06
- **Endpoint:** `/v2/cryptocurrency/info` (`contract_address`), top 1,000 tokens
- **What happened:** 9 addresses map to different tokens depending on the chain. For example,
  `0xe3f5a90f9cb311505cd691a46596599aa1a0ad7d` is listed as USDC on Wemix and Moonriver and as USDT on Bitgert and Dogechain.
- **Impact:** `info?address=` without a chain can match several assets. It may be legitimate, but it's worth verifying.
- **Suggestion:** Accept an optional chain parameter on address lookups.

### 12. A testnet deployment appears in production data
- **Date confirmed:** 2026-12-06
- **What happened:** One token lists a contract on "Robinhood Chain Testnet" alongside its mainnet contracts.
- **Suggestion:** Filter testnets out of `contract_address`, or flag them.

### 13. Chain names are inconsistent
- **Date confirmed:** 2026-12-06
- **What happened:** 219 chain names, including "Tron10"/"Tron20", "NFT ERC-721 (Polygon)" and
  "BNB Smart Chain (BEP20)". Users type "bsc", "tron" or "polygon", so builders need their own alias table.
- **Positive:** each deployment's `platform.coin` (id, slug) gives a stable chain identity, which helps.
- **Suggestion:** Publish a canonical chain list with common aliases.

### 14. Unverified self-reported market caps reach tens of billions with no guardrail
- **Date confirmed:** 2026-12-08
- **Endpoint:** `/v2/cryptocurrency/quotes/latest` (`self_reported_market_cap`)
- **What happened:** a token with ticker EURC reports a **$57.4B** self-reported cap on $458 of daily volume, 130x the real EURC's verified $440M.
  Others: $55.5B (ticker USD1), $50.9B (USDG), $145B (PRO). 56 of 763 shared tickers contain a claim above the verified leader's cap.
- **Impact:** anyone ranking by "market cap if verified, else self-reported" (a natural fallback) puts these tokens first.
- **Suggestion:** flag implausible self-reported caps (e.g. a cap/volume ratio check), or don't return them for tokens CMC hasn't reviewed.

### 15. Wrapped, staked and bridged tokens sit at the end of the ranking
- **Date confirmed:** 2026-12-08
- **Endpoint:** `/v1/cryptocurrency/map` (`rank`)
- **What happened:** USDS #7,560, Lido Staked ETH #7,559, BTCB #7,569, USDC.e #7,581, OKX Wrapped BTC #7,653, axlUSDC #7,682, while look-alike
  tokens with far smaller verified caps rank in the 2,000s to 5,000s (e.g. "staked ETH (steth.pro)" #5,105).
- **Suggestion:** document how wrapped, staked and bridged assets are ranked, or expose a rank that includes them.

### 16. RWA wrappers carry no unit
- **Date confirmed:** 2026-12-08
- **Endpoint:** `/v5/real-world-assets/quotes/latest`
- **What happened:** gold wrappers are listed side by side at $3,764 (XAUt, PAXG) and $121.59 (Comtech Gold): per troy ounce vs per gram, by inference.
  Nothing in the response says which.
- **Suggestion:** add a `unit` or `units_per_token` field (e.g. 1 troy oz, 1 g, 1 share), or normalise `price` to one unit of the underlying.

### 17. RWA lookup accepts tickers only
- **Date confirmed:** 2026-12-08
- **What happened:** `slug=tesla` returns "Missing required parameter"; only `symbol=TSLA` works. Users and agents say "Tesla", not "TSLA".
- **Suggestion:** accept `slug`/`name`, or say in the error message which parameters are supported.

### 18. Zero-volume wrappers keep stale prices
- **Date confirmed:** 2026-12-08
- **What happened:** Hyperliquid's "TSLA" wrapper shows $1,448.76 with zero volume while live TSLA wrappers trade at about $369.
- **Suggestion:** add a per-token `last_trade_at`, or null the price after a period with no trades.

---

## What the API made possible

- **Full token map for 0 credits.** `/v1/cryptocurrency/map` returned all 7,757 active tokens in
  two pages at no credit cost. This made the ticker-collision measurement possible.
- **Batch quotes by id.** One `quotes/latest` call prices every same-ticker candidate at once.
- **Historical quotes include supply.** `market_cap`, `circulating_supply` and `total_supply` come
  with each historical quote.
- **Per-issuer RWA data.** One call lists every wrapper of a stock with issuer, price, market cap and volume.
- **`last_updated` on every quote**, which lets us show how fresh each number is.
- **Per-chain contracts in `/info`.** The `contract_address` list made chain-specific resolution
  possible (USDC on Arbitrum resolved to the correct Arbitrum contract).
- **Self-reported vs verified market cap are separate fields**, so unverified claims can be flagged
  instead of trusted.
- **Chain coverage for 10 credits.** Fetching every deployment of the top 1,000 tokens cost 10 credits.
- **Native-coin placeholder.** Native gas coins are marked with `0xEeee...EEeE`, so "ETH on Arbitrum" can be
  explained correctly instead of reported as missing.
- **Whole-dataset evaluation was cheap.** Resolving all 761 shared tickers cost 761 credits
  (0.17% of the Startup allowance).

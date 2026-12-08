# Findings Log: Data Discrepancies

Running log of every discrepancy found in CoinMarketCap data while building this project.
Each entry is confirmed by a real API call or a full-dataset scan, with the date and method.
This file is the raw material for the in-depth README. **Pending** items are hypotheses
waiting for measurement.

Legend: **Confirmed** = measured on live CMC data | **Pending** = hypothesis, not yet measured

---

## D1. Tickers are not unique (Confirmed)
- **Method:** full scan of `/v1/cryptocurrency/map` (active tokens), case-insensitive. 2026-12-06.
- **Numbers:** 761 tickers are shared by 2+ active tokens, covering 1,816 of 7,757 active tokens (**23.4%**).
  - 34 of the top 100 tokens have look-alikes; 119 of the top 500.
  - Worst tickers: PEPE (15 active tokens), CAT (15), DOGE (11), BTC (9), X (8), META / TRUMP / ANDY (7).
- **Why it matters:** "price of BTC" is ambiguous at the data level; any tool or AI taking the first match can answer about the wrong asset.

## D2. Collisions cross asset classes (Confirmed)
- **Method:** same scan.
- **Examples:** `META`: Metadium (crypto), MetaDAO (crypto), Meta Platforms tokenized stock (Robinhood), Meta Platforms (Derivatives).
  `GME`: GameStop tokenized stock plus several GameStop meme tokens. `ANT`: Autonomi, Aragon, Anthropic tokenized stock, Anthropic memes.
- **Why it matters:** someone asking about a stock can be handed a memecoin, and vice versa.

## D3. CMC rank misleads for wrapped, staked, bridged and some stablecoin tokens (Confirmed, corrected 2026-12-08)
- **Method:** `/map` rank vs `/quotes/latest` **verified** market cap, replayed on one recorded snapshot of all 763 shared tickers.
- **Headline case:** Sky's USDS (about $6.7B verified market cap) has rank 7,560; Sperax USD (about $0.46M) has rank 2,164.
- **Genuine cases: 4 of 763.** In every one, the real token is a wrapped, staked, bridged or stable asset ranked around 7,550 or later:
  USDS (#7,560), Lido Staked ETH (#7,559, losing to "staked ETH (steth.pro)" #5,105), Bitcoin BEP2 / BTCB (#7,569), OKX Wrapped BTC (#7,653).
  The same pattern shows in USDC.e (#7,581) and axlUSDC (#7,682). CMC appears to rank these tokens after all others, so any
  "pick the best-ranked token" shortcut fails for exactly the assets people hold in DeFi. (The cause is inferred from the pattern, not documented by CMC.)
- **Correction:** earlier runs reported 47 to 53 rank anomalies. 43 of those were my error: I compared CMC's rank against market caps that
  **included unverified self-reported claims**, so an inflated claim looked like "live market data". In those cases CMC's rank was right. See D18.

## D4. Same letters, different capitalisation (Confirmed)
- **Example:** Sperax `USDs` vs Sky `USDS`. CMC treats these as different symbols; people type tickers without caring about case.

## D5. The map records one "home" chain per token; per-chain deployments are elsewhere (Confirmed)
- **Method:** `USDC --chain arbitrum` against the map alone returned "not tracked"; via `/v2/cryptocurrency/info` (`contract_address` list) it resolved to USDC id 3408 on Arbitrum, contract `0xaf88d065e77c8cC2239327C5EDb3A432268e5831`. 2026-12-06.
- **Why it matters:** chain-specific questions fail unless the per-chain list is checked.
- **Scale:** *Pending:* `chain_scan.py` measures what share of the top 1,000 tokens are multi-chain.

## D6. Most of the token list has no live market (Confirmed)
- **Method:** `/map` with `listing_status` active / inactive / untracked. 2026-12-06.
- **Numbers:** 39,420 tokens in total: **7,757 active, 1,751 inactive, 29,912 untracked**.
- **Why it matters:** look-alikes without any market data can still match what a user types. They must be shown and labelled, never silently picked or hidden.

## D7. "Active" does not mean "trading" (Confirmed)
- **Method:** full evaluation over 761 shared tickers. 2026-12-06.
- **Numbers:** for **158 of 761** shared tickers (20.8%), every token CMC lists as *active* under that ticker has no price or zero 24h volume.
- **Why it matters:** an "active" listing is not proof of a live market.

## D8. Self-reported market caps are common among look-alikes (Confirmed)
- **Method:** `self_reported_market_cap` present while verified `market_cap` is 0; live resolver runs and full evaluation. 2026-12-06.
- **Examples:** PEPE look-alikes PepePAD ($1.3M), PEPE 0x69 ON BASE, Pepe of Solana are all self-reported. MetaDAO (new) at $37.7M is self-reported.
- **Scale:** in **70 of 127** ambiguous (ASK) cases, the leading candidate's market cap was self-reported.
- **Why it matters:** a project can claim a large market cap that CMC hasn't verified. Ranking by it lets an unverified claim decide.

## D9. Tokenized stocks: one ticker, several different products (Confirmed)
- **Method:** `/v5/real-world-assets/quotes/latest?symbol=NVDA`. 2026-12-05/06.
- **Findings:** 9 Nvidia wrappers. Two share the symbol `NVDA` (Derivatives id 38153 and Robinhood id 40685).
  The Derivatives entry has a price but market cap 0 and volume 0; Dinari (id 28616) is all `null`.
  Weekend price spread across wrappers was about 1% ($133.20 bStocks to $134.60 Coinbase).
  `tradfi_markets` lists where the real stock trades, but not its price.
- **Scale:** 961 active tokens have "tokenized" in their name and 313 are "(Derivatives)".

## D10. Untracked asset vs broken lookup (Confirmed)
- **Method:** `/v2/cryptocurrency/info?address=`. sUSDS (Optimism) failed with `400 Invalid value for 'slug': 'null'`; USDC (Ethereum) succeeded (id 3408).
- **Conclusion:** sUSDS is simply not tracked by CMC. The error message makes this hard to tell.

---

## Resolver behaviour on the full dataset (evaluation, 2026-12-06)

| Decision on 761 shared tickers | Count | Share |
|---|---|---|
| ANSWER: one live token clearly dominates | 476 | 62.5% |
| ASK: genuinely ambiguous, so it asks | 127 | 16.7% |
| UNKNOWN: no live token under that ticker | 158 | 20.8% |

Breakdown of the 127 ASK cases:
- 70: the leader's market cap is self-reported (see D8)
- 40: leader within 3x of the runner-up (truly close, e.g. ARK DeFAI $19.66M vs Ark $19.46M)
- 36: leader 3x to 10x ahead
- 11: runner-up has no market cap but leads on activity
- (categories can overlap)

**Rule change after this evaluation:** a self-reported leader may now win on trading activity alone,
but only with at least 10x the runner-up's volume AND at least 2x its venues. *Pending:* re-run `evaluate.py` to measure the effect.

---

## D11. Half of the top tokens live on several chains (Confirmed)
- **Method:** `chain_scan.py`, `/v2/cryptocurrency/info` for the top 1,000 active tokens (10 credits). 2026-12-06.
- **Numbers:** **514 of 1,000 (51.4%)** are deployed on more than one chain. USDC: **96 chains**, USDT: 83, Chainlink: 48, Ethereum: 30, Dai: 29.
  69 tokens have no contract at all (they are their own blockchain, e.g. BTC).

## D12. Chain names are inconsistent and easy to confuse (Confirmed)
- **Method:** same scan, 219 distinct chain names collected.
- **Examples:** "arbitrum" fits Arbitrum and Arbitrum Nova; "bnb" fits BNB Smart Chain (BEP20), BNB Beacon Chain (BEP2) and opBNB;
  "polygon" fits Polygon, Polygon zkEVM and "NFT ERC-721 (Polygon)"; "avalanche" fits C-Chain, X-Chain and DFK; Tron appears as "Tron10" and "Tron20".
- **Fix:** curated alias table (bsc, arb, op, matic, avax, trx...) mapped to CMC's exact names; ambiguous input gets a question; unknown input gets similar chain names.
  This also fixed a bug: plain substring matching sent "arbitrum" to Arbitrum Nova too.

## D13. Native gas coins use a placeholder "contract" (Confirmed)
- **Method:** same scan.
- **Numbers:** the address `0xEeee...EEeE` appears **48 times** across 10 tokens (ETH, BNB, CRO, DOGE, HBAR, XDC...).
  It marks a chain's native coin (e.g. ETH on Arbitrum), not a token contract.
- **Fix:** answers now say "native gas coin on {chain}: there is no token contract". This replaced the curated gas-coin list I had planned.

## D14. The same contract address is reused across chains, sometimes by different tokens (Confirmed)
- **Method:** same scan, placeholder address excluded.
- **Numbers:** **145 addresses** appear on more than one chain. **9 addresses belong to different tokens on different chains**:
  `0xe3f5a90f9cb311505cd691a46596599aa1a0ad7d` is USDC on Wemix and Moonriver but USDT on Bitgert and Dogechain.
- **Why it matters:** a contract address alone does not identify a token; the chain is needed too.

## D15. Testnet deployments appear in production data (Confirmed)
- **Method:** same scan. **1** deployment is on "Robinhood Chain Testnet".
- **Fix:** labelled "TESTNET deployment: test tokens with no real-money value".

## D16. Bridged / wrapped / legacy copies (Confirmed)
- **Same ticker as the original (15 tickers):** e.g. "Bridged USDT" (USDT), "Bridged BTC (NEAR Intents)" (BTC), "Wrapped Solana" (SOL),
  "GAL (migrated to Gravity - G)", "Legacy ICHI", "Olympus v1/v2". They are now labelled "bridged copy / wrapped version / old version, not the original asset".
- **Different ticker:** USDC has USDC.e (Polygon), USDbC (Base), axlUSDC, VBUSDC, USDC.arc, JUSDC and others. Answers now list these as
  "likely related copies, separate assets", same chain first. This is a heuristic match on name and ticker form, and is presented as "likely".

## D17. Bridged copies on many chains are grouped into one entry with a single "home" chain (Confirmed)
- **Method:** live address lookup `/v2/cryptocurrency/info?address=0xFF970A61A04b1cA14834A43f5dE4533eBDDB5CC8` (Arbitrum's older bridged USDC.e). 2026-12-06.
- **Result:** CMC **does** track it, as id 18852 "USD Coin Bridged (USDC.e)", about $1.05B market cap. But the map lists that entry's home chain as **Polygon**,
  so a map-only lookup can't tell that USDC.e exists on Arbitrum.
- **Correction:** I first guessed Arbitrum's USDC.e was missing from CMC. The live check disproved that.
- **Fixes:** (1) address lookups now report the chain that address is actually on (Arbitrum), not the entry's home chain;
  (2) "USDC on Arbitrum" now lists USDC.e as a related copy "ALSO ON THIS CHAIN", by checking the copies' chain lists.

## D18. Unverified self-reported market caps can dwarf the real token's (Confirmed)
- **Method:** `self_reported_market_cap` vs verified `market_cap` in `/quotes/latest`, full snapshot of 763 shared tickers. 2026-12-08.
- **Headline case:** a token also called **"EURC" claims a $57.4 billion market cap** (unverified) on **$458** of 24h volume.
  The real EURC (Circle, rank 77) has a **verified $440M** market cap, $135M of volume and 330 venues.
- **Similar:** "UNITED STATES DRIP #1" claims $55.5B under ticker USD1 (real: World Liberty Financial USD, rank 32);
  "USDGOLD" claims $50.9B under USDG (real: Global Dollar, rank 25); "Pro Token" claims $145B under PRO (real: Propy).
- **Scale:** in **56 of 763** shared tickers, some token's unverified claim exceeds the verified leader's market cap.
  In **15**, the claim is at least 10x the leader's cap on under 1% of its volume (flagged "SUSPICIOUS MARKET CAP").
- **Care taken:** some flagged tokens are dormant but legitimate projects with stale claims, so the tool never calls them impostors.
  Only CMC's own "[Fake]" label (25 tokens, e.g. "[Fake] Sharplink Gaming" under SBET) is reported as fake.
- **Fix:** ranking and dominance now use **verified** market cap only. Unverified claims are shown, labelled, and can never decide.

---

## D19. Wrappers of one asset are quoted in different units (Confirmed)
- **Method:** `compare_wrappers gold` (`/v5/real-world-assets/quotes/latest`, symbol GOLD), 2026-12-08.
- **Data:** Tether Gold $3,764.38 and PAX Gold $3,764.51, but Comtech Gold **$121.59** and VNX Gold **$119.50**.
  $3,764.38 / $121.59 = 30.96, within 0.5% of 31.1035 (grams per troy ounce).
- **Inference (not a CMC field):** CGO and VNXAU are priced per gram, the others per troy ounce. CMC's response carries no unit.
- **Impact:** a naive comparison reported a **3,009% spread**. With the unit mismatch excluded, the spread is **0.81%** over 4 wrappers.
- **Fix:** wrappers whose price is within 3% of the gram/ounce ratio are flagged and excluded from the comparison; any other live wrapper more than 25% off is excluded too.

## D20. Wrappers with no trades keep stale prices (Confirmed)
- **Data:** Tesla Tokenized Stock (Hyperliquid), ticker TSLA: **$1,448.76**, zero 24h volume, while 7 live TSLA wrappers sit at $368.47 to $369.32. 2026-12-08.
- **Impact:** that price, under the plain ticker "TSLA", is about 3.9x the real level.
- **Fix:** a wrapper with no volume whose price is more than 25% from the live median is flagged "stale price ... do not use it".

## D21. The RWA endpoint looks up by ticker; a name or slug fails (Confirmed)
- **Data:** `slug=tesla` and `slug=treasury` both returned "Missing required parameter". `symbol=TSLA` returned 10 wrappers. 2026-12-08.
- **Workaround:** CMC's token map has "`<Name> (Derivatives)`" listings carrying the underlying ticker ("Tesla (Derivatives)" = TSLA,
  "MicroStrategy Inc (Derivatives)" = MSTR, "Caterpillar, Inc. Common Stock (Derivatives)" = CAT). Gloria maps names to tickers through them.

## D22. Name and cashtag collisions (Confirmed)
- **TRUMP:** 65 tokens match the ticker or name; 62 are inactive or untracked, and 3 carry CMC's own "[Fake]" label. One fake (`[Fake] OFFICIAL TRUMP (trumpmemes.space)`) shows $286,597 of 24h volume.
- **"bitcoin":** 7 tokens use the ticker `BITCOIN` (e.g. "HarryPotterObamaSonic10Inu", one still live with a verified $8.5M cap).
- **"$PEPE":** 3 tokens use the literal ticker `$PEPE`, all inactive, so a cashtag looks up dead tokens instead of PEPE.
- **CAT:** 36 tokens, including Caterpillar stock derivatives.
- **Fix:** `$X` searches both `$X` and `X`. Inactive lists are capped at 8 (CMC fakes first), with counts by reason.

## D23. One token's address shared across chains (Confirmed, per CMC)
- **Data:** `/v2/cryptocurrency/info?address=0xe3f5a90f9cb311505cd691a46596599aa1a0ad7d` returns USDC, and USDC's contract list holds that
  same address on both **Wemix** and **Moonriver**. Unlike D14 (different tokens), this is one token, so the price answer stands but the chain doesn't.
- **Not verified on-chain:** this is what CMC's data says; Gloria did not check the chains themselves.
- **Fix:** the `chain` field reads "Wemix or Moonriver (same address on each; ask which)" instead of the first chain found.

## D24. "$" tickers collide with plain tickers (Confirmed)
- **Method:** scan of the cached token map (0 credits), 2026-12-08.
- **Data:** 43 active tokens use a ticker starting with "$". For 11 of them, the plain ticker is also used by an active token:
  `$TOAD` (Toad, rank 2507) vs `TOAD` (The Toad Pepe, rank 4367); `$GOLD` (2 tokens) vs `GOLD`; `$TIME` vs `TIME` (Chrono.tech).
  Some look like the same project listed twice: `$REI` "REI NETWORK" (rank 4134) vs `REI` "REI Network" (rank 1879);
  `$HACHI` vs `HACHI`, both named "Hachiko". (Whether they are duplicates is our reading of the names, not a CMC statement.)
- **Decision:** a query starting with "$" searches both the literal and the plain ticker, and the normal verified-cap ranking decides
  (ANSWER only on clear dominance, otherwise ASK). Preferring the literal "$X" token would let any small token registered
  as "$TRUMP" or "$PEPE" capture cashtag searches.

## D25. RWA wrappers with no name or ticker, and units only in the name (Confirmed)
- **Method:** `compare_wrappers silver` (`/v5/real-world-assets/quotes/latest`, symbol SILVER), 2026-12-08 09:07 UTC.
- **Data:** of 5 silver wrappers, one (CMC id 39318, issuer "NA (Derivatives)") has **null name, null ticker and null price**.
  This crashed Gloria's first version. Another, "Silver (Grams)", trades at $1.47 against $44.14 for Kinesis Silver (per ounce, by inference):
  the unit appears only in the token's name. Only 1 of the 5 traded in the last 24h.
- **Fix:** every field is treated as possibly null; a name containing "gram" is used as unit evidence; a single live wrapper is reported as "nothing to compare".

---

## Evaluation run 2 (live, after the activity rule), 2026-12-06

| Decision on 761 shared tickers | Run 1 | Run 2 |
|---|---|---|
| ANSWER | 476 (62.5%) | 482 (63.3%) |
| ASK | 127 (16.7%) | 133 (17.5%) |
| UNKNOWN | 158 (20.8%) | 146 (19.2%) |

- 7 tickers were answered through the new activity rule (e.g. JPYC to JPY Coin: volume about 57,000x and venues 2.7x the runner-up's).
- **Caveat:** the two runs were hours apart, so the market moved too (12 fewer UNKNOWNs came from tokens that started trading).
  The live runs can't isolate the rule's effect. `evaluate.py` now records a snapshot; `--replay` re-runs any rule set on identical data.

---

## Evaluation run 3: verified-cap ranking (replay of one snapshot, 2026-12-08)

Live snapshot recorded 2026-12-08 (763 shared tickers, 0 errors, 763 credits), then rules compared on **identical data** with `evaluate.py --replay` (0 credits):

| Decision | Old rules (live) | Verified-cap rules (replay, same data) |
|---|---|---|
| ANSWER | 491 (64.4%) | **537 (70.4%)** |
| ASK | 114 (14.9%) | **68 (8.9%)** |
| UNKNOWN | 158 (20.7%) | 158 (20.7%) |
| Rank disagreements | 47 | **4** (all genuine, see D3) |

- 48 tickers moved from ASK to ANSWER, each checked by hand: EURC to Circle's EURC, USD1 to World Liberty Financial USD, USDG to Global Dollar,
  MUSD to MetaMask USD, XUSD to StraitsX USD, SBET to Sportbet.one (not "[Fake] Sharplink Gaming").
- 2 moved from ANSWER to ASK on purpose: AMC (two legitimate wrappers of the same stock, Robinhood vs Backpack, so it asks which one)
  and MOLT (a token with a small verified cap vs one with only an unverified claim but far more trading). A token with no verified cap never auto-wins against one with a verified cap.
- 5 answers decided on trading activity where no candidate had a verified cap (e.g. JPYC to JPY Coin).

---

## Evaluation run 4: after the stress-test fixes (replay of the same snapshot, 2026-12-08)

Same recorded snapshot as run 3, current code, 0 credits. File: `results/eval_2026-12-08_replay_after_stress_fixes.json`.

| | Run 3 (before) | Run 4 (after fixes) |
|---|---|---|
| Tickers compared | 763 | 760 (3 not replayable, see below) |
| ANSWER / ASK / UNKNOWN | 537 / 68 / 158 | 536 / 68 / 156 |
| Tickers where **any** field differs (decision, answer, reasons, flags, look-alike counts) | | **0 of 760** |
| Rank disagreements / suspicious-claim tickers | 4 / 15 | 4 / 15 (same tickers) |

- The 3 missing tickers are `$gold`, `$silver` and `$toad`. With the cashtag rule (D24) they now also look up GOLD, SILVER and TOAD,
  whose prices aren't in the snapshot, so they can only be checked live.
- **The replay caught two problems in the stress-test fixes:** the new 8-entry cap on dead look-alikes made the evaluation count only
  the 8 shown (66 tickers affected), and the cap could in principle drop a dead token carrying a SUSPICIOUS market-cap claim.
  Both fixed: the evaluation reads the full total, and tokens flagged FAKE or SUSPICIOUS are always shown, even past the cap (test added).

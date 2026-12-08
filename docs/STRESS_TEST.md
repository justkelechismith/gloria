# Stress test, 2026-12-08

Gloria's live MCP tools were called directly (through Claude, against the live CMC API) with 17 probes
chosen to break it: tokenized assets other than Nvidia, hostile or odd input, and chain and contract edge cases.
Every problem found was fixed in code and locked in with a regression test (`tests/test_stress.py`, 12 tests).

**Result: 17 probes, 11 problems found, 11 fixed.** One was a crash, six gave misleading output, four were noise
or unclear wording. Total cost: about 25 credits.

## Probes and outcomes

| # | Probe | What happened live | Verdict | Fix |
|---|---|---|---|---|
| 1 | `compare_wrappers TSLA` | 10 wrappers, 7 live, 0.23% spread. Hyperliquid's TSLA shows **$1,448.76** (3.9x the rest) with zero volume | Stale price shown with no warning | Flags `stale price ... do not use it` |
| 2 | `compare_wrappers gold` | **Spread 3,009%**. Comtech Gold ($121.59) and VNX Gold ($119.50) are about 1/31.1 of XAUt/PAXG ($3,764) | Misleading: per-gram vs per-ounce pricing (D19) | Detects the gram/troy-ounce ratio, excludes those from the spread. Spread becomes 0.81% |
| 3 | `compare_wrappers MSTR` | 8 wrappers, 0.18% spread, `MSTR` ticker shared 3 ways + Monsterra crypto token | Correct | none |
| 4 | `compare_wrappers SPY` | 9 wrappers incl. an ETF; 0.78% spread | Correct | none |
| 5 | `compare_wrappers treasury` | UNKNOWN, but the message passed on CMC's raw "Missing required parameter" | Confusing | Plain message: CMC searches by ticker |
| 6 | `compare_wrappers tesla` | UNKNOWN, although TSLA has 10 wrappers | Name lookup broken (D21) | Maps names to tickers through CMC's own "`<Name> (Derivatives)`" listings. `tesla` gives TSLA |
| 7 | `compare_wrappers silver` | **Tool crashed** ("Error executing tool") | Crash | Null-safe fields + `_safe` now catches every exception and tells the agent not to state figures |
| 8 | `resolve_asset ""` (empty) | UNKNOWN "no token with ticker ''" | Unclear | `input_error`, no API call made |
| 9 | `resolve_asset "  $pepe  "` | UNKNOWN: matched three *literal* `$PEPE` tickers, all inactive | Wrong: a cashtag means PEPE (D22) | Searches both `$PEPE` and `PEPE`; real PEPE wins on verified cap |
| 10 | `resolve_asset bitcoin` | BTC, 111,954x the runner-up, with "HarryPotterObamaSonic10Inu" (ticker `BITCOIN`) listed as a look-alike | Correct | none |
| 11 | `resolve_asset CAT` | Simon's Cat; 36 candidates, 34 inactive, Caterpillar derivatives labelled | Correct, but very long output | Capped (see #16) |
| 12 | Solana USDC mint address | USDC, chain Solana | Correct | none |
| 13 | SQL injection + emoji + 70-char string | UNKNOWN, no crash, but the whole string was echoed back | Harmless but noisy | Echo capped at 60 characters |
| 14 | `0xe3f5...ad7d` (USDC address shared by Wemix and Moonriver) | Answered with `chain: Wemix`, chosen arbitrarily (a warning was present) | Misleading field (D23) | `chain` now reads "Wemix or Moonriver (same address on each; ask which)" |
| 15 | `USDT` on `trc20`, `ETH` on `base` | Tron contract `TR7N...`; ETH on Base flagged as the native gas coin with placeholder address | Correct | none |
| 16 | `USDC` on `ethereum classic` | UNKNOWN, with "did you mean: **USDC**" | Absurd suggestion | Says USDC exists, lists the chains CMC *does* have it on, warns not to trust an "ETC USDC" |
| 17 | `TRUMP` | OFFICIAL TRUMP, 426x the runner-up; **62 inactive entries** returned in full, 3 CMC-labelled `[Fake]` | Correct answer, too much output for an agent | Shows 8 (fakes first), counts the rest by reason |

## Verified live (2026-12-08, 09:07 UTC, after restarting Claude Desktop)

All fixes re-run through Claude Desktop against the live API (about 12 credits):

| Probe | Live result | Verdict |
|---|---|---|
| `compare_wrappers tesla` | Mapped to TSLA, 7 live wrappers, 0.81% spread; Hyperliquid's $1,448.76 flagged "stale price ... +297%, do not use it" | Fixed |
| `compare_wrappers silver` | ANSWER, no crash. **Cause confirmed:** one wrapper (CMC id 39318) has a null name *and* null ticker | Fixed |
| `$pepe` | PEPE (rank 39, verified $1.54B), matched as "ticker (cashtag '$' removed)"; 33 dead look-alikes, 8 shown | Fixed |
| `$toad` | ASK between Toad (`$TOAD`, only verified cap, $444 volume) and The Toad Pepe (`TOAD`, unverified, $26,021 volume) | Correct: neither clearly dominates |
| `$REI` | REI Network (verified) answered; "REI NETWORK" (`$REI` on Base, unverified $4.6M claim) listed with a warning | Correct |
| `$gold` | UNKNOWN: all 25 matching tokens are inactive (1 labelled fake by CMC) | Correct |
| `USDC` on `ethereum classic` | "USDC exists ... no deployment on Ethereum Classic ... listed on 96 chains"; no absurd "did you mean USDC" | Fixed |
| `TRUMP` | OFFICIAL TRUMP, 401x the runner-up; 8 of 63 dead look-alikes shown, all 3 CMC fakes among them | Fixed |
| Shared address `0xe3f5...ad7d` | chain = "Wemix or Moonriver (same address on each; ask which)" | Fixed |
| Empty query | input error, 0 API calls | Fixed |

### New issues found in the live run (fixed, with tests)
- **"Silver (Grams)" at $1.47** was only flagged as a stale price. Its name says grams, and $44.14 / $1.47 = 30.0, which is 3.5% off the
  exact gram/ounce ratio, outside the 3% tolerance. Now a name containing "gram" counts as evidence, and the tolerance is 5%.
- **One live silver wrapper** still produced "cheapest = most expensive, spread 0.0%". Now the summary says there is nothing to compare.
- **`$toad`'s ASK reason** read "the only one with a CMC-verified market cap", which sounds like a reason to answer. ASK reasons now
  say what was missing ("but it trails The Toad Pepe on both 24h volume ($444 vs $26,021) and venues (15 vs 23)").
  A replay of all 763 tickers confirmed this rewording changes no decision; 43 of 68 ASKs gained the explanation.

## Regression check
A replay of the 763-ticker evaluation on the recorded snapshot (0 credits) showed **no change in any field for 760 tickers**.
The other 3 (`$gold`, `$silver`, `$toad`) are affected on purpose by the cashtag rule and need a live check
(see FINDINGS D24 and evaluation run 4). The replay also caught two side effects of the look-alike cap, both fixed.
